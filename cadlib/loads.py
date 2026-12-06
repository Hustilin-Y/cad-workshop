"""A beam estimate from a part's declared loads: bending stress against the plastic's strength.

A model declares what it carries and where it is held:

    LOADS = [{"kg": 5, "at": (120, 0, 10), "dir": "-z", "class": "held"}]     # or "n": 50
    SUPPORT = "-x"              # a cantilever held at the part's -X end
    SUPPORT = ("-x", "+x")      # a beam resting on both ends

Loads with a "case" name act only in that case (a shelf loaded at one place at a time), loads
without one in every case; the worst case decides and is named. A load's "class" says how long it acts: "short" (the default, said in an INFO line), "repeated",
"held" (for months; "held": True is the same) or "cyclic" with "cycles": N. Each class may use a
share k_duration of the short-term strength ([loads.duration] in printer.toml): every load counts
as its force over its k, so mixed classes add up honestly.

The beam axis is the support axis. Sections are cut along the whole beam, from a band of layers
past the held end: area, centroid and second moments (holes count), and the largest stress
M c / I + N / A over the outline (biaxial bending included, torsion and shear left out). The worst
is compared with the plastic's tensile strength from printer.toml: along the layers (X-Y) when the
beam axis lies in the layer plane, across them (Z, times k_z_asprinted: a real print keeps less
than the data sheet's annealed specimen) when it stands along the print's up, in between by angle.
The print's up is the opposite of PRINT_DOWN (the model's +Z without one).

With a `shell` (cadlib.shell, from the print goal) the worst sections are taken as printed: walls
and skins of full strength around an infill core that counts by its stiffness only. A compressed
slender beam is checked for Euler buckling. This is still an estimate for a plain beam: no
deflection or stress raisers at holes and corners (cadlib.corners names the corners, `build --fea`
reads the real shape). The safety factor in printer.toml covers the rest.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import trimesh

from .checks import Report, down_vector
from .config import PRINTER_TOML, printer_data

G = 9.81
CLASSES = ("short", "repeated", "held", "cyclic")
MILLION = 10**6
SIDES = ("-z", "-y", "+y", "-x", "+x", "+z")     # the order a better PRINT_DOWN is looked for in
CREEPS = ("PLA",)                                # plastics that creep under a load held for months
STATIONS = 400                                   # the most sections cut along a beam
SLENDER = 25                                     # λ above which a compressed beam is checked for buckling
HELD_LAYERS = 12                                 # sections this many layers from a support are not cut:
                                                 # a held end is clamped there, its chamfers don't bend


def held_band(layer: float) -> float:
    return HELD_LAYERS * layer


@dataclass(frozen=True)
class Load:
    force_n: float
    at: np.ndarray
    dir: np.ndarray
    cls: str = "short"
    cycles: int = 0
    stated: bool = True        # the model gave the class (or "held")
    case: str | None = None    # acts only in this load case; None: in every case
    contact: tuple | None = None    # (kind, mm): "pad" length, "face" size, "eye" pin Ø; None: at a point
    zone: np.ndarray | None = None  # (k, 3) points the force is spread over (cadlib.topology sets them)

    @property
    def held(self) -> bool:
        return self.cls == "held"


@dataclass(frozen=True)
class Support:
    sides: tuple[str, ...]     # one side (cantilever) or two opposite ones (simple beam); () with regions
    axis: np.ndarray | None    # the beam axis, from the (first) held end into the part; None with regions
    regions: tuple = ()        # cadlib.regions: where a part that is not a beam is held

    @property
    def is_beam(self) -> bool:
        return not self.regions


def _data(path: Path = PRINTER_TOML) -> dict:
    return printer_data(path)


@dataclass(frozen=True)
class Plastic:
    """A plastic's data sheet strengths (MPa) and what the checks add to them."""
    name: str
    xy: float                  # tensile strength along the layers
    z: float                   # across them, the data sheet's annealed specimen
    k_z: float | None          # share of z a real print keeps (None: not in printer.toml)
    young_xy: float | None
    young_z: float | None
    poisson: float | None
    tds: str

    @property
    def z_printed(self) -> float:
        return self.z * (self.k_z if self.k_z is not None else 1.0)


