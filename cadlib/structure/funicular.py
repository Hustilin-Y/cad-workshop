"""Lines in pure tension or compression: force density and the moment analogy (gaudi).

Force density (Schek 1974): with a force per length q fixed on every edge, the free nodes' positions
follow from one linear solve, Cᵀ Q C x = p − Cᵀ Q C_fixed x_fixed. An edge's force is q times its
length. A chain under its own weight (a load per arc length) is iterated: the loads follow the
lengths. Written here from the paper.

The moment analogy: under vertical loads a line from A to B with horizontal thrust H hangs
y(x) = y_AB(x) − M₀(x) / H, M₀ the moment of a simply supported beam AB under the same loads. Turned
upside down it is the arch that stands on its loads in pure compression (Hooke's hanging chain).
"""

from __future__ import annotations

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve


def force_density(xyz, edges, q, fixed, loads) -> tuple[np.ndarray, np.ndarray]:
    """(positions, edge forces) of the network in equilibrium: `xyz` (n, d) start positions (the
    fixed ones stay), `edges` [(i, j)], `q` force densities, `fixed` node indices, `loads` (n, d)."""
    xyz = np.array(xyz, float)
    loads = np.asarray(loads, float)
    edges = np.asarray(edges, np.int64)
    n, m = len(xyz), len(edges)
    c = sparse.csr_matrix((np.concatenate([np.ones(m), -np.ones(m)]),
                           (np.concatenate([np.arange(m)] * 2), np.concatenate([edges[:, 0], edges[:, 1]]))),
                          shape=(m, n))
    fixed = np.asarray(sorted(set(int(i) for i in fixed)), np.int64)
    free = np.setdiff1d(np.arange(n), fixed)
    cf, cx = c[:, free], c[:, fixed]
    qm = sparse.diags(np.asarray(q, float))
    d_ff = (cf.T @ qm @ cf).tocsc()
    d_fx = cf.T @ qm @ cx
    rhs = loads[free] - d_fx @ xyz[fixed]
    xyz[free] = np.asarray(spsolve(d_ff, rhs)).reshape(len(free), xyz.shape[1])
    lengths = np.linalg.norm(c @ xyz, axis=1)
    return xyz, np.asarray(q, float) * lengths


def hanging_chain(a, b, *, w: float, h: float, n: int = 100, rounds: int = 50) -> np.ndarray:
    """The chain from a to b (2D) with weight w per length and horizontal pull h: a catenary."""
    xs = np.linspace(a[0], b[0], n + 1)
    xyz = np.column_stack([xs, np.linspace(a[1], b[1], n + 1)])
    edges = [(i, i + 1) for i in range(n)]
    q = np.full(n, h / (xs[1] - xs[0]))                 # the horizontal component q·dx stays h
    for _ in range(rounds):
        seg = np.linalg.norm(np.diff(xyz, axis=0), axis=1)
        loads = np.zeros_like(xyz)
        loads[:-1, 1] -= w * seg / 2
        loads[1:, 1] -= w * seg / 2
        new, _ = force_density(xyz, edges, q, [0, n], loads)
        if np.abs(new - xyz).max() < 1e-12:
            break
        xyz = new
    return xyz


def thrust_line(xs, loads, a, b, h: float) -> np.ndarray:
    """Heights of the line from a to b hanging under point loads [(x, P down)] with thrust h, at xs.

    Negate the loads (or take −M₀) for the arch standing on them: a + M₀ / h."""
    xs = np.asarray(xs, float)
    (xa, ya), (xb, yb) = a, b
    span = xb - xa
    m0 = np.zeros_like(xs)
    inner = [(x, p) for x, p in loads if xa < x < xb]
    ra = sum(p * (xb - x) for x, p in inner) / span
    m0 += ra * (xs - xa)
    for x, p in inner:
        m0 -= p * np.clip(xs - x, 0, None)
    return ya + (yb - ya) * (xs - xa) / span - m0 / h
