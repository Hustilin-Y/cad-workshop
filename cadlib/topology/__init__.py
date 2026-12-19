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
import sys
import time
import tomllib
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from ..config import PRINTER_TOML
from ..regions import box, face, hole  # noqa: F401  (re-exported for models)

VERSION = 3                 # bump when a change alters results, so frozen ones are recomputed
MODE = "auto"               # "auto": frozen, else preliminary; "full": frozen full, else run it (build --topo)
CONTACT_WALLS = 2.5          # a contact zone (pad, face, eye ring): this many min walls thick
ZONE_STEP_MM = 2.0           # a contact zone's force is spread over points this far apart
FROZEN_FILE = "topology.npz"
KEEP_ENTRIES = 4


def styled(style: str, domain, p, loads, support, **kw):
    """`optimize` with a dialect's skin (roadmap 7d): the optimiser lays the material out and sizes it,
    the skin draws it in the dialect ("plain": the optimised outline as is). Same keywords as optimize."""
    from .skins import skin_for

    return optimize(domain, p, loads, support, _skin=skin_for(style), **kw)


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
        "sag_share": float(t.get("sag_share", 0.01)),
    }


_T0 = [None]


def _stage(message: str) -> None:
    """A progress line on stderr while a result is computed (minutes): which stage, how long so far.
    Silent for a frozen result."""
    if _T0[0] is None:
        return
    t = time.perf_counter() - _T0[0]
    print(f"topology [{int(t // 60):3d}:{int(t % 60):02d}] {message}", file=sys.stderr, flush=True)


def _note(message: str, level: str = "info") -> None:
    from ..style.log import note

    note("topology", message, level)


def _mesh_bytes(obj) -> bytes:
    """What the key hashes of one solid, the same on every machine (the PC freezes, the server and CI
    read). A CAD solid by its B-rep (volume, area, centre of mass, face and edge counts), never a mesh:
    Windows and Linux tessellate a curved solid to other vertices and join a cylinder's vertices into
    other triangles. A mesh (Manifold, trimesh) by its vertices, rounded and sorted."""
    from . import domain

    props = _shape_props(obj)
    if props is not None:
        return (np.round(np.asarray(props, float), 3) + 0.0).tobytes()  # + 0.0: no -0.0
    v = np.round(np.asarray(domain.to_manifold(obj).to_mesh().vert_properties, float)[:, :3], 4) + 0.0
    return v[np.lexsort(v.T[::-1])].tobytes()  # + 0.0: no -0.0


def _shape_props(obj) -> list[float] | None:
    """A build123d shape's exact properties, or None for a mesh."""
    try:
        from build123d import CenterOf, Shape
    except ImportError:  # pragma: no cover
        return None
    if not isinstance(obj, Shape):
        return None
    c = obj.center(CenterOf.MASS)
    return [obj.volume, obj.area, c.X, c.Y, c.Z, len(obj.faces()), len(obj.edges())]


def _legacy_mesh_bytes(obj) -> bytes:
    from .domain import to_manifold

    m = to_manifold(obj).to_mesh()
    return np.round(np.asarray(m.vert_properties, float), 4).tobytes() + np.asarray(m.tri_verts).tobytes()


def _hash(parts: dict, objs, mesh_bytes) -> str:
    h = hashlib.sha256()
    h.update(json.dumps(parts, sort_keys=True, default=str).encode())
    for obj in objs:
        h.update(mesh_bytes(obj))
    return h.hexdigest()[:24]


def _key(parts: dict, domain, keep, avoid) -> str:
    return _hash(parts, [domain, *keep, *avoid], _mesh_bytes)


def _legacy_key(parts: dict, domain, keep, avoid) -> str:
    """The key before 2026-12-10 (it hashed the triangles too): results frozen under it are still read."""
    return _hash(parts, [domain, *keep, *avoid], _legacy_mesh_bytes)


