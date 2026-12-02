"""From the optimised density to a printable body.

Both modes first clean the voxel result: voids enclosed by material are filled (FDM could print them,
but they cost a ceiling and weight), material not connected to a support is dropped (it would carry
nothing). Then the density is smoothed (a Gaussian of `smooth` voxels) and sampled finely.

3D: the 0.5 level of the smooth density through Manifold's level set (marching tetrahedra, always
watertight), cut to the design domain, the `keep` solids added, the `avoid` tools cut again (so a hole
from cadlib.fasteners keeps its exact profile), small crumbs dropped, simplified. A trimesh mesh: no
STEP, like a part with the logo.

2D (planar): the 0.5 contour of the section (contourpy, matplotlib's own), simplified, as build123d
faces extruded through the slab's thickness, then the same domain, keep and avoid booleans in
OCCT. A B-rep solid: STEP comes out too.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage

from .domain import Design, to_manifold

FINE_MM = 0.5               # the level set's sampling, mm (3D)
FINE_MM_2D = 0.25
SIMPLIFY_MM = 0.05          # surface simplification tolerance
CRUMB = 0.01                # pieces under this share of the volume are dropped
SMOOTH_VOXELS = 0.6         # Gaussian sigma of the density before the surface
LEVEL_RANGE = (0.2, 0.5)    # the surface's density level, set to keep the voxel volume


def clean(design: Design, rho: np.ndarray) -> tuple[np.ndarray, list[str]]:
    """The density with enclosed voids filled and unsupported islands removed (grid-shaped)."""
    notes = []
    shape = design.grid.shape
    a = rho.reshape(shape).copy()
    avoid = design.avoid.reshape(shape)
    solid = a > 0.5
    filled = ndimage.binary_fill_holes(solid | avoid) & ~avoid
    voids = filled & ~solid
    if design.dim == 3 and voids.sum():                      # in 2D an enclosed hole goes through the slab
        notes.append(f"{int(voids.sum())} enclosed void voxels filled")
        a[voids] = 1.0
        solid = a > 0.5
    labels, n = ndimage.label(solid)
    if n > 1:
        anchored = np.unique(labels[(design.pad.reshape(shape)) & solid])
        anchored = anchored[anchored > 0]
        drop = np.isin(labels, anchored, invert=True) & solid
        if drop.sum():
            notes.append(f"{n - len(anchored)} loose island(s) of {int(drop.sum())} voxels dropped")
            a[drop] = 0.0
    return a, notes


def _smooth_fine(a: np.ndarray, h: float, fine: float) -> tuple[np.ndarray, float, float]:
    """The density padded with one empty voxel, smoothed and resampled at about `fine` mm, and the
    level that keeps the solid voxels' volume (smoothing thins a member one or two voxels wide, so a
    fixed 0.5 would lose it; the level stays within LEVEL_RANGE). Returns (array, spacing, level);
    sample i sits at (i + 0.5) * spacing − h from the grid's origin."""
    pad = np.pad(a, 1)
    pad = ndimage.gaussian_filter(pad, SMOOTH_VOXELS, mode="constant")
    zoom = max(1, int(round(h / fine)))
    out = ndimage.zoom(pad, zoom, order=1, grid_mode=True, mode="grid-constant")
    solid = float((a > 0.5).sum()) * zoom ** a.ndim
    level = float(np.quantile(out, 1 - solid / out.size)) if 0 < solid < out.size else 0.5
    return out, h / zoom, min(max(level, LEVEL_RANGE[0]), LEVEL_RANGE[1])


