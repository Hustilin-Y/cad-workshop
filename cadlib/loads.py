"""A beam estimate from a part's declared loads: bending stress against the plastic's strength.

A model declares what it carries and where it is held:

    LOADS = [{"kg": 5, "at": (120, 0, 10), "dir": "-z"}]     # or "n": 50; "held": True for months
    SUPPORT = "-x"              # a cantilever held at the part's -X end
    SUPPORT = ("-x", "+x")      # a beam resting on both ends

The beam axis is the support axis. For a cantilever the bending moment is checked one layer in from
the held end, for a beam on two supports under each load. The section there is cut from the mesh:
area, centroid and second moments (holes count), and the largest bending stress M c / I over its
outline (biaxial bending included, torsion and shear left out). It is compared with the plastic's
tensile strength from printer.toml: along the layers (X-Y) when the beam axis lies in the layer
plane, across them (Z) when it stands along the print's up, in between by angle. The print's up is
the opposite of PRINT_DOWN (the model's +Z without one).

This is an estimate for a plain beam: no deflection, buckling, fatigue or stress raisers at holes
and corners. The safety factor in printer.toml covers those and the data sheets' ideal specimens.
"""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import trimesh

from .checks import Report, down_vector
from .config import PRINTER_TOML

G = 9.81
SIDES = ("-z", "-y", "+y", "-x", "+x", "+z")     # the order a better PRINT_DOWN is looked for in
CREEPS = ("PLA",)                                # plastics that creep under a load held for months
STATIONS = 400                                   # the most sections cut along a beam
HELD_LAYERS = 12                                 # sections this many layers from a support are not cut:
                                                 # a held end is clamped there, its chamfers don't bend


def held_band(layer: float) -> float:
    return HELD_LAYERS * layer


@dataclass(frozen=True)
class Load:
    force_n: float
    at: np.ndarray
    dir: np.ndarray
    held: bool = False


@dataclass(frozen=True)
class Support:
    sides: tuple[str, ...]     # one side (cantilever) or two opposite ones (simple beam)
    axis: np.ndarray           # the beam axis, from the (first) held end into the part


def _data(path: Path = PRINTER_TOML) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def strength(material: str, path: Path = PRINTER_TOML) -> tuple[float, float] | None:
    """(along the layers, across them) tensile strength in MPa, or None without data."""
    mat = _data(path).get("materials", {}).get(material.upper(), {})
    if "tensile_xy_mpa" not in mat or "tensile_z_mpa" not in mat:
        return None
    return float(mat["tensile_xy_mpa"]), float(mat["tensile_z_mpa"])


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
    unknown = set(raw) - {"kg", "n", "at", "dir", "held"}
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
    return Load(force, at, _vec(raw.get("dir"), f"{where} dir"), bool(raw.get("held", False)))


def _support(raw) -> Support:
    if raw is None:
        raise ValueError("LOADS without SUPPORT: say where the part is held, \"-x\" or (\"-x\", \"+x\")")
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

    def stress_of(self, moment: np.ndarray) -> float:
        """The largest |σ| in MPa (N, mm) for a bending moment vector (its part along the axis drops)."""
        mu, mv = float(moment @ self.u), float(moment @ self.v)
        d = self.iuu * self.ivv - self.iuv ** 2
        uu, vv = self.outline[:, 0], self.outline[:, 1]
        sigma = ((mu * self.ivv + mv * self.iuv) * vv - (mv * self.iuu + mu * self.iuv) * uu) / d
        return float(np.max(np.abs(sigma)))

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
                   suu - a_sum * cv * cv, svv - a_sum * cu * cu, suv - a_sum * cu * cv, outline)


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
                layer: float = 0.2, path: Path = PRINTER_TOML) -> None:
    """Adds "Load" (ok, warn, fail), "Layers" (warn: stress across the layers) and "Creep" (warn)."""
    if declared is None:
        return
    loads, support = declared
    material = material.upper()
    if any(l.held for l in loads) and material in CREEPS:
        report.add("Creep", "warn", f"{material} creeps under a load held for months: the part sags over time. "
                                    "PETG or ASA hold a constant load better")
    st = strength(material, path)
    if st is None:
        report.add("Load", "warn", f"{material} has no strength data in printer.toml, the loads are not checked")
        return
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
    worst = (0.0, None)
    bent = False
    for s in _stations(s0 + band, hi):
        point = centre + (s - centre @ a) * a
        try:
            sec = section(mesh, point, a)
        except ValueError:
            continue                                   # a gap in the part along the beam
        m, n = _resultants(loads, support, s0, s1, s, sec.centroid)
        if np.linalg.norm(m - (m @ a) * a) > 1e-9 or abs(n) > 1e-9:
            bent = True
        sigma = sec.stress_of(m) + abs(n) / sec.area
        if sigma > worst[0]:
            worst = (sigma, s)
    if not bent or worst[1] is None:
        report.add("Load", "ok", "no bending: the loads act along the beam or at its support")
        return
    xy, z = st
    across = _share_across(support.axis, print_down)
    allowed = xy + (z - xy) * across
    sigma = worst[0]
    factor = allowed / sigma
    target = safety_target(path)
    way = "across the layers" if across > 0.5 else "along the layers"
    level = "fail" if factor < 1 else "warn" if factor < target else "ok"
    report.add("Load", level, f"σ {sigma:.1f} MPa, {material} {allowed:.0f} MPa {way}: safety ×{factor:.1f} "
                              f"(target ×{target:g}); a beam estimate, no stress raisers")
    if across > 0.5:
        better = next(sd for sd in SIDES if _share_across(support.axis, sd) < 1e-6)
        report.add("Layers", "warn", f"the bending pulls the layers apart; printed with PRINT_DOWN = \"{better}\" "
                                     f"the beam lies flat and takes {xy:.0f} MPa instead of {allowed:.0f}")
