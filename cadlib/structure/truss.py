"""The lightest truss for a load: a plastic ground-structure layout, solved as a linear programme.

Every pair of grid nodes is a candidate bar. The member forces q = q⁺ − q⁻ (tension positive) must
balance the loads at every free node, B q = −f, and the material volume Σ (lᵢ + s)(q⁺ᵢ/σt + q⁻ᵢ/σc)
is the least (Dorn, Gomory and Greenberg 1964). `s` is a joint cost: a bar costs as if it were s
longer, which thins out the swarm of short bars (Parkes 1975). Candidates are added in rounds from the
LP's dual: a bar whose dual strain max(σt Bᵢᵀu, −σc Bᵢᵀu) / (lᵢ + s) exceeds 1 would lower the volume
(Gilbert and Tyas 2003; He, Gilbert and Song 2019). Truss optima are degenerate: the LP's dual is not
unique and keeps naming new bars that do not lower the volume, so the adding also stops after STALL
rounds without a lower volume. The code is written here from those equations.

On a grid, collinear overlapping bars are left out (only index steps with gcd 1), bars that leave the
domain are dropped, tiny bars are filtered and the LP solved again on the rest (no mechanism left
behind), and a straight chain of bars through free unloaded nodes becomes one member. `size_members`
turns the forces into printed bar widths: strength, Euler buckling for struts (K = 1, pinned ends),
at least the minimum width.

`ground_structure_cases` carries several load cases, one at a time, with one set of areas (the
multiple-load-case LP, Hemp 1973), optionally with bars that may only push and a minimum printed
area priced in by reweighting.

Two checks hold exactly: a load P at L from a supported line takes two bars at ±45° and volume
2PL/σ (Michell 1904), with unequal strengths 2PL/√(σt σc).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import sparse
from scipy.optimize import linprog

ROUNDS = 40                  # member-adding rounds at most
STALL = 2                    # rounds without a lower volume end the adding (a degenerate dual)
TOL = 1e-4                   # dual violations above this share are added
KEEP = 1e-6                  # bars thinner than this share of the thickest are dropped


@dataclass(frozen=True)
class Member:
    a: tuple[float, float]
    b: tuple[float, float]
    force: float             # tension positive, in the load's units (several load cases: the largest)
    area: float              # force / strength (several load cases: the largest)
    envelope: tuple[float, float] | None = None   # several load cases: (most tension, most compression), both ≥ 0

    @property
    def length(self) -> float:
        return math.dist(self.a, self.b)

    @property
    def peaks(self) -> tuple[float, float]:
        """(most tension, most compression), both ≥ 0."""
        if self.envelope is not None:
            return self.envelope
        return (self.force, 0.0) if self.force > 0 else (0.0, -self.force)


@dataclass(frozen=True)
class Layout:
    members: list[Member]
    volume: float            # Σ l · area, the joint cost left out


@dataclass(frozen=True)
class SizedMember:
    a: tuple[float, float]
    b: tuple[float, float]
    force: float             # N, tension positive
    width: float             # printed bar width in the drawing plane, mm


def grid(xr: tuple[float, float], yr: tuple[float, float], n: int) -> np.ndarray:
    """Nodes on a square grid, n steps along x and as many of the same size along y as fit."""
    h = (xr[1] - xr[0]) / n
    ny = int(round((yr[1] - yr[0]) / h))
    xs = xr[0] + h * np.arange(n + 1)
    ys = yr[0] + h * np.arange(ny + 1)
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    return np.column_stack([gx.ravel(), gy.ravel()])


def _candidates(nodes: np.ndarray, inside) -> tuple[np.ndarray, np.ndarray]:
    """(pairs (m, 2), lengths): node pairs one gcd-1 grid step apart, inside the domain. The nodes
    are points of one square grid (`grid`, maybe with some left out): the gcd filter works on their
    grid indices."""
    d = np.diff(np.unique(nodes[:, 0]))
    e = np.diff(np.unique(nodes[:, 1]))
    steps = np.concatenate([d[d > 1e-12], e[e > 1e-12]])
    h = float(steps.min()) if len(steps) else 1.0
    ij = np.rint((nodes - nodes.min(axis=0)) / h).astype(np.int64)
    i, j = np.triu_indices(len(nodes), k=1)
    di, dj = np.abs(ij[j, 0] - ij[i, 0]), np.abs(ij[j, 1] - ij[i, 1])
    ok = np.gcd(di, dj) == 1
    pairs = np.column_stack([i[ok], j[ok]])
    if inside is not None and len(pairs):
        a, b = nodes[pairs[:, 0]], nodes[pairs[:, 1]]
        n_s = int(np.clip(np.ceil(np.linalg.norm(b - a, axis=1).max() / h) * 2, 3, 60))
        keep = np.ones(len(pairs), bool)
        for t in np.linspace(0, 1, n_s + 1)[1:-1]:
            keep &= inside(a + t * (b - a))
        pairs = pairs[keep]
    lengths = np.linalg.norm(nodes[pairs[:, 1]] - nodes[pairs[:, 0]], axis=1)
    return pairs, lengths


def _equilibrium(nodes: np.ndarray, pairs: np.ndarray, lengths: np.ndarray, free: np.ndarray) -> sparse.csr_matrix:
    """B: rows 2 per free node, a column per bar; tension pulls node a toward b."""
    row_of = -np.ones(len(nodes), np.int64)
    row_of[free] = np.arange(len(free))
    e = (nodes[pairs[:, 1]] - nodes[pairs[:, 0]]) / lengths[:, None]
    rows, cols, vals = [], [], []
    for end, sign in ((0, 1.0), (1, -1.0)):
        r = row_of[pairs[:, end]]
        ok = r >= 0
        for c in range(2):
            rows.append(2 * r[ok] + c)
            cols.append(np.flatnonzero(ok))
            vals.append(sign * e[ok, c])
    return sparse.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                             shape=(2 * len(free), len(pairs)))


def _solve(b: sparse.csr_matrix, f: np.ndarray, cost_t: np.ndarray, cost_c: np.ndarray):
    m = b.shape[1]
    res = linprog(np.concatenate([cost_t, cost_c]), A_eq=sparse.hstack([b, -b]).tocsc(), b_eq=-f,
                  bounds=(0, None), method="highs")
    if res.status != 0:
        return None
    return res.x[:m] - res.x[m:], res.eqlin.marginals, float(res.fun)


def ground_structure(nodes, fixed, loads: dict[int, tuple[float, float]], sigma_t: float, sigma_c: float, *,
                     joint_cost: float = 0.0, inside=None, adaptive: bool = True, discount=None) -> Layout:
    """The least-volume truss on `nodes` (n, 2) held at the `fixed` node indices under `loads`
    ({node: (fx, fy)}). `inside(points (k, 2)) -> bool mask` keeps bars within a domain,
    `discount(a (m, 2), b (m, 2)) -> factors` scales a bar's cost (a member that exists already)."""
    nodes = np.asarray(nodes, float)
    fixed = np.unique(np.asarray(fixed, np.int64))
    free = np.setdiff1d(np.arange(len(nodes)), fixed)
    f = np.zeros(2 * len(nodes))
    for k, (fx, fy) in loads.items():
        f[2 * k], f[2 * k + 1] = fx, fy
    row_of = -np.ones(len(nodes), np.int64)
    row_of[free] = np.arange(len(free))
    f_free = np.zeros(2 * len(free))
    for k in loads:
        if row_of[k] < 0:
            raise ValueError(f"a load sits on a held node {tuple(nodes[k])}: it goes straight to the support")
        f_free[2 * row_of[k]: 2 * row_of[k] + 2] = f[2 * k: 2 * k + 2]

    pairs, lengths = _candidates(nodes, inside)
    if not len(pairs):
        raise ValueError("no candidate bars in the domain")
    b_all = _equilibrium(nodes, pairs, lengths, free)
    cost_t, cost_c = (lengths + joint_cost) / sigma_t, (lengths + joint_cost) / sigma_c
    scale = np.ones(len(pairs))
    if discount is not None:
        scale = np.asarray(discount(nodes[pairs[:, 0]], nodes[pairs[:, 1]]), float)
        cost_t, cost_c = cost_t * scale, cost_c * scale
    h = float(lengths.min())
    active = np.flatnonzero(lengths <= 1.5 * h + 1e-9) if adaptive else np.arange(len(pairs))
    sol, best, flat = None, None, 0
    solved = active                                       # the bars `sol` belongs to
    for _ in range(ROUNDS):
        sol = _solve(b_all[:, active], f_free, cost_t[active], cost_c[active])
        solved = active
        if sol is None:
            if len(active) == len(pairs):
                raise ValueError("no truss in the domain carries the loads to the supports")
            active = np.arange(len(pairs))
            continue
        if not adaptive or len(active) == len(pairs):
            break
        u = sol[1]
        strain = b_all.T @ u
        ratio = np.maximum(sigma_t * strain, -sigma_c * strain) / ((lengths + joint_cost) * scale)
        ratio[active] = 0.0
        add = np.flatnonzero(ratio > 1 + TOL)
        if not len(add):
            break
        if best is None or sol[2] < best * (1 - 1e-7):
            best, flat = sol[2], 0
        else:
            flat += 1
        if flat >= STALL:
            break                     # a degenerate optimum: the dual keeps changing, the volume does not
        active = np.union1d(active, add)
    if sol is None:
        raise ValueError("no truss in the domain carries the loads to the supports")
    active, q = solved, sol[0]

    area = np.where(q > 0, q / sigma_t, -q / sigma_c)
    keep = area > KEEP * area.max()
    if not keep.all():                                    # filter, then make sure no mechanism is left
        again = _solve(b_all[:, active[keep]], f_free, cost_t[active[keep]], cost_c[active[keep]])
        if again is not None:
            active, q = active[keep], again[0]
            area = np.where(q > 0, q / sigma_t, -q / sigma_c)
            keep = area > KEEP * area.max()
            active, q, area = active[keep], q[keep], area[keep]
    members = _merge(nodes, pairs[active], q, area, set(fixed.tolist()) | set(loads))
    return Layout(members, float(sum(m.length * m.area for m in members)))


