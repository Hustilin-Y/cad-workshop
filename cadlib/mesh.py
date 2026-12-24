"""Operations on finished meshes for remixes (STL/3MF): repair, scale, cut, booleans.

Booleans are done by manifold3d: it is reliable on triangle meshes, where OCCT stumbles.
Tool bodies are easiest to build in build123d (exact cylinders, slots, fasteners from cadlib.fasteners)
and pass here as they are: they are turned into meshes automatically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import manifold3d
import numpy as np
import trimesh

from .meshio import SKIPPED, load_mesh


@dataclass
class RepairResult:
    mesh: trimesh.Trimesh
    notes: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.notes)


# --- loading and repair -----------------------------------------------------


def repair(mesh: trimesh.Trimesh) -> RepairResult:
    """Usual repair of a downloaded mesh. Changes topology, never the shape; everything done is listed in notes."""
    mesh = mesh.copy()
    notes: list[str] = []

    verts_before = len(mesh.vertices)
    mesh.merge_vertices()
    if len(mesh.vertices) < verts_before:
        notes.append(f"merged duplicate vertices: {verts_before - len(mesh.vertices)}")

    # A zero-area triangle may be what closes the mesh: some exporters split one side of an
    # edge and fill the T-junction with it. Dropping it opens the mesh for good, so such a
    # triangle is flipped into its neighbour first, and what cannot be flipped stays when
    # dropping it would open a closed mesh.
    closed_before = mesh.is_watertight
    faces, flipped = _flip_slivers(np.asarray(mesh.vertices), np.asarray(mesh.faces))
    if flipped:
        candidate = trimesh.Trimesh(vertices=mesh.vertices, faces=faces, process=False)
        if candidate.is_watertight or not closed_before:
            mesh = candidate
            notes.append(f"rebuilt zero-area triangles at T-junctions: {flipped}")

    keep = mesh.nondegenerate_faces() & mesh.unique_faces()
    if not keep.all():
        cleaned = mesh.copy()
        cleaned.update_faces(keep)
        cleaned.remove_unreferenced_vertices()
        if closed_before and not cleaned.is_watertight:
            notes.append(f"kept {int((~keep).sum())} zero-area triangles: dropping them would open the mesh")
        else:
            notes.append(f"removed degenerate and duplicate triangles: {len(mesh.faces) - len(cleaned.faces)}")
            mesh = cleaned

    if not mesh.is_winding_consistent:
        trimesh.repair.fix_winding(mesh)
        notes.append("made triangle winding consistent")
    if not mesh.is_watertight:
        trimesh.repair.fill_holes(mesh)
        notes.append("closed holes" if mesh.is_watertight else "could not close the holes: the mesh stays open")
    if mesh.volume < 0:
        mesh.invert()
        notes.append("the mesh was inside out: normals flipped")
    return RepairResult(mesh, notes)


def _flip_slivers(vertices: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, int]:
    """Replace each zero-area triangle on three distinct vertices by an edge flip.

    Such a triangle (u, m, w) has m on the edge u-w of its neighbour (u, w, x). The pair
    becomes (u, m, x) and (m, w, x): the same surface, no zero-area triangle, every edge
    still shared by two faces. Returns the new faces and how many triangles were rebuilt.
    A triangle whose neighbour is zero-area too waits for the next pass, so a chain of
    T-junctions on one edge unwinds from the real triangle outward. A flip that would make another
    zero-area triangle (vertices a hair over the merge distance apart) is not made: every flip
    leaves one fewer, so the loop ends.
    """
    faces = np.array(faces, dtype=np.int64)
    n_vertices = len(vertices)
    flipped = 0

    def key(a, b):
        return np.minimum(a, b) * n_vertices + np.maximum(a, b)

    while True:
        ok = trimesh.triangles.nondegenerate(vertices[faces], height=trimesh.tol.merge)
        distinct = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 2] != faces[:, 0])
        slivers = np.flatnonzero(~ok & distinct)
        if len(slivers) == 0:
            break
        # every undirected edge of the mesh as one sorted integer, to find a face's neighbour
        edge_keys = key(faces[:, [0, 1, 2]], faces[:, [1, 2, 0]]).ravel()
        order = np.argsort(edge_keys, kind="stable")
        sorted_keys = edge_keys[order]

        def owners(k):
            lo, hi = np.searchsorted(sorted_keys, k, "left"), np.searchsorted(sorted_keys, k, "right")
            return order[lo:hi] // 3

        touched: set[int] = set()
        progress = 0
        for t in slivers:
            if t in touched:
                continue
            tri = faces[t]
            lengths = np.linalg.norm(vertices[tri[[1, 2, 0]]] - vertices[tri], axis=1)
            i = int(np.argmax(lengths))                    # the long edge runs tri[i] → tri[i + 1]
            u, w, mid = int(tri[i]), int(tri[(i + 1) % 3]), int(tri[(i + 2) % 3])
            pair = owners(key(u, w))
            if len(pair) != 2:
                continue                                   # an open or a non-manifold edge: not ours
            n = int(pair[0] if pair[1] == t else pair[1])
            if n == t or n in touched or not ok[n]:
                continue
            j = next(j for j in range(3) if faces[n][j] not in (u, w))
            x, p, q = int(faces[n][j]), int(faces[n][(j + 1) % 3]), int(faces[n][(j + 2) % 3])
            if x == mid or len(owners(key(mid, x))):
                continue                                   # the new edge would double an existing one
            pair_of_two = np.array([(p, mid, x), (mid, q, x)])
            if not trimesh.triangles.nondegenerate(vertices[pair_of_two], height=trimesh.tol.merge).all():
                continue
            faces[t] = (p, mid, x)                         # the neighbour's own winding is kept
            faces[n] = (mid, q, x)
            touched.update((int(t), n))
            progress += 1
        flipped += progress
        if progress == 0:
            break
    return faces, flipped


def load_source(path: Path, fix: bool = True) -> RepairResult:
    """A remix's original: read, and repaired with fix=True. The file itself is never changed."""
    mesh = load_mesh(path)
    result = repair(mesh) if fix else RepairResult(mesh)
    result.notes[:0] = mesh.metadata.get(SKIPPED, [])
    return result


