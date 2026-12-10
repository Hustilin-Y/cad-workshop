"""FEA of a loaded part on request (`build --fea`): P2 tetrahedra, linear elasticity, stress per layer direction.

The part's STL is meshed into tetrahedra (pytetwild, fTetWild), solved as isotropic linear elasticity
with quadratic tetrahedra (scikit-fem `ElementTetP2`: linear ones lock in bending and understate the
stress by 20-45%) and an algebraic multigrid CG (pyamg, with the rigid-body modes). The held end from
SUPPORT is clamped (two supports: both end faces held only across the beam, the near one along it at
the node nearest its middle, so the beam rests and turns like the estimate's), each load from LOADS is spread
over the nodes around its point, weighted by its class like the beam estimate (force over k_duration).

Region supports (cadlib.regions): a face or a box is clamped in its `fix` directions; a screw bore
is held by stiff springs on its wall, radial and along the screw but free round it, so one screw is
a pivot and a moment needs two (the same model as cadlib.topology).

The stress is projected to the corner nodes and read per layer direction: the stress normal to the
layers (the print's up, from PRINT_DOWN) against the Z strength as printed, the larger principal stress
in the layer plane against the X-Y strength. Single node peaks at a clamp, a load point or an
unfilleted inside corner are singular and grow with the mesh, so the check takes a high percentile
of the nodes outside a band around them, and solves on two mesh sizes to show the spread.

The modulus is the plastic's lower one (across the layers): conservative for stiffness. Everything
needs the optional uv group `fea` (`uv sync --group fea`); without it the check is an INFO. A run
takes minutes on a real part, so the result is cached in out/<name>.fea.json by a hash of the mesh,
the loads, the plastic and the settings.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
import tomllib
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
import trimesh

from .checks import Report, down_vector
from .config import PRINTER_TOML

VERSION = 6                     # bump when the method changes, so old caches are not reused
CLAMP_TOL = 0.3                 # nodes this close to the held end's plane are clamped, mm
CG_MAXITER = 2000                # AMG-preconditioned CG converges in tens to hundreds; past this it is stuck
CG_RTOL = 1e-8


class LoosePieces(ValueError):
    """Some of the part is not connected to anything held: its stiffness is singular, no solve."""


BORE_SPRING = 10.0              # a screw bore's springs, per node: this times E times the mesh's edge


def available() -> bool:
    try:
        import pyamg  # noqa: F401
        import pytetwild  # noqa: F401
        import skfem  # noqa: F401
    except ImportError:
        return False
    return True


def settings(path: Path = PRINTER_TOML) -> dict:
    with open(path, "rb") as f:
        data = tomllib.load(f).get("fea", {})
    return {"edge_fac": [float(x) for x in data.get("edge_fac", [0.07, 0.05])],
            "percentile": float(data.get("percentile", 99.5)),
            "spread_warn": float(data.get("spread_warn", 0.15)),
            "envelope": float(data.get("envelope", 1e-3))}


# --- the solver ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Field:
    points: np.ndarray          # (n, 3) corner nodes
    stress: np.ndarray          # (n, 3, 3) MPa, projected to the nodes
    displacement: np.ndarray    # (n, 3) mm


def tet_mesh(mesh: trimesh.Trimesh, edge: float, envelope: float = 1e-3) -> tuple[np.ndarray, np.ndarray]:
    """(points (n, 3), tets (m, 4)) filling the surface mesh, edges about `edge` mm long, the surface
    followed within `envelope` of the part's diagonal (fTetWild's epsilon)."""
    import contextlib
    import tempfile

    import pytetwild

    with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):   # fTetWild leaves a file in the cwd
        v, t = pytetwild.tetrahedralize(np.asarray(mesh.vertices, float), np.asarray(mesh.faces, np.int32),
                                        edge_length_abs=edge, epsilon=envelope, quiet=True)
    return np.asarray(v, float), np.asarray(t, np.int64)


def _rigid_modes(locs: np.ndarray, comp: np.ndarray) -> np.ndarray:
    """(N, 6) translations and rotations of every dof: the near-null space AMG needs for elasticity."""
    b = np.zeros((len(comp), 6))
    x, y, z = locs
    for c in range(3):
        b[comp == c, c] = 1.0
    # rotation about x: (0, -z, y), about y: (z, 0, -x), about z: (-y, x, 0)
    b[comp == 1, 3], b[comp == 2, 3] = -z[comp == 1], y[comp == 2]
    b[comp == 0, 4], b[comp == 2, 4] = z[comp == 0], -x[comp == 2]
    b[comp == 0, 5], b[comp == 1, 5] = -y[comp == 0], x[comp == 1]
    return b


def _components(m) -> np.ndarray:
    """The displacement component (0, 1, 2) of every dof of a P2 vector basis on the tet mesh m."""
    from skfem import Basis, ElementTetP2, ElementVector

    ib = Basis(m, ElementVector(ElementTetP2()))
    return _comp_of(ib)


def _comp_of(ib) -> np.ndarray:
    comp = np.full(ib.N, -1, int)
    for c in range(3):
        comp[ib.nodal_dofs[c]] = c
        comp[ib.edge_dofs[c]] = c
    if (comp < 0).any():
        raise RuntimeError("FEA: some degrees of freedom have no displacement component")
    return comp


def analyse(points: np.ndarray, tets: np.ndarray, loads, support, young: float, poisson: float,
            *, load_radius: float) -> Field:
    """Solves the part held by `support` under `loads` (cadlib.loads Load/Support, forces as given)."""
    return analyse_cases(points, tets, [loads], support, young, poisson, load_radius=load_radius)[0]


def analyse_cases(points: np.ndarray, tets: np.ndarray, cases, support, young: float, poisson: float,
                  *, load_radius: float) -> list[Field]:
    """One Field per load case (a list of loads each), on one assembled matrix and one multigrid."""
    from skfem import Basis, ElementTetP2, ElementVector, MeshTet, asm
    from skfem.models.elasticity import lame_parameters, linear_elasticity

    m = MeshTet(np.ascontiguousarray(points.T, float), np.ascontiguousarray(tets.T, np.int64))
    ib = Basis(m, ElementVector(ElementTetP2()))
    lam, mu = lame_parameters(young, poisson)
    k = asm(linear_elasticity(lam, mu), ib)

    locs = ib.doflocs                                         # (3, N), each dof's place
    comp = _comp_of(ib)
    if not support.is_beam:
        clamped = region_dofs(locs.T, comp, support.regions)
        springs = bore_springs(ib, support.regions, young, _mean_edge(points, tets))
        k = k + springs
        held = np.union1d(clamped, np.flatnonzero(springs.diagonal()))
    else:
        clamped = _beam_clamp(support, locs, comp)
        held = clamped
    _check_held(points, tets, ib, held)

    def rhs(loads) -> np.ndarray:
        f = np.zeros(ib.N)
        for load in loads:
            dist = _to_load(locs.T, load)
            near = np.flatnonzero(dist < load_radius)
            if len(near) < 3:
                near = np.argsort(dist)[:30]
            for c in range(3):
                pick = near[comp[near] == c]
                f[pick] += load.force_n * load.dir[c] / len(pick)
        return f

    return _solve_cases(m, ib, k, locs, comp, clamped, cases, rhs, lam, mu)


def _to_load(points: np.ndarray, load) -> np.ndarray:
    """Each point's distance to the load: its point, or the nearest point of its contact zone."""
    zone = getattr(load, "zone", None)
    if zone is None:
        return np.linalg.norm(points - load.at, axis=1)
    from scipy.spatial import cKDTree

    return cKDTree(zone).query(points)[0]