def mesh_3d(design: Design, rho: np.ndarray, domain, keep, avoid, infill=None):
    """The 3D result as a trimesh mesh and the notes. `infill(x, y, z, e) -> value`: a skin's field
    inside the envelope, given e (the envelope's density over its surface level, > 0 inside); the
    surface is where it crosses 0 (default: e itself, the plain envelope)."""
    import manifold3d as mf

    from ..mesh import from_manifold

    a, notes = clean(design, rho)
    g = design.grid
    fine, step, level = _smooth_fine(a, g.h, FINE_MM)
    nx, ny, nz = fine.shape
    flat = fine.ravel().tolist()
    o = np.asarray(g.origin, float) - g.h + step / 2           # the first sample's position
    ox, oy, oz = (float(v) for v in o)
    inv = 1.0 / step

    def sampler(lvl):
        def f(x, y, z):                                        # trilinear sample, positive inside
            fx, fy, fz = (x - ox) * inv, (y - oy) * inv, (z - oz) * inv
            i, j, k = int(fx // 1), int(fy // 1), int(fz // 1)
            if i < 0 or j < 0 or k < 0 or i >= nx - 1 or j >= ny - 1 or k >= nz - 1:
                return -lvl if infill is None else min(-lvl, infill(x, y, z, -lvl))
            tx, ty, tz = fx - i, fy - j, fz - k
            b = (i * ny + j) * nz + k
            c00 = flat[b] * (1 - tz) + flat[b + 1] * tz
            c01 = flat[b + nz] * (1 - tz) + flat[b + nz + 1] * tz
            b2 = b + ny * nz
            c10 = flat[b2] * (1 - tz) + flat[b2 + 1] * tz
            c11 = flat[b2 + nz] * (1 - tz) + flat[b2 + nz + 1] * tz
            e = (c00 * (1 - ty) + c01 * ty) * (1 - tx) + (c10 * (1 - ty) + c11 * ty) * tx - lvl
            return e if infill is None else infill(x, y, z, e)
        return f

    lo = o
    hi = o + step * (np.array(fine.shape) - 1)
    # Two branches that only kiss along a line are separate in Manifold but pinch into a non-manifold
    # edge once coincident vertices merge in the STL: a slightly lower level joins them
    for attempt, lvl in enumerate(level * np.array([1.0, 0.97, 0.93, 0.88])):
        mesh, extra = _assemble(mf.Manifold.level_set(sampler(float(lvl)), [*map(float, lo), *map(float, hi)],
                                                      step, 0.0), domain, keep, avoid, from_manifold)
        if _closed(mesh):
            break
    if attempt:
        extra.append(f"the surface level was lowered {attempt} time(s) to join branches that only touched")
    if not _closed(mesh):
        extra.append("the surface still has a pinched edge: check the STL in Bambu Studio")
    return mesh, notes + extra


def _closed(mesh) -> bool:
    import trimesh

    m = trimesh.Trimesh(mesh.vertices, mesh.faces, process=True)
    return bool(m.is_watertight and m.is_winding_consistent)


def _assemble(body, domain, keep, avoid, from_manifold):
    """The level set cut to the domain, keep added, avoid cut, crumbs dropped, simplified, needles fixed."""
    import manifold3d as mf

    notes = []
    if body.is_empty():
        raise ValueError("the optimised density has no solid part: the load path did not form")
    body = body ^ to_manifold(domain)
    for k in keep:
        body = body + to_manifold(k)
    for t in avoid:
        body = body - to_manifold(t)
    parts = sorted(body.decompose(), key=lambda m: -m.volume())
    total = sum(m.volume() for m in parts)
    kept = [m for m in parts if m.volume() >= CRUMB * total]
    if len(kept) < len(parts):
        notes.append(f"{len(parts) - len(kept)} crumb(s) under {100 * CRUMB:g}% of the volume dropped")
    body = mf.Manifold.batch_boolean(kept, mf.OpType.Add) if len(kept) > 1 else kept[0]
    if len(kept) > 1:
        notes.append(f"{len(kept)} separate bodies remain: a keep region is not reached by the load path")
    body = body.simplify(SIMPLIFY_MM)
    mesh = fix_needles(_separated(body))
    pieces = mesh.split(only_watertight=False)
    if len(pieces) > 1:                                # slivers and flat leftovers under CRUMB go
        total = abs(float(mesh.volume))
        kept_pieces = [q for q in pieces if abs(float(q.volume)) >= CRUMB * total]
        if len(kept_pieces) < len(pieces):
            import trimesh

            mesh = trimesh.util.concatenate(kept_pieces)
    return mesh, notes


SEPARATE_MM = 2e-3          # coincident vertices of a level set are moved apart by this along their normals


def _separated(body):
    """The Manifold as a trimesh mesh with its coincident vertices moved apart. Manifold's level set
    snaps grid points onto the surface, so two thin features passing one grid point share a position
    under different vertex numbers: topologically fine, but a pinched edge once an STL is read back and
    its equal positions merged. Each such vertex moves SEPARATE_MM inward along its normal."""
    import trimesh

    out = body.to_mesh()
    v = np.asarray(out.vert_properties[:, :3], dtype=float)
    f = np.asarray(out.tri_verts, dtype=np.int64)
    mesh = trimesh.Trimesh(v, f, process=False)
    _, inverse, counts = np.unique(np.round(v, 6), axis=0, return_inverse=True, return_counts=True)
    shared = counts[inverse.ravel()] > 1
    if shared.any():
        v = v.copy()
        v[shared] -= SEPARATE_MM * mesh.vertex_normals[shared]
    return trimesh.Trimesh(v, f, process=True)


def fix_needles(mesh, height: float = 1e-3, rounds: int = 20):
    """Booleans of flat keep faces with the level set leave "needles": a vertex m within `height` mm
    of the opposite edge p-q, often whole chains of them along one line (the 3MF's 5 decimals then make
    them zero-area). Each m is collapsed onto the nearer of p and q: it lies on that line, so the shape
    does not change, and the needle and its neighbour across that short edge vanish. A round touches
    each vertex once; a collapse that would pinch the surface (more than two common neighbours) is
    skipped. Returns the mesh unchanged if the result is not closed."""
    import trimesh

    work = mesh.copy()
    work.merge_vertices(digits_vertex=4)                 # near-coincident vertices first
    v = np.asarray(work.vertices)
    faces = np.asarray(work.faces).copy()
    for _ in range(rounds):
        faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
        tri = v[faces]
        e = np.stack([tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 1], tri[:, 0] - tri[:, 2]], axis=1)
        lengths = np.linalg.norm(e, axis=2)
        k_long = np.argmax(lengths, axis=1)
        h = np.linalg.norm(np.cross(e[:, 0], -e[:, 2]), axis=1) / np.maximum(lengths.max(axis=1), 1e-12)
        bad = np.flatnonzero(h < height)
        if len(bad) == 0:
            break
        neighbours: dict[int, set] = {}
        for a, b, c in faces:
            neighbours.setdefault(a, set()).update((b, c))
            neighbours.setdefault(b, set()).update((a, c))
            neighbours.setdefault(c, set()).update((a, b))
        target = np.arange(len(v))
        touched = set()
        for i in bad:
            f = faces[i]
            k = int(k_long[i])
            q, p_, m = f[k], f[(k + 1) % 3], f[(k + 2) % 3]
            to = p_ if np.linalg.norm(v[m] - v[p_]) <= np.linalg.norm(v[m] - v[q]) else q
            if {m, to} & touched or len(neighbours[m] & neighbours[to]) != 2:
                continue
            target[m] = to
            touched.update(neighbours[m] | neighbours[to] | {m, to})
        if not touched:
            break
        faces = target[faces]
    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
    out = trimesh.Trimesh(v, faces, process=False)
    out.remove_unreferenced_vertices()
    return out if out.is_watertight and out.is_winding_consistent else mesh