# --- conversion between trimesh, build123d and manifold ---------------------


def to_mesh(obj) -> trimesh.Trimesh:
    if isinstance(obj, trimesh.Trimesh):
        return obj
    from build123d import Shape

    if isinstance(obj, Shape):
        from .export import shape_to_mesh

        return shape_to_mesh(obj)
    raise TypeError(f"expected a trimesh mesh or a build123d solid, got {type(obj).__name__}")


def to_manifold(obj) -> manifold3d.Manifold:
    mesh = to_mesh(obj)
    m = manifold3d.Manifold(manifold3d.Mesh(
        vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
        tri_verts=np.asarray(mesh.faces, dtype=np.uint32),
    ))
    if m.status() != manifold3d.Error.NoError:
        raise ValueError(
            f"the mesh is unfit for booleans ({m.status().name}): "
            "it is open or not manifold. Run mesh.repair() first, then cad.py check."
        )
    return m


def from_manifold(m: manifold3d.Manifold) -> trimesh.Trimesh:
    out = m.to_mesh()
    if len(out.tri_verts) == 0:
        raise ValueError(
            "nothing is left after the operation: the tool covered the whole part "
            "or missed it (for intersect). Check the tool's position and size."
        )
    return trimesh.Trimesh(vertices=np.asarray(out.vert_properties[:, :3], dtype=float), faces=np.asarray(out.tri_verts), process=True)


# --- operations -------------------------------------------------------------


def subtract(mesh: trimesh.Trimesh, *tools) -> trimesh.Trimesh:
    """Subtract one or more bodies (holes, slots, pockets)."""
    result = to_manifold(mesh)
    for tool in tools:
        result = result - to_manifold(tool)
    return from_manifold(result)


def add(mesh: trimesh.Trimesh, *tools) -> trimesh.Trimesh:
    """Add bodies (bosses, ribs, pads), merging them into one."""
    result = to_manifold(mesh)
    for tool in tools:
        result = result + to_manifold(tool)
    return from_manifold(result)