def _grow(r) -> float:
    return max(CLAMP_TOL, 0.02 * getattr(r, "d", 0.0))          # a faceted bore lies a little off its circle


def region_dofs(points: np.ndarray, comp: np.ndarray, regions) -> np.ndarray:
    """The dofs held by face and box supports (cadlib.regions): every node in a region, in its `fix`
    directions. Screw bores are not clamped (bore_springs). A region that holds nothing is an error (it
    missed the part); a lone bore with nothing else is refused, as by cadlib.topology."""
    from .regions import Hole

    bounds = (points.min(axis=0), points.max(axis=0))
    held = np.zeros(len(comp), bool)
    for r in regions:
        inside = r.contains(points, bounds, _grow(r))
        if not inside.any():
            raise ValueError(f"SUPPORT {r.describe()} holds no point of the part: it misses it")
        if not isinstance(r, Hole):
            held |= inside & np.isin(comp, r.fix)
    if not held.any() and sum(isinstance(r, Hole) for r in regions) < 2:
        raise ValueError("SUPPORT: one screw alone lets the part turn round it; add a second screw or a "
                         "face or box the part rests on")
    return np.flatnonzero(held)


def _mean_edge(points: np.ndarray, tets: np.ndarray) -> float:
    return float(np.linalg.norm(points[tets[:, 0]] - points[tets[:, 1]], axis=1).mean())