def plastic(material: str, path: Path = PRINTER_TOML) -> Plastic | None:
    """The plastic's strength data, None when printer.toml has no tensile strengths for it."""
    mat = _data(path).get("materials", {}).get(material.upper(), {})
    if "tensile_xy_mpa" not in mat or "tensile_z_mpa" not in mat:
        return None

    def opt(key):
        return float(mat[key]) if key in mat else None

    return Plastic(material.upper(), float(mat["tensile_xy_mpa"]), float(mat["tensile_z_mpa"]),
                   opt("k_z_asprinted"), opt("young_xy_mpa"), opt("young_z_mpa"), opt("poisson"),
                   str(mat.get("tds_edition", "data sheet edition not recorded")))


def strength(material: str, path: Path = PRINTER_TOML) -> tuple[float, float] | None:
    """(along the layers, across them) data sheet tensile strength in MPa, or None without data."""
    pl = plastic(material, path)
    return None if pl is None else (pl.xy, pl.z)


def duration_factor(load: Load, material: str, path: Path = PRINTER_TOML) -> float:
    """k_duration: the share of the short-term strength this load's class may use."""
    data = _data(path)
    table = data.get("loads", {}).get("duration", {})
    if load.cls != "cyclic":
        return float(table.get(load.cls, 1.0))
    mat = data.get("materials", {}).get(material.upper(), {})
    k6 = float(mat.get("k_cyclic_1e6", table.get("cyclic_1e6", 0.2)))
    n = min(max(load.cycles, 1), MILLION)                  # past 10^6 the 10^6 factor (no data beyond)
    return k6 ** (math.log10(n) / 6)


def safety_target(path: Path = PRINTER_TOML) -> float:
    return float(_data(path).get("loads", {}).get("safety_factor", 3))


def _vec(value, what: str) -> np.ndarray:
    try:
        return down_vector(value)
    except (ValueError, TypeError) as e:
        raise ValueError(f"{what}: {e}") from e


def _load(i: int, raw) -> Load:
    where = f"LOADS[{i}]"
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: a dict like {{'kg': 5, 'at': (x, y, z), 'dir': '-z'}}")
    unknown = set(raw) - {"kg", "n", "at", "dir", "held", "class", "cycles", "case", "contact"}
    if unknown:
        raise ValueError(f"{where}: unknown keys {', '.join(sorted(unknown))}")
    if ("kg" in raw) == ("n" in raw):
        raise ValueError(f"{where}: give the load in kg or n, one of them")
    amount = raw.get("kg", raw.get("n"))
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not amount > 0:
        raise ValueError(f"{where}: the load {amount!r} must be a number above 0")
    force = float(amount) * (G if "kg" in raw else 1.0)
    if "at" not in raw:
        raise ValueError(f"{where}: 'at' (x, y, z) in mm, where the load acts, is missing")
    at = np.asarray(raw["at"], float)
    if at.shape != (3,) or not np.all(np.isfinite(at)):
        raise ValueError(f"{where}: 'at' {raw['at']!r} must be (x, y, z) in mm")
    cls, cycles, stated = _class(where, raw)
    case = raw.get("case")
    if "case" in raw and (not isinstance(case, str) or not case.strip()):
        raise ValueError(f"{where}: case {case!r} must be a name like \"tip\" (loads with one case act together)")
    return Load(force, at, _vec(raw.get("dir"), f"{where} dir"), cls, cycles, stated, case,
                _contact(where, raw["contact"]) if "contact" in raw else None)


CONTACT_EXTENT = {"pad": "length", "face": "size", "eye": "d"}


