"""Shafts: bores for the standard shafts printed parts sit on, and printed stubs of the same profiles.

A shaft is a profile by name from SHAFTS, its nominal sizes from the makers' data sheets (like the
ISO tables of cadlib.fasteners). Fits come from printer.toml, never from here, and depend on the
pair. A bore takes the real (metal) shaft: `fit="press"` adds `shaft_press_mm` on the diameter (a
knob pressed on), `fit="slide"` adds `shaft_slide_mm` (a hub held by a set screw against the flat).
A stub is printed plastic, so it takes the printed-pin fits `press_fit_mm` / `slide_fit_mm`. A bore
grows the profile by half of its clearance on every side, a stub shrinks by half of its own. The
`shaft` coupon (cadlib.coupon) steps the bore's clearance on the real shaft.

Tools follow cadlib.fasteners: a bore is a cutter from Z = +EPS down to Z = −depth, its mouth at
Z = 0 with a 45° lead-in that follows the profile; a stub stands from Z = 0 up, its tip chamfered.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from build123d import Circle, Cone, Cylinder, Face, Part, Plane, Polygon, Pos, Rectangle, Rot, extrude

from . import roles
from .config import Profile
from .fasteners import EPS, clearance_hole, nut_flats, nut_pocket, thread, vent_groove

LEAD_IN = 0.5        # the bore's 45° lead-in and the stub's tip chamfer, mm
FITS = ("press", "slide")


@dataclass(frozen=True)
class Shaft:
    name: str
    kind: str               # "d" (one flat), "knurl" (straight serrations), "square"
    d: float                # diameter, or the side of a square, mm
    flat: float = 0.0       # "d": across the flat (from the flat to the far side), mm
    teeth: int = 0          # "knurl": serrations
    depth: float = 0.0      # "knurl": serration depth, mm
    source: str = ""


SHAFTS: dict[str, Shaft] = {s.name: s for s in (
    Shaft("pot-6d", "d", 6.0, flat=4.5,
          source="6 mm D shaft of panel potentiometers and encoders, 4.5 across the flat (Alps RK09K, Bourns PTV09)"),
    Shaft("pot-6k18", "knurl", 6.0, teeth=18, depth=0.3,
          source="6 mm knurled shaft with 18 serrations (Alps RK09K); the serration depth is not given by the "
                 "makers and varies, 0.3 is typical: the shaft coupon settles the fit"),
    Shaft("nema17-5d", "d", 5.0, flat=4.5,
          source="5 mm D-cut shaft of NEMA 17 steppers, 4.5 across the flat (17HS series data sheets)"),
    Shaft("n20-3d", "d", 3.0, flat=2.5,
          source="3 mm D shaft of N20 micro gear motors, 2.5 across the flat"),
    Shaft("square-8", "square", 8.0,
          source="8 mm square spindle of door handles (DIN 18273)"),
)}


def shaft(name: str) -> Shaft:
    try:
        return SHAFTS[name]
    except KeyError:
        raise ValueError(f"no shaft {name!r}, there are: {', '.join(SHAFTS)}") from None


def section(s: Shaft, grow: float) -> Face:
    """The shaft's cross-section in XY about the axis, every side moved out by `grow` (in when < 0).
    A D's flat faces +Y."""
    r = s.d / 2 + grow
    if s.kind == "d":
        y_flat = s.flat - s.d / 2 + grow
        return (Circle(r) - Pos(0, y_flat + 2 * r) * Rectangle(4 * r, 4 * r)).faces()[0]
    if s.kind == "square":
        return Rectangle(s.d + 2 * grow, s.d + 2 * grow).faces()[0]
    if s.kind == "knurl":
        root = r - s.depth
        pts = []
        for k in range(2 * s.teeth):
            a = math.pi * k / s.teeth
            rad = r if k % 2 == 0 else root
            pts.append((rad * math.cos(a), rad * math.sin(a)))
        return Polygon(*pts).faces()[0]
    raise ValueError(f"shaft {s.name}: unknown kind {s.kind!r}")


def clearance(p: Profile, fit: str) -> float:
    """A bore's clearance on the diameter for the real shaft, from printer.toml."""
    _check_fit(fit)
    return p.shaft_press_mm if fit == "press" else p.shaft_slide_mm


def stub_clearance(p: Profile, fit: str) -> float:
    """A printed stub's clearance on the diameter: the printed-pin fits, from printer.toml."""
    _check_fit(fit)
    return p.press_fit_mm if fit == "press" else p.slide_fit_mm


def _check_fit(fit: str) -> None:
    if fit not in FITS:
        raise ValueError(f"fit {fit!r}: {' or '.join(FITS)}")