def bore_springs(ib, regions, young: float, edge: float):
    """Stiff springs on every node of a screw bore's wall (cadlib.regions.hole), radial and along the
    screw but free round it, so one screw is a pivot and a moment needs two, as on the real part and
    in cadlib.topology. Stiffness: BORE_SPRING times E times the mesh's edge per node and direction."""
    import scipy.sparse as sp

    from .regions import Hole

    holes = [r for r in regions if isinstance(r, Hole)]
    n = ib.N
    if not holes:
        return sp.csr_matrix((n, n))
    triples = np.vstack([np.column_stack([ib.nodal_dofs[c] for c in range(3)]),
                         np.column_stack([ib.edge_dofs[c].ravel() for c in range(3)])])
    pts = ib.doflocs[:, triples[:, 0]].T
    bounds = (pts.min(axis=0), pts.max(axis=0))
    k = BORE_SPRING * young * edge
    rows, cols, vals = [], [], []
    for r in holes:
        a = np.asarray(r.axis, float)
        for i in np.flatnonzero(r.contains(pts, bounds, _grow(r))):
            v = pts[i] - np.asarray(r.centre)
            radial = v - (v @ a) * a
            dirs = [a]
            if np.linalg.norm(radial) > 1e-9:
                dirs.append(radial / np.linalg.norm(radial))
            for d in dirs:
                for ci in range(3):
                    for cj in range(3):
                        if d[ci] * d[cj] != 0.0:
                            rows.append(triples[i, ci])
                            cols.append(triples[i, cj])
                            vals.append(k * d[ci] * d[cj])
    return sp.csr_matrix((vals, (rows, cols)), shape=(n, n))