def intersect(mesh: trimesh.Trimesh, tool) -> trimesh.Trimesh:
    return from_manifold(to_manifold(mesh) ^ to_manifold(tool))


def cut(mesh: trimesh.Trimesh, normal=(0, 0, 1), origin=(0, 0, 0)) -> trimesh.Trimesh:
    """Cut by a plane: the part on the normal's side stays. The cut face is closed automatically."""
    n = np.asarray(normal, dtype=float)
    n /= np.linalg.norm(n)
    offset = float(np.dot(n, np.asarray(origin, dtype=float)))
    return from_manifold(to_manifold(mesh).trim_by_plane(tuple(n), offset))


def split_by_plane(mesh: trimesh.Trimesh, normal=(0, 0, 1), origin=(0, 0, 0)) -> tuple[trimesh.Trimesh, trimesh.Trimesh]:
    """Both halves: (on the normal's side, on the other). For example, to split a large model to fit the bed."""
    keep = cut(mesh, normal, origin)
    other = cut(mesh, -np.asarray(normal, dtype=float), origin)
    return keep, other


def scale(mesh: trimesh.Trimesh, factors, about: str = "min") -> trimesh.Trimesh:
    """Scale per axis: a number or (sx, sy, sz). about='min' keeps the model's corner in place (it stays on the bed), 'center' the centre."""
    f = np.broadcast_to(np.asarray(factors, dtype=float), (3,))
    if np.any(f <= 0):
        raise ValueError(f"scale must be > 0, got {tuple(f)}")
    pivot = mesh.bounds[0] if about == "min" else mesh.bounds.mean(axis=0)
    out = mesh.copy()
    out.vertices = (out.vertices - pivot) * f + pivot
    return out


def scale_to(mesh: trimesh.Trimesh, size, about: str = "min") -> trimesh.Trimesh:
    """Scale to the given size (mm); None for an axis keeps it. For example scale_to(m, (None, None, 50))."""
    factors = [1.0 if s is None else s / e for s, e in zip(size, mesh.extents)]
    return scale(mesh, factors, about)


def translate(mesh: trimesh.Trimesh, offset) -> trimesh.Trimesh:
    out = mesh.copy()
    out.apply_translation(offset)
    return out


def rotate(mesh: trimesh.Trimesh, degrees, about: str = "center") -> trimesh.Trimesh:
    """Turn by (rx, ry, rz) degrees about the X, then Y, then Z axes.

    about='center' turns about the centre of the bounds, 'min' about the lowest corner. After turning the
    model may go below the bed: usually drop_to_bed follows. To lay it on its side: rotate(m, (90, 0, 0)).
    """
    rx, ry, rz = (float(a) for a in np.broadcast_to(np.asarray(degrees, dtype=float), (3,)))
    pivot = mesh.bounds[0] if about == "min" else mesh.bounds.mean(axis=0)
    turn = trimesh.transformations.euler_matrix(*np.radians([rx, ry, rz]), axes="sxyz")
    out = mesh.copy()
    out.apply_transform(
        trimesh.transformations.translation_matrix(pivot) @ turn @ trimesh.transformations.translation_matrix(-pivot)
    )
    return out


def mirror(mesh: trimesh.Trimesh, axis: str = "x") -> trimesh.Trimesh:
    """Mirror copy along an axis ('x', 'y' or 'z') about the centre of the bounds: a left part from a right one.

    Normals stay outward: trimesh flips the triangle winding on a reflection.
    """
    if axis not in ("x", "y", "z"):
        raise ValueError(f"axis {axis!r}: expected 'x', 'y' or 'z'")
    i = "xyz".index(axis)
    center = mesh.bounds.mean(axis=0)
    flip = np.eye(4)
    flip[i, i] = -1.0
    flip[i, 3] = 2 * center[i]
    out = mesh.copy()
    out.apply_transform(flip)
    return out


def drop_to_bed(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Lower the model's bottom to Z=0."""
    return translate(mesh, (0, 0, -mesh.bounds[0][2]))
