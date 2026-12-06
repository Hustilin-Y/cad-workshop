"""The design problem on a voxel grid: which voxels may hold material, which must, which must not,
which nodes are held and where the forces go.

The design domain is any solid (a build123d shape, a trimesh mesh or a Manifold). A voxel belongs to
it when its centre is inside (slices through Manifold, an even-odd test per slice). `keep` voxels are
always solid: a voxel counts when any of its 8 sub-points is inside, so a thin seat is not lost.
`avoid` voxels are always empty (centre test: the exact tool is cut again from the final surface).

Every load and every support gets a pad of solid voxels round it, so the force has material to go
into. A wider zone round them is where the stress estimate is not read (a point load, a clamp and a
screw's rigid ring are singular), as cadlib.fea leaves a band round its clamps and loads.

Planar mode (dim 2): the domain is a slab in X-Y, its thickness along Z, the grid a section through
its middle; loads must lie in the X-Y plane.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..checks import down_vector
from .fem import Grid, levels_for, padded

PAD_VOXELS = 1.5            # a load or support pad reaches this many voxels past its region
LOAD_RADIUS_VOXELS = 1.5    # a point load is spread over the nodes this close
QUIET_MM = 6.0              # round a support or a load, stress is not read for sizing this far (singular
QUIET_VOXELS = 2.0          # at a point load, a clamp, a screw's rigid ring), at least this many voxels


def to_manifold(obj):
    """A build123d shape, trimesh mesh or Manifold as a Manifold."""
    import manifold3d as mf

    if isinstance(obj, mf.Manifold):
        return obj
    from ..mesh import to_manifold as _tm

    return _tm(obj)


def _slice_inside(m, z: float, xy: np.ndarray) -> np.ndarray:
    """Which X-Y points lie inside the solid's section at height z (even-odd over its loops)."""
    from matplotlib.path import Path

    inside = np.zeros(len(xy), bool)
    for loop in m.slice(float(z)).to_polygons():
        if len(loop) >= 3:
            inside ^= Path(np.asarray(loop, float)).contains_points(xy)
    return inside


def voxelize(obj, grid: Grid, *, z_mid: float | None = None, any_point: bool = False) -> np.ndarray:
    """(elements,) bool: the voxels of `grid` inside the solid. 3D: by centre (or, with any_point, by
    any of 2^dim sub-points). 2D: the section at z_mid."""
    m = to_manifold(obj)
    offsets = [np.zeros(grid.dim)]
    if any_point:
        q = grid.h / 4
        offsets = [np.array(o) * q for o in np.ndindex(*(2,) * grid.dim)]
        offsets = [2 * o - q for o in offsets]                    # ±h/4 round the centre
    centres = grid.element_centres()
    out = np.zeros(grid.n_elements, bool)
    for off in offsets:
        pts = centres + off
        if grid.dim == 2:
            out |= _slice_inside(m, z_mid, pts)
            continue
        zs = pts[:, 2]
        for z in np.unique(zs):
            sel = np.flatnonzero(zs == z)
            out[sel] |= _slice_inside(m, z, pts[sel, :2])
    return out


@dataclass
class Design:
    grid: Grid
    inside: np.ndarray                  # (elements,) in the design domain
    keep: np.ndarray                    # always solid
    avoid: np.ndarray                   # always empty (and every voxel outside the domain)
    fixed: np.ndarray                   # held dofs
    forces: list[np.ndarray]            # one force vector (N, weighted by load class) per case
    cases: list[str | None]
    pad: np.ndarray                     # round loads and supports: no stress read there, islands anchored
    up_axis: int | None                 # the grid axis that points up when printed (None: printed flat in 2D)
    up_sign: int
    up: np.ndarray                      # the print's up in model coordinates (3,)
    thickness: float = 1.0              # 2D: the slab's thickness, mm
    z_range: tuple[float, float] = (0.0, 0.0)
    symmetry: tuple[int, ...] = field(default_factory=tuple)   # grid axes mirrored about the domain's middle
    springs: list = field(default_factory=list)                 # (node, unit direction): a stiff spring each
    spans: list[tuple[int, int]] = field(default_factory=list)  # per axis the cells covering the domain's box
    probes: list = field(default_factory=list)                  # per case [(nodes, load direction, lever mm)]
    notes: list[str] = field(default_factory=list)

    @property
    def dim(self) -> int:
        return self.grid.dim

    @property
    def free(self) -> np.ndarray:
        """Voxels the optimiser decides."""
        return self.inside & ~self.keep & ~self.avoid