def _check_held(points: np.ndarray, tets: np.ndarray, ib, held: np.ndarray) -> None:
    """Raises LoosePieces when a connected piece of the mesh has no held degree of freedom (a loose
    lattice island, a part cut in two): its stiffness matrix is singular and CG would never converge."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(points)
    a = np.repeat(tets, 4, axis=1).ravel()
    b = np.tile(tets, (1, 4)).ravel()
    count, label = connected_components(coo_matrix((np.ones(len(a)), (a, b)), shape=(n, n)), directed=False)
    if count == 1:
        return
    vertex = np.full(ib.N, -1)
    for c in range(3):
        vertex[ib.nodal_dofs[c]] = np.arange(n)
    held_v = vertex[held]
    held_pieces = set(label[held_v[held_v >= 0]].tolist())
    loose = [i for i in range(count) if i not in held_pieces]
    if not loose:
        return
    p = points[tets]
    vol = np.abs(np.einsum("ij,ij->i", np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), p[:, 3] - p[:, 0])) / 6
    piece = label[tets[:, 0]]
    sizes = ", ".join(f"{vol[piece == i].sum() / 1000:.2f}" for i in loose)
    raise LoosePieces(f"{len(loose)} piece(s) of {sizes} cm³ not connected to the support")


def _beam_clamp(support, locs: np.ndarray, comp: np.ndarray) -> np.ndarray:
    a = support.axis
    s = a @ locs
    s0, s1 = float(s.min()), float(s.max())
    near = s < s0 + CLAMP_TOL
    if len(support.sides) == 1:
        clamped = np.flatnonzero(near)
    else:                                                     # both ends rest: held across, free to turn
        cross = (np.abs(a) < 0.5)[comp]
        ends = near | (s > s1 - CLAMP_TOL)
        held = ends & cross
        face = np.flatnonzero(near)
        middle = locs[:, face].mean(axis=1)
        pin = face[np.argmin(np.linalg.norm(locs[:, face].T - middle, axis=1))]
        along = np.flatnonzero(np.all(np.isclose(locs.T, locs[:, pin]), axis=1) & ~cross)
        clamped = np.union1d(np.flatnonzero(held), along)
    return clamped


def _solve_cases(m, ib, k, locs, comp, clamped, cases, rhs, lam, mu) -> list[Field]:
    from pyamg import smoothed_aggregation_solver
    from skfem import ElementTetP1, solve, solver_iter_pcg
    from skfem.helpers import eye, sym_grad, trace

    free = np.setdiff1d(np.arange(ib.N), clamped)
    kk = k[free][:, free].tocsr()
    ml = smoothed_aggregation_solver(kk, B=_rigid_modes(locs, comp)[free])
    pb = ib.with_element(ElementTetP1())
    out = []
    for loads in cases:
        u = np.zeros(ib.N)
        b = rhs(loads)[free]
        u[free] = solve(kk, b, solver=solver_iter_pcg(M=ml.aspreconditioner(), rtol=CG_RTOL, maxiter=CG_MAXITER))
        if np.linalg.norm(kk @ u[free] - b) > 1e3 * CG_RTOL * max(np.linalg.norm(b), 1e-30):
            raise RuntimeError(f"FEA: the solver did not converge in {CG_MAXITER} iterations")
        strain = sym_grad(ib.interpolate(u))
        sig = 2 * mu * strain + lam * eye(trace(strain), 3)
        stress = np.empty((m.nvertices, 3, 3))
        for i in range(3):
            for j in range(i, 3):
                stress[:, i, j] = stress[:, j, i] = pb.project(sig[i, j])
        disp = np.column_stack([u[ib.nodal_dofs[c]] for c in range(3)])
        out.append(Field(m.p.T.copy(), stress, disp))
    return out


# --- the check -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Result:
    in_plane: float             # percentile of the largest principal |σ| in the layer plane, MPa
    normal: float               # percentile of |σ| normal to the layers, MPa
    von_mises: float            # percentile von Mises, MPa
    deflection: float           # largest displacement, mm
    tets: int
    edge: float                 # tet edge of the checked (fine) mesh, mm
    spread: float               # the governing stress, fine against coarse mesh, as a share
    seconds: float
    case: str | None = None     # the worst load case (LOADS "case"), None without cases


def _layer_stresses(stress: np.ndarray, up: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    helper = np.array([1.0, 0.0, 0.0]) if abs(up[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(up, helper)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(up, e1)
    normal = np.einsum("i,nij,j->n", up, stress, up)
    a = np.einsum("i,nij,j->n", e1, stress, e1)
    b = np.einsum("i,nij,j->n", e2, stress, e2)
    c = np.einsum("i,nij,j->n", e1, stress, e2)
    r = np.hypot((a - b) / 2, c)
    in_plane = np.maximum(np.abs((a + b) / 2 + r), np.abs((a + b) / 2 - r))
    s = stress
    vm = np.sqrt(0.5 * ((s[:, 0, 0] - s[:, 1, 1]) ** 2 + (s[:, 1, 1] - s[:, 2, 2]) ** 2
                        + (s[:, 2, 2] - s[:, 0, 0]) ** 2)
                 + 3 * (s[:, 0, 1] ** 2 + s[:, 1, 2] ** 2 + s[:, 2, 0] ** 2))
    return in_plane, np.abs(normal), vm


def _kept(points: np.ndarray, loads, support, band: float, radius: float, exclude) -> np.ndarray:
    """Nodes the check reads: outside the clamp band, the load patches and the excluded spots."""
    if not support.is_beam:
        bounds = (points.min(axis=0), points.max(axis=0))
        keep = np.ones(len(points), bool)
        for r in support.regions:
            keep &= ~r.contains(points, bounds, band)
    else:
        a = support.axis
        s = points @ a
        s0, s1 = float(s.min()), float(s.max())
        keep = s > s0 + band
        if len(support.sides) == 2:
            keep &= s < s1 - band
    for load in loads:
        keep &= _to_load(points, load) > radius
    for spot, r in exclude:
        keep &= np.linalg.norm(points - np.asarray(spot, float), axis=1) > r
    return keep


def _key(mesh, weighted, support, young, poisson, up, cfg, exclude, layer, *, strengths=None) -> str:
    """The cache key. `strengths` (along, across the layers as printed) pick the check's worst case."""
    h = hashlib.sha256()
    h.update(np.ascontiguousarray(np.round(mesh.vertices, 6)).tobytes())
    h.update(np.ascontiguousarray(mesh.faces).tobytes())
    h.update(json.dumps({
        "v": VERSION, "loads": [[l.force_n, *map(float, l.at), *map(float, l.dir)]
                                + ([] if getattr(l, "zone", None) is None else np.round(l.zone, 4).ravel().tolist())
                                for l in weighted],
        "cases": [l.case for l in weighted], "support": list(support.sides) + [repr(r) for r in support.regions], "E": young, "nu": poisson, "up": [float(x) for x in up], "cfg": cfg,
        "exclude": [[*map(float, p), float(r)] for p, r in exclude], "layer": layer,
        "strengths": None if strengths is None else [float(x) for x in strengths],
    }, sort_keys=True).encode())
    return h.hexdigest()