def _contact(where: str, raw) -> tuple[str, float]:
    """("pad" | "face" | "eye", mm) from a LOADS "contact" like {"kind": "pad", "length": 80}; the kind
    defaults to "pad"."""
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: contact {raw!r} must be a dict like {{'kind': 'pad', 'length': 80}}")
    kind = raw.get("kind", "pad")
    if kind not in CONTACT_EXTENT:
        raise ValueError(f"{where}: contact kind {kind!r} is not one of {', '.join(CONTACT_EXTENT)}")
    key = CONTACT_EXTENT[kind]
    unknown = set(raw) - {"kind", key}
    if unknown:
        raise ValueError(f"{where}: contact {kind!r} takes {key!r} (mm), not {', '.join(sorted(unknown))}")
    mm = raw.get(key)
    if isinstance(mm, bool) or not isinstance(mm, (int, float)) or not mm > 0:
        raise ValueError(f"{where}: contact {kind!r} needs {key!r}, a size in mm above 0")
    return kind, float(mm)


def cases_of(loads: list[Load]) -> list[tuple[str | None, list[Load]]]:
    """[(case, the loads acting in it)]: a named case takes its own loads and every load without a
    case; with no names at all one case, None, of all the loads."""
    names = sorted({l.case for l in loads if l.case is not None})
    if not names:
        return [(None, list(loads))]
    return [(n, [l for l in loads if l.case in (None, n)]) for n in names]


def _class(where: str, raw: dict) -> tuple[str, int, bool]:
    held = bool(raw.get("held", False))
    cls = raw.get("class")
    if cls is not None and cls not in CLASSES:
        raise ValueError(f"{where}: class {cls!r} is not one of {', '.join(CLASSES)}")
    if held and cls not in (None, "held"):
        raise ValueError(f"{where}: \"held\": True and class {cls!r} disagree")
    if held:
        cls = "held"
    cycles = raw.get("cycles")
    if cls == "cyclic":
        if isinstance(cycles, bool) or not isinstance(cycles, int) or cycles < 1:
            raise ValueError(f"{where}: a cyclic load needs \"cycles\": a whole number from 1 (how often over its life)")
    elif cycles is not None:
        raise ValueError(f"{where}: \"cycles\" goes with \"class\": \"cyclic\" only")
    return cls or "short", int(cycles or 0), cls is not None


def _support(raw) -> Support:
    from .regions import Region

    if raw is None:
        raise ValueError("LOADS without SUPPORT: say where the part is held, \"-x\" or (\"-x\", \"+x\"), "
                         "or regions from cadlib.regions (hole, face, box)")
    if isinstance(raw, Region):
        raw = [raw]
    if isinstance(raw, (list, tuple)) and raw and any(isinstance(r, Region) for r in raw):
        if not all(isinstance(r, Region) for r in raw):
            raise ValueError(f"SUPPORT {raw!r}: regions (cadlib.regions) and sides do not mix, give one kind")
        return Support((), None, tuple(raw))
    sides = (raw,) if isinstance(raw, str) else tuple(raw)
    if len(sides) not in (1, 2) or not all(isinstance(s, str) for s in sides):
        raise ValueError(f"SUPPORT {raw!r}: one side like \"-x\" or two like (\"-x\", \"+x\")")
    vs = [_vec(s, "SUPPORT") for s in sides]
    if len(vs) == 2 and not np.allclose(vs[0], -vs[1]):
        raise ValueError(f"SUPPORT {raw!r}: the two supports must be opposite sides of one axis")
    return Support(tuple(sides), -vs[0])


def loads_of(module):
    """(loads, support) from a model, None when it declares none. ValueError on a bad declaration."""
    raw = getattr(module, "LOADS", None)
    if raw is None:
        return None
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ValueError("LOADS: a list of loads like [{'kg': 5, 'at': (x, y, z), 'dir': '-z'}]")
    return [_load(i, r) for i, r in enumerate(raw)], _support(getattr(module, "SUPPORT", None))