def ground_structure_cases(nodes, fixed, cases: list[dict[int, tuple[float, float]]], sigma_t: float,
                           sigma_c: float, *, pairs=None, joint_cost: float = 0.0, discount=None,
                           compression_only=None, min_area: float = 0.0, rounds: int = 0) -> Layout:
    """The least-volume truss that carries each of several load `cases` ({node: (fx, fy)}) on its own:
    one set of areas a, a force vector q_k per case, B q_k = −f_k and −σc a ≤ q_k ≤ σt a. Every
    candidate bar is in the LP (no member adding): keep the grid coarse or pass `pairs`.

    `pairs` (m, 2) node indices: the candidates (default: every gcd-1 pair of the grid).
    `compression_only(a, b) -> mask`: bars that may not pull (a masonry dialect).
    `min_area` > 0 with `rounds`: a printed bar is never thinner than its minimum, so a barely loaded
    bar costs as much as one at min_area. Reweighted ℓ1 (Candès, Wakin and Boyd 2008) prices each
    bar at cost · max(1, min_area / its last area) for `rounds` solves, which drops those bars.

    The layout's `volume` is that of the plain LP (the first solve), its members carry their
    `envelope` over the cases."""
    nodes = np.asarray(nodes, float)
    fixed = np.unique(np.asarray(fixed, np.int64))
    free = np.setdiff1d(np.arange(len(nodes)), fixed)
    row_of = -np.ones(len(nodes), np.int64)
    row_of[free] = np.arange(len(free))
    if pairs is None:
        pairs, lengths = _candidates(nodes, None)
    else:
        pairs = np.asarray(pairs, np.int64).reshape(-1, 2)
        lengths = np.linalg.norm(nodes[pairs[:, 1]] - nodes[pairs[:, 0]], axis=1)
    if not len(pairs):
        raise ValueError("no candidate bars")
    m, k = len(pairs), len(cases)
    b = _equilibrium(nodes, pairs, lengths, free)
    cost = lengths + joint_cost
    if discount is not None:
        cost = cost * np.asarray(discount(nodes[pairs[:, 0]], nodes[pairs[:, 1]]), float)
    pull = np.ones(m)
    if compression_only is not None:
        pull = np.where(compression_only(nodes[pairs[:, 0]], nodes[pairs[:, 1]]), 0.0, 1.0)

    f_all = []
    for case in cases:
        f = np.zeros(2 * len(free))
        for node, (fx, fy) in case.items():
            if row_of[node] < 0:
                raise ValueError(f"a load sits on a held node {tuple(nodes[node])}: it goes straight to the support")
            f[2 * row_of[node]: 2 * row_of[node] + 2] = fx, fy
        f_all.append(f)
    # variables: a (m), then q_1 … q_k (m each)
    zero = sparse.csr_matrix(b.shape)
    a_eq = sparse.vstack([sparse.hstack([zero] + [b if j == i else zero for j in range(k)]) for i in range(k)]).tocsc()
    b_eq = -np.concatenate(f_all)
    eye, nil = sparse.identity(m, format="csr"), sparse.csr_matrix((m, m))
    rows = []
    for i in range(k):
        rows.append(sparse.hstack([-sigma_t * sparse.diags(pull)] + [eye if j == i else nil for j in range(k)]))
        rows.append(sparse.hstack([-sigma_c * eye] + [-eye if j == i else nil for j in range(k)]))
    a_ub = sparse.vstack(rows).tocsc()
    b_ub = np.zeros(a_ub.shape[0])
    bounds = [(0, None)] * m + [(None, None)] * (k * m)

    def solve(c):
        res = linprog(np.concatenate([c, np.zeros(k * m)]), A_ub=a_ub, b_ub=b_ub, A_eq=a_eq, b_eq=b_eq,
                      bounds=bounds, method="highs")
        return res if res.status == 0 else None

    res = solve(cost)
    if res is None:
        raise ValueError("no truss in the domain carries the loads to the supports")
    plain = float(lengths @ res.x[:m])
    for _ in range(rounds if min_area > 0 else 0):
        last = res.x[:m]
        again = solve(cost * np.maximum(1.0, min_area / np.maximum(last, 1e-6 * min_area)))
        if again is None:
            break
        res = again
    area = res.x[:m]
    q = res.x[m:].reshape(k, m).T                          # (m, k)
    keep = area > KEEP * area.max()
    loaded = {n for case in cases for n in case}
    members = _merge(nodes, pairs[keep], q[keep], area[keep], set(fixed.tolist()) | loaded)
    return Layout(members, plain)


