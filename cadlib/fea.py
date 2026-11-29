"""FEA of a loaded part on request (`build --fea`): P2 tetrahedra, linear elasticity, stress per layer direction.

The part's STL is meshed into tetrahedra (pytetwild, fTetWild), solved as isotropic linear elasticity
with quadratic tetrahedra (scikit-fem `ElementTetP2`: linear ones lock in bending and understate the
stress by 20-45%) and an algebraic multigrid CG (pyamg, with the rigid-body modes). The held end from
SUPPORT is clamped (two supports: both end faces held only across the beam, the near one along it at
the node nearest its middle, so the beam rests and turns like the estimate's), each load from LOADS is spread
over the nodes around its point, weighted by its class like the beam estimate (force over k_duration).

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

VERSION = 2                     # bump when the method changes, so old caches are not reused
CLAMP_TOL = 0.3                 # nodes this close to the held end's plane are clamped, mm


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
    from pyamg import smoothed_aggregation_solver
    from skfem import Basis, ElementTetP1, ElementTetP2, ElementVector, MeshTet, asm, condense, solve, solver_iter_pcg
    from skfem.helpers import eye, sym_grad, trace
    from skfem.models.elasticity import lame_parameters, linear_elasticity

    m = MeshTet(np.ascontiguousarray(points.T, float), np.ascontiguousarray(tets.T, np.int64))
    ib = Basis(m, ElementVector(ElementTetP2()))
    lam, mu = lame_parameters(young, poisson)
    k = asm(linear_elasticity(lam, mu), ib)

    locs = ib.doflocs                                         # (3, N), each dof's place
    comp = _comp_of(ib)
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

    f = np.zeros(ib.N)
    for load in loads:
        dist = np.linalg.norm(locs.T - load.at, axis=1)
        near = np.flatnonzero(dist < load_radius)
        if len(near) < 3:
            near = np.argsort(dist)[:30]
        for c in range(3):
            pick = near[comp[near] == c]
            f[pick] += load.force_n * load.dir[c] / len(pick)

    kk, ff, _, free = condense(k, f, D=clamped)
    ml = smoothed_aggregation_solver(kk.tocsr(), B=_rigid_modes(locs, comp)[free])
    u = np.zeros(ib.N)
    u[free] = solve(kk, ff, solver=solver_iter_pcg(M=ml.aspreconditioner(), rtol=1e-8))

    pb = ib.with_element(ElementTetP1())
    strain = sym_grad(ib.interpolate(u))
    sig = 2 * mu * strain + lam * eye(trace(strain), 3)
    stress = np.empty((m.nvertices, 3, 3))
    for i in range(3):
        for j in range(i, 3):
            stress[:, i, j] = stress[:, j, i] = pb.project(sig[i, j])
    disp = np.column_stack([u[ib.nodal_dofs[c]] for c in range(3)])
    return Field(m.p.T.copy(), stress, disp)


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
    a = support.axis
    s = points @ a
    s0, s1 = float(s.min()), float(s.max())
    keep = s > s0 + band
    if len(support.sides) == 2:
        keep &= s < s1 - band
    for load in loads:
        keep &= np.linalg.norm(points - load.at, axis=1) > radius
    for spot, r in exclude:
        keep &= np.linalg.norm(points - np.asarray(spot, float), axis=1) > r
    return keep


def _key(mesh, weighted, support, young, poisson, up, cfg, exclude, layer) -> str:
    h = hashlib.sha256()
    h.update(np.ascontiguousarray(np.round(mesh.vertices, 6)).tobytes())
    h.update(np.ascontiguousarray(mesh.faces).tobytes())
    h.update(json.dumps({
        "v": VERSION, "loads": [[l.force_n, *map(float, l.at), *map(float, l.dir)] for l in weighted],
        "support": list(support.sides), "E": young, "nu": poisson, "up": [float(x) for x in up], "cfg": cfg,
        "exclude": [[*map(float, p), float(r)] for p, r in exclude], "layer": layer,
    }, sort_keys=True).encode())
    return h.hexdigest()


def check_fea(report: Report, declared, mesh: trimesh.Trimesh, material: str, print_down=None, *,
              cache: Path | None, layer: float = 0.2, exclude=(), shell_factor: float = 1.0,
              path: Path = PRINTER_TOML) -> Result | None:
    """Adds "FEA" (and "FEA mesh" when the two meshes disagree) and returns the result (as solved,
    for a solid part). `shell_factor`: how much the printed shell raises the stress over a solid
    part, from the beam estimate's shell model (a tet mesh fine enough for a 1 mm shell would take
    50-100 times the tets); the check multiplies the stresses by it."""
    from .loads import duration_factor, held_band, plastic, safety_target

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
    key = _key(mesh, weighted, support, young, poisson, up, cfg, exclude, layer)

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
        runs = []
        for edge in edges:
            pts, tets = tet_mesh(mesh, edge, cfg["envelope"])
            field = analyse(pts, tets, weighted, support, young, poisson, load_radius=max(2.0, 0.5 * edge))
            band = max(held_band(layer), 1.5 * edge)
            keep = _kept(field.points, weighted, support, band, max(3.0, 1.5 * edge), exclude)
            if keep.sum() < 10:
                keep = np.ones(len(field.points), bool)
            ip, nn, vm = _layer_stresses(field.stress, up)
            q = cfg["percentile"]
            runs.append((float(np.percentile(ip[keep], q)), float(np.percentile(nn[keep], q)),
                         float(np.percentile(vm[keep], q)),
                         float(np.linalg.norm(field.displacement, axis=1).max()), len(tets), edge))
        fine, coarse = runs[-1], runs[0]
        gov = 0 if pl.xy / max(fine[0], 1e-12) <= pl.z_printed / max(fine[1], 1e-12) else 1
        spread = abs(fine[gov] - coarse[gov]) / max(fine[gov], 1e-12) if len(runs) > 1 else 0.0
        result = Result(*fine[:4], fine[4], round(fine[5], 3), spread, time.perf_counter() - t0)
        if cache is not None:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"key": key, "result": asdict(result)}, indent=1), encoding="utf-8")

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
    report.add("FEA", level,
               f"{q} {in_plane:.1f} MPa in the layer plane (×{f_xy:.1f} of {pl.xy:g}), "
               f"{normal:.1f} MPa across the layers (×{f_z:.1f} of {pl.z_printed:.0f}): safety "
               f"×{factor:.1f} (target ×{target:g}){lasting}; sag {result.deflection:.2f} mm; "
               f"{result.tets} tets, 2 meshes within {100 * result.spread:.0f}%"
               + (" (cached)" if cached else f", {result.seconds:.0f} s"))
    if result.spread > cfg["spread_warn"]:
        report.add("FEA mesh", "warn", f"the two mesh sizes disagree by {100 * result.spread:.0f}%: "
                                       "the peak is not converged, a fillet at the sharp corner helps")
    return result
