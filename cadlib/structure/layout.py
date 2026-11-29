"""From a part's loads to members an archetype draws: the translator between cadlib.structure and the
style dialects.

`bracket(kind, ...)` lays out the bracing of a wall bracket in its elevation (x from the wall, z up),
held along the wall x = 0 between z = 0 and the top, loaded at the tip:

- "truss" (hitech): the least-volume truss on a grid over the elevation (cadlib.structure.truss),
  each bar sized for strength and, in compression, Euler buckling.
- "arch" (gaudi): the strut from the wall's foot to the tip follows the line of thrust of the tip
  load and its own weight (cadlib.structure.funicular), its width following the force at each point.
  A single tip load gives a nearly straight strut: that is the funicular, Gaudí's own method.

`along="shelf"`: the load may stand anywhere on the arm, as on a shelf. It is laid out for the full
load at a third, two thirds and the tip of the reach, one at a time (SHELF_AT); the arm spans between
those points in bending. Each layout weighs a printed bar at least at its minimum width
(cadlib.structure.truss.ground_structure_cases):

- "truss" (hitech): a lattice of equilateral triangles (PATTERNS: "triangles", one cell per third of
  the reach, or "isogrid", two) inside the triangle between the wall, the arm and the bottom chord from
  the wall's foot to the tip, clipped at the chord and the wall. Every lattice member is drawn, so the
  pattern stays whole: the LP shares the forces out over them (a statically admissible set, the
  lower bound of plastic design) and each is sized for its share. Tension and compression.
- "arch" (gaudi): a fan of struts that only push, from one heel on the wall to the arm. The wall holds
  the bracing at the heel and at the arm only, and a joint cost of FAN_JOINT_COST grid steps keeps the
  struts few and bold.

Each `Bar` is a centre line with a width per point and the force it carries (N, tension positive).
The arm along the top is the archetype's own: it is the tie the layout leans on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import funicular, truss

G = 9.81
GRID_STEPS = 12              # truss grid steps along the reach
JOINT_COST = 1.0             # joint cost in grid steps: no swarm of short bars
TOP_COST = 1e-3              # cost share of a bar along an arm that is there anyway
SHELF_AT = (1 / 3, 2 / 3, 1.0)   # shelf: the load at these shares of the tip's reach, one at a time
PATTERNS = {"triangles": 1, "isogrid": 2}   # shelf truss: lattice cells per third of the reach
LATTICE_MERGE = 0.3          # lattice ends closer than this share of a cell become one node
FAN_STEPS = 12               # shelf fan grid steps along the reach
FAN_JOINT_COST = 3.0         # shelf fan joint cost in grid steps: few, bold struts
REWEIGHT_ROUNDS = 4          # solves that price a barely loaded bar at its minimum printed width
ARCH_POINTS = 17
ARCH_ROUNDS = 8


@dataclass(frozen=True)
class Bar:
    centre: list[tuple[float, float]]
    widths: list[float]
    force: float
    along_top: bool = False  # runs along the top (the arm): the archetype's own member, not drawn


@dataclass(frozen=True)
class Material:
    sigma_t: float           # allowable tension along the bars, MPa (strength / safety)
    sigma_c: float           # allowable compression, MPa
    young: float             # MPa, for buckling
    density: float           # g/cm³, for self-weight
    min_width: float         # the thinnest printed bar, mm
    depth: float             # the bracket's depth across the elevation, mm


def bracket(kind: str, *, reach: float, height: float, foot: float, tip: tuple[float, float],
            load_n: float, mat: Material, top_free: bool = False, along: str = "tip",
            pattern: str = "triangles") -> list[Bar]:
    """The bracing of a wall bracket for a load `load_n` straight down at `tip` (x, z); `foot` is
    the lowest z the bracing may reach on the wall. `top_free` (truss): the grid's top row runs
    through the tip inside an arm the archetype draws anyway, so bars along it cost (almost) nothing
    and come back marked `along_top`: the LP leans on the arm instead of a tie running beside it.
    `along="shelf"`: laid out for the load anywhere on the arm (the module docstring); the grid's top
    row is the arm then, in both kinds. `pattern`: the shelf truss's lattice, one of PATTERNS."""
    if along not in ("tip", "shelf"):
        raise ValueError(f"along={along!r}: tip or shelf")
    if along == "shelf":
        if kind not in ("truss", "arch"):
            raise ValueError(f"no load-driven layout {kind!r}: truss or arch")
        if kind == "truss":
            if pattern not in PATTERNS:
                raise ValueError(f"pattern={pattern!r}: {' or '.join(PATTERNS)}")
            return _lattice_shelf(foot, tip, load_n, mat, PATTERNS[pattern])
        return _shelf(kind, foot, tip, load_n, mat)
    if kind == "truss":
        return _truss(reach, height, foot, tip, load_n, mat, top_free)
    if kind == "arch":
        return _arch(foot, tip, load_n, mat)
    raise ValueError(f"no load-driven layout {kind!r}: truss or arch")


