"""SIMP density optimisation on the voxel grid: minimum compliance for a volume fraction.

The chain from the design variables x to the physical density ρ the solver sees:

1. a density filter of radius r (a cone, normalised over the design domain, so the domain's border
   is not thinned): the minimum member size (Bruns, Tortorelli 2001, Bourdin 2001);
2. a Heaviside projection with β raised step by step (1 → β_max) for a crisp solid/void result
   (Wang, Lazarov, Sigmund 2011, threshold η = 0.5);
3. the passive voxels: `keep` solid, `avoid` and everything outside the domain empty;
4. optionally the additive-manufacturing filter (Langelaar 2016, 2017): layer by layer from the bed,
   a voxel's printed density is a smooth minimum of its own density and the smooth maximum of the
   voxels under it (itself and its face neighbours one layer down). A voxel nobody supports is not
   printed, so the optimiser only builds what rests on the layer below within 45°.

Stiffness E = E_min + ρ³ (E − E_min). The update is the method of moving asymptotes (Svanberg 1987,
"The method of moving asymptotes", Int J Numer Meth Eng 24; the 2007 notes' p/q terms) with the one
volume constraint, its dual solved by bisection. The optimality criteria update was tried first: with
the AM filter its sensitivities change sign and it did not converge. Load cases add their
compliances. All sensitivities run back through the chain (adjoint of each step); a finite-difference
test keeps them honest.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from .domain import Design
from .fem import E_MIN, Solver

PENALTY = 3.0
ETA = 0.5
AM_P = 40.0                 # Langelaar's smooth maximum exponent
AM_EPS = 1e-4               # and the smooth minimum's
AM_XI0 = 0.5
MOVE = 0.2


@dataclass
class Settings:
    volume: float                   # target volume fraction of the free voxels (not keep, not avoid)
    radius: float                   # filter radius, voxels
    iterations: int = 80
    beta_max: float = 16.0
    beta_every: int = 15            # β doubles every this many iterations (and when the change stalls)
    overhang: bool = True
    beta_start: float = 1.0


@dataclass
class Result:
    x: np.ndarray                   # design variables
    rho: np.ndarray                 # physical density
    displacements: list[np.ndarray]
    compliance: float
    iterations: int
    seconds: float
    history: list[float]


# --- the chain ------------------------------------------------------------------------------------


def _kernel(radius: float, dim: int) -> np.ndarray:
    r = int(math.ceil(radius)) - 1 if radius == int(radius) else int(math.floor(radius))
    r = max(r, 1)
    g = np.mgrid[tuple(slice(-r, r + 1) for _ in range(dim))]
    return np.maximum(0.0, radius - np.sqrt((g**2).sum(axis=0)))


class Chain:
    """x → ρ and back. Arrays are flat over the grid's elements (C order)."""

    def __init__(self, design: Design, radius: float, overhang: bool):
        self.d = design
        self.shape = design.grid.shape
        self.kernel = _kernel(radius, design.dim)
        self.mask = (design.inside & ~design.avoid).astype(float)
        self.norm = self._conv(self.mask)
        self.norm[self.norm == 0] = 1.0
        self.beta = 1.0
        self.overhang = overhang and design.up_axis is not None
        n_support = 1 + 2 * (design.dim - 1)
        self.q = AM_P + math.log(n_support) / math.log(AM_XI0)

    def _conv(self, v: np.ndarray) -> np.ndarray:
        return ndimage.correlate(v.reshape(self.shape), self.kernel, mode="constant").ravel()

    # filter
    def _filter(self, x):
        return self._conv(x * self.mask) / self.norm

    def _filter_t(self, g):
        return self._conv(g / self.norm) * self.mask

    # projection
    def _project(self, xt):
        b = self.beta
        return (math.tanh(b * ETA) + np.tanh(b * (xt - ETA))) / (math.tanh(b * ETA) + math.tanh(b * (1 - ETA)))

    def _project_d(self, xt):
        b = self.beta
        return b * (1 - np.tanh(b * (xt - ETA)) ** 2) / (math.tanh(b * ETA) + math.tanh(b * (1 - ETA)))

    # the AM filter works on an array whose axis 0 runs up from the bed
    def _to_layers(self, v):
        a = v.reshape(self.shape)
        a = np.moveaxis(a, self.d.up_axis, 0)
        return a[::-1] if self.d.up_sign < 0 else a

    def _from_layers(self, a):
        a = a[::-1] if self.d.up_sign < 0 else a
        return np.moveaxis(a, 0, self.d.up_axis).ravel()

    @staticmethod
    def _shift(a, axis, step):
        out = np.zeros_like(a)
        n = a.shape[axis]
        src = [slice(None)] * a.ndim
        dst = [slice(None)] * a.ndim
        if step > 0:
            src[axis], dst[axis] = slice(0, n - step), slice(step, n)
        else:
            src[axis], dst[axis] = slice(-step, n), slice(0, n + step)
        out[tuple(dst)] = a[tuple(src)]
        return out

    def _supports(self, layer):
        out = [layer]
        for ax in range(layer.ndim):
            out += [self._shift(layer, ax, 1), self._shift(layer, ax, -1)]
        return out

    def _am(self, xb):
        x = self._to_layers(xb)
        xi = np.empty_like(x)
        xi[0] = x[0]
        cache = []
        for j in range(1, len(x)):
            s = self._supports(xi[j - 1])
            sp_ = sum(t**AM_P for t in s)
            sp_ = np.maximum(sp_, 1e-300)
            smax = sp_ ** (1 / self.q)
            diff = x[j] - smax
            root = np.sqrt(diff * diff + AM_EPS)
            xi[j] = 0.5 * (x[j] + smax - root + math.sqrt(AM_EPS))
            dmax = [(AM_P / self.q) * t ** (AM_P - 1) * sp_ ** (1 / self.q - 1) for t in s]
            cache.append((0.5 * (1 - diff / root), 0.5 * (1 + diff / root), dmax))
        return self._from_layers(xi), cache

    def _am_t(self, g, cache):
        g = self._to_layers(g).copy()
        out = np.empty_like(g)
        for j in range(len(g) - 1, 0, -1):
            d_x, d_s, dmax = cache[j - 1]
            out[j] = g[j] * d_x
            mu = g[j] * d_s
            k = 0
            add = mu * dmax[k]
            for ax in range(g.ndim - 1):
                add = add + self._shift(mu * dmax[1 + 2 * ax], ax, -1) + self._shift(mu * dmax[2 + 2 * ax], ax, 1)
            g[j - 1] += add
        out[0] = g[0]
        return self._from_layers(out)

    def forward(self, x):
        xt = self._filter(x)
        xb = self._project(xt)
        xb[self.d.keep] = 1.0
        xb[self.d.avoid] = 0.0
        cache = None
        rho = xb
        if self.overhang:
            rho, cache = self._am(xb)
            rho[self.d.avoid] = 0.0
        return rho, (xt, cache)

    def backward(self, g, state):
        xt, cache = state
        g = g.copy()
        g[self.d.avoid] = 0.0
        if self.overhang:
            g = self._am_t(g, cache)
        g[self.d.keep | self.d.avoid] = 0.0
        g = g * self._project_d(xt)
        return self._filter_t(g)