def bore(s: Shaft, p: Profile, depth: float, fit: str = "press", *, set_screw: str | None = None,
         hub_r: float | None = None, c: float | None = None, vent: bool = False) -> Part:
    """A cutter for a hole the real shaft `s` goes into, `depth` deep, with a lead-in at the mouth.

    `c` overrides the fit's clearance (the coupon steps it). `set_screw` ("M3"): a screw hole along +Y
    onto the flat at mid-depth, out through a hub of radius `hub_r`, and a nut pocket in the hub's wall
    with a slot up to the mouth to drop the nut in. `vent`: a groove down the wall on -X lets the air
    out of a blind bore as the shaft goes in (a D shaft's flat on +Y vents it partly already)."""
    c = clearance(p, fit) if c is None else c
    hole = Pos(0, 0, -depth) * extrude(section(s, c / 2), amount=depth + EPS)
    # the lead-in follows the profile: grown by LEAD_IN at the mouth, narrowing at 45° to the bore
    hole += Pos(0, 0, EPS) * extrude(section(s, c / 2 + LEAD_IN), amount=LEAD_IN + EPS, dir=(0, 0, -1), taper=45)
    if vent:
        hole += vent_groove(s.d + c, depth, p, 180.0)
    # the bore's own faces take its fit; the set screw's hole below registers itself as a free fit
    roles.mark_tool(hole, "mating", fit, source="shafts.bore")
    if set_screw is None:
        return hole
    if s.kind != "d":
        raise ValueError(f"shaft {s.name}: a set screw needs a flat to bear on (a D shaft)")
    if hub_r is None:
        raise ValueError("a set screw goes out through the hub: give hub_r, the hub's radius "
                         f"(at least {min_hub_r(s, p, set_screw, fit, c):.1f} mm)")
    m = thread(set_screw)
    screw_d = float(set_screw.upper().lstrip("M"))       # the screw's tip bears on the flat: its nominal size
    chord = 2 * math.sqrt(max((s.d / 2) ** 2 - (s.flat - s.d / 2) ** 2, 0.0))
    if screw_d > chord + 0.05:
        raise ValueError(f"shaft {s.name}: a {set_screw} screw is wider than the flat ({chord:.1f} mm across): "
                         "take a smaller screw")
    nut_w, nut_m, y_flat, y_far = _nut(s, p, set_screw, c)
    if hub_r < min_hub_r(s, p, set_screw, fit, c) - 1e-9:
        raise ValueError(f"a {set_screw} nut needs a wall round its corners: hub_r {hub_r:g} is under "
                         f"{min_hub_r(s, p, set_screw, fit, c):.2f} mm")
    if depth / 2 < nut_w / math.sqrt(3) + p.min_wall_mm:
        raise ValueError(f"a {set_screw} nut at mid-depth needs the bore {2 * (nut_w / math.sqrt(3) + p.min_wall_mm):.1f} "
                         f"mm deep, it is {depth:g}")
    z = -depth / 2
    hole += Pos(0, 0, z) * Rot(90, 0, 0) * clearance_hole(set_screw, hub_r + 1, p)
    pocket = nut_pocket(set_screw, p, depth=nut_m, slot=depth / 2 + m.nut_s)
    hole += Plane(origin=(0, y_far, z), x_dir=(0, 0, 1), z_dir=(0, 1, 0)) * pocket
    return hole


def _nut(s: Shaft, p: Profile, size: str, c: float) -> tuple[float, float, float, float]:
    """(pocket width across the nut's flats, pocket thickness, the flat's y, the pocket's outer y)."""
    m = thread(size)
    nut_w = nut_flats(size, p)                            # as cadlib.fasteners.nut_pocket cuts it
    nut_m = m.nut_m + p.layer_mm
    y_flat = s.flat - s.d / 2 + c / 2
    return nut_w, nut_m, y_flat, y_flat + p.min_wall_mm + nut_m


def min_hub_r(s: Shaft, p: Profile, size: str, fit: str = "slide", c: float | None = None) -> float:
    """The smallest hub radius that keeps a wall round a set screw's nut pocket (its outer corners)."""
    c = clearance(p, fit) if c is None else c
    nut_w, _, _, y_far = _nut(s, p, size, c)
    return math.hypot(nut_w / 2, y_far) + p.min_wall_mm


def stub(s: Shaft, p: Profile, length: float, fit: str = "slide") -> Part:
    """A printed shaft of the profile, shrunk by the fit's clearance, standing from Z = 0, its tip
    chamfered so it finds the bore."""
    if length <= 2 * LEAD_IN:
        raise ValueError(f"stub length {length:g} mm: at least {2 * LEAD_IN:g} for the tip's chamfer")
    c = stub_clearance(p, fit)
    body = extrude(section(s, -c / 2), amount=length)
    r = s.d / 2 * math.sqrt(2) + 1.0                      # beyond every corner of the profile
    cap = Pos(0, 0, (length - LEAD_IN) / 2) * Cylinder(r, length - LEAD_IN)
    far = (s.d / 2 - c / 2) * (math.sqrt(2) if s.kind == "square" else 1.0)   # the profile's farthest point
    cap += Pos(0, 0, length - LEAD_IN / 2) * Cone(far, far - LEAD_IN, LEAD_IN)      # 45° at the tip
    return roles.mark_tool(body & cap, "mating", fit, source="shafts.stub", boss=True)