def _truss(reach, height, foot, tip, load_n, mat, top_free) -> list[Bar]:
    del reach                                           # the bracing ends at the load
    h = tip[0] / GRID_STEPS                              # the grid runs through the load point
    z0 = tip[1] - h * math.floor((tip[1] - foot) / h + 1e-9)
    z1 = tip[1] if top_free else z0 + h * math.floor((max(height, tip[1]) - z0) / h + 1e-9)
    nodes = truss.grid((0.0, tip[0]), (z0, z1), GRID_STEPS)
    t = int(np.argmin(np.linalg.norm(nodes - tip, axis=1)))
    fixed = np.flatnonzero(np.isclose(nodes[:, 0], 0.0))

    def on_top(a, b):
        return np.isclose(a[:, 1], z1) & np.isclose(b[:, 1], z1)

    lay = truss.ground_structure(nodes, fixed, {t: (0.0, -1.0)}, mat.sigma_t, mat.sigma_c,
                                 joint_cost=JOINT_COST * h,
                                 discount=(lambda a, b: np.where(on_top(a, b), TOP_COST, 1.0)) if top_free else None)
    sized = truss.size_members(lay, depth=mat.depth, young=mat.young, min_width=mat.min_width,
                               sigma_t=mat.sigma_t, sigma_c=mat.sigma_c, scale=load_n)
    return [Bar([m.a, m.b], [m.width, m.width], m.force,
                top_free and math.isclose(m.a[1], z1) and math.isclose(m.b[1], z1)) for m in sized]


def _shelf_cases(nodes, z1, x1):
    top = np.flatnonzero(np.isclose(nodes[:, 1], z1) & (nodes[:, 0] > 1e-9))
    spots = sorted({int(top[np.argmin(np.abs(nodes[top, 0] - share * x1))]) for share in SHELF_AT})
    return [{i: (0.0, -1.0)} for i in spots]


def _sized(lay, z1, load_n, mat) -> list[Bar]:
    sized = truss.size_members(lay, depth=mat.depth, young=mat.young, min_width=mat.min_width,
                               sigma_t=mat.sigma_t, sigma_c=mat.sigma_c, scale=load_n)
    return [Bar([m.a, m.b], [m.width, m.width], m.force, math.isclose(m.a[1], z1) and math.isclose(m.b[1], z1))
            for m in sized]


def _shelf(kind, foot, tip, load_n, mat) -> list[Bar]:
    """The gaudi fan: struts that only push, from one heel to the arm, on a grid of FAN_STEPS."""
    del kind
    h = tip[0] / FAN_STEPS
    z0 = tip[1] - h * math.floor((tip[1] - foot) / h + 1e-9)
    z1 = tip[1]
    if z1 - z0 < h - 1e-9:
        raise ValueError("the bracket is too low for a shelf layout: no room below the arm for a grid row")
    nodes = truss.grid((0.0, tip[0]), (z0, z1), FAN_STEPS)
    wall = np.flatnonzero(np.isclose(nodes[:, 0], 0.0))

    def on_top(a, b):
        return np.isclose(a[:, 1], z1) & np.isclose(b[:, 1], z1)

    heel_and_arm = wall[[np.argmin(nodes[wall, 1]), np.argmax(nodes[wall, 1])]]
    lay = truss.ground_structure_cases(nodes, heel_and_arm, _shelf_cases(nodes, z1, tip[0]), mat.sigma_t,
                                       mat.sigma_c, joint_cost=FAN_JOINT_COST * h,
                                       compression_only=lambda a, b: ~on_top(a, b),
                                       discount=lambda a, b: np.where(on_top(a, b), TOP_COST, 1.0),
                                       min_area=mat.min_width * mat.depth / load_n, rounds=REWEIGHT_ROUNDS)
    return _sized(lay, z1, load_n, mat)