# --- the optimiser --------------------------------------------------------------------------------


def _symmetrise(x, design: Design):
    if not design.symmetry:
        return x
    a = x.reshape(design.grid.shape).copy()
    for ax in design.symmetry:
        lo, hi = design.spans[ax]
        sl = [slice(None)] * a.ndim
        sl[ax] = slice(lo, hi)
        part = a[tuple(sl)]
        a[tuple(sl)] = 0.5 * (part + np.flip(part, axis=ax))
    return a.ravel()


class MMA:
    """The method of moving asymptotes for min f0(x) s.t. f1(x) <= 0, 0 <= x <= 1, on the variables
    where `active` is set (Svanberg 1987; asymptote rule and p/q terms of Svanberg's 2007 notes)."""

    def __init__(self, move: float = MOVE):
        self.move = move
        self.old1 = self.old2 = None
        self.low = self.upp = None
        self.k = 0

    def step(self, x, df0, f1, df1, active):
        xa, d0, d1 = x[active], df0[active], df1[active]
        self.k += 1
        if self.k <= 2:
            low, upp = xa - 0.5, xa + 0.5
        else:
            o1, o2 = self.old1[active], self.old2[active]
            sign = (xa - o1) * (o1 - o2)
            g = np.where(sign > 0, 1.2, np.where(sign < 0, 0.7, 1.0))
            low = xa - g * (o1 - self.low)
            upp = xa + g * (self.upp - o1)
            low = np.clip(low, xa - 10.0, xa - 0.01)
            upp = np.clip(upp, xa + 0.01, xa + 10.0)
        alpha = np.maximum.reduce([np.zeros_like(xa), low + 0.1 * (xa - low), xa - self.move])
        beta = np.minimum.reduce([np.ones_like(xa), upp - 0.1 * (upp - xa), xa + self.move])
        u2, l2 = (upp - xa) ** 2, (xa - low) ** 2
        raa = 1e-5
        p0 = u2 * (1.001 * np.maximum(d0, 0) + 0.001 * np.maximum(-d0, 0) + raa)
        q0 = l2 * (0.001 * np.maximum(d0, 0) + 1.001 * np.maximum(-d0, 0) + raa)
        p1 = u2 * (1.001 * np.maximum(d1, 0) + 0.001 * np.maximum(-d1, 0) + raa)
        q1 = l2 * (0.001 * np.maximum(d1, 0) + 1.001 * np.maximum(-d1, 0) + raa)
        b = (p1 / (upp - xa) + q1 / (xa - low)).sum() - f1

        def x_of(lam):
            sp, sq = np.sqrt(p0 + lam * p1), np.sqrt(q0 + lam * q1)
            return np.clip((sp * low + sq * upp) / (sp + sq), alpha, beta)

        def g1(xn):
            return (p1 / (upp - xn) + q1 / (xn - low)).sum() - b

        lam_lo, lam_hi = 0.0, 1.0
        if g1(x_of(0.0)) <= 0:
            xn = x_of(0.0)
        else:
            while g1(x_of(lam_hi)) > 0 and lam_hi < 1e12:
                lam_lo, lam_hi = lam_hi, lam_hi * 10
            for _ in range(100):
                mid = 0.5 * (lam_lo + lam_hi)
                if g1(x_of(mid)) > 0:
                    lam_lo = mid
                else:
                    lam_hi = mid
                if lam_hi - lam_lo < 1e-10 * max(1.0, lam_hi):
                    break
            xn = x_of(lam_hi)
        self.old2 = self.old1 if self.old1 is not None else x.copy()
        self.old1 = x.copy()
        self.low, self.upp = low, upp                    # over the active variables (fixed for a run)
        out = x.copy()
        out[active] = xn
        return out