def _lookup(entries: dict, path, parts: dict, domain, keep, avoid):
    """The frozen (meta, rho) for these inputs, or None. A result found under the old key moves to the new
    one, so the file can be committed and read on any machine."""
    key = _key(parts, domain, keep, avoid)
    if key in entries:
        return entries[key]
    if not entries:
        return None
    old = _legacy_key(parts, domain, keep, avoid)
    if old not in entries:
        return None
    entries[key] = entries.pop(old)
    if path:
        _save_frozen(path, entries)
    return entries[key]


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
             member_mm: float | None = None, max_sag: float | bool | None = None, frozen: Path | None | bool = None,
             plane: str = "xy", path: Path = PRINTER_TOML, _skin=None, _plane_tag: str = "xy"):
    """The load-driven body inside `domain` (see the module docstring). `loads`, `support`: as LOADS
    and SUPPORT. `volume`: a fixed volume fraction instead of sizing by strength. `member_mm`: the
    thinnest member (default twice p.min_wall_mm, at least 1.5 voxels). `max_sag`: the most a load's
    point may sag under the load as it acts (not weighted by class), in mm; None: [topology] sag_share
    of the load's lever (its distance to the nearest support); False: no stiffness limit, strength only.
    `frozen`: the file results are kept in (default topology.npz beside the calling model), False for
    none. `plane`: in planar mode, the plane the elevation lies in ("xy", "yz" or "xz"; the slab's
    thickness runs along the third axis)."""
    if planar and plane != "xy":
        from . import frame

        down = print_down
        if down is not None:
            down = frame.side_to(down, plane) if isinstance(down, str) else frame.vec_to(down, plane)
        if frozen is None:
            folder = _caller_dir()
            frozen = folder / FROZEN_FILE if folder is not None else False
        body = optimize(frame.shape_to(domain, plane), p, frame.loads_to(loads, plane),
                        frame.support_to(support, plane), keep=[frame.shape_to(k, plane) for k in keep],
                        avoid=[frame.shape_to(a, plane) for a in avoid], print_down=down, material=material,
                        planar=True, symmetry=frame.axes_to(symmetry, plane), overhang=overhang, volume=volume,
                        member_mm=member_mm, max_sag=max_sag, frozen=frozen, path=path, _skin=_skin,
                        _plane_tag=plane)
        return frame.shape_from(body, plane)
    from ..loads import cases_of, duration_factor, loads_of, plastic, safety_target
    from . import surface
    from .domain import build_design, to_manifold
    from .fem import Solver
    from .simp import Settings, optimise, safety_estimate, sag_at_loads

    keep, avoid = list(keep), list(avoid)
    cfg = settings(path)
    declared = loads_of(SimpleNamespace(LOADS=loads, SUPPORT=support))
    lds, sup = declared
    if any(l.contact for l in lds):
        lds, zones, holes = _contacts(lds, domain, p)
        keep, avoid = keep + zones, avoid + holes
        declared = (lds, sup)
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
    k_case = [max(duration_factor(l, material, path) for l in g) for _, g in cases_of(lds)]
    stiff_on = max_sag is not False and (max_sag is not None or cfg["sag_share"] > 0)

    def limit(lever: float) -> float:
        return float(max_sag) if max_sag not in (None, False) else cfg["sag_share"] * lever

    def stiffness(d, res):
        """(the worst actual sag over its limit, its case, sag mm, limit mm), None when off."""
        if not stiff_on:
            return None
        worst = None
        for ci, case in enumerate(sag_at_loads(d, res)):
            for sag_w, lever in case:
                sag, lim = sag_w * k_case[ci], limit(lever)
                if worst is None or sag / lim > worst[0]:
                    worst = (sag / lim, ci, sag, lim)
        return worst

    member = member_mm if member_mm is not None else 2 * p.min_wall_mm
    if _skin is not None and hasattr(_skin, "member_mm"):
        member = max(member, _skin.member_mm(p))              # a lattice needs members a few cells wide

    def ctx(d, r):
        from .skins import TopoResult

        return TopoResult(d, r, domain, keep, avoid, planar, p, young, nu, pl, target, weighted, sup, _skin)

    bb = np.asarray(to_manifold(domain).bounding_box(), float)
    dim = 2 if planar else 3
    lo, hi = bb[:dim], bb[3:3 + dim]
    fixed_parts = {
        "v": VERSION, "planar": planar, "symmetry": symmetry, "overhang": overhang, "volume": volume,
        "member": member, "print_down": print_down, "material": material, "E": young, "nu": nu,
        "xy": pl.xy, "z": pl.z_printed, "target": target, "min_wall": p.min_wall_mm,
        "loads": [[l.force_n, *map(float, l.at), *map(float, l.dir), l.case]
                  + (list(l.contact) if l.contact else []) for l in weighted],
        "support": list(sup.sides) + [repr(r) for r in sup.regions], "cfg": cfg, "max_sag": max_sag,
    }
    if _plane_tag != "xy":
        fixed_parts["plane"] = _plane_tag
    if _skin is not None and getattr(_skin, "name", "plain") != "plain":
        fixed_parts["skin"] = _skin.name                       # --topo sizes the volume by the skinned body's FEA
    if _skin is not None and getattr(_skin, "target_factor", 1.0) != 1.0:
        fixed_parts["skin_factor"] = _skin.target_factor          # a lattice skin asks for a stronger envelope
        target = target * _skin.target_factor
    key = _key(fixed_parts, domain, keep, avoid)
    if frozen is None:
        folder = _caller_dir()
        frozen = folder / FROZEN_FILE if folder is not None else False
    entries = _load_frozen(frozen) if frozen else {}
    mode = os.environ.get("CAD_TOPOLOGY", MODE)
    hit = _lookup(entries, frozen, fixed_parts, domain, keep, avoid)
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
        _T0[0] = time.perf_counter()
        _stage(f"{quality} run, skin {getattr(_skin, 'name', 'plain')}, frozen key {key}")

        def verify(d, r):
            """(the FEA's margin as a safety: strength or sag, whichever is shorter, strength, sag mm)."""
            _stage("drawing the body for the FEA check")
            body = _body(d, r, domain, keep, avoid, planar, ctx(d, r))[0]
            _stage("P2 FEA check")
            got = _fea_safety(body, declared, material, print_down, p)
            if got is None:
                _stage("no FEA result, no correction")
                return None
            safety, deflection = got
            _stage(f"FEA: safety ×{safety:.2f}, sag {deflection * max(k_case):.2f} mm")
            sag = deflection * max(k_case)                    # the FEA solves the class-weighted loads
            if not stiff_on:
                return safety, safety, sag
            lim = limit(max(lever for case in d.probes for _, _, lever in case))
            return min(safety, target * lim / max(sag, 1e-12)), safety, sag

        meta, rho, design = _run(domain, keep, avoid, weighted, sup, p, cfg, quality, lo, hi, dim, planar,
                                 print_down, symmetry, overhang, volume, member, young, nu, pl, target,
                                 Solver, Settings, optimise, safety_estimate, build_design, verify, stiffness)
        rho = rho.astype(np.float16).astype(float)               # as frozen: the same body now and later
        if frozen:
            meta["saved"] = time.time()
            entries[key] = (meta, rho)
            _save_frozen(frozen, entries)
        _report(meta, target, cached=False, frozen=frozen)

    if _T0[0] is not None:
        _stage("drawing the final body")
    body, notes = _body(design, rho, domain, keep, avoid, planar, ctx(design, rho))
    if _T0[0] is not None:
        _stage("done")
        _T0[0] = None
    for n in notes:
        _note(n)
    return body