def _lattice_shelf(foot, tip, load_n, mat, per_third: int) -> list[Bar]:
    """The hitech shelf truss: every member of the triangle lattice drawn, sized for the LP's forces."""
    x1, z1 = tip
    cell = x1 / (3 * per_third)
    if z1 - foot < cell * math.sqrt(3) / 2:
        raise ValueError("the bracket is too low for a shelf lattice: no room below the arm for a row of cells")
    nodes, pairs = triangle_lattice((0.0, foot), tip, cell)
    wall = np.flatnonzero(nodes[:, 0] < 1e-9)
    # The lattice is drawn anyway: it costs (almost) nothing, the LP shares the forces out over it. A
    # low bracket's lattice, clipped to a row or so, can be a mechanism: any bar between its nodes may
    # join it then, at full price (and a barely loaded one at its minimum width's), drawn when used.
    i, j = np.triu_indices(len(nodes), k=1)
    extra = np.column_stack([i, j])
    lattice = {(int(a), int(b)) for a, b in pairs}
    extra = extra[[(int(a), int(b)) not in lattice for a, b in extra]]
    candidates = np.vstack([pairs, extra])
    drawn = {tuple(map(float, nodes[a])) + tuple(map(float, nodes[b])) for a, b in pairs}

    def cost(a, b):
        return np.array([TOP_COST if tuple(p) + tuple(q) in drawn else 1.0 for p, q in zip(a, b)])

    lay = truss.ground_structure_cases(nodes, wall, _shelf_cases(nodes, z1, x1), mat.sigma_t, mat.sigma_c,
                                       pairs=candidates, discount=cost,
                                       min_area=mat.min_width * mat.depth / load_n, rounds=REWEIGHT_ROUNDS)
    carried = _sized(lay, z1, load_n, mat)
    out = []
    for i, j in pairs:
        a, b = tuple(map(float, nodes[i])), tuple(map(float, nodes[j]))
        if a[0] < 1e-9 and b[0] < 1e-9:
            continue                                       # along the wall: the plate
        m = next((c for c in carried if _covers(c, a, b)), None)
        w, f = (m.widths[0], m.force) if m else (mat.min_width, 0.0)
        out.append(Bar([a, b], [w, w], f, math.isclose(a[1], z1) and math.isclose(b[1], z1)))
    biggest = max(abs(c.force) for c in carried)
    for c in carried:                                      # bars the LP added to the lattice
        if abs(c.force) > 1e-3 * biggest and not any(_covers(c, tuple(map(float, nodes[a])), tuple(map(float, nodes[b]))) for a, b in pairs):
            if not (c.centre[0][0] < 1e-9 and c.centre[-1][0] < 1e-9):
                out.append(c)
    return out


def _covers(bar: Bar, a, b) -> bool:
    """`a`-`b` lies on the (maybe merged) member `bar`."""
    p, q = np.asarray(bar.centre[0]), np.asarray(bar.centre[-1])
    u = q - p
    length = float(np.hypot(*u))
    for pt in (a, b):
        v = np.asarray(pt) - p
        if abs(u[0] * v[1] - u[1] * v[0]) / length > 1e-6 or not -1e-6 <= (u @ v) / length <= length + 1e-6:
            return False
    return True


