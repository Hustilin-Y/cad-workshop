"""Load-driven shape for any part (roadmap phase 7c): topology optimisation on a voxel grid.

    from cadlib import topology as tp
    from cadlib.regions import hole

    LOADS = [{"kg": 3, "at": (90, 0, 60), "dir": "-z", "class": "held"}]
    SUPPORT = [hole((0, -20, 40), axis="x", d=5.5), hole((0, 20, 40), axis="x", d=5.5)]

    def build(p):
        domain = Pos(...) * Box(100, 60, 70)           # any solid: a free block or the part's own outline
        screws = [Pos(...) * Rot(0, 90, 0) * f.clearance_hole("M5", 12, p) for ...]
        return tp.optimize(domain, p, LOADS, SUPPORT, keep=[...], avoid=screws, print_down=PRINT_DOWN)

The optimiser decides where material goes inside the domain so the part is as stiff as possible for
its volume, and sizes that volume so the voxel stress estimate sits at the safety factor of
printer.toml ([loads] safety_factor) under LOADS (weighted by their class like every check) for the
plastic (`material`, else the profile's). `keep` solids are always material (seats, mating faces),
`avoid` solids never (holes, clearances: cut again exactly from the result). With `overhang` (the
default) every surface faces down at 45° or steeper on the PRINT_DOWN side, so it prints without
supports. `planar=True` optimises a slab's X-Y section and returns a B-rep with STEP; otherwise a
smooth mesh (no STEP). The verdict on strength is `build --fea` (quadratic tets on the result).

Runs: the first build of a new set of inputs runs a preliminary optimisation (about a minute or two,
coarse voxels). `build --topo` runs the full one (minutes). Every result is frozen in
`topology.npz` next to the model, keyed by a hash of all inputs, so later builds take seconds and the
workshop server never optimises (set CAD_TOPOLOGY=frozen there: a missing result is then an error).
"""

from __future__ import annotations

import hashlib
import inspect
import io
import json
import math
import os
import time
import tomllib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from ..config import PRINTER_TOML
from ..regions import box, face, hole  # noqa: F401  (re-exported for models)

VERSION = 2                 # bump when a change alters results, so frozen ones are recomputed
MODE = "auto"               # "auto": frozen, else preliminary; "full": frozen full, else run it (build --topo)
FROZEN_FILE = "topology.npz"
KEEP_ENTRIES = 4


def settings(path: Path = PRINTER_TOML) -> dict:
    with open(path, "rb") as f:
        t = tomllib.load(f).get("topology", {})
    return {
        "max_voxels": int(t.get("max_voxels", 25000)),
        "max_voxels_preliminary": int(t.get("max_voxels_preliminary", 6000)),
        "max_pixels": int(t.get("max_pixels", 40000)),
        "max_pixels_preliminary": int(t.get("max_pixels_preliminary", 10000)),
        "iterations": int(t.get("iterations", 200)),
        "iterations_preliminary": int(t.get("iterations_preliminary", 80)),
        "beta_every": int(t.get("beta_every", 30)),
        "beta_every_preliminary": int(t.get("beta_every_preliminary", 15)),
        "percentile": float(t.get("percentile", 99.0)),
        "tolerance": float(t.get("tolerance", 0.15)),
        "rounds": int(t.get("rounds", 4)),
    }


def _note(message: str, level: str = "info") -> None:
    from ..style.log import note

    note("topology", message, level)


def _mesh_bytes(obj) -> bytes:
    from .domain import to_manifold

    m = to_manifold(obj).to_mesh()
    return np.round(np.asarray(m.vert_properties, float), 4).tobytes() + np.asarray(m.tri_verts).tobytes()


def _key(parts: dict, domain, keep, avoid) -> str:
    h = hashlib.sha256()
    h.update(json.dumps(parts, sort_keys=True, default=str).encode())
    for obj in [domain, *keep, *avoid]:
        h.update(_mesh_bytes(obj))
    return h.hexdigest()[:24]


def _load_frozen(path: Path) -> dict:
    if not path.is_file():
        return {}
    with np.load(path, allow_pickle=False) as data:
        meta = json.loads(str(data["meta"]))
        return {k: (v, data[f"rho_{k}"].astype(float)) for k, v in meta.items()}


def _save_frozen(path: Path, entries: dict) -> None:
    keep = sorted(entries.items(), key=lambda kv: kv[1][0].get("saved", 0))[-KEEP_ENTRIES:]
    arrays = {f"rho_{k}": rho.astype(np.float16) for k, (_, rho) in keep}
    meta = json.dumps({k: m for k, (m, _) in keep})
    buf = io.BytesIO()
    np.savez_compressed(buf, meta=np.array(meta), **arrays)
    path.write_bytes(buf.getvalue())


