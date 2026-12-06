"""The role map sidecar: `out/<name>.roles.json` beside the print-ready 3MF, triangle for triangle.

The 3MF lists its triangles face by face in role order (`in_role_order`), so each face's role is one
range of triangle indices in the sidecar. Coordinates (zones) are in the printed orientation, as in the 3MF.
The slicing back end turns the ranges into seam paint, modifiers and per-object settings; this side only
says what each face is for.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import trimesh

from .facemesh import FaceMesh, reorder
from .roles import ROLES, RoleMap

ROLE_MAP_SCHEMA = 1
ZONE_ROLES = ("mating", "thread")   # face groups the back end may reinforce with a modifier
AREA_DECIMALS = 3                   # mm², in the sidecar
BBOX_DECIMALS = 3                   # mm, a zone's box in the sidecar


def in_role_order(fm: FaceMesh, rm: RoleMap) -> FaceMesh:
    """The triangles reordered by role (ROLES order), then face, each face's triangles keeping their order."""
    rank = np.array([ROLES.index(face.role) for face in rm.faces], dtype=np.int32)
    return reorder(fm, np.lexsort((fm.face, rank[fm.face])))


def turn_for_print(fm: FaceMesh, print_down) -> None:
    """Turn the mesh in place as `orient.print_ready` turns a mesh: `print_down` on the bed, standing on Z = 0.

    In place, so the build never holds a second copy of the part's triangles.
    """
    from .checks import down_vector

    fm.mesh.apply_transform(trimesh.geometry.align_vectors(down_vector(print_down), [0, 0, -1]))
    fm.mesh.apply_translation((0, 0, -fm.mesh.bounds[0][2]))


def zones(fm: FaceMesh, rm: RoleMap, margin_mm: float) -> list[dict]:
    """A reinforce zone per group of `mating` or `thread` faces (connected triangles of one role and fit):
    the group's bounding box grown by `margin_mm`, and whether a `cosmetic` triangle reaches into it
    (a modifier cut through a seen face leaves lines on it). In the order of the groups' first triangles."""
    keys = sorted({(f.role, f.fit) for f in rm.faces if f.role in ZONE_ROLES},
                  key=lambda k: (ROLES.index(k[0]), k[1] or ""))
    if not keys:
        return []
    key_of_face = np.array([keys.index((f.role, f.fit)) if f.role in ZONE_ROLES else -1 for f in rm.faces])
    key = key_of_face[fm.face]
    picked = np.flatnonzero(key >= 0)
    sub = fm.mesh.faces[picked]
    pairs = trimesh.graph.face_adjacency(faces=sub)
    pairs = pairs[key[picked[pairs[:, 0]]] == key[picked[pairs[:, 1]]]]
    label = trimesh.graph.connected_component_labels(pairs, node_count=len(picked))
    order = np.argsort(label, kind="stable")
    starts = np.flatnonzero(np.r_[True, np.diff(label[order]) != 0])
    corners = fm.mesh.vertices[sub[order]]                       # (k, 3, 3), grouped by label
    lo = np.minimum.reduceat(corners.min(axis=1), starts) - margin_mm
    hi = np.maximum.reduceat(corners.max(axis=1), starts) + margin_mm
    first = order[starts]                                        # each group's first triangle (picked is sorted)
    touches = _touches_cosmetic(fm, rm, lo, hi)
    out = []
    for g in np.argsort(first):
        role, fit = keys[key[picked[first[g]]]]
        out.append({
            "role": role,
            "fit": fit,
            "bbox_mm": [[round(float(v), BBOX_DECIMALS) for v in lo[g]], [round(float(v), BBOX_DECIMALS) for v in hi[g]]],
            "touches_cosmetic": bool(touches[g]),
        })
    return out


def _touches_cosmetic(fm: FaceMesh, rm: RoleMap, lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """For each box (lo[g], hi[g]): whether a cosmetic triangle meets it."""
    cosmetic = np.array([f.role == "cosmetic" for f in rm.faces], dtype=bool)
    tris = np.flatnonzero(cosmetic[fm.face])
    touches = np.zeros(len(lo), dtype=bool)
    if len(tris) == 0:
        return touches
    corners = fm.mesh.vertices[fm.mesh.faces[tris]]
    tree = trimesh.util.bounds_tree(np.hstack((corners.min(axis=1), corners.max(axis=1))))
    for g in range(len(lo)):
        near = np.fromiter(tree.intersection(np.r_[lo[g], hi[g]]), dtype=np.int64)
        touches[g] = len(near) > 0 and bool(_meets_box(corners[near], lo[g], hi[g]).any())
    return touches


def _meets_box(tri: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """Whether each triangle (k, 3, 3) meets the box: no separating axis among the box's three, the
    triangle's normal and the nine edge-axis cross products (Akenine-Möller)."""
    centre, half = (lo + hi) / 2, (hi - lo) / 2
    v = tri - centre
    apart = (v.min(axis=1) > half).any(axis=1) | (v.max(axis=1) < -half).any(axis=1)
    edges = (v[:, 1] - v[:, 0], v[:, 2] - v[:, 1], v[:, 0] - v[:, 2])
    axes = [np.cross(edges[0], edges[1])] + [np.cross(unit, e) for unit in np.eye(3) for e in edges]
    for axis in axes:
        p = np.einsum("kij,kj->ki", v, axis)
        r = np.abs(axis) @ half
        apart |= (p.min(axis=1) > r) | (p.max(axis=1) < -r)
    return ~apart


def write_role_map(path: Path, fm: FaceMesh, rm: RoleMap, file: str, file_sha256: str, zones: list[dict]) -> None:
    """The sidecar for the 3MF `file` written from `fm` (already in role order, as printed).

    UTF-8, LF, indent 1, keys sorted. Raises ValueError when a face's triangles are not one run, or the
    runs are not in role order: the ranges would not describe the 3MF.
    """
    from .manifest import write_manifest

    face = fm.face
    if len(face) == 0:
        raise ValueError("the role map needs triangles")
    starts = np.flatnonzero(np.r_[True, np.diff(face) != 0])
    ends = np.r_[starts[1:], len(face)]
    ids = face[starts]
    if len(np.unique(ids)) != len(ids):
        raise ValueError("each face's triangles must be one contiguous run (reorder with in_role_order)")
    ranks = [(ROLES.index(rm.faces[i].role), int(i)) for i in ids]
    if ranks != sorted(ranks):
        raise ValueError("the faces must run in role order, then by face (reorder with in_role_order)")
    faces = []
    for i, start, end in zip(ids.tolist(), starts.tolist(), ends.tolist()):
        role = rm.faces[i]
        faces.append({"face": i, "start": start, "end": end, "role": role.role, "fit": role.fit,
                      "area_mm2": round(role.area_mm2, AREA_DECIMALS), "reason": role.reason})
    write_manifest({
        "schema": ROLE_MAP_SCHEMA,
        "file": file,
        "file_sha256": file_sha256,
        "triangles": len(face),
        "faces": faces,
        "areas_mm2": {role: round(area, AREA_DECIMALS) for role, area in rm.areas().items()},
        "zones": zones,
        "notes": list(rm.notes),
    }, path)


def summary(rm: RoleMap) -> str:
    """Area per role in mm² and its share of the part's surface, for the build report."""
    areas = rm.areas()
    total = sum(areas.values()) or 1.0
    return ", ".join(f"{role} {area:.0f} mm² ({100 * area / total:.0f} %)" for role, area in areas.items())