def optimise(design: Design, solver: Solver, young: float, s: Settings, x0: np.ndarray | None = None,
             log=None) -> Result:
    """Minimum summed compliance at the volume fraction s.volume of the free voxels."""
    t0 = time.perf_counter()
    chain = Chain(design, s.radius, s.overhang)
    chain.beta = s.beta_start
    free = design.free
    inside = free                                  # the volume fraction counts the voxels the optimiser decides,
    n_inside = max(int(inside.sum()), 1)           # not the kept ones (a big keep would eat the budget)
    x = np.where(free, s.volume if x0 is None else x0, 0.0)
    x[design.keep] = 1.0
    us = [None] * len(design.forces)
    history = []
    stall = 0
    it = 0
    mma = MMA()
    scale = None
    for it in range(1, s.iterations + 1):
        rho, state = chain.forward(x)
        e = young * (E_MIN + (1 - E_MIN) * rho**PENALTY)
        solver.update(e)
        dc = np.zeros_like(rho)
        c = 0.0
        for k, f in enumerate(design.forces):
            us[k], _ = solver.solve(f, us[k])
            en = solver.element_energy(us[k])
            c += float((e * en).sum())
            dc -= PENALTY * (1 - E_MIN) * young * rho ** (PENALTY - 1) * en
        history.append(c)
        if scale is None:
            scale = 100.0 / max(c, 1e-30)               # the objective near 100 suits MMA's constants
        dc = _symmetrise(chain.backward(dc, state), design) * scale
        vol = float(rho[inside].sum()) / n_inside
        dv = _symmetrise(chain.backward(np.where(inside, 1.0 / n_inside, 0.0), state), design) / s.volume
        xnew = mma.step(x, dc, vol / s.volume - 1.0, dv, free)
        xnew = _symmetrise(xnew, design)
        change = float(np.abs(xnew - x).max())
        x = xnew
        if log is not None and (it % 10 == 0 or it == 1):
            log(f"it {it}: compliance {c:.4g} N·mm, volume {vol:.3f}, change {change:.3f}, β {chain.beta:g}")
        stall = stall + 1 if change < 0.01 else 0
        if (it % s.beta_every == 0 or stall >= 3) and chain.beta < s.beta_max:
            chain.beta = min(2 * chain.beta, s.beta_max)
            stall = 0
        elif stall >= 3 and chain.beta >= s.beta_max:
            break
    rho, _ = chain.forward(x)
    e = young * (E_MIN + (1 - E_MIN) * rho**PENALTY)
    solver.update(e)
    c = 0.0
    for k, f in enumerate(design.forces):
        us[k], _ = solver.solve(f, us[k])
        c += float((e * solver.element_energy(us[k])).sum())
    return Result(x, rho, list(us), c, it, time.perf_counter() - t0, history)