# --- sections ------------------------------------------------------------------------


def _basis(axis: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    helper = np.array([0.0, 0.0, 1.0]) if abs(axis[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(axis, helper)
    u /= np.linalg.norm(u)
    return u, np.cross(axis, u)


def _inside(pt, poly) -> bool:
    x, y = pt
    n, hit = len(poly), False
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


@dataclass(frozen=True)
class Section:
    area: float
    centroid: np.ndarray       # 3D
    axis: np.ndarray
    u: np.ndarray
    v: np.ndarray
    iuu: float                 # ∫ v² dA about the centroid
    ivv: float                 # ∫ u² dA
    iuv: float                 # ∫ u v dA
    outline: np.ndarray        # (n, 2) outline points about the centroid
    loops: tuple = ()          # the outline's closed loops (k, 2) about the centroid, holes included

    def stress_of(self, moment: np.ndarray) -> float:
        """The largest |σ| in MPa (N, mm) for a bending moment vector (its part along the axis drops)."""
        mu, mv = float(moment @ self.u), float(moment @ self.v)
        d = self.iuu * self.ivv - self.iuv ** 2
        uu, vv = self.outline[:, 0], self.outline[:, 1]
        sigma = ((mu * self.ivv + mv * self.iuv) * vv - (mv * self.iuu + mu * self.iuv) * uu) / d
        return float(np.max(np.abs(sigma)))

    @property
    def i_min(self) -> float:
        """The smaller principal second moment, mm⁴: the axis a strut buckles about."""
        mean = (self.iuu + self.ivv) / 2
        return mean - math.hypot((self.iuu - self.ivv) / 2, self.iuv)

    def stress(self, force_dir, moment: float) -> float:
        """|σ| max for a moment of that size from a force along force_dir across the beam."""
        n = np.cross(self.axis, down_vector(force_dir))
        return self.stress_of(moment * n / np.linalg.norm(n))


def section(mesh: trimesh.Trimesh, point, axis) -> Section:
    """The mesh cut square to `axis` through `point`."""
    a = np.asarray(axis, float) / np.linalg.norm(axis)
    cut = mesh.section(plane_normal=a, plane_origin=np.asarray(point, float))
    if cut is None:
        raise ValueError(f"no section through the part at {tuple(np.round(point, 1))} square to {tuple(a)}")
    u, v = _basis(a)
    o = np.asarray(point, float)
    loops = [np.column_stack([(lp - o) @ u, (lp - o) @ v]) for lp in cut.discrete if len(lp) >= 3]
    a_sum = su = sv = suu = svv = suv = 0.0
    for k, lp in enumerate(loops):
        depth = sum(_inside(lp[0], other) for j, other in enumerate(loops) if j != k)
        if np.sum(lp[:, 0] * np.roll(lp[:, 1], -1) - np.roll(lp[:, 0], -1) * lp[:, 1]) < 0:
            lp = lp[::-1]                                # counter-clockwise
        sign = 1.0 if depth % 2 == 0 else -1.0           # a hole inside an outline subtracts
        x, y = lp[:, 0], lp[:, 1]
        x1, y1 = np.roll(x, -1), np.roll(y, -1)
        cross = x * y1 - x1 * y
        a_sum += sign * cross.sum() / 2
        su += sign * np.sum((x + x1) * cross) / 6
        sv += sign * np.sum((y + y1) * cross) / 6
        svv += sign * np.sum((x * x + x * x1 + x1 * x1) * cross) / 12
        suu += sign * np.sum((y * y + y * y1 + y1 * y1) * cross) / 12
        suv += sign * np.sum((x * y1 + 2 * x * y + 2 * x1 * y1 + x1 * y) * cross) / 24
    if a_sum <= 0:
        raise ValueError("the section through the part has no area")
    cu, cv = su / a_sum, sv / a_sum
    outline = np.vstack(loops) - [cu, cv]
    return Section(a_sum, o + cu * u + cv * v, a, u, v,
                   suu - a_sum * cv * cv, svv - a_sum * cu * cu, suv - a_sum * cu * cv, outline,
                   tuple(lp - [cu, cv] for lp in loops))


# --- the check -------------------------------------------------------------------------


def _stations(lo: float, hi: float) -> list[float]:
    """Places along the beam to cut, from lo to hi."""
    if hi <= lo:
        return [(lo + hi) / 2]
    n = max(2, min(STATIONS, int((hi - lo) / 0.5) + 1))
    return list(np.linspace(lo, hi, n))


def _resultants(loads: list[Load], support: Support, s0: float, s1: float, s: float, centre: np.ndarray):
    """(moment vector, axial force) carried by the section at s with its centroid at `centre`.

    Cantilever: everything beyond s, the full r × F (an off-axis pull bends too). Beam on two supports:
    everything on the near side with the reaction there; the supports take only the cross forces, the
    first one the pull along the axis."""
    a = support.axis
    pos = [float(l.at @ a) for l in loads]
    forces = [l.force_n * l.dir for l in loads]
    if len(support.sides) == 1:
        beyond = [(l, f) for l, f, q in zip(loads, forces, pos) if q > s]
        m = sum((np.cross(l.at - centre, f) for l, f in beyond), np.zeros(3))
        n = sum((float(f @ a) for _, f in beyond), 0.0)
        return m, n
    span = s1 - s0
    cross = [f - (f @ a) * a for f in forces]
    r1 = -sum((c * (q - s0) for c, q in zip(cross, pos)), np.zeros(3)) / span
    r0 = -sum(cross, np.zeros(3)) - r1
    m = np.cross((s0 - s) * a, r0)
    m = m + sum((np.cross(l.at - centre, f) for l, f, q in zip(loads, forces, pos) if q < s), np.zeros(3))
    n = sum((float(f @ a) for f, q in zip(forces, pos) if q > s), 0.0)
    return m, n


def _share_across(axis: np.ndarray, print_down) -> float:
    up = -down_vector(print_down) if print_down is not None else np.array([0.0, 0.0, 1.0])
    return float(np.dot(axis, up)) ** 2           # cos² of the angle between the beam axis and the up


def check_loads(report: Report, declared, mesh: trimesh.Trimesh, material: str, print_down=None,
                layer: float = 0.2, path: Path = PRINTER_TOML, shell=None) -> float:
    """Adds "Load" (ok, warn, fail), "Load class" (info: a class assumed), "Layers" (warn: stress
    across the layers), "Creep" (warn), "Plastic data" (warn: a factor missing in printer.toml) and
    "Shell" (info: the printed shell assumed). `shell` (cadlib.shell) None: a solid part.

    Returns how much the printed shell raises the worst stress over a solid part (1 when solid), for
    the FEA, whose mesh is too coarse to resolve a 1 mm shell."""
    if declared is None:
        return 1.0
    loads, support = declared
    material = material.upper()
    unstated = [i for i, l in enumerate(loads) if not l.stated]
    if unstated:
        which = ", ".join(f"LOADS[{i}]" for i in unstated)
        report.add("Load class", "info", f"{which} without \"class\": short assumed (a load for seconds to "
                                         "hours). Say \"repeated\", \"held\" or \"cyclic\" when it lasts")
    if any(l.held for l in loads) and material in CREEPS:
        report.add("Creep", "warn", f"{material} creeps under a load held for months: the part sags over time. "
                                    "PETG or ASA hold a constant load better")
    pl = plastic(material, path)
    if pl is None:
        report.add("Load", "warn", f"{material} has no strength data in printer.toml, the loads are not checked")
        return 1.0
    if pl.k_z is None:
        report.add("Plastic data", "warn", f"{material} has no k_z_asprinted in printer.toml: the data sheet's "
                                           f"{pl.z:g} MPa across the layers is used, real prints keep less")
    if not support.is_beam:
        report.add("Load", "info", "the part is held by regions (" + ", ".join(r.describe() for r in support.regions)
                   + "), not as a beam: no beam estimate, build --fea checks it")
        return 1.0
    a = support.axis
    proj = mesh.vertices @ a
    s0, s1 = float(proj.min()), float(proj.max())
    for i, l in enumerate(loads):                     # numbered as in LOADS, before the cases split them
        q = float(l.at @ a)
        if q < s0 - 1e-6 or q > s1 + 1e-6:
            raise ValueError(f"LOADS[{i}] at {tuple(float(c) for c in l.at)} is outside the part along "
                             f"the beam ({s0:g} to {s1:g} mm)")
    groups = cases_of(loads)
    if len(groups) == 1:
        return _check_case(report, loads, support, mesh, material, pl, print_down, layer, path, shell)[0]
    results = []
    for name, group in groups:
        scratch = Report()
        raised, factor = _check_case(scratch, group, support, mesh, material, pl, print_down, layer, path, shell)
        results.append((factor, name, scratch, raised))
    factor, name, worst_report, raised = min(results, key=lambda t: t[0])
    for c in worst_report.checks:
        msg = f'case "{name}" (the worst of {len(groups)}): {c.message}' if c.name == "Load" else c.message
        report.add(c.name, c.level, msg)
    for _, other, scratch, _ in results:
        if other != name:
            for c in scratch.checks:
                if c.name == "Buckling" and c.level != "ok":
                    report.add("Buckling", c.level, f'case "{other}": {c.message}')
    return raised


def _check_case(report: Report, loads, support, mesh, material: str, pl, print_down, layer: float, path: Path,
                shell) -> tuple[float, float]:
    """The beam estimate for loads acting together: (the shell's stress factor, the safety factor)."""
    ks = [duration_factor(l, material, path) for l in loads]
    weighted = [replace(l, force_n=l.force_n / k) for l, k in zip(loads, ks)]
    if not support.is_beam:
        report.add("Load", "info", "the part is held by regions (" + ", ".join(r.describe() for r in support.regions)
                   + "), not as a beam: no beam estimate, build --fea checks it")
        return 1.0
    a = support.axis
    proj = mesh.vertices @ a
    s0, s1 = float(proj.min()), float(proj.max())
    for i, l in enumerate(loads):
        q = float(l.at @ a)
        if q < s0 - 1e-6 or q > s1 + 1e-6:
            raise ValueError(f"LOADS[{i}] at {tuple(float(c) for c in l.at)} is outside the part along "
                             f"the beam ({s0:g} to {s1:g} mm)")
    band = held_band(layer)
    hi = s1 - (band if len(support.sides) == 2 else layer)     # a cantilever's free end is not held
    centre = mesh.bounds.mean(axis=0)
    worst = (0.0, 0.0, None)                                   # (weighted σ, real σ, station)
    bent = False
    cut = []                                                   # (weighted σ, section, s) for the shell model
    push, weakest = 0.0, None                                  # the largest weighted compression, the weakest section
    for s in _stations(s0 + band, hi):
        point = centre + (s - centre @ a) * a
        try:
            sec = section(mesh, point, a)
        except ValueError:
            continue                                   # a gap in the part along the beam
        m, n = _resultants(loads, support, s0, s1, s, sec.centroid)
        if np.linalg.norm(m - (m @ a) * a) > 1e-9 or abs(n) > 1e-9:
            bent = True
        mw, nw = _resultants(weighted, support, s0, s1, s, sec.centroid)
        push = max(push, -nw)
        # buckling: only a section that carries the compression counts (past the load, a cantilever's
        # free end is a rounded or chamfered cap with a tiny section and no force in it)
        if nw < -1e-9 and (weakest is None or sec.i_min < weakest.i_min):
            weakest = sec
        sigma_w = sec.stress_of(mw) + abs(nw) / sec.area
        if sigma_w > worst[0]:
            worst = (sigma_w, sec.stress_of(m) + abs(n) / sec.area, s)
        cut.append((sigma_w, sec, s))
    if push > 1e-9 and weakest is not None:
        _check_buckling(report, pl, push, weakest, s1 - s0, len(support.sides) == 1, path)
    if not bent or worst[2] is None:
        report.add("Load", "ok", "no bending: the loads act along the beam or at its support")
        return 1.0, math.inf
    across = _share_across(support.axis, print_down)
    strength_now = pl.xy + (pl.z_printed - pl.xy) * across
    sigma_w, sigma = worst[0], worst[1]
    raised = 1.0
    if shell is not None and not shell.solid:
        report.add("Shell", "info", f"printed as {shell.describe()}: the infill core counts by its stiffness only")
        up = -down_vector(print_down) if print_down is not None else np.array([0.0, 0.0, 1.0])
        best = (0.0, 0.0)
        for _, sec, s in sorted(cut, key=lambda c: -c[0])[:LAYERED_STATIONS]:
            m, n = _resultants(loads, support, s0, s1, s, sec.centroid)
            mw, nw = _resultants(weighted, support, s0, s1, s, sec.centroid)
            sw = layered_stress(sec, mw, nw, shell, up)
            if sw > best[0]:
                best = (sw, layered_stress(sec, m, n, shell, up))
        if best[0] > 0:
            raised = best[0] / sigma_w
            sigma_w, sigma = best
    factor = strength_now / sigma_w
    allowed = factor * sigma                     # the strength left for this mix of load classes
    target = safety_target(path)
    way = "across the layers" if across > 0.5 else "along the layers"
    level = "fail" if factor < 1 else "warn" if factor < target else "ok"
    classes = sorted({l.cls for l in loads}, key=CLASSES.index)
    lasting = "" if classes == ["short"] else f" for {'/'.join(classes)} loads (k_duration)"
    report.add("Load", level, f"σ {sigma:.1f} MPa, {material} {allowed:.0f} MPa {way}{lasting}: "
                              f"safety ×{factor:.1f} (target ×{target:g}); a beam estimate, no stress raisers")
    if across > 0.5:
        better = next(sd for sd in SIDES if _share_across(support.axis, sd) < 1e-6)
        report.add("Layers", "warn", f"the bending pulls the layers apart; printed with PRINT_DOWN = \"{better}\" "
                                     f"the beam lies flat and takes {pl.xy:.0f} MPa instead of {pl.z_printed:.0f}")
    return raised, factor


# --- the printed shell --------------------------------------------------------------------------


RASTER = 300                                    # pixels across a section's longer side
LAYERED_STATIONS = 8                            # the worst sections by the solid estimate get the shell model


def _runs(inside: np.ndarray, axis: int) -> tuple[np.ndarray, np.ndarray]:
    """Pixels from each inside pixel to the nearest outside one, backwards and forwards along an axis."""
    a = np.moveaxis(inside, axis, 0)
    back = np.zeros(a.shape, int)
    fwd = np.zeros(a.shape, int)
    for i in range(a.shape[0]):
        back[i] = np.where(a[i], (back[i - 1] if i else 0) + 1, 0)
    for i in range(a.shape[0] - 1, -1, -1):
        fwd[i] = np.where(a[i], (fwd[i + 1] if i < a.shape[0] - 1 else 0) + 1, 0)
    return np.moveaxis(back, 0, axis), np.moveaxis(fwd, 0, axis)


def _layered(sec: Section, shell, up: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """The section as pixels: (points (k, 2) in u, v about the section's centroid, modulus share, shell?,
    pixel size).

    Along the layers the walls reach `wall_mm` in from the outline, along the print's up the skins
    `top_mm` from above and `bottom_mm` from below; the rest is the infill core."""
    from matplotlib.path import Path as MPath

    w = np.array([up @ sec.u, up @ sec.v])
    standing = np.linalg.norm(w) < 0.3                  # the beam stands along the up: all sides are walls
    w = np.array([0.0, 1.0]) if standing else w / np.linalg.norm(w)
    h = np.array([w[1], -w[0]])
    loops = [np.column_stack([lp @ h, lp @ w]) for lp in sec.loops]
    pts = np.vstack(loops)
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    px = max(float((hi - lo).max()) / RASTER, 0.02)
    xs = np.arange(lo[0] + px / 2, hi[0], px)
    ys = np.arange(lo[1] + px / 2, hi[1], px)
    gx, gy = np.meshgrid(xs, ys)                        # rows along w (up), columns along h
    flat = np.column_stack([gx.ravel(), gy.ravel()])
    inside = np.zeros(len(flat), bool)
    for lp in loops:
        inside ^= MPath(lp).contains_points(flat)
    inside = inside.reshape(gx.shape)
    left, right = _runs(inside, 1)
    below, above = _runs(inside, 0)
    wall = (np.minimum(left, right) - 0.5) * px < shell.wall_mm
    if standing:
        skin = (np.minimum(below, above) - 0.5) * px < shell.wall_mm
    else:
        skin = ((above - 0.5) * px < shell.top_mm) | ((below - 0.5) * px < shell.bottom_mm)
    is_shell = (wall | skin)[inside]
    hw = flat[inside.ravel()]
    uv = np.outer(hw[:, 0], h) + np.outer(hw[:, 1], w)
    share = np.where(is_shell, 1.0, shell.core_e)
    return uv, share, is_shell, px


def layered_stress(sec: Section, moment: np.ndarray, axial: float, shell, up: np.ndarray) -> float:
    """The largest |σ| in the printed shell of the section (MPa): the infill core carries by its
    stiffness share, the shell's outer fibres decide."""
    uv, n, is_shell, px = _layered(sec, shell, up)
    area = n.sum()
    c = (uv * n[:, None]).sum(axis=0) / area
    uu, vv = uv[:, 0] - c[0], uv[:, 1] - c[1]
    iuu, ivv, iuv = (n * vv * vv).sum(), (n * uu * uu).sum(), (n * uu * vv).sum()
    px2 = px * px
    mu, mv = float(moment @ sec.u), float(moment @ sec.v)
    d = iuu * ivv - iuv ** 2
    bend = ((mu * ivv + mv * iuv) * vv - (mv * iuu + mu * iuv) * uu) / d / px2
    sigma = n * (np.abs(bend) + abs(axial) / (area * px2))
    return float(sigma[is_shell].max()) if is_shell.any() else float(sigma.max())


def _check_buckling(report: Report, pl: Plastic, push: float, sec: Section, length: float,
                    cantilever: bool, path: Path) -> None:
    """Euler: N_cr = π² E I / (K L)², K = 2 for a cantilever, 1 between two supports. Checked when the
    slenderness K L / r is above SLENDER; the weakest section along the beam and the lower modulus."""
    k = 2.0 if cantilever else 1.0
    r = math.sqrt(sec.i_min / sec.area)
    slender = k * length / r
    if slender <= SLENDER:
        return
    moduli = [e for e in (pl.young_xy, pl.young_z) if e is not None]
    if not moduli:
        report.add("Buckling", "warn", f"a slender strut (λ {slender:.0f}) under compression, but {pl.name} has "
                                       "no young_*_mpa in printer.toml: buckling not checked")
        return
    n_cr = math.pi ** 2 * min(moduli) * sec.i_min / (k * length) ** 2
    factor = n_cr / push
    target = safety_target(path)
    level = "fail" if factor < 1 else "warn" if factor < target else "ok"
    report.add("Buckling", level, f"compressed {push:.0f} N (weighted by load class), slenderness {slender:.0f}: "
                                  f"N_cr {n_cr:.1f} N, safety ×{factor:.1f} (target ×{target:g}); "
                                  "a thicker or shorter strut, or a brace, raises it")