def _contacts(lds, domain, p):
    """(loads, zones, holes) for the loads that act through a contact zone (LOADS "contact"). Each zone
    is kept solid, CONTACT_WALLS min walls thick, and the load is spread over it (Load.zone), so it
    acts where the owner put it and has no point-load peak:
    - "pad" (a board resting on the part): a strip `length` mm long centred on `at`, square to the load
      and to the thin axis, across the whole thickness, reaching from `at` into the part along the load;
    - "face" (a push on an end face or a screw seat): a `size` mm square patch centred on `at`, the same way;
    - "eye" (a pin or a hook): a ring round `at` with a hole of the pin's Ø plus the hole clearance, its
      axis the thin axis; the pin bears on the ring's loaded half.
    The thin axis is the domain's thinnest axis square to the load (planar: the slab's thickness)."""
    from build123d import Axis, Box, Cylinder, Pos

    bb = domain.bounding_box()
    lo, hi = np.array(tuple(bb.min)), np.array(tuple(bb.max))
    t = CONTACT_WALLS * p.min_wall_mm
    out, zones, holes = [], [], []
    for ld in lds:
        if not ld.contact:
            out.append(ld)
            continue
        kind, extent = ld.contact
        d = np.asarray(ld.dir, float)
        square = [a for a in range(3) if abs(d[a]) < 0.5] or [int(np.argmin(np.abs(d)))]
        thin = min(square, key=lambda a: hi[a] - lo[a])
        e_t = np.eye(3)[thin]
        u = np.cross(d, e_t)
        u /= np.linalg.norm(u)
        depth = float(hi[thin] - lo[thin])
        mid = (lo[thin] + hi[thin]) / 2
        if kind == "pad":
            across = np.linspace(lo[thin] + t / 2, hi[thin] - t / 2, max(2, int(depth // ZONE_STEP_MM)))
        elif kind == "face":
            across = ld.at[thin] + np.linspace(-extent / 2, extent / 2, max(2, int(extent // ZONE_STEP_MM)))
        else:
            across = np.linspace(lo[thin] + t / 2, hi[thin] - t / 2, max(2, int(depth // ZONE_STEP_MM)))
        if kind == "eye":
            hole_r = (extent + p.hole_clearance_mm) / 2
            centre = ld.at.copy()
            centre[thin] = mid
            turn = {0: Axis.Y, 1: Axis.X, 2: None}[thin]

            def cyl(r, centre=centre, turn=turn):
                c = Cylinder(r, depth)
                return Pos(*centre) * (c.rotate(turn, 90) if turn is not None else c)

            zones.append(cyl(hole_r + t) & domain)
            holes.append(cyl(hole_r))
            rim = hole_r + t / 2
            line = [centre + rim * (np.cos(a) * d + np.sin(a) * u) for a in np.radians(np.linspace(-60, 60, 7))]
        else:
            n = max(2, int(round(extent / ZONE_STEP_MM)) + 1)
            line = [ld.at + u * s for s in np.linspace(-extent / 2, extent / 2, n)]
            size = np.abs(u) * extent + np.abs(d) * t + e_t * (depth if kind == "pad" else min(extent, depth))
            centre = ld.at + d * t / 2
            centre[thin] = mid if kind == "pad" else ld.at[thin]
            zones.append(Pos(*centre) * Box(*np.maximum(size, 1e-3)) & domain)
        zone = []
        for q in line:
            for c in across:
                r = np.array(q, float)
                r[thin] = c
                zone.append(r)
        out.append(replace(ld, zone=np.array(zone)))
    return out, zones, holes


def _body(design, rho, domain, keep, avoid, planar: bool, result=None):
    """(the printable body, notes) from a density: a B-rep in planar mode, else a mesh; with a skin
    (`result.skin`, cadlib.topology.skins) the skin draws it."""
    from build123d import Shape

    from . import surface

    if result is not None and result.skin is not None:
        return result.skin(result)
    if planar:
        if not all(isinstance(o, Shape) for o in [domain, *keep, *avoid]):
            raise ValueError("planar mode builds a B-rep: give the domain, keep and avoid as build123d shapes")
        loops, notes = surface.outline_2d(design, rho)
        return surface.solid_2d(design, loops, domain, keep, avoid), notes
    return surface.mesh_3d(design, rho, domain, keep, avoid)


def _fea_safety(body, declared, material: str, print_down, p) -> tuple[float, float] | None:
    """(the P2 FEA safety, the largest displacement in mm under the class-weighted loads) of a result
    (cadlib.fea, no cache), None without the fea group; safety 0 when a piece (the loaded tip, say) has
    come loose from the support: too light a volume for this layout."""
    from .. import fea
    from ..checks import Report
    from ..mesh import to_mesh

    if not fea.available():
        return None
    r = Report()
    res = fea.check_fea(r, declared, to_mesh(body), material, print_down, cache=None, layer=p.layer_mm)
    line = next((c.message for c in r.checks if c.name == "FEA"), "")
    if "not connected to the support" in line:
        _stage(f"FEA: {line}")
        return 0.0, float("inf")                              # a loose piece carries nothing: unsafe
    if res is None or "safety ×" not in line:
        _stage(f"FEA gave no safety: {line}")
        return None
    return float(line.split("safety ×")[1].split(" ")[0]), float(res.deflection)


def _run(domain, keep, avoid, weighted, sup, p, cfg, quality, lo, hi, dim, planar, print_down, symmetry,
         overhang, volume, member, young, nu, pl, target, Solver, Settings, optimise, safety_estimate,
         build_design, verify=None, stiffness=None):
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
        """The margin as a safety: the strength's, or the sag's limit over the sag times the target,
        whichever is shorter (so the sizing meets both), and the case that sets it."""
        f, k, _ = safety_estimate(d, s_, res, young, nu, pl.xy, pl.z_printed, cfg["percentile"])
        st = stiffness(d, res) if stiffness is not None else None
        if st is None or f <= target / st[0]:
            return f, k
        return target / st[0], st[1]

    iters_pre, every_pre = cfg["iterations_preliminary"], cfg["beta_every_preliminary"]
    done = [0]

    def run(d, s_, vf, iters, every, beta_start=1.0, x0=None):
        _stage(f"optimising: {d.grid.n_elements} elements of {d.grid.h:.2f} mm, volume {vf:.3f}, "
               f"up to {iters} iterations")
        r = optimise(d, s_, young, settings_for(d, vf, iters, every, beta_start), x0=x0)
        done[0] += r.iterations
        f, k = estimate(d, s_, r)
        _stage(f"optimised in {r.iterations} iterations: estimated safety ×{f:.2f} (target ×{target:g})")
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
    # the lightest volume the preliminary grid found unsafe: the fine grid reads safer (thinner members
    # resolved), but a volume where the coarse layout fell apart is no place for the corrections to go
    floor = max((v for v, f in history if f < target), default=None)
    h = h_pre
    if quality == "full":
        h = _voxel(lo, hi, dim, full_budget)
        design, solver = setup(h)
        res, safety, case = run(design, solver, vf, cfg["iterations"], cfg["beta_every"])
        runs = [(vf, safety, case, res)]
        if sized and abs(safety / target - 1) > cfg["tolerance"]:
            vf = _next_volume([(vf, safety)], target, floor=floor)
            res, safety, case = run(design, solver, vf, cfg["iterations"], cfg["beta_every"])
            runs.append((vf, safety, case, res))
            rounds += 1
        vf, safety, case, res = _best(runs, target, cfg["tolerance"])
        if sized and verify is not None:
            checked = verify(design, res.rho)
            if checked is not None:
                fea_runs = [(vf, checked[0], case, res, safety, checked)]
                if abs(checked[0] / target - 1) > cfg["tolerance"]:
                    unsafe = [v for v, f, *_ in runs if f < target] + ([floor] if floor is not None else [])
                    vf2 = _next_volume([(vf, checked[0])], target, floor=max(unsafe, default=None))
                    r2, s2, k2 = run(design, solver, vf2, cfg["iterations"], cfg["beta_every"])
                    c2 = verify(design, r2.rho)
                    if c2 is not None:
                        fea_runs.append((vf2, c2[0], k2, r2, s2, c2))
                        rounds += 1
                vf, _, case, res, safety, fea_note = _best(fea_runs, target, cfg["tolerance"])
    total_iters = done[0]
    inside = design.inside & ~design.avoid
    strength, _, _ = safety_estimate(design, solver, res, young, nu, pl.xy, pl.z_printed, cfg["percentile"])
    st = stiffness(design, res) if stiffness is not None else None
    meta = {
        "quality": quality, "h": h, "voxels": int(design.grid.n_elements), "dim": dim,
        "volume": float(res.rho[inside].mean()), "target_volume": vf, "safety": safety,
        "case": design.cases[case], "cases": len(design.cases), "iterations": total_iters,
        "seconds": time.perf_counter() - t0, "sized": sized, "rounds": rounds,
        "history": [[round(v, 4), round(f, 3)] for v, f in history],
        "fea_safety": None if fea_note is None else fea_note[1],
        "fea_sag": None if fea_note is None else fea_note[2],
        "strength": strength,
        "sag": None if st is None else st[2], "sag_limit": None if st is None else st[3],
        "limit": "max" if sized and safety < target * (1 - cfg["tolerance"]) and vf >= VF_MAX - 1e-6 else
                 "min" if sized and safety > target * (1 + cfg["tolerance"]) and vf <= VF_MIN + 1e-6 else "",
    }
    return meta, res.rho, design


VF_MIN, VF_MAX = 0.04, 0.85


def _best(runs, target: float, tolerance: float):
    """The lightest run that reaches the target (within the tolerance), else the safest one."""
    ok = [r for r in runs if r[1] >= target * (1 - tolerance)]
    return min(ok, key=lambda r: r[0]) if ok else max(runs, key=lambda r: r[1])


def _next_volume(history, target: float, floor: float | None = None) -> float:
    """The next volume fraction: a power law stress ∝ volume^-a through the two nearest runs on either
    side of the target (a = 1.3 from one run), kept inside the bracket the runs so far give (a safe
    volume above, an unsafe one below) and VF_MIN..VF_MAX. `floor`: a volume known unsafe from
    elsewhere (the preliminary grid); a lighter guess goes halfway (geometrically) to it instead."""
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
    if floor is not None and guess <= floor < v2:
        guess = math.sqrt(floor * v2)
    return float(min(max(guess, VF_MIN, lo if unsafe else VF_MIN), VF_MAX, hi if safe else VF_MAX))


def _report(meta: dict, target: float, *, cached: bool, frozen) -> None:
    where = f"frozen in {Path(frozen).name}" if frozen else "not frozen"
    how = "from the frozen result" if cached else f"computed in {meta['seconds'] / 60:.1f} min, {where}"
    kind = "pixels" if meta["dim"] == 2 else "voxels"
    _note(f"{meta['quality']} result: {meta['voxels'] / 1000:.1f}k {kind} of {meta['h']:.2f} mm, "
          f"{meta['iterations']} iterations, material {100 * meta['volume']:.0f}% of the domain; {how}")
    case = f' (case "{meta["case"]}", the worst of {meta["cases"]})' if meta.get("case") else ""
    level = "info"
    msg = (f"voxel estimate of the safety ×{meta.get('strength', meta['safety']):.1f}{case}, target ×{target:g}; it only sizes the "
           "volume, build --fea gives the verdict. Strengths are data-sheet values, k_z_asprinted "
           "UNVERIFIED until the bend coupon prints")
    if meta.get("limit") == "max":
        level = "warn"
        msg += f". The domain cannot reach ×{target:g} even at {100 * VF_MAX:.0f}% material: enlarge it or take a stronger plastic"
    elif meta.get("limit") == "min":
        msg += f". Even {100 * VF_MIN:.0f}% material is stronger than needed: the load is light for this domain"
    _note(msg, level)
    if meta.get("sag") is not None:
        governs = ("stiffness" if target * meta["sag_limit"] / max(meta["sag"], 1e-12) < meta.get("strength", 0)
                   else "strength")
        _note(f"voxel estimate of the sag at a load's point: {meta['sag']:.2f} mm, the limit {meta['sag_limit']:.2f} mm "
              f"(max_sag, or [topology] sag_share of the lever); the volume is set by {governs}")
    if meta.get("fea_safety") is not None:
        sag = f", sag {meta['fea_sag']:.2f} mm" if meta.get("fea_sag") is not None else ""
        _note(f"--topo checked the result by P2 FEA: safety ×{meta['fea_safety']:.1f}{sag} (the volume was sized to them)")
    if meta["quality"] == "preliminary":
        _note("preliminary (coarse) result: build --topo runs the full one (minutes) and freezes it")
