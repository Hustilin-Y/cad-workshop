"""Voxel elasticity for topology optimisation: a regular grid of bilinear squares (2D, plane stress) or
trilinear cubes (3D), solved by a multigrid-preconditioned conjugate gradient.

Every element has the same shape, so one element matrix serves the whole grid, scaled by the
element's modulus. The global matrix keeps one sparsity pattern; a new set of moduli only rewrites
its values (a bincount over a precomputed map), so an optimiser iteration does not re-sort 20 million
entries.

The preconditioner is a geometric multigrid V-cycle (Amir, Aage, Lazarov 2014, "On multigrid-CG for
efficient topology optimization", Struct Multidisc Optim 49): trilinear prolongation between grids
halved in every direction, Galerkin coarse matrices (P^T A P), damped Jacobi smoothing and a sparse
LU on the coarsest grid. It stays robust at the 1e9 stiffness contrast between solid and void,
where algebraic multigrid and plain CG were measured 4-10 times slower (plan 2026-11-30-topology-7c).

Linear elements are stiff in bending and the staircase surface is not the part's: this solver lays
out material, it never gives the verdict. The verdict is cadlib.fea (quadratic tets) on the final
smooth mesh.

Units: mm, N, MPa. Dofs are numbered node * dim + component, nodes in C order over the node grid.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
from scipy.sparse.linalg import splu

E_MIN = 1e-6                    # a void element's stiffness as a share of the solid's (1e-9 slowed CG 2-3x)
COARSEST_DOFS = 2500            # stop coarsening at this many dofs
JACOBI_OMEGA = 0.5
SMOOTHING_STEPS = 2
SPRING = 10.0                   # a support spring's stiffness in solid elements


def corners(dim: int) -> np.ndarray:
    """(2^dim, dim) element corner offsets in {0, 1}: the local node order everywhere."""
    return np.array(list(itertools.product((0, 1), repeat=dim)), int)


def _constitutive(dim: int, nu: float) -> np.ndarray:
    """Unit-modulus elasticity matrix: plane stress (3x3) in 2D, isotropic (6x6) in 3D. Engineering
    shear strains: 2D (xx, yy, xy), 3D (xx, yy, zz, xy, yz, zx)."""
    if dim == 2:
        return np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]]) / (1 - nu * nu)
    lam = nu / ((1 + nu) * (1 - 2 * nu))
    mu = 1 / (2 * (1 + nu))
    d = np.zeros((6, 6))
    d[:3, :3] = lam
    d[range(3), range(3)] += 2 * mu
    d[range(3, 6), range(3, 6)] = mu
    return d


def _b_matrix(dim: int, xi: np.ndarray) -> np.ndarray:
    """Strain-displacement matrix of a unit element at local point xi in [-1, 1]^dim."""
    c = 2 * corners(dim) - 1                                      # corner signs
    n = len(c)
    grad = np.empty((n, dim))                                     # dN/dx on a unit element (x = (xi+1)/2)
    for a in range(n):
        for i in range(dim):
            g = c[a, i] / 2.0
            for j in range(dim):
                if j != i:
                    g *= (1 + c[a, j] * xi[j]) / 2.0
            grad[a, i] = 2 * g
    pairs = [(0, 1)] if dim == 2 else [(0, 1), (1, 2), (2, 0)]
    b = np.zeros((dim + len(pairs), dim * n))
    for a in range(n):
        for i in range(dim):
            b[i, dim * a + i] = grad[a, i]
        for r, (i, j) in enumerate(pairs, start=dim):
            b[r, dim * a + i] = grad[a, j]
            b[r, dim * a + j] = grad[a, i]
    return b


def element_matrix(dim: int, nu: float) -> np.ndarray:
    """Stiffness of a unit element with modulus 1: 2D a unit square of unit thickness (scale by E·t),
    3D a unit cube (scale by E·h)."""
    d = _constitutive(dim, nu)
    g = 1 / np.sqrt(3)
    k = np.zeros((dim * 2**dim,) * 2)
    for xi in itertools.product((-g, g), repeat=dim):
        b = _b_matrix(dim, np.array(xi))
        k += b.T @ d @ b / 2**dim                                  # unit element: weight·det J = 1/2^dim
    return k


def stress_matrix(dim: int, nu: float) -> np.ndarray:
    """Unit-modulus D·B at the element centre for a unit element: stress = E/h · S @ u_e (3D), E · S @ u_e
    per unit length in 2D (h = 1 voxel: divide by the voxel size)."""
    return _constitutive(dim, nu) @ _b_matrix(dim, np.zeros(dim))


@dataclass
class Grid:
    """A regular grid of `shape` elements of side `h`, its first corner at `origin`."""

    shape: tuple[int, ...]
    h: float
    origin: np.ndarray = field(default_factory=lambda: np.zeros(3))

    @property
    def dim(self) -> int:
        return len(self.shape)

    @property
    def nodes_shape(self) -> tuple[int, ...]:
        return tuple(n + 1 for n in self.shape)

    @property
    def n_elements(self) -> int:
        return int(np.prod(self.shape))

    @property
    def n_dofs(self) -> int:
        return self.dim * int(np.prod(self.nodes_shape))

    def element_nodes(self) -> np.ndarray:
        """(elements, 2^dim) node numbers in the local corner order."""
        nid = np.arange(int(np.prod(self.nodes_shape)), dtype=np.int32).reshape(self.nodes_shape)
        idx = np.meshgrid(*[np.arange(n) for n in self.shape], indexing="ij")
        idx = [a.ravel() for a in idx]
        return np.stack([nid[tuple(i + o for i, o in zip(idx, off))] for off in corners(self.dim)], axis=1)

    def element_dofs(self) -> np.ndarray:
        en = self.element_nodes()
        d = self.dim
        return (d * en[:, :, None] + np.arange(d, dtype=np.int32)).reshape(len(en), -1)

    def node_points(self) -> np.ndarray:
        """(nodes, dim) node coordinates in mm."""
        axes = [self.origin[i] + self.h * np.arange(n) for i, n in enumerate(self.nodes_shape)]
        return np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, self.dim)

    def element_centres(self) -> np.ndarray:
        axes = [self.origin[i] + self.h * (np.arange(n) + 0.5) for i, n in enumerate(self.shape)]
        return np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, self.dim)


def levels_for(shape: tuple[int, ...]) -> int:
    """How many times the grid is halved for the multigrid: while every side is even and at least 4
    elements and the current grid still has more than COARSEST_DOFS dofs (the coarsest is solved
    directly, and a direct 3D solve grows fast with its size)."""
    dim = len(shape)
    levels = 0
    s = list(shape)
    while all(n % 2 == 0 and n >= 4 for n in s) and dim * np.prod([n + 1 for n in s]) > COARSEST_DOFS:
        s = [n // 2 for n in s]
        levels += 1
    return levels


def padded(n: int, levels: int) -> int:
    """n rounded up to a multiple of 2^levels."""
    m = 2**levels
    return -(-n // m) * m


def _prolong_1d(n: int) -> sp.csr_matrix:
    nc = n // 2
    rows = np.concatenate([2 * np.arange(nc + 1), 2 * np.arange(nc) + 1, 2 * np.arange(nc) + 1])
    cols = np.concatenate([np.arange(nc + 1), np.arange(nc), np.arange(nc) + 1])
    vals = np.concatenate([np.ones(nc + 1), np.full(2 * nc, 0.5)])
    return sp.csr_matrix((vals, (rows, cols)), shape=(n + 1, nc + 1))


def prolongation(shape: tuple[int, ...]) -> sp.csr_matrix:
    p = _prolong_1d(shape[0])
    for n in shape[1:]:
        p = sp.kron(p, _prolong_1d(n))
    return sp.kron(p, sp.identity(len(shape))).tocsr()


class Solver:
    """K(E) u = f on a grid with some dofs held at zero; `update(E)` sets the element moduli (MPa),
    `solve(f)` returns u. The pattern and the prolongations are built once."""

    def __init__(self, grid: Grid, nu: float, fixed: np.ndarray, *, thickness: float = 1.0, levels: int | None = None,
                 springs=()):
        """`springs`: (node, unit direction) pairs, each a stiff spring to the ground along that
        direction (SPRING times a solid element's stiffness): a screw bore held radially."""
        self.grid = grid
        self._springs = None
        if len(springs):
            d = grid.dim
            rows, cols, vals = [], [], []
            for node, n in springs:
                n = np.asarray(n, float)[:d]
                for i in range(d):
                    for j in range(d):
                        if n[i] * n[j] != 0.0:
                            rows.append(d * node + i)
                            cols.append(d * node + j)
                            vals.append(n[i] * n[j])
            self._springs = sp.csr_matrix((vals, (rows, cols)), shape=(grid.n_dofs, grid.n_dofs))
        self.dim = grid.dim
        self.ke = element_matrix(self.dim, nu)
        self.scale = grid.h if self.dim == 3 else thickness    # element stiffness = E · scale · ke
        self.edof = grid.element_dofs()
        n = grid.n_dofs
        self.free = np.ones(n, bool)
        self.free[np.asarray(fixed, int)] = False
        k = self.ke.shape[0]
        rows = np.repeat(self.edof, k, axis=1).ravel()
        cols = np.tile(self.edof, (1, k)).ravel()
        keep = self.free[rows] & self.free[cols]
        rows, cols = rows[keep], cols[keep]
        self._local = np.tile(np.arange(k * k, dtype=np.int32), grid.n_elements)[keep]
        self._elem = np.repeat(np.arange(grid.n_elements, dtype=np.int32), k * k)[keep]
        # map every kept entry onto the CSR data array of the summed pattern
        key = rows.astype(np.int64) * n + cols
        uniq, self._map = np.unique(key, return_inverse=True)
        self._map = self._map.astype(np.int32)
        del key
        held = np.flatnonzero(~self.free)
        all_rows = np.concatenate([uniq // n, held]).astype(np.int32)
        all_cols = np.concatenate([uniq % n, held]).astype(np.int32)
        order = np.lexsort((all_cols, all_rows))
        self._order = order
        self._n_entries = len(uniq)
        self._pattern = sp.csr_matrix((np.ones(len(order)), (all_rows[order], all_cols[order])), shape=(n, n))
        self._pattern.sort_indices()
        self.levels = levels_for(grid.shape) if levels is None else levels
        self._p = []
        s = grid.shape
        for _ in range(self.levels):
            self._p.append(prolongation(s))
            s = tuple(m // 2 for m in s)
        self.matrix = None

    def update(self, young: np.ndarray) -> None:
        """Element moduli (MPa, one per element) → the global matrix and the multigrid hierarchy."""
        kr = self.ke.ravel()
        w = young[self._elem] * kr[self._local] * self.scale
        vals = np.bincount(self._map, weights=w, minlength=self._n_entries)
        data = np.concatenate([vals, np.full((~self.free).sum(), float(np.max(young)) * self.scale)])
        a = self._pattern.copy()
        a.data = data[self._order]
        if self._springs is not None:
            free = sp.diags(self.free.astype(float))
            a = (a + (SPRING * float(np.max(young)) * self.scale) * (free @ self._springs @ free)).tocsr()
        self.matrix = a
        self._a = [a]
        for p in self._p:
            self._a.append((p.T @ self._a[-1] @ p).tocsr())
        self._dinv = [JACOBI_OMEGA / m.diagonal() for m in self._a]
        self._lu = splu(self._a[-1].tocsc())

    def _vcycle(self, b: np.ndarray, level: int = 0) -> np.ndarray:
        if level == len(self._p):
            return self._lu.solve(b)
        a, di = self._a[level], self._dinv[level]
        x = di * b
        for _ in range(SMOOTHING_STEPS - 1):
            x += di * (b - a @ x)
        x += self._p[level] @ self._vcycle(self._p[level].T @ (b - a @ x), level + 1)
        for _ in range(SMOOTHING_STEPS):
            x += di * (b - a @ x)
        return x

    def solve(self, f: np.ndarray, x0: np.ndarray | None = None, rtol: float = 1e-5, maxiter: int = 400) -> tuple[np.ndarray, int]:
        """(u, CG iterations). Held dofs are zero in u whatever f says there."""
        if self.matrix is None:
            raise RuntimeError("Solver.update(young) first")
        a = self.matrix
        b = np.where(self.free, f, 0.0)
        x = np.zeros_like(b) if x0 is None else np.where(self.free, x0, 0.0)
        r = b - a @ x
        nb = np.linalg.norm(b)
        if nb == 0:
            return np.zeros_like(b), 0
        z = self._vcycle(r)
        p = z.copy()
        rz = r @ z
        for k in range(1, maxiter + 1):
            ap = a @ p
            alpha = rz / (p @ ap)
            x += alpha * p
            r -= alpha * ap
            if np.linalg.norm(r) < rtol * nb:
                return x, k
            z = self._vcycle(r)
            rz, rz_old = r @ z, rz
            p = z + (rz / rz_old) * p
        return x, maxiter

    def element_energy(self, u: np.ndarray) -> np.ndarray:
        """u_eᵀ ke u_e per element (unit modulus, times `scale`): the compliance sensitivity's core."""
        ue = u[self.edof]
        return np.einsum("ij,jk,ik->i", ue, self.ke, ue) * self.scale

    def element_stress(self, u: np.ndarray, young: np.ndarray, nu: float) -> np.ndarray:
        """(elements, 3 or 6) centre stress in MPa (Voigt, engineering order as _constitutive)."""
        s = stress_matrix(self.dim, nu) / self.grid.h
        return (u[self.edof] @ s.T) * young[:, None]