def grid_for(lo: np.ndarray, hi: np.ndarray, h: float, up_axis: int | None, up_sign: int) -> tuple[Grid, list[tuple[int, int]]]:
    """A grid over lo..hi with voxels of side h, padded to suit the multigrid, and per axis the cells
    (first, last + 1) that cover lo..hi. The padding goes on the top side when printed (so the bed stays
    the grid's first layer) and on the + side of the other axes."""
    dim = len(lo)
    n = [max(2, int(np.ceil((hi[i] - lo[i]) / h - 1e-9))) for i in range(dim)]
    levels = min(levels_for(tuple(padded(k, 4) for k in n)), 4)
    shape = tuple(padded(k, levels) for k in n)
    origin = np.array(lo, float)
    spans = []
    for i in range(dim):
        extra = shape[i] - n[i]
        if up_axis == i and up_sign < 0:                          # printed upside down along i: pad below
            origin[i] -= extra * h
            spans.append((extra, shape[i]))
        else:
            spans.append((0, n[i]))
    return Grid(shape, h, origin), spans


def build_design(domain, keep, avoid, loads, support, h: float, *, print_down=None, planar: bool = False,
                 symmetry: str = "") -> Design:
    """Voxelise everything onto one grid (see the module docstring). `loads`, `support`: parsed
    (cadlib.loads Load list, Support), forces already weighted by load class."""
    from ..loads import cases_of

    m = to_manifold(domain)
    bb = np.asarray(m.bounding_box(), float)
    lo3, hi3 = bb[:3], bb[3:]
    up = -down_vector(print_down) if print_down is not None else np.array([0.0, 0.0, 1.0])
    axis = int(np.argmax(np.abs(up)))
    if not np.isclose(abs(up[axis]), 1.0):
        raise ValueError(f"PRINT_DOWN {print_down!r}: the optimiser needs a side (-x, +y, ...), not a tilted vector")
    sign = int(np.sign(up[axis]))
    dim = 2 if planar else 3
    if planar:
        up_axis = axis if axis < 2 else None
        lo, hi = lo3[:2], hi3[:2]
    else:
        up_axis = axis
        lo, hi = lo3, hi3
    grid, spans = grid_for(lo, hi, h, up_axis, sign)
    z_mid = float((lo3[2] + hi3[2]) / 2)
    inside = voxelize(m, grid, z_mid=z_mid)
    if not inside.any():
        raise ValueError("the design domain is thinner than one voxel: make it larger or the voxel smaller")
    keep_mask = np.zeros(grid.n_elements, bool)
    for k in keep:
        keep_mask |= voxelize(k, grid, z_mid=z_mid, any_point=True)
    avoid_mask = ~inside
    for a in avoid:
        avoid_mask |= voxelize(a, grid, z_mid=z_mid)
    keep_mask &= ~avoid_mask

    centres = grid.element_centres()
    nodes = grid.node_points()
    c3 = centres if dim == 3 else np.column_stack([centres, np.full(len(centres), z_mid)])
    n3 = nodes if dim == 3 else np.column_stack([nodes, np.full(len(nodes), z_mid)])
    bounds = (lo3, hi3)
    pad = np.zeros(grid.n_elements, bool)
    notes = []

    # supports: the nodes of material voxels inside each region, in its fixed directions. A screw
    # bore holds its wall radially and along the screw (stiff springs), not round it: one screw is a
    # pivot, so a moment needs two supports, as on the real part
    from ..regions import Hole

    solid_nodes = np.zeros(len(nodes), bool)
    solid_nodes[grid.element_nodes()[~avoid_mask].ravel()] = True
    held = np.zeros(grid.n_dofs, bool)
    springs = []                                                  # (node, unit direction)
    regions = _regions(support)
    for r in regions:
        inside_r = r.contains(n3, bounds, grow=0.75 * h) & solid_nodes
        if not inside_r.any():
            raise ValueError(f"SUPPORT {r.describe()} holds no voxel of the design domain")
        if isinstance(r, Hole):
            a = np.asarray(r.axis)
            for i in np.flatnonzero(inside_r):
                v = n3[i] - np.asarray(r.centre)
                radial = v - (v @ a) * a
                n = np.linalg.norm(radial)
                if n > 1e-9:
                    springs.append((i, (radial / n)[:dim]))
                if dim == 3:
                    springs.append((i, a))
        else:
            comps = [c for c in r.fix if c < dim]
            if planar and not comps:
                raise ValueError(f"SUPPORT {r.describe()}: a planar part must be held in X or Y")
            for c in comps:
                held[dim * np.flatnonzero(inside_r) + c] = True
        grown = r.contains(c3, bounds, grow=PAD_VOXELS * h) & inside & ~avoid_mask
        keep_mask |= grown
        pad |= r.contains(c3, bounds, grow=max(QUIET_MM, QUIET_VOXELS * h)) & inside & ~avoid_mask
    if not held.any() and not springs:
        raise ValueError("SUPPORT holds nothing")
    if not held.any() and sum(isinstance(r, Hole) for r in regions) < 2:
        raise ValueError("SUPPORT: one screw alone lets the part turn round it; add a second screw or a "
                         "face or box the part rests on")

    # loads: spread over the material nodes near their point, a solid pad round it; each also a probe
    # for the sag at its point, with its lever (the distance to the nearest held node)
    support_nodes = np.union1d(np.flatnonzero(held) // dim, np.array([i for i, _ in springs], int))
    groups = cases_of(loads)
    forces = []
    probes = []
    radius = max(LOAD_RADIUS_VOXELS * h, 2.0)
    for name, group in groups:
        f = np.zeros(grid.n_dofs)
        case_probes = []
        for ld in group:
            pts = (ld.zone if ld.zone is not None else ld.at[None])
            at = ld.at[:dim]
            if planar and abs(ld.dir[2]) > 1e-6:
                raise ValueError(f"planar mode: the load at {tuple(ld.at)} points out of the X-Y plane ({tuple(ld.dir)})")
            d = _dist(nodes, pts[:, :dim])
            near = np.flatnonzero((d <= radius) & solid_nodes)
            if len(near) == 0:
                cand = np.flatnonzero(solid_nodes)
                nearest = cand[np.argmin(d[cand])]
                if d[nearest] > 2 * h + radius:
                    raise ValueError(f"the load at {tuple(float(c) for c in ld.at)} is outside the design domain "
                                     f"({d[nearest]:.1f} mm from it)")
                near = np.array([nearest])
            for c in range(dim):
                f[dim * near + c] += ld.force_n * ld.dir[c] / len(near)
            lever = float(np.linalg.norm(n3[support_nodes] - ld.at, axis=1).min())
            case_probes.append((near, np.asarray(ld.dir, float)[:dim], lever))
            dist = _dist(c3, pts)
            keep_mask |= (dist <= radius + PAD_VOXELS * h) & inside & ~avoid_mask
            pad |= (dist <= radius + max(QUIET_MM, QUIET_VOXELS * h)) & inside & ~avoid_mask
        forces.append(f)
        probes.append(case_probes)

    sym = tuple("xyz".index(a) for a in symmetry.lower()) if symmetry else ()
    if any(a >= dim for a in sym):
        raise ValueError(f"symmetry {symmetry!r}: a planar part mirrors about x or y only")
    return Design(grid, inside, keep_mask, avoid_mask, np.flatnonzero(held), forces,
                  [n for n, _ in groups], pad, up_axis, sign, up,
                  float(hi3[2] - lo3[2]) if planar else 1.0, (float(lo3[2]), float(hi3[2])), sym, springs, spans, probes, notes)


def _dist(points: np.ndarray, to: np.ndarray) -> np.ndarray:
    """Each point's distance to the nearest of `to`."""
    from scipy.spatial import cKDTree

    return cKDTree(to).query(points)[0]


def _regions(support):
    """A Support as regions: beam sides become faces (the far side of a simple beam held across only)."""
    from ..regions import face

    if not support.is_beam:
        return list(support.regions)
    first = face(support.sides[0])
    if len(support.sides) == 1:
        return [first]
    along = int(np.argmax(np.abs(support.axis)))
    across = "".join(a for i, a in enumerate("xyz") if i != along)
    return [first, face(support.sides[1], fix=across)]