def _caller_dir() -> Path | None:
    for frame in inspect.stack()[2:]:
        f = frame.frame.f_globals.get("__file__")
        if f and Path(f).resolve().parent != Path(__file__).resolve().parent:
            return Path(f).resolve().parent
    return None


def _voxel(lo, hi, dim: int, budget: int) -> float:
    ext = np.maximum(np.asarray(hi) - np.asarray(lo), 1e-6)
    return float((np.prod(ext) / budget) ** (1 / dim))


def optimize(domain, p, loads, support, *, keep=(), avoid=(), print_down=None, material: str | None = None,
             planar: bool = False, symmetry: str = "", overhang: bool = True, volume: float | None = None,
             member_mm: float | None = None, frozen: Path | None | bool = None, path: Path = PRINTER_TOML):
    """The load-driven body inside `domain` (see the module docstring). `loads`, `support`: as LOADS
    and SUPPORT. `volume`: a fixed volume fraction instead of sizing by strength. `member_mm`: the
    thinnest member (default twice p.min_wall_mm, at least 1.5 voxels). `frozen`: the file results are
    kept in (default topology.npz beside the calling model), False for none."""
    from ..loads import duration_factor, loads_of, plastic, safety_target
    from . import surface
    from .domain import build_design, to_manifold
    from .fem import Solver
    from .simp import Settings, optimise, safety_estimate

    keep, avoid = list(keep), list(avoid)
    cfg = settings(path)
    declared = loads_of(SimpleNamespace(LOADS=loads, SUPPORT=support))
    lds, sup = declared
    material = (material or p.material).upper()
    pl = plastic(material, path)
    if pl is None:
        raise ValueError(f"topology: {material} has no strengths in printer.toml")
    moduli = [e for e in (pl.young_xy, pl.young_z) if e is not None]
    if not moduli:
        raise ValueError(f"topology: {material} has no young_*_mpa in printer.toml")
    young, nu = min(moduli), pl.poisson if pl.poisson is not None else 0.35
    weighted = [replace(l, force_n=l.force_n / duration_factor(l, material, path)) for l in lds]
    target = safety_target(path)
    member = member_mm if member_mm is not None else 2 * p.min_wall_mm

    bb = np.asarray(to_manifold(domain).bounding_box(), float)
    dim = 2 if planar else 3
    lo, hi = bb[:dim], bb[3:3 + dim]
    fixed_parts = {
        "v": VERSION, "planar": planar, "symmetry": symmetry, "overhang": overhang, "volume": volume,
        "member": member, "print_down": print_down, "material": material, "E": young, "nu": nu,
        "xy": pl.xy, "z": pl.z_printed, "target": target, "min_wall": p.min_wall_mm,
        "loads": [[l.force_n, *map(float, l.at), *map(float, l.dir), l.case] for l in weighted],
        "support": list(sup.sides) + [repr(r) for r in sup.regions], "cfg": cfg,
    }
    key = _key(fixed_parts, domain, keep, avoid)
    if frozen is None:
        folder = _caller_dir()
        frozen = folder / FROZEN_FILE if folder is not None else False
    entries = _load_frozen(frozen) if frozen else {}
    mode = os.environ.get("CAD_TOPOLOGY", MODE)
    hit = entries.get(key)
    want_full = mode == "full"

    if hit is not None and (hit[0]["quality"] == "full" or not want_full):
        meta, rho = hit
        h = meta["h"]
        design = build_design(domain, keep, avoid, weighted, sup, h, print_down=print_down, planar=planar,
                              symmetry=symmetry)
        if rho.shape != (design.grid.n_elements,):
            raise RuntimeError("topology: the frozen result does not fit the grid: delete topology.npz")
        _report(meta, target, cached=True, frozen=frozen)
    else:
        if mode == "frozen":
            raise RuntimeError("topology: no frozen result for these inputs (CAD_TOPOLOGY=frozen): "
                               "run build (or build --topo) on the PC and copy topology.npz")
        quality = "full" if want_full else "preliminary"
        def verify(d, r):
            return _fea_safety(_body(d, r, domain, keep, avoid, planar)[0], declared, material, print_down, p)

        meta, rho, design = _run(domain, keep, avoid, weighted, sup, p, cfg, quality, lo, hi, dim, planar,
                                 print_down, symmetry, overhang, volume, member, young, nu, pl, target,
                                 Solver, Settings, optimise, safety_estimate, build_design, verify)
        rho = rho.astype(np.float16).astype(float)               # as frozen: the same body now and later
        if frozen:
            meta["saved"] = time.time()
            entries[key] = (meta, rho)
            _save_frozen(frozen, entries)
        _report(meta, target, cached=False, frozen=frozen)

    body, notes = _body(design, rho, domain, keep, avoid, planar)
    for n in notes:
        _note(n)
    return body


