"""From a part's loads to members an archetype draws: the translator between cadlib.structure and the
style dialects.

`bracket(kind, ...)` lays out the bracing of a wall bracket in its elevation (x from the wall, z up),
held along the wall x = 0 between z = 0 and the top, loaded at the tip:

- "truss" (hitech): the least-volume truss on a grid over the elevation (cadlib.structure.truss),
  each bar sized for strength and, in compression, Euler buckling.
- "arch" (gaudi): the strut from the wall's foot to the tip follows the line of thrust of the tip
  load and its own weight (cadlib.structure.funicular), its width following the force at each point.
  A single tip load gives a nearly straight strut: that is the funicular, Gaudí's own method.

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
            load_n: float, mat: Material, top_free: bool = False) -> list[Bar]:
    """The bracing of a wall bracket for a load `load_n` straight down at `tip` (x, z); `foot` is
    the lowest z the bracing may reach on the wall. `top_free` (truss): the grid's top row runs
    through the tip inside an arm the archetype draws anyway, so bars along it cost (almost) nothing
    and come back marked `along_top`: the LP leans on the arm instead of a tie running beside it."""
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
