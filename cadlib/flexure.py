"""Flexure blades: a thin printed sheet that bends on purpose (Blanding, Exact Constraint, ch. 4).

A blade holds the three motions in its own plane and frees the other three. In its own frame it
runs along +X from its root at x = 0, `thickness` along Z (it bends about Y, the hinge line),
`width` along Y, centred:

    part, b = blade(p, length=15, width=10, thickness=0.8)     # fuse `part` to the root block at x <= 0
    check_blade(b, "PETG", angle=10, length_axis=(1, 0, 0), print_down=PRINT_DOWN)
    gap = stop_gap(b, angle=10, p=p)                            # model the limit stop this far away

Rules it follows:

- Thickness on the print grid: a blade lying flat (`lay="flat"`, thickness along print Z) gets
  whole layers, a standing one (`lay="standing"`, hinge line vertical) whole nozzle lines, at
  least two.
- In-plane over out-of-plane stiffness is about 4 (L/t)²: slenderness, not material. A printed
  blade is far from the book's ideal, so its stiff directions are only stiff.
- Bending stress σ = E · t/2 · θ/L for a bend of θ (a uniform arc). It must stay under the
  plastic's tensile strength along the layers times the fatigue share for its cycles (printer.toml
  `k_cyclic_1e6`, UNVERIFIED), with a WARN above 80 %.
- The bending stress must run along the layers: the blade's length must lie in the bed plane in
  print. A blade standing on its end (hinge line horizontal) peels its layers and is refused.
- In compression a blade buckles at Pcr = π² E I / (K L)² (K 0.5 both ends held, 2 one end free).
- Every blade gets a limit stop a little beyond its working deflection (`stop_gap`).

E comes from printer.toml (`young_xy_mpa` along the layers). Nothing here is measured on our
prints yet: a coupon before trusting a hinge.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import numpy as np
from build123d import Box, Cylinder, Part, Pos, Rot

from .config import Profile
from .loads import Load, duration_factor, plastic
from .layers import snap
from .style.log import note

EPS = 0.01
MIN_LINES = 2           # a standing blade is at least this many nozzle lines thick
WARN_SHARE = 0.8        # WARN when the stress passes this share of the allowable
CYCLES = 10_000         # a hinge's default life
K_ENDS = {"fixed": 0.5, "pinned": 1.0, "free": 2.0}   # Euler's effective length factor
LAYS = ("flat", "standing")


@dataclass(frozen=True)
class Blade:
    length: float
    width: float
    thickness: float
    lay: str = "flat"

    @property
    def inertia(self) -> float:
        """Second moment of the section about the hinge line, mm⁴."""
        return self.width * self.thickness ** 3 / 12


def blade_thickness(t: float, p: Profile, lay: str = "flat") -> float:
    """`t` on the print grid: whole layers for a flat blade, whole nozzle lines (at least two) for a
    standing one. Rounded to the nearest, never under one layer or two lines."""
    if lay not in LAYS:
        raise ValueError(f"lay {lay!r}: {' or '.join(LAYS)}")
    if lay == "flat":
        return max(p.layer_mm, snap(t, p, "nearest"))
    lines = max(MIN_LINES, round(t / p.nozzle_mm))
    return round(lines * p.nozzle_mm, 3)


def blade(p: Profile, length: float, width: float, thickness: float, lay: str = "flat",
          fillets: bool = True) -> tuple[Part, Blade]:
    """A flat blade along +X from x = 0, thickness on the print grid (see blade_thickness), with
    concave root fillets (r = t) on both faces where it leaves the root block at x <= 0. Returns the
    solid and its Blade."""
    if min(length, width, thickness) <= 0:
        raise ValueError("blade: length, width and thickness must be positive")
    t = blade_thickness(thickness, p, lay)
    b = Blade(length, width, t, lay)
    part = Pos(length / 2, 0, t / 2) * Box(length + EPS, width, t)
    if fillets:
        r = t
        for z, zc in ((t, t + r), (0.0, -r)):          # above the top face, below the bottom face
            block = Pos(r / 2, 0, (z + zc) / 2) * Box(r, width, r)
            hollow = Pos(r, 0, zc) * Rot(90, 0, 0) * Cylinder(r, width + 2 * EPS)
            part += block - hollow
    return part, b


def stiffness_ratio(b: Blade) -> float:
    """In-plane over out-of-plane stiffness, about 4 (L/t)²."""
    return 4 * (b.length / b.thickness) ** 2


def _plastic(material: str):
    pl = plastic(material)
    if pl is None or pl.young_xy is None:
        raise ValueError(f"{material.upper()} has no tensile strength or young_xy_mpa in printer.toml: no flexure check")
    return pl


def _young(material: str) -> float:
    return _plastic(material).young_xy


def allowable(material: str, cycles: int = CYCLES) -> float:
    """The stress (MPa) a blade may bend to for `cycles` flexes: tensile strength along the layers
    times k_cyclic_1e6 ** (log10(cycles) / 6), the fatigue share (printer.toml, UNVERIFIED)."""
    flex = Load(0.0, np.zeros(3), np.zeros(3), cls="cyclic", cycles=max(int(cycles), 1))
    return _plastic(material).xy * duration_factor(flex, material)


def stress(b: Blade, angle: float, material: str) -> float:
    """Bending stress (MPa) at the surface for a bend of `angle` degrees over the blade's length."""
    return _young(material) * (b.thickness / 2) * math.radians(angle) / b.length