def _merge(nodes, pairs, q, area, pinned: set[int]) -> list[Member]:
    """Straight chains of bars through free, unloaded nodes with no other bar become one member.
    `q` (m,) forces, or (m, k) one per load case: the bars of a chain carry the same in every case."""
    q = np.asarray(q, float)
    bars = [[int(a), int(b), f if q.ndim > 1 else float(f), float(ar)] for (a, b), f, ar in zip(pairs, q, area)]
    changed = True
    while changed:
        changed = False
        at: dict[int, list[int]] = {}
        for k, (a, b, _, _) in enumerate(bars):
            at.setdefault(a, []).append(k)
            at.setdefault(b, []).append(k)
        for node, ks in at.items():
            if node in pinned or len(ks) != 2:
                continue
            k1, k2 = ks
            a1, b1, f1, r1 = bars[k1]
            a2, b2, f2, r2 = bars[k2]
            o1 = a1 if b1 == node else b1
            o2 = a2 if b2 == node else b2
            v1, v2 = nodes[o1] - nodes[node], nodes[o2] - nodes[node]
            cos = float(v1 @ v2) / (np.linalg.norm(v1) * np.linalg.norm(v2))
            f1v, f2v = np.atleast_1d(f1), np.atleast_1d(f2)
            if cos > -1 + 1e-9 or np.abs(f1v - f2v).max() > 1e-6 * max(np.abs(f1v).max(), np.abs(f2v).max(), 1e-12):
                continue
            bars[k1] = [o1, o2, f1, max(r1, r2)]
            bars.pop(k2)
            changed = True
            break
    if q.ndim == 1:
        return [Member(tuple(map(float, nodes[a])), tuple(map(float, nodes[b])), f, ar) for a, b, f, ar in bars]
    out = []
    for a, b, f, ar in bars:
        peaks = (float(max(f.max(), 0.0)), float(max(-f.min(), 0.0)))
        out.append(Member(tuple(map(float, nodes[a])), tuple(map(float, nodes[b])),
                          peaks[0] if peaks[0] >= peaks[1] else -peaks[1], ar, peaks))
    return out


def size_members(layout: Layout, *, depth: float, young: float, min_width: float, sigma_t: float,
                 sigma_c: float, scale: float = 1.0) -> list[SizedMember]:
    """Printed widths for bars `depth` deep: forces × `scale` in N, strengths in MPa, lengths in mm.

    Width = the largest of the strength's (tension and compression, over every load case), a strut's
    Euler width (K = 1) and `min_width`."""
    out = []
    for m in layout.members:
        force = m.force * scale
        tension, compression = (v * scale for v in m.peaks)
        w = max(min_width, tension / (sigma_t * depth), compression / (sigma_c * depth))
        if compression > 0:
            # buckling about the weaker axis: across the bar when it is thinner than the depth
            need = 12 * compression * m.length ** 2 / (math.pi ** 2 * young)      # = I_needed · 12
            w_thin = (need / depth) ** (1 / 3)
            if w_thin <= depth:
                w = max(w, w_thin)
            else:                                                                 # the depth buckles first
                w = max(w, need / depth ** 3)
        out.append(SizedMember(m.a, m.b, force, w))
    return out