# --- strength --------------------------------------------------------------------------------------


def to_tensor(voigt: np.ndarray, dim: int) -> np.ndarray:
    """(n, 3 or 6) Voigt stress → (n, 3, 3); 2D plane stress has no σz."""
    n = len(voigt)
    t = np.zeros((n, 3, 3))
    if dim == 2:
        t[:, 0, 0], t[:, 1, 1] = voigt[:, 0], voigt[:, 1]
        t[:, 0, 1] = t[:, 1, 0] = voigt[:, 2]
        return t
    for i in range(3):
        t[:, i, i] = voigt[:, i]
    for r, (i, j) in enumerate([(0, 1), (1, 2), (2, 0)], start=3):
        t[:, i, j] = t[:, j, i] = voigt[:, r]
    return t


def safety_estimate(design: Design, solver: Solver, res: Result, young: float, poisson: float, xy: float,
                    z_printed: float, percentile: float) -> tuple[float, int, np.ndarray]:
    """(safety, the worst case's index, the ratio of stress to strength per voxel of that case) from the
    voxel stresses of solid voxels outside the pads: the stress normal to the layers against the Z
    strength as printed, the larger in-plane principal against the X-Y strength (cadlib.fea's
    criterion). Voxel stress is approximate (linear cubes, a staircase): it sizes, cadlib.fea judges."""
    from ..fea import _layer_stresses

    solid = (res.rho > 0.5) & ~design.pad & design.inside & ~design.avoid
    if solid.sum() < 5:
        solid = (res.rho > 0.5) & design.inside
    worst, worst_k, worst_ratio = math.inf, 0, None
    for k, u in enumerate(res.displacements):
        sig = solver.element_stress(u, np.full(design.grid.n_elements, young), poisson)
        ip, nn, _ = _layer_stresses(to_tensor(sig, design.dim), design.up)
        ratio = np.maximum(ip / xy, nn / z_printed)
        q = float(np.percentile(ratio[solid], percentile))
        f = 1.0 / max(q, 1e-12)
        if f < worst:
            worst, worst_k, worst_ratio = f, k, ratio
    return worst, worst_k, worst_ratio


def sag_at_loads(design: Design, res: Result) -> list[list[tuple[float, float]]]:
    """Per case, per load: (the sag at the load's point along its direction in mm, its lever in mm),
    under the case's forces as the design holds them (weighted by load class)."""
    out = []
    for probes, u in zip(design.probes, res.displacements):
        d = design.dim
        case = []
        for nodes, direction, lever in probes:
            disp = np.stack([u[d * nodes + c] for c in range(d)], axis=1).mean(axis=0)
            case.append((float(abs(disp @ direction)), lever))
        out.append(case)
    return out
