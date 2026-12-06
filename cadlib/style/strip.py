"""Lattice along a member: cells chained down a beam's axis, sized to its width, graded by its load.

`lattice` fills a wide panel and drops cells that touch its edge, so a beam 20-30 mm wide gets a few
random holes or none. Here the cells are laid out in the beam's own coordinates (s along the
centreline, n across it), so every stretch of the member gets cells that fit its width: one row in a
narrow member, two or three in a wide one, round a bend and along a curve alike. The member's outline
is `members.curved_beam` with the same centre and widths, so cells and outline share one axis.

Kinds:
  organic  irregular Voronoi pebbles (biomech): seeds on a jittered grid, each cell shrunk by half its
           bar and rounded, so the bars read as tendons.
  tri      a Warren truss (hitech): triangles alternating across the member, flat bars between them.
  oval     a chain of ovals (gaudi): one opening per bay, its length following the bay.
  hex      a honeycomb (parametric): regular hexagons, rows across following the width.
  arch     pointed lancet windows in a row (gothic), pointing from one edge towards the other.

`field(x, y, z)` (0..1, world coordinates, like `lattice`) grades the bars: bar_min where it is 0,
bar_max where it is 1. `moment_field` gives the field of a single load: the bending moment it puts on
each point of the member, so bars thicken where the beam works hardest.

The holes are cut straight through the extrusion: lay the elevation on the bed (the cuts vertical)
when printing, as the cantilever archetype does by default. There is no roof shaping for an upright
print here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Literal

import numpy as np
from build123d import Compound, Edge, Face, Plane, Vector, Wire
from scipy.spatial import Voronoi

from cadlib.style.lattice import LatticeCut, _ccw, _clip_convex, _inner_radius, _pebble, _point_seg_dist, _shrink
from cadlib.style.log import note

StripKind = Literal["organic", "tri", "oval", "hex", "arch"]
Field = Callable[[float, float, float], float]
Point = tuple[float, float]

SAMPLE_MM = 0.5         # centreline sampling step
JITTER = 0.28           # organic: seed jitter / pitch
ORGANIC_ASPECT = 1.0    # organic: pitch along the axis / pitch across
TRI_ASPECT = 1.15       # tri: bay length / member inner width (1.15: near equilateral triangles)
OVAL_ASPECT = 1.6       # oval: bay length / member inner width
OVAL_POINTS = 28
ARCH_ASPECT = 0.9       # arch: bay length / member inner width (lancets stand taller than wide)
HEX_ROUND = 0.6         # hex: corner radius of the hexagon holes, mm
ROUND_SHARE = 0.6       # organic: corner radius / the shrunk cell's inner radius
TRI_ROUND = 0.6         # tri: corner radius of the triangle holes, mm
TIDY_MM = 0.2           # outline points closer than this merge
MIN_HOLE = 1.2          # a hole whose inner radius falls under this (mm) is left solid


@dataclass(frozen=True)
class _Axis:
    """The centreline sampled by arc length: points, unit tangents, left normals, half widths."""
    s: np.ndarray
    pts: np.ndarray
    tan: np.ndarray
    nor: np.ndarray
    half: np.ndarray

    @property
    def length(self) -> float:
        return float(self.s[-1])

    def at(self, s: np.ndarray, n: np.ndarray) -> np.ndarray:
        """World (u, v) of local (s, n) points; n is a share of the local inner half width (-1..1)."""
        s = np.clip(s, 0.0, self.length)
        x = np.interp(s, self.s, self.pts[:, 0])
        y = np.interp(s, self.s, self.pts[:, 1])
        nx = np.interp(s, self.s, self.nor[:, 0])
        ny = np.interp(s, self.s, self.nor[:, 1])
        h = np.interp(s, self.s, self.half)
        return np.stack([x + n * h * nx, y + n * h * ny], axis=-1)


def _axis(centre: list[Point], widths: list[float], border: float, plane: Plane) -> _Axis:
    """The centreline as curved_beam draws it (a spline through `centre`), with the inner half width."""
    if len(centre) < 2 or len(centre) != len(widths):
        raise ValueError("strip_lattice needs at least 2 centre points and one width per point")
    if len(centre) == 2:
        a, b = np.array(centre[0], float), np.array(centre[1], float)
        n = max(2, math.ceil(np.hypot(*(b - a)) / SAMPLE_MM) + 1)
        pts = np.linspace(a, b, n)
    else:
        edge = Edge.make_spline([Vector(u, 0, v) for u, v in centre])
        n = max(8, math.ceil(edge.length / SAMPLE_MM) + 1)
        pts = np.array([(q.X, q.Z) for q in (edge.position_at(k / (n - 1)) for k in range(n))])
    seg = np.hypot(*np.diff(pts, axis=0).T)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    tan = np.gradient(pts, axis=0)
    tan /= np.maximum(np.hypot(tan[:, 0], tan[:, 1]), 1e-12)[:, None]
    nor = np.stack([-tan[:, 1], tan[:, 0]], axis=1)
    # widths belong to the centre points: place each at its nearest sample, interpolate between them
    cs = np.array([s[int(np.argmin(np.hypot(*(pts - np.array(c, float)).T)))] for c in centre])
    order = np.argsort(cs)
    half = np.interp(s, cs[order], np.array(widths, float)[order]) / 2 - border
    return _Axis(s, pts, tan, nor, half)


def moment_field(load_at: Point, load_dir: Point, reach: float) -> Field:
    """0..1: the bending moment a single load at `load_at` (along `load_dir`, in the elevation's u, v)
    puts on a point, over the moment at `reach` mm of lever. Points level with the load's line get 0."""
    d = np.array(load_dir, float)
    d /= max(float(np.hypot(*d)), 1e-12)

    def field(x: float, y: float, z: float) -> float:
        r = np.array([x - load_at[0], z - load_at[1]])
        lever = abs(r[0] * d[1] - r[1] * d[0])
        return float(min(1.0, lever / reach))

    return field


def strip_lattice(
    centre: list[Point],
    widths: list[float],
    p,
    *,
    kind: StripKind = "organic",
    border: float,
    cell: float,
    bar_min: float,
    bar_max: float | None = None,
    field: Field | None = None,
    skip: tuple[float, float] = (0.0, 0.0),
    keepout: list[Face] = (),
    seed: int = 0,
    plane: Plane = Plane.XZ,
) -> LatticeCut:
    """Holes chained along the member drawn by curved_beam(centre, widths), in its plane.

    `border` is the solid band left along both edges, `cell` the target pitch of the cells (the count
    across follows the width), `skip` the lengths at the start and the end left solid (a foot, a hole
    at the tip). Keep-outs drop the cells that reach into them. Bars are never under p.min_wall_mm.
    """
    bar_max = bar_min if bar_max is None else bar_max
    if bar_min < p.min_wall_mm:
        raise ValueError(f"strip_lattice: bar_min {bar_min} mm is under the profile's min wall {p.min_wall_mm} mm")
    ax = _axis(centre, widths, border, plane)
    if ax.half.max() * 2 < cell * 0.5:
        note("lattice", "member too narrow for cells: left solid")
        return LatticeCut(None, 0, 0)
    s0, s1 = skip[0], ax.length - skip[1]
    if s1 - s0 < cell * 0.5:
        note("lattice", "member too short for cells: left solid")
        return LatticeCut(None, 0, 0)
    grade = _grade(field, plane, bar_min, bar_max)
    builder = {"organic": _organic, "tri": _tri, "oval": _oval, "hex": _hex, "arch": _arch}[kind]
    holes = builder(ax, s0, s1, cell, grade, np.random.default_rng(seed))
    holes = [h for h in holes if len(h) >= 3]
    holes = _keep_bars(holes, bar_min)
    holes = [_tidy(h) for h in holes if len(h) >= 3]
    holes = [h for h in holes if len(h) >= 3 and _inner_radius(h) >= MIN_HOLE]
    org = np.array(tuple(plane.origin))
    xd, yd = np.array(tuple(plane.x_dir)), np.array(tuple(plane.y_dir))
    faces, dropped = [], 0
    for h in holes:
        face = Face(Wire.make_polygon([Vector(*(org + u * xd + v * yd)) for u, v in h], close=True))
        if any((face & ko).area > 1e-6 for ko in keepout):
            dropped += 1
            continue
        faces.append(face)
    if not faces:
        note("lattice", "no cell fits the member: left solid")
        return LatticeCut(None, 0, dropped)
    if dropped:
        note("lattice", f"{dropped} cells dropped at keep-outs", level="info")
    return LatticeCut(Compound(faces), len(faces), dropped)


def _tidy(poly: np.ndarray, step: float = TIDY_MM) -> np.ndarray:
    """The outline without points closer than `step` to the one kept before them: the shrink and the
    rounding leave near-duplicates, and edges a few microns long leave gaps in the tessellated mesh."""
    keep = [poly[0]]
    for q in poly[1:]:
        if np.hypot(*(q - keep[-1])) >= step:
            keep.append(q)
    if len(keep) > 3 and np.hypot(*(keep[-1] - keep[0])) < step:
        keep.pop()
    return np.array(keep)


def _gap(a: np.ndarray, b: np.ndarray) -> float:
    """Distance between two polygons that do not overlap (vertex-to-edge, both ways)."""
    da = _point_seg_dist(a, b, np.roll(b, -1, axis=0)).min()
    db = _point_seg_dist(b, a, np.roll(a, -1, axis=0)).min()
    return float(min(da, db))


def _keep_bars(holes: list[np.ndarray], bar_min: float) -> list[np.ndarray]:
    """Shrink neighbours that a bend has pushed closer than bar_min, until every bar is wide enough.

    The cells are laid out on the axis and shrunk by half their bar, but on the inside of a bend the
    mapped cells crowd together; this pass takes the shortfall off both holes."""
    holes = [h for h in holes]
    for _ in range(4):
        changed = False
        for i in range(len(holes)):
            for j in range(i + 1, len(holes)):
                a, b = holes[i], holes[j]
                if len(a) < 3 or len(b) < 3:
                    continue
                if np.hypot(*(a.mean(axis=0) - b.mean(axis=0))) > 60:
                    continue
                d = _gap(a, b)
                if d < bar_min:
                    cut = (bar_min - d) / 2 + 0.05
                    holes[i], holes[j] = _shrink(_ccw(a), cut), _shrink(_ccw(b), cut)
                    changed = True
        if not changed:
            break
    return holes


def _grade(field: Field | None, plane: Plane, bar_min: float, bar_max: float) -> Callable[[np.ndarray], float]:
    """bar width at a world (u, v) point."""
    org = np.array(tuple(plane.origin))
    xd, yd = np.array(tuple(plane.x_dir)), np.array(tuple(plane.y_dir))

    def bar(uv: np.ndarray) -> float:
        if field is None:
            return bar_min
        w = org + uv[0] * xd + uv[1] * yd
        f = min(1.0, max(0.0, float(field(*w))))
        return bar_min + (bar_max - bar_min) * f

    return bar


def _to_world(ax: _Axis, local: np.ndarray, densify: float = 1.0) -> np.ndarray:
    """A local polygon (s, n share) to world, its edges split every `densify` mm along s so a bend
    maps smoothly."""
    pts = []
    for i in range(len(local)):
        a, b = local[i], local[(i + 1) % len(local)]
        k = max(1, math.ceil(abs(b[0] - a[0]) / densify))
        for j in range(k):
            pts.append(a + (b - a) * j / k)
    pts = np.array(pts)
    return ax.at(pts[:, 0], pts[:, 1])


def _shrunk_world(ax: _Axis, local: np.ndarray, bar: Callable[[np.ndarray], float]) -> np.ndarray | None:
    """A convex local cell in world, shrunk by half its bar (graded at its centre)."""
    world = _ccw(_to_world(ax, local))
    if len(world) < 3:
        return None
    world = _hull(world)  # a bend bows the mapped cell a little: _shrink needs it convex
    centre = world.mean(axis=0)
    out = _shrink(world, bar(centre) / 2)
    return _ccw(out) if len(out) >= 3 else None


def _hull(poly: np.ndarray) -> np.ndarray:
    """Convex hull (ccw) of a polygon that a bend has bowed slightly."""
    from scipy.spatial import ConvexHull

    if len(poly) < 3:
        return poly
    return poly[ConvexHull(poly).vertices]


def _voronoi_holes(ax, s0, s1, h_med, seeds, bar, round_share, round_min=0.0) -> list[np.ndarray]:
    """The Voronoi cells of `seeds` (local s, n mm) on the strip, mapped to world, shrunk by half their
    bar and rounded by round_share of their inner radius (at least round_min mm)."""
    seeds = np.array(seeds, float).reshape(-1, 2)
    if not len(seeds):                      # no cell fits: a member too short or too narrow
        return []
    lo, hi = np.array([s0, -h_med]), np.array([s1, h_med])
    mirrored = [seeds]                      # mirrored seeds close the outer cells on the rectangle
    for axis in (0, 1):
        for bound in (lo[axis], hi[axis]):
            m = seeds.copy()
            m[:, axis] = 2 * bound - m[:, axis]
            mirrored.append(m)
    vor = Voronoi(np.concatenate(mirrored))
    box = np.array([[s0, -h_med], [s1, -h_med], [s1, h_med], [s0, h_med]])
    holes = []
    for i in range(len(seeds)):
        region = vor.regions[vor.point_region[i]]
        if not region or -1 in region:
            continue
        poly = _clip_convex(_ccw(vor.vertices[region]), box)
        if len(poly) < 3:
            continue
        local = poly.copy()
        local[:, 1] /= h_med                                 # n in shares, so it follows the local width
        shrunk = _shrunk_world(ax, local, bar)
        if shrunk is None:
            continue
        shrunk = _hull(shrunk)
        r = max(round_min, round_share * _inner_radius(shrunk))
        core = _shrink(shrunk, r)
        if len(core) < 3 or r < 0.3:
            continue
        holes.append(_pebble(_ccw(core), r))
    return holes


def _organic(ax, s0, s1, cell, bar, rng) -> list[np.ndarray]:
    h_med = float(np.median(ax.half[(ax.s >= s0) & (ax.s <= s1)]))
    rows = max(1, round(2 * h_med / cell))
    pitch_n = 2.0 / rows                  # in shares of the half width (-1..1)
    pitch_s = 2 * h_med / rows * ORGANIC_ASPECT
    count = max(1, round((s1 - s0) / pitch_s))
    pitch_s = (s1 - s0) / count
    seeds = []
    for i in range(count):
        for r in range(rows):
            off = 0.5 * pitch_s if r % 2 else 0.0           # stagger the rows
            s = s0 + (i + 0.5) * pitch_s + off + rng.uniform(-JITTER, JITTER) * pitch_s
            n = -1 + (r + 0.5) * pitch_n + rng.uniform(-JITTER, JITTER) * pitch_n * (0.6 if rows > 1 else 0.0)
            if s0 < s < s1:
                seeds.append((s, n * h_med))
    return _voronoi_holes(ax, s0, s1, h_med, seeds, bar, ROUND_SHARE)


def _hex(ax, s0, s1, cell, bar, rng) -> list[np.ndarray]:
    """A honeycomb (parametric): seeds on a regular staggered grid, whose Voronoi cells are hexagons;
    rows across follow the width, the bars the field."""
    h_med = float(np.median(ax.half[(ax.s >= s0) & (ax.s <= s1)]))
    rows = max(1, round(2 * h_med / cell))
    pitch_n = 2 * h_med / rows
    pitch_s = 2 * pitch_n / math.sqrt(3)  # staggered rows this far apart make regular hexagons
    count = max(1, round((s1 - s0) / pitch_s))
    pitch_s = (s1 - s0) / count
    seeds = []
    for i in range(count + 1):
        for r in range(rows):
            off = 0.5 * pitch_s if r % 2 else 0.0
            s = s0 + i * pitch_s + off
            if s0 < s < s1:
                seeds.append((s, -h_med + (r + 0.5) * pitch_n))
    return _voronoi_holes(ax, s0, s1, h_med, seeds, bar, 0.0, round_min=HEX_ROUND)


def _arch(ax, s0, s1, cell, bar, rng) -> list[np.ndarray]:
    """Pointed (lancet) windows in a row (gothic): one per bay, its base on the inner edge and its point
    towards the outer one (n = -1 to +1)."""
    from cadlib.style.outline import arch

    h_med = float(np.median(ax.half[(ax.s >= s0) & (ax.s <= s1)]))
    bay = max(cell, 2 * h_med * ARCH_ASPECT)
    count = max(1, round((s1 - s0) / bay))
    bay = (s1 - s0) / count
    holes = []
    for i in range(count):
        c = s0 + (i + 0.5) * bay
        b = bar(ax.at(np.array([c]), np.array([0.0]))[0])
        h_loc = max(float(np.interp(c, ax.s, ax.half)), 1e-6)
        span, rise = bay - b, 2 * h_loc - b          # mm: the window inside half a bar all round
        if span <= 2 * MIN_HOLE or rise <= 2 * MIN_HOLE:
            continue
        pts = np.array(arch("pointed", span, rise, n=24))   # base on v = 0, apex at v = rise (mm)
        local = np.stack([c + pts[:, 0], (pts[:, 1] + b / 2) / h_loc - 1.0], axis=1)
        holes.append(_ccw(ax.at(local[:, 0], local[:, 1])))
    return holes


def _tri(ax, s0, s1, cell, bar, rng) -> list[np.ndarray]:
    h_med = float(np.median(ax.half[(ax.s >= s0) & (ax.s <= s1)]))
    bay = max(cell, 2 * h_med * TRI_ASPECT)
    count = max(1, math.floor((s1 - s0) / (bay / 2)) - 1)
    start = s0 + ((s1 - s0) - (count + 1) * bay / 2) / 2
    holes = []
    for i in range(count):
        a = start + i * bay / 2
        if i % 2 == 0:   # apex up
            local = np.array([[a, -1.0], [a + bay, -1.0], [a + bay / 2, 1.0]])
        else:            # apex down
            local = np.array([[a, 1.0], [a + bay / 2, -1.0], [a + bay, 1.0]])
        shrunk = _shrunk_world(ax, local, bar)
        if shrunk is None:
            continue
        shrunk = _hull(shrunk)
        core = _shrink(shrunk, TRI_ROUND)
        if len(core) >= 3:
            holes.append(_pebble(_ccw(core), TRI_ROUND))
    return holes


def _oval(ax, s0, s1, cell, bar, rng) -> list[np.ndarray]:
    h_med = float(np.median(ax.half[(ax.s >= s0) & (ax.s <= s1)]))
    bay = max(cell, 2 * h_med * OVAL_ASPECT)
    count = max(1, round((s1 - s0) / bay))
    bay = (s1 - s0) / count
    holes = []
    t = np.linspace(0, 2 * math.pi, OVAL_POINTS, endpoint=False)
    for i in range(count):
        c = s0 + (i + 0.5) * bay
        mid = ax.at(np.array([c]), np.array([0.0]))[0]
        b = bar(mid)
        a_s = bay / 2 - b / 2
        a_n = 1.0 - b / 2 / max(float(np.interp(c, ax.s, ax.half)), 1e-6)
        if a_s <= MIN_HOLE or a_n <= 0:
            continue
        local = np.stack([c + a_s * np.cos(t), a_n * np.sin(t)], axis=1)
        world = _ccw(ax.at(local[:, 0], local[:, 1]))
        holes.append(world)
    return holes


def densify(centre: list[Point], widths: list[float], step: float = 4.0) -> tuple[list[Point], list[float]]:
    """The centre and widths with points every `step` mm along straight runs, so the spline that
    curved_beam and strip_lattice lay through them keeps to the polyline (sparse points overshoot)."""
    out_c: list[Point] = [tuple(centre[0])]
    out_w: list[float] = [widths[0]]
    for (a, wa), (b, wb) in zip(zip(centre, widths), zip(centre[1:], widths[1:])):
        k = max(1, math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / step))
        for j in range(1, k + 1):
            f = j / k
            out_c.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
            out_w.append(wa + (wb - wa) * f)
    return out_c, out_w


def l_centre(foot: Point, corner: Point, tip: Point, radius: float, n: int = 10) -> list[Point]:
    """An L centreline: up from `foot` to `corner`, a quarter turn of `radius`, along to `tip`.
    The leg runs along v, the arm along +u or -u (whichever way `tip` lies)."""
    sx = 1.0 if tip[0] >= corner[0] else -1.0
    start = (corner[0], corner[1] - radius)
    arc = [(corner[0] + sx * radius * (1 - math.cos(a)), corner[1] - radius + radius * math.sin(a))
           for a in [k * math.pi / 2 / n for k in range(1, n)]]
    return [foot, start, *arc, (corner[0] + sx * radius, corner[1]), tip]