def max_angle(b: Blade, material: str, cycles: int = CYCLES) -> float:
    """The largest bend (degrees) the blade takes for `cycles` flexes."""
    return math.degrees(allowable(material, cycles) * b.length / (_young(material) * b.thickness / 2))


def stop_gap(b: Blade, angle: float, p: Profile) -> float:
    """Where to put the limit stop: the tip's deflection at `angle` (a uniform arc) plus a nozzle line."""
    th = math.radians(angle)
    tip = b.length * (1 - math.cos(th)) / th if th > 1e-9 else 0.0
    return tip + p.nozzle_mm


def euler_load(b: Blade, material: str, ends: str = "fixed") -> float:
    """The end load (N) at which the blade buckles: π² E I / (K L)²."""
    if ends not in K_ENDS:
        raise ValueError(f"ends {ends!r}: {', '.join(K_ENDS)}")
    return math.pi ** 2 * _young(material) * b.inertia / (K_ENDS[ends] * b.length) ** 2


def check_blade(b: Blade, material: str, angle: float, *, cycles: int = CYCLES,
                length_axis: Sequence[float] | None = None, print_down=None,
                end_load: float | None = None, ends: str = "fixed", name: str = "") -> None:
    """Raise when the blade fails (stress over the allowable, standing on its end in print, end load
    at the buckling load); note a WARN in the report above 80 %, and an INFO with the numbers.
    `length_axis`: the blade's +X in the part's frame, checked against `print_down` (the part's
    PRINT_DOWN; None = -Z on the bed)."""
    what = f"{name} " if name else ""
    if length_axis is not None:
        from .checks import down_vector

        up = -down_vector(print_down) if print_down is not None else np.array([0.0, 0.0, 1.0])
        ax = np.asarray(length_axis, float)
        if abs(float(np.dot(ax / np.linalg.norm(ax), up))) > 0.5:
            raise ValueError(f"{what}blade stands on its end in print: bending would peel the layers. "
                             "Lay it flat or stand it with the hinge line vertical")
    s, allow = stress(b, angle, material), allowable(material, cycles)
    if s > allow:
        raise ValueError(f"{what}blade {b.length:g} × {b.thickness:g} mm bent {angle:g}°: {s:.1f} MPa over "
                         f"{allow:.1f} for {cycles} flexes of {material.upper()} (takes {max_angle(b, material, cycles):.1f}°). "
                         "A longer or thinner blade, a smaller angle, or PETG")
    if end_load is not None:
        pcr = euler_load(b, material, ends)
        if end_load >= pcr:
            raise ValueError(f"{what}blade buckles: end load {end_load:g} N at or over Pcr {pcr:.1f} N")
    level = "warn" if s > WARN_SHARE * allow else "info"
    note("flexure", f"{what}blade {b.length:g} × {b.width:g} × {b.thickness:g} mm ({b.lay}) bent {angle:g}°: "
                    f"{s:.1f} of {allow:.1f} MPa for {cycles} flexes, stiffness ratio {stiffness_ratio(b):.0f}",
         level)