def triangle_lattice(heel, tip, cell) -> tuple[np.ndarray, np.ndarray]:
    """(nodes, pairs): equilateral triangles of side `cell` hung from the arm's line (the tip's z), the
    rows running down from the tip, clipped to the triangle heel (on the wall), tip and the wall's top,
    plus the arm and the bottom chord heel-tip between the nodes on them. A `cell` that divides the
    tip's reach puts the wall's top and the load points on nodes."""
    x1, z1 = tip
    tri = [np.asarray(heel, float), np.asarray(tip, float), np.array([0.0, z1])]          # counter-clockwise
    a1, a2 = np.array([cell, 0.0]), np.array([cell / 2, -cell * math.sqrt(3) / 2])
    n = int(math.ceil(max(x1, z1 - heel[1]) / cell * 2.5)) + 2
    pts = {(i, j): np.asarray(tip, float) - i * a1 + j * a2 for i in range(-n, n + 1) for j in range(n + 1)}
    nodes = [tri[0], tri[2], tri[1]]

    def node(pt) -> int:
        for k, q in enumerate(nodes):
            if math.dist(q, pt) < LATTICE_MERGE * cell:
                return k
        nodes.append(np.asarray(pt, float))
        return len(nodes) - 1

    pairs = set()
    for (i, j), p in pts.items():
        for di, dj in ((1, 0), (0, 1), (1, 1)):
            q = pts.get((i + di, j + dj))
            if q is None:
                continue
            seg = _clip(p, q, tri)
            if seg is None or math.dist(*seg) < LATTICE_MERGE * cell:
                continue
            a, b = node(seg[0]), node(seg[1])
            if a != b:
                pairs.add((min(a, b), max(a, b)))
    nodes = np.array(nodes)

    def on_chord(q):
        return abs(q[1] - (heel[1] + (z1 - heel[1]) * q[0] / x1)) < 1e-6 * cell

    for on in (on_chord, lambda q: abs(q[1] - z1) < 1e-6 * cell):
        line = sorted((k for k, q in enumerate(nodes) if on(q)), key=lambda k: nodes[k][0])
        pairs |= {(min(a, b), max(a, b)) for a, b in zip(line, line[1:])}
    return nodes, np.array(sorted(pairs))


def _clip(p, q, polygon):
    """The segment p-q clipped to the convex `polygon` (counter-clockwise), or None (Cyrus and Beck)."""
    d = q - p
    t0, t1 = 0.0, 1.0
    for k in range(len(polygon)):
        a, e = polygon[k], polygon[(k + 1) % len(polygon)] - polygon[k]
        inward = np.array([-e[1], e[0]])
        num, den = inward @ (p - a), inward @ d
        if abs(den) < 1e-12:
            if num < -1e-9:
                return None
            continue
        t = -num / den
        if den > 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1 - 1e-9:
            return None
    return p + t0 * d, p + t1 * d


def _arch(foot, tip, load_n, mat) -> list[Bar]:
    a = (0.0, foot)
    xs = np.linspace(a[0], tip[0], ARCH_POINTS)
    rise = tip[1] - a[1]
    if rise <= 0 or tip[0] <= 0:
        raise ValueError("the arch needs the tip above and away from the wall's foot")
    thrust = load_n * tip[0] / rise                      # the tie's pull: the tip load's moment over the rise
    zs = a[1] + rise * xs / tip[0]
    widths = np.full(len(xs), mat.min_width)
    weight = mat.density * 1e-3 * G * 1e-3                # N per mm³ (g/cm³ → kg/mm³ · g)
    for _ in range(ARCH_ROUNDS):
        seg = np.hypot(np.diff(xs), np.diff(zs))
        w_mid = (widths[:-1] + widths[1:]) / 2
        own = weight * w_mid * mat.depth * seg            # each segment's weight, N
        loads = [(float(x), float(p)) for x, p in zip((xs[:-1] + xs[1:]) / 2, own)]
        # the arch stands on its loads: the hanging line turned over, a + M0 / H
        hang = funicular.thrust_line(xs, loads, a, tip, thrust)
        line = a[1] + rise * xs / tip[0]
        zs = 2 * line - hang
        slope = np.gradient(zs, xs)
        force = thrust * np.sqrt(1 + slope ** 2)          # compression along the line
        need = force / (mat.sigma_c * mat.depth)
        seg = np.hypot(np.diff(xs), np.diff(zs))
        length = float(seg.sum())
        i12 = 12 * force.max() * length ** 2 / (math.pi ** 2 * mat.young)        # 12 · I needed
        w_buckle = (i12 / mat.depth) ** (1 / 3)
        if w_buckle > mat.depth:                           # the depth is the thin side: it buckles first
            w_buckle = i12 / mat.depth ** 3
        widths = np.maximum.reduce([need, np.full(len(xs), mat.min_width), np.full(len(xs), w_buckle)])
    return [Bar(list(zip(map(float, xs), map(float, zs))), list(map(float, widths)), -float(force.max()))]