def _rdp(points: np.ndarray, tol: float) -> np.ndarray:
    """Ramer-Douglas-Peucker on a closed loop (the first point kept)."""
    if len(points) < 4:
        return points

    def rec(p):
        if len(p) < 3:
            return p
        a, b = p[0], p[-1]
        ab = b - a
        n = np.linalg.norm(ab)
        if n < 1e-12:
            d = np.linalg.norm(p - a, axis=1)
        else:
            d = np.abs(ab[0] * (p[:, 1] - a[1]) - ab[1] * (p[:, 0] - a[0])) / n
        i = int(np.argmax(d))
        if d[i] <= tol:
            return np.array([a, b])
        return np.vstack([rec(p[: i + 1])[:-1], rec(p[i:])])

    far = int(np.argmax(np.linalg.norm(points - points[0], axis=1)))
    first = rec(points[: far + 1])
    second = rec(np.vstack([points[far:], points[:1]]))
    return np.vstack([first[:-1], second[:-1]])


def outline_2d(design: Design, rho: np.ndarray) -> tuple[list[np.ndarray], list[str]]:
    """The planar result as closed X-Y loops (outer loops counter-clockwise, holes clockwise)."""
    import contourpy
    import manifold3d as mf

    a, notes = clean(design, rho)
    g = design.grid
    fine, step, level = _smooth_fine(a, g.h, FINE_MM_2D)
    o = np.asarray(g.origin, float)[:2] - g.h + step / 2
    xs = o[0] + step * np.arange(fine.shape[0])
    ys = o[1] + step * np.arange(fine.shape[1])
    gen = contourpy.contour_generator(xs, ys, fine.T, fill_type=contourpy.FillType.OuterOffset)
    loops = []
    for pts, offs in zip(*gen.filled(level, 2.0)):
        for i in range(len(offs) - 1):
            loop = pts[offs[i]:offs[i + 1]]
            if len(loop) > 3:
                loops.append(np.asarray(loop[:-1] if np.allclose(loop[0], loop[-1]) else loop, float))
    cs = mf.CrossSection([lp.tolist() for lp in loops], mf.FillRule.EvenOdd).simplify(SIMPLIFY_MM)
    out = []
    for lp in cs.to_polygons():
        lp = _rdp(np.asarray(lp, float), SIMPLIFY_MM)
        if len(lp) >= 3:
            out.append(lp)
    if not out:
        raise ValueError("the optimised density has no solid part: the load path did not form")
    return out, notes