def check_fea(report: Report, declared, mesh: trimesh.Trimesh, material: str, print_down=None, *,
              cache: Path | None, layer: float = 0.2, exclude=(), shell_factor: float = 1.0,
              path: Path = PRINTER_TOML) -> Result | None:
    """Adds "FEA" (and "FEA mesh" when the two meshes disagree) and returns the result (as solved,
    for a solid part). `shell_factor`: how much the printed shell raises the stress over a solid
    part, from the beam estimate's shell model (a tet mesh fine enough for a 1 mm shell would take
    50-100 times the tets); the check multiplies the stresses by it."""
    from .loads import cases_of, duration_factor, held_band, plastic, safety_target

    if declared is None:
        return None
    if not available():
        report.add("FEA", "info", "not run: the optional FEA packages are missing, "
                                  "install them with uv sync --group fea")
        return None
    loads, support = declared
    material = material.upper()
    pl = plastic(material, path)
    moduli = [] if pl is None else [e for e in (pl.young_xy, pl.young_z) if e is not None]
    if pl is None or not moduli:
        report.add("FEA", "warn", f"not run: {material} has no young_*_mpa (or no strengths) in printer.toml")
        return None
    young, poisson = min(moduli), pl.poisson if pl.poisson is not None else 0.35
    weighted = [replace(l, force_n=l.force_n / duration_factor(l, material, path)) for l in loads]
    up = -down_vector(print_down) if print_down is not None else np.array([0.0, 0.0, 1.0])
    cfg = settings(path)
    diag = float(np.linalg.norm(mesh.extents))
    edges = [fac * diag for fac in cfg["edge_fac"]]
    exclude = [(tuple(p), float(r)) for p, r in exclude]
    key = _key(mesh, weighted, support, young, poisson, up, cfg, exclude, layer, strengths=(pl.xy, pl.z_printed))

    result, cached = None, False
    if cache is not None and cache.is_file():
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data.get("key") == key:
                result, cached = Result(**data["result"]), True
        except (ValueError, TypeError, KeyError):
            result = None
    if result is None:
        t0 = time.perf_counter()
        groups = cases_of(weighted)
        runs = []                                         # per mesh size: {case: run}
        for edge in edges:
            pts, tets = tet_mesh(mesh, edge, cfg["envelope"])
            try:
                fields = analyse_cases(pts, tets, [g for _, g in groups], support, young, poisson,
                                       load_radius=max(2.0, 0.5 * edge))
            except LoosePieces as e:
                report.add("FEA", "fail", f"not solved: {e}; a loose piece cannot carry load (join it or drop it)")
                return None
            band = max(held_band(layer), 1.5 * edge)
            per = {}
            for (name, group), field in zip(groups, fields):
                keep = _kept(field.points, group, support, band, max(3.0, 1.5 * edge), exclude)
                if keep.sum() < 10:
                    keep = np.ones(len(field.points), bool)
                ip, nn, vm = _layer_stresses(field.stress, up)
                q = cfg["percentile"]
                per[name] = (float(np.percentile(ip[keep], q)), float(np.percentile(nn[keep], q)),
                             float(np.percentile(vm[keep], q)),
                             float(np.linalg.norm(field.displacement, axis=1).max()), len(tets), edge)
            runs.append(per)

        def safety(run):
            return min(pl.xy / max(run[0], 1e-12), pl.z_printed / max(run[1], 1e-12))

        worst = min(runs[-1], key=lambda name: safety(runs[-1][name]))
        fine, coarse = runs[-1][worst], runs[0][worst]
        gov = 0 if pl.xy / max(fine[0], 1e-12) <= pl.z_printed / max(fine[1], 1e-12) else 1
        spread = abs(fine[gov] - coarse[gov]) / max(fine[gov], 1e-12) if len(runs) > 1 else 0.0
        result = Result(*fine[:4], fine[4], round(fine[5], 3), spread, time.perf_counter() - t0,
                        worst if len(groups) > 1 else None)
        if cache is not None:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"key": key, "result": asdict(result)}, indent=1), encoding="utf-8")

    # the shell factor comes from the beam estimate's worst case; with load cases the FEA's worst case
    # may be another one, which the factor then fits only roughly
    in_plane, normal = result.in_plane * shell_factor, result.normal * shell_factor
    f_xy = pl.xy / max(in_plane, 1e-12)
    f_z = pl.z_printed / max(normal, 1e-12)
    factor = min(f_xy, f_z)
    target = safety_target(path)
    level = "fail" if factor < 1 else "warn" if factor < target else "ok"
    q = f"p{cfg['percentile']:g}"
    lasting = "" if all(l.cls == "short" for l in loads) else ", loads weighted by class"
    if shell_factor > 1.0 + 1e-6:
        lasting += f", ×{shell_factor:.2f} for the printed shell"
    named = f'case "{result.case}", the worst: ' if result.case is not None else ""
    report.add("FEA", level,
               f"{named}{q} {in_plane:.1f} MPa in the layer plane (×{f_xy:.1f} of {pl.xy:g}), "
               f"{normal:.1f} MPa across the layers (×{f_z:.1f} of {pl.z_printed:.0f}): safety "
               f"×{factor:.1f} (target ×{target:g}){lasting}; sag {result.deflection:.2f} mm; "
               f"{result.tets} tets, 2 meshes within {100 * result.spread:.0f}%"
               + (" (cached)" if cached else f", {result.seconds:.0f} s"))
    if result.spread > cfg["spread_warn"]:
        report.add("FEA mesh", "warn", f"the two mesh sizes disagree by {100 * result.spread:.0f}%: "
                                       "the peak is not converged, a fillet at the sharp corner helps")
    return result