def _body(design, rho, domain, keep, avoid, planar: bool):
    """(the printable body, notes) from a density: a B-rep in planar mode, else a mesh."""
    from build123d import Shape

    from . import surface

    if planar:
        if not all(isinstance(o, Shape) for o in [domain, *keep, *avoid]):
            raise ValueError("planar mode builds a B-rep: give the domain, keep and avoid as build123d shapes")
        loops, notes = surface.outline_2d(design, rho)
        return surface.solid_2d(design, loops, domain, keep, avoid), notes
    return surface.mesh_3d(design, rho, domain, keep, avoid)


def _fea_safety(body, declared, material: str, print_down, p) -> float | None:
    """The P2 FEA safety of a result (cadlib.fea, no cache), None without the fea group."""
    from .. import fea
    from ..checks import Report
    from ..mesh import to_mesh

    if not fea.available():
        return None
    r = Report()
    res = fea.check_fea(r, declared, to_mesh(body), material, print_down, cache=None, layer=p.layer_mm)
    if res is None:
        return None
    line = next((c.message for c in r.checks if c.name == "FEA"), "")
    return float(line.split("safety ×")[1].split(" ")[0]) if "safety ×" in line else None


def _run(domain, keep, avoid, weighted, sup, p, cfg, quality, lo, hi, dim, planar, print_down, symmetry,
         overhang, volume, member, young, nu, pl, target, Solver, Settings, optimise, safety_estimate,
         build_design, verify=None):
    """Sizes the volume on the preliminary grid; a full run then repeats the size on the fine grid and
    corrects it once if the voxel estimate misses; with the fea group (`verify`) the result is then
    checked by P2 FEA and, if that misses the target, the volume is corrected once more by the FEA's
    safety. Returns (meta, rho, design)."""
    t0 = time.perf_counter()
    prelim_budget = cfg["max_pixels_preliminary" if planar else "max_voxels_preliminary"]
    full_budget = cfg["max_pixels" if planar else "max_voxels"]
    h_pre = _voxel(lo, hi, dim, prelim_budget)

    def setup(h):
        d = build_design(domain, keep, avoid, weighted, sup, h, print_down=print_down, planar=planar,
                         symmetry=symmetry)
        return d, Solver(d.grid, nu, d.fixed, thickness=d.thickness, springs=d.springs)

    def settings_for(d, vf, iters, every, beta_start=1.0):
        return Settings(volume=vf, radius=max(1.5, member / d.grid.h), iterations=iters, beta_every=every,
                        overhang=overhang, beta_start=beta_start)

    def estimate(d, s_, res):
        f, k, _ = safety_estimate(d, s_, res, young, nu, pl.xy, pl.z_printed, cfg["percentile"])
        return f, k

    iters_pre, every_pre = cfg["iterations_preliminary"], cfg["beta_every_preliminary"]
    done = [0]

    def run(d, s_, vf, iters, every, beta_start=1.0, x0=None):
        r = optimise(d, s_, young, settings_for(d, vf, iters, every, beta_start), x0=x0)
        done[0] += r.iterations
        f, k = estimate(d, s_, r)
        return r, f, k

    design, solver = setup(h_pre)
    fea_note = None
    sized = volume is None
    vf = volume if volume is not None else 0.3
    res, safety, case = run(design, solver, vf, iters_pre, every_pre)
    history = [(vf, safety)]                       # (volume fraction, safety) on the preliminary grid
    runs = [(vf, safety, case, res)]
    rounds = 1
    while sized and abs(safety / target - 1) > cfg["tolerance"] and rounds < cfg["rounds"]:
        nvf = _next_volume(history, target)
        if abs(nvf - vf) < 1e-3:
            break
        vf = nvf
        res, safety, case = run(design, solver, vf, iters_pre, every_pre)   # from scratch: a warm start at
        history.append((vf, safety))                                         # a much smaller volume broke up
        runs.append((vf, safety, case, res))
        rounds += 1
    vf, safety, case, res = _best(runs, target, cfg["tolerance"])
    h = h_pre
    if quality == "full":
        h = _voxel(lo, hi, dim, full_budget)
        design, solver = setup(h)
        res, safety, case = run(design, solver, vf, cfg["iterations"], cfg["beta_every"])
        runs = [(vf, safety, case, res)]
        if sized and abs(safety / target - 1) > cfg["tolerance"]:
            vf = _next_volume([(vf, safety)], target)
            res, safety, case = run(design, solver, vf, cfg["iterations"], cfg["beta_every"])
            runs.append((vf, safety, case, res))
            rounds += 1
        vf, safety, case, res = _best(runs, target, cfg["tolerance"])
        if sized and verify is not None:
            checked = verify(design, res.rho)
            if checked is not None:
                fea_runs = [(vf, checked, case, res, safety)]
                if abs(checked / target - 1) > cfg["tolerance"]:
                    vf2 = _next_volume([(vf, checked)], target)
                    r2, s2, k2 = run(design, solver, vf2, cfg["iterations"], cfg["beta_every"])
                    c2 = verify(design, r2.rho)
                    if c2 is not None:
                        fea_runs.append((vf2, c2, k2, r2, s2))
                        rounds += 1
                vf, fea_safety, case, res, safety = _best(fea_runs, target, cfg["tolerance"])
                fea_note = fea_safety
    total_iters = done[0]
    inside = design.inside & ~design.avoid
    meta = {
        "quality": quality, "h": h, "voxels": int(design.grid.n_elements), "dim": dim,
        "volume": float(res.rho[inside].mean()), "target_volume": vf, "safety": safety,
        "case": design.cases[case], "cases": len(design.cases), "iterations": total_iters,
        "seconds": time.perf_counter() - t0, "sized": sized, "rounds": rounds,
        "history": [[round(v, 4), round(f, 3)] for v, f in history],
        "fea_safety": fea_note,
        "limit": "max" if sized and safety < target * (1 - cfg["tolerance"]) and vf >= VF_MAX - 1e-6 else
                 "min" if sized and safety > target * (1 + cfg["tolerance"]) and vf <= VF_MIN + 1e-6 else "",
    }
    return meta, res.rho, design