def solid_2d(design: Design, loops: list[np.ndarray], domain, keep, avoid):
    """The loops extruded through the slab as a build123d solid, cut to the domain, keep added and
    avoid cut (every input a build123d shape)."""
    from build123d import Face, Part, Pos, Shape, Wire, extrude

    z0, z1 = design.z_range
    outer, holes = [], []
    for lp in loops:
        area = 0.5 * float(np.sum(lp[:, 0] * np.roll(lp[:, 1], -1) - np.roll(lp[:, 0], -1) * lp[:, 1]))
        ccw = lp if area > 0 else lp[::-1]                     # every face's normal +Z, so it extrudes up
        wire = Wire.make_polygon([(float(x), float(y), 0.0) for x, y in ccw], close=True)
        (outer if area > 0 else holes).append(Face(wire))
    body = None
    for f in outer:
        s = extrude(Pos(0, 0, z0) * f, amount=z1 - z0)
        body = s if body is None else body + s
    for f in holes:
        body = body - extrude(Pos(0, 0, z0 - 1) * f, amount=z1 - z0 + 2)
    if isinstance(domain, Shape):
        body = body & domain
    for k in keep:
        body = body + k
    for t in avoid:
        body = body - t
    solids = body.solids() if hasattr(body, "solids") else [body]
    if len(solids) > 1:
        solids = sorted(solids, key=lambda s: -s.volume)
        total = sum(s.volume for s in solids)
        solids = [s for s in solids if s.volume >= CRUMB * total]
        body = Part(solids) if len(solids) > 1 else solids[0]
    return body