# --- the stress field (roadmap 7b): what a lattice is graded by ----------------------------------

FIELD_NEIGHBOURS = 8            # nodes a sample is averaged over (inverse distance)


@dataclass(frozen=True)
class StressField:
    """The solved stress of a part at its tet nodes, read per layer direction (see the module doc)."""

    points: np.ndarray          # (n, 3)
    in_plane: np.ndarray        # the larger principal |σ| in the layer plane, MPa
    normal: np.ndarray          # |σ| normal to the layers, MPa
    von_mises: np.ndarray
    direction: np.ndarray       # (n, 3) unit: that principal stress's direction (sign free)

    def sample(self, pts) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(in_plane, normal, direction (k, 3)) at points (k, 3): inverse-distance weights of the
        nearest nodes; directions are lined up with the nearest one first (d and -d are one)."""
        from scipy.spatial import cKDTree

        pts = np.atleast_2d(np.asarray(pts, float))
        tree = getattr(self, "_tree", None)
        if tree is None:
            tree = cKDTree(self.points)
            object.__setattr__(self, "_tree", tree)
        k = min(FIELD_NEIGHBOURS, len(self.points))
        dist, idx = tree.query(pts, k=k)
        dist, idx = dist.reshape(len(pts), k), idx.reshape(len(pts), k)
        w = 1.0 / np.maximum(dist, 1e-6) ** 2
        w /= w.sum(axis=1, keepdims=True)
        d = self.direction[idx]                                  # (k_pts, k, 3)
        sign = np.sign(np.einsum("pkc,pc->pk", d, d[:, 0, :]))
        sign[sign == 0] = 1.0
        mean = np.einsum("pk,pkc->pc", w * sign, d)
        mean /= np.maximum(np.linalg.norm(mean, axis=1, keepdims=True), 1e-12)
        return (w * self.in_plane[idx]).sum(axis=1), (w * self.normal[idx]).sum(axis=1), mean


def _principal_in_plane(stress: np.ndarray, up: np.ndarray) -> np.ndarray:
    """(n, 3) unit direction of the larger-magnitude principal stress in the layer plane."""
    helper = np.array([1.0, 0.0, 0.0]) if abs(up[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(up, helper)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(up, e1)
    a = np.einsum("i,nij,j->n", e1, stress, e1)
    b = np.einsum("i,nij,j->n", e2, stress, e2)
    c = np.einsum("i,nij,j->n", e1, stress, e2)
    theta = 0.5 * np.arctan2(2 * c, a - b)                       # the principal with the larger value
    r = np.hypot((a - b) / 2, c)
    larger_is_max = np.abs((a + b) / 2 + r) >= np.abs((a + b) / 2 - r)
    theta = np.where(larger_is_max, theta, theta + np.pi / 2)
    return np.cos(theta)[:, None] * e1 + np.sin(theta)[:, None] * e2


def envelope(fields: list[Field], up: np.ndarray) -> StressField:
    """The stress field over load cases solved on one mesh: per node the largest in-plane stress of
    any case with that case's direction, the largest normal stress and von Mises."""
    per = [(_layer_stresses(f.stress, up), _principal_in_plane(f.stress, up)) for f in fields]
    in_planes = np.array([ls[0] for ls, _ in per])
    pick = np.argmax(in_planes, axis=0)
    nodes = np.arange(len(pick))
    return StressField(fields[0].points, in_planes[pick, nodes],
                       np.array([ls[1] for ls, _ in per]).max(axis=0),
                       np.array([ls[2] for ls, _ in per]).max(axis=0),
                       np.array([d for _, d in per])[pick, nodes])