VF_MIN, VF_MAX = 0.04, 0.85


def _best(runs, target: float, tolerance: float):
    """The lightest run that reaches the target (within the tolerance), else the safest one."""
    ok = [r for r in runs if r[1] >= target * (1 - tolerance)]
    return min(ok, key=lambda r: r[0]) if ok else max(runs, key=lambda r: r[1])


def _next_volume(history, target: float) -> float:
    """The next volume fraction: a power law stress ∝ volume^-a through the two nearest runs on either
    side of the target (a = 1.3 from one run), kept inside the bracket the runs so far give (a safe
    volume above, an unsafe one below) and VF_MIN..VF_MAX."""
    safe = [v for v, f in history if f >= target]
    unsafe = [v for v, f in history if f < target]
    lo = max(unsafe, default=VF_MIN)
    hi = min(safe, default=VF_MAX)
    v2, s2 = history[-1]
    a = 1.3
    if safe and unsafe:
        (v1, s1), (v2, s2) = (next(p for p in history if p[0] == lo), next(p for p in history if p[0] == hi))
        if abs(math.log(v2 / v1)) > 1e-6 and s1 > 0 and s2 > 0:
            a = min(max(math.log(s2 / s1) / math.log(v2 / v1), 0.5), 3.0)
    guess = v2 * (target / max(s2, 1e-9)) ** (1 / a)
    if safe and unsafe and not lo < guess < hi:
        guess = math.sqrt(lo * hi)
    return float(min(max(guess, VF_MIN, lo if unsafe else VF_MIN), VF_MAX, hi if safe else VF_MAX))


def _report(meta: dict, target: float, *, cached: bool, frozen) -> None:
    where = f"frozen in {Path(frozen).name}" if frozen else "not frozen"
    how = "from the frozen result" if cached else f"computed in {meta['seconds'] / 60:.1f} min, {where}"
    kind = "pixels" if meta["dim"] == 2 else "voxels"
    _note(f"{meta['quality']} result: {meta['voxels'] / 1000:.1f}k {kind} of {meta['h']:.2f} mm, "
          f"{meta['iterations']} iterations, material {100 * meta['volume']:.0f}% of the domain; {how}")
    case = f' (case "{meta["case"]}", the worst of {meta["cases"]})' if meta.get("case") else ""
    level = "info"
    msg = (f"voxel estimate of the safety ×{meta['safety']:.1f}{case}, target ×{target:g}; it only sizes the "
           "volume, build --fea gives the verdict. Strengths are data-sheet values, k_z_asprinted "
           "UNVERIFIED until the bend coupon prints")
    if meta.get("limit") == "max":
        level = "warn"
        msg += f". The domain cannot reach ×{target:g} even at {100 * VF_MAX:.0f}% material: enlarge it or take a stronger plastic"
    elif meta.get("limit") == "min":
        msg += f". Even {100 * VF_MIN:.0f}% material is stronger than needed: the load is light for this domain"
    _note(msg, level)
    if meta.get("fea_safety") is not None:
        _note(f"--topo checked the result by P2 FEA: safety ×{meta['fea_safety']:.1f} (the volume was sized to it)")
    if meta["quality"] == "preliminary":
        _note("preliminary (coarse) result: build --topo runs the full one (minutes) and freezes it")
