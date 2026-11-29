"""Inside corners of a loaded part: sharp, or with a fillet under about half the wall.

Stress gathers in an inside corner: the sharper, the more (a sharp one is a singularity, an FEA peak
there grows without end as the mesh is refined). The beam estimate leaves such corners out and the
FEA excludes a band around them, so the build names them instead.

Read from the mesh: a concave crease between two triangles steeper than SHARP_DEG is sharp (the
export tessellates a fillet in steps of about 6°). A fillet's radius comes from its steps, r = chord
/ (2 sin(θ/2)). The wall is the shortest way out of the material from the corner within ±75° of the
corner's bisector, in the plane across the crease. A fillet under FILLET_SHARE of that wall warns:
for a right angle that is the usual "r at least half the thinner leg".

Not corners: a round hole or any concave surface closed round its centre (the centre of curvature has
material on its far side within a few radii), and a sharp crease whose faces run less than
SHALLOW_MM across it, or that is shorter than that itself (lettering, a logo or a shallow groove:
the stress there is the surface's).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import trimesh

from .checks import Report

SHARP_DEG = 30.0       # a crease steeper than this between two triangles is a sharp corner
STEP_MIN_DEG = 1.0     # concave steps flatter than this are noise
FILLET_SHARE = 0.4     # a fillet under this share of the wall (measured from the fillet) warns
CELL = 2.0             # corners are grouped on a grid this coarse, mm
MAX_CELLS = 300        # the most groups measured
FAN_DEG = 75.0
FAN_RAYS = 11
SHALLOW_MM = 1.0       # a sharp crease with a face shorter than this across it is lettering, not a corner
ENCLOSED = 2.5         # material within this many radii beyond a curve's centre: a hole, not a fillet
RUN_TURN_DEG = 10.0    # a face's straight run across the crease ends where the outline turns by more


@dataclass(frozen=True)
class Corner:
    point: np.ndarray        # on the crease or the fillet
    radius: float            # 0 for a sharp corner
    wall: float              # the shortest way out of the material from the corner, mm


def _ray_exit(o: np.ndarray, d: np.ndarray, segs: np.ndarray) -> float:
    """The nearest crossing of the 2D ray o + t d (t > 0) with segments (n, 2, 2); inf without one."""
    a, b = segs[:, 0], segs[:, 1]
    s = b - a
    den = d[0] * s[:, 1] - d[1] * s[:, 0]
    ok = np.abs(den) > 1e-12
    w = a - o
    t = np.where(ok, (w[:, 0] * s[:, 1] - w[:, 1] * s[:, 0]) / np.where(ok, den, 1), np.inf)
    u = np.where(ok, (w[:, 0] * d[1] - w[:, 1] * d[0]) / np.where(ok, den, 1), -1)
    hit = ok & (t > 1e-3) & (u >= 0) & (u <= 1)
    return float(t[hit].min()) if hit.any() else math.inf


def _loops(mesh: trimesh.Trimesh, point: np.ndarray, edge: np.ndarray, inward: np.ndarray) -> list[np.ndarray]:
    """The section across the crease as 2D loops, x along `inward` (into the material) from the point."""
    cut = mesh.section(plane_normal=edge, plane_origin=point)
    if cut is None:
        return []
    v = np.cross(edge, inward)
    return [np.column_stack([(lp - point) @ inward, (lp - point) @ v]) for lp in cut.discrete]


def _segments(loops: list[np.ndarray]) -> np.ndarray:
    return np.concatenate([np.stack([q[:-1], q[1:]], axis=1) for q in loops])


def _wall(segs: np.ndarray) -> float:
    o = np.array([0.01, 0.0])                              # just inside the material
    best = math.inf
    for ang in np.radians(np.linspace(-FAN_DEG, FAN_DEG, FAN_RAYS)):
        best = min(best, _ray_exit(o, np.array([math.cos(ang), math.sin(ang)]), segs))
    return best


def _runs(loops: list[np.ndarray]) -> float:
    """The shorter of the two straight runs the outline makes away from the crease (at the origin)."""
    best = min(((k, i, float(np.linalg.norm(q[i]))) for k, q in enumerate(loops) for i in range(len(q))),
               key=lambda t: t[2])
    q = loops[best[0]]
    if len(q) > 2 and np.allclose(q[0], q[-1]):
        q = q[:-1]
    n, i0 = len(q), best[1] % len(q)
    runs = []
    for step in (1, -1):
        length, first, i = 0.0, None, i0
        for _ in range(n - 1):
            j = (i + step) % n
            seg = q[j] - q[i]
            d = float(np.linalg.norm(seg))
            if d < 1e-9:
                i = j
                continue
            if first is None:
                first = seg / d
            elif float(seg @ first) / d < math.cos(math.radians(RUN_TURN_DEG)):
                break
            length += d
            i = j
        runs.append(length)
    return min(runs)


def inside_corners(mesh: trimesh.Trimesh) -> list[Corner]:
    """Sharp inside corners and ones with a small fillet, one per CELL of the crease."""
    angles = mesh.face_adjacency_angles
    pick = (~mesh.face_adjacency_convex) & (angles > math.radians(STEP_MIN_DEG))
    if not pick.any():
        return []
    faces = mesh.face_adjacency[pick]
    edges = mesh.face_adjacency_edges[pick]
    theta = angles[pick]
    v = mesh.vertices
    a, b = v[edges[:, 0]], v[edges[:, 1]]
    e = b - a
    e /= np.linalg.norm(e, axis=1)[:, None]
    mid = (a + b) / 2
    length = np.linalg.norm(b - a, axis=1)
    chords = []
    for k in range(2):
        tri = mesh.faces[faces[:, k]]
        far = v[tri] - a[:, None, :]                       # the vertex off the shared edge decides
        perp = far - (far * e[:, None, :]).sum(axis=2)[:, :, None] * e[:, None, :]
        chords.append(np.linalg.norm(perp, axis=2).max(axis=1))
    chord = np.minimum(*chords)
    radius = np.where(theta > math.radians(SHARP_DEG), 0.0, chord / (2 * np.sin(theta / 2)))
    normals = mesh.face_normals[faces]
    bis = normals.sum(axis=1)
    bis /= np.maximum(np.linalg.norm(bis, axis=1), 1e-12)[:, None]

    cells: dict[tuple, list[int]] = {}
    for i, key in enumerate(map(tuple, np.floor(mid / CELL).astype(int))):
        cells.setdefault(key, []).append(i)
    groups = sorted(cells.values(), key=lambda ix: float(np.median(radius[ix])))[:MAX_CELLS]
    found = []
    for ix in groups:
        ix = np.asarray(ix)
        r = 0.0 if (radius[ix] == 0).any() else float(np.median(radius[ix]))
        if r == 0:
            sharp = ix[radius[ix] == 0]
            j = sharp[np.argmax(length[sharp])]           # the cell's longest sharp crease speaks for it
        else:
            j = ix[np.argmin(np.abs(radius[ix] - r))]
        loops = _loops(mesh, mid[j], e[j], -bis[j])
        if not loops:
            continue
        segs = _segments(loops)
        if r > 0 and _ray_exit(np.array([-r, 0.0]), np.array([-1.0, 0.0]), segs) < ENCLOSED * r:
            continue                                       # a hole: material round the curve's centre
        if r == 0:
            along = sharp[np.abs(e[sharp] @ e[j]) > 0.98]
            if length[along].sum() < SHALLOW_MM or _runs(loops) < SHALLOW_MM:
                continue                                   # lettering or a shallow groove
        wall = _wall(segs)
        if math.isfinite(wall) and r < FILLET_SHARE * wall:
            found.append(Corner(mid[j], r, wall))
    return found


def check_corners(report: Report, mesh: trimesh.Trimesh) -> list[Corner]:
    """Adds "Corners" (warn) for a loaded part's sharp or barely rounded inside corners."""
    found = inside_corners(mesh)
    if not found:
        return []
    sharp = [c for c in found if c.radius == 0]
    shown = sorted(found, key=lambda c: c.radius)[:3]
    where = ", ".join("(" + ", ".join(f"{x:.0f}" for x in c.point) + ")" for c in shown)
    wall = min(c.wall for c in found)
    kind = (f"{len(sharp)} sharp" if sharp else "") + (" and " if sharp and len(sharp) < len(found) else "")
    kind += f"{len(found) - len(sharp)} with a small fillet" if len(found) > len(sharp) else ""
    report.add("Corners", "warn", f"inside corners where stress gathers: {kind} (2 mm pieces) at {where}"
                                  f"{' …' if len(found) > 3 else ''}. The estimate and the FEA leave them out: "
                                  f"a fillet of at least half the wall (r ≥ {wall / 2:.1f} mm there) spreads it")
    return found