def stress_field(mesh: trimesh.Trimesh, declared, material: str, print_down=None, *,
                 cache_dir: Path | None, path: Path = PRINTER_TOML) -> StressField:
    """The FEA stress of `mesh` under its LOADS and SUPPORT (weighted by load class like the check;
    with load cases the envelope: per node the largest stress of any case and that case's direction),
    solved once on the fine mesh of [fea] and cached as out-of-repo .npz by the check's key.
    RuntimeError without the `fea` group or the plastic's modulus."""
    from .loads import cases_of, duration_factor, plastic

    if not available():
        raise RuntimeError("a stress field needs the optional FEA packages: uv sync --group fea")
    loads, support = declared
    material = material.upper()
    pl = plastic(material, path)
    moduli = [] if pl is None else [e for e in (pl.young_xy, pl.young_z) if e is not None]
    if pl is None or not moduli:
        raise RuntimeError(f"a stress field needs young_*_mpa of {material} in printer.toml")
    young, poisson = min(moduli), pl.poisson if pl.poisson is not None else 0.35
    weighted = [replace(l, force_n=l.force_n / duration_factor(l, material, path)) for l in loads]
    up = -down_vector(print_down) if print_down is not None else np.array([0.0, 0.0, 1.0])
    cfg = settings(path)
    key = _key(mesh, weighted, support, young, poisson, up, cfg, [], "field")
    file = None if cache_dir is None else Path(cache_dir) / f"{key}.npz"
    if file is not None and file.is_file():
        with np.load(file) as data:                    # closed at once: Windows keeps an open file locked
            return StressField(data["points"], data["in_plane"], data["normal"], data["von_mises"],
                               data["direction"])
    edge = cfg["edge_fac"][-1] * float(np.linalg.norm(mesh.extents))
    pts, tets = tet_mesh(mesh, edge, cfg["envelope"])
    fields = analyse_cases(pts, tets, [g for _, g in cases_of(weighted)], support, young, poisson,
                           load_radius=max(2.0, 0.5 * edge))
    out = envelope(fields, up)
    if file is not None:
        file.parent.mkdir(parents=True, exist_ok=True)
        np.savez(file, points=out.points, in_plane=out.in_plane, normal=out.normal, von_mises=out.von_mises,
                 direction=out.direction)
    return out
