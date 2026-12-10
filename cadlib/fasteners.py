"""Fastener tools to subtract from a part: holes, countersinks, counterbores, nuts, inserts.

Convention: every tool stands with its top at Z=0 and goes down (−Z): that's the side the screw
enters from. Put it on a surface like this: `body -= Pos(x, y, z_surface) * clearance_hole("M4", 5, p)`.
For a side face turn the tool: `Pos(...) * Rot(0, 90, 0) * ...` (the entry faces −X).

Tolerances come from the printer profile (printer.toml), not from code.

Every hole tool registers its round faces as `mating` faces (cadlib.roles): `free` for screw holes and
nut pockets, `press` for heat-set inserts. A nut pocket's faces are planes, which no signature matches.

Printing (opt-in, today's shapes stay the default):
- `up=(x, y, 0)`: the direction that is up on the bed, in the tool's own axes before you turn it.
  A hole lying along the bed then gets a 45° roof (a teardrop), a nut pocket a 45° roof over its
  top flat, so nothing needs support and the top doesn't sag. Leave it off for holes that must stay round.
- `bridge="stepped"` on `counterbore_hole` and `nut_pocket`, for a pocket whose entry face lies on
  the bed: the first layer above the pocket keeps a slot as wide as the screw hole, the next a
  square, so every layer bridges straight between solid edges. `"sacrificial"` leaves a two-layer
  membrane to pierce after printing instead. Without `bridge` the tool registers a bridge candidate
  (cadlib.rules): the build's `sacrificial_bridge` rule leaves that membrane where the step ends up
  facing down on the bed.
- `vent=True` on blind holes something is pressed into (`insert_hole`, and `locate.press_holes`,
  `magnets.pocket`, `shafts.bore`): a groove down the hole's wall to the bottom lets the trapped air
  out, so the pin, magnet or shaft goes all the way in. `vent_groove` is the groove alone.

Checks for a model's `_validate` (they raise ValueError with what to change):
- `check_engagement(size, depth)`: a screw holds in plastic when it goes in at least 2 × its
  diameter; `self_tap_hole` notes it in the report when its pilot is shorter.
- `check_screw_access(body, at, into, size)`: a screwdriver needs `ACCESS_MM` from the screw's
  axis to the nearest wall along its way in, or a tool channel. `at` is the hole's mouth on the
  part's surface, so a counterbore below it is not in the way (a recessed entry helps).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from build123d import (Box, CenterArc, Cone, Cylinder, Face, Line, Part, Pos, RegularPolygon, Rot, Wire,
                       extrude, loft)

from . import roles, rules
from .config import Profile
from .style.log import note

EPS = 0.01  # tools stick out of the surface this much so the boolean leaves no skin


@dataclass(frozen=True)
class Metric:
    d: float              # nominal thread diameter
    clear_fine: float     # clearance hole, fine series — ISO 273 (fine)
    head_d: float         # socket head cap screw head — ISO 4762 (dk max)
    head_h: float         # head height — ISO 4762 (k max)
    cbore_d: float        # counterbore for ISO 4762 — DIN 974-1 (series 1)
    csk_d: float          # countersink for a 90° countersunk head — ISO 15065 (= theoretical dk max, ISO 7046-1)
    nut_s: float          # nut across flats — ISO 4032 (s)
    nut_m: float          # nut height — ISO 4032 (m max)
    insert_d: float | None  # heat-set insert hole — D3 from the CNC Kitchen and ruthex tables (for a printed hole); None = not described
    insert_l: float | None  # heat-set insert length (typical)


# Reference sizes, mm. Sources: ISO 273:1979, ISO 4762:2004, DIN 974-1:2008,
# ISO 7046-1:2011 and ISO 15065:2005, ISO 4032:2012. The countersink follows the head's theoretical
# dk (6.3 for M3): the actual head is smaller (5.5) because of its cylindrical land, and a
# countersink sized to it would be shallow, leaving the head 0.4–0.5 mm proud. Inserts differ by
# maker: measure yours with a caliper and pass hole_d/length explicitly if they differ.
METRIC: dict[str, Metric] = {
    "M2":   Metric(2.0, 2.2, 3.8, 2.0, 4.3, 4.4, 4.0, 1.6, 3.2, 4.0),
    "M2.5": Metric(2.5, 2.7, 4.5, 2.5, 5.0, 5.5, 5.0, 2.0, 4.0, 5.7),
    "M3":   Metric(3.0, 3.2, 5.5, 3.0, 6.0, 6.3, 5.5, 2.4, 4.0, 5.7),
    "M4":   Metric(4.0, 4.3, 7.0, 4.0, 8.0, 9.4, 7.0, 3.2, 5.6, 8.1),
    "M5":   Metric(5.0, 5.3, 8.5, 5.0, 10.0, 10.4, 8.0, 4.7, 6.4, 9.5),
    "M6":   Metric(6.0, 6.4, 10.0, 6.0, 11.0, 12.6, 10.0, 5.2, None, None),
}

# Hex head bolts (ISO 4017 / DIN 933) have the same across-flats size as the ISO 4032 nut for M3–M6,
# so nut_pocket(size, p, depth=HEX_HEAD_K[size] + ...) also holds a bolt head.
HEX_HEAD_K: dict[str, float] = {"M3": 2.0, "M4": 2.8, "M5": 3.5, "M6": 4.0}   # head height k, ISO 4017


def metric(size: str) -> Metric:
    key = size.upper()
    if key not in METRIC:
        raise ValueError(f"fastener {size} isn't described, there are: {', '.join(METRIC)}")
    return METRIC[key]


@dataclass(frozen=True)
class Inch:
    d: float              # nominal thread diameter, mm
    clear_fine: float     # close-fit clearance hole — ASME B18.2.8 (close)
    nut_s: float          # hex nut across flats — ASME B18.2.2 (max)
    nut_m: float          # hex nut height — ASME B18.2.2 (max)


# Inch sizes, only where a bought part needs them. 1/4"-20 UNC is the camera and tripod screw:
# close-fit clearance 17/64" (ASME B18.2.8), nut 7/16" across flats and 0.226" high (ASME B18.2.2).
INCH: dict[str, Inch] = {
    "1/4-20": Inch(6.35, 6.747, 11.1125, 5.740),
}


def thread(size: str) -> Metric | Inch:
    """A metric size (M4) or an inch one (1/4-20): what clearance holes and nut pockets need."""
    if size in INCH:
        return INCH[size]
    if size.upper() in METRIC:
        return METRIC[size.upper()]
    raise ValueError(f"fastener {size} isn't described, there are: {', '.join([*METRIC, *INCH])}")


# --- sizes with the profile's clearance: models take these instead of adding it by hand ---

def clearance_d(size: str, p: Profile) -> float:
    """A screw's clearance hole: ISO 273 fine (ASME close fit for inch) + `hole_clearance_mm`."""
    return thread(size).clear_fine + p.hole_clearance_mm


def cbore_d(size: str, p: Profile) -> float:
    """The counterbore for an ISO 4762 socket head + `hole_clearance_mm`."""
    return metric(size).cbore_d + p.hole_clearance_mm


def csk_d(size: str, p: Profile) -> float:
    """The top of a 90° countersink (ISO 15065) + `hole_clearance_mm`."""
    return metric(size).csk_d + p.hole_clearance_mm


def nut_flats(size: str, p: Profile) -> float:
    """A nut pocket across its flats: ISO 4032 s + `slide_fit_mm`."""
    return thread(size).nut_s + p.slide_fit_mm


def nut_corners(size: str, p: Profile) -> float:
    """A nut pocket across its corners."""
    return 2 * nut_flats(size, p) / 3 ** 0.5


def wood_clearance_d(d: float, p: Profile) -> float:
    """The hole a wood screw of diameter d passes through freely."""
    return d + WOOD_SCREW_CLEARANCE + p.hole_clearance_mm


def wood_head_d(d: float, p: Profile, head_d: float | None = None) -> float:
    """The countersink top for a wood screw's head: DIN 7997 dk, or a measured `head_d`."""
    if head_d is None:
        if d not in WOOD_SCREW_HEAD:
            raise ValueError(f"wood screw {d} mm isn't described, there are: {', '.join(f'{k:g}' for k in WOOD_SCREW_HEAD)}; or pass head_d")
        head_d = WOOD_SCREW_HEAD[d]
    return head_d + p.hole_clearance_mm


BRIDGES = ("stepped", "sacrificial")

Up = Sequence[float] | None


def _up_angle(up: Up) -> float | None:
    """The angle of `up` in the tool's XY plane, degrees; None without one."""
    if up is None:
        return None
    x, y, z = (float(v) for v in up)
    if math.hypot(x, y) < 1e-9 or abs(z) > 1e-6 * max(1.0, math.hypot(x, y)):
        raise ValueError(f"up={tuple(up)}: it must lie across the hole (Z = 0 in the tool's axes), "
                         "e.g. (0, 1, 0)")
    return math.degrees(math.atan2(y, x))


def _teardrop(d: float, angle: float) -> Face:
    """A circle of diameter d with a 45° roof whose apex (r·√2 out) points at `angle` degrees."""
    r = d / 2
    a = math.radians(angle)
    arc = CenterArc((0, 0), r, angle + 45, 270)
    apex = (r * math.sqrt(2) * math.cos(a), r * math.sqrt(2) * math.sin(a))
    return Face(Wire([arc, Line(arc @ 1, apex), Line(apex, arc @ 0)]))


def _down_cylinder(d: float, depth: float, up: Up = None) -> Part:
    """A cylinder from Z=+EPS down to Z=−depth; a teardrop prism with `up`."""
    angle = _up_angle(up)
    if angle is None:
        return Pos(0, 0, (EPS - depth) / 2) * Cylinder(d / 2, depth + EPS)
    return Pos(0, 0, -depth) * extrude(_teardrop(d, angle), amount=depth + EPS)


def _mating(tool: Part, fit: str, name: str) -> Part:
    """Register the tool's round faces as `mating` with `fit` (cadlib.roles) and return it unchanged."""
    return roles.mark_tool(tool, "mating", fit, source=f"fasteners.{name}")


def _check_bridge(bridge: str | None, up: Up) -> None:
    if bridge is None:
        return
    if bridge not in BRIDGES:
        raise ValueError(f"bridge={bridge!r}: {' or '.join(BRIDGES)}")
    if up is not None:
        raise ValueError("a bridge is for a pocket whose entry lies on the bed (a vertical hole), "
                         "up is for a hole along the bed: give one of them")


def _stepped_layers(top: float, span: float, hole_d: float, layer: float) -> Part:
    """Under a pocket's floor at Z = −top: a slot `span` long (X) and `hole_d` wide for one layer,
    then a `hole_d` square for the next, so both layers bridge between solid edges."""
    slot = Pos(0, 0, -top - layer / 2 + EPS / 2) * Box(span, hole_d, layer + EPS)
    square = Pos(0, 0, -top - 1.5 * layer + EPS / 2) * Box(hole_d, hole_d, layer + EPS)
    return slot + square


def clearance_hole(size: str, depth: float, p: Profile, up: Up = None) -> Part:
    """Through or blind hole for a screw: ISO 273 fine (ASME close fit for inch) + the printer's clearance."""
    return _mating(_down_cylinder(clearance_d(size, p), depth, up), "free", "clearance_hole")


def counterbore_hole(size: str, depth: float, p: Profile, head_depth: float | None = None,
                     up: Up = None, bridge: str | None = None) -> Part:
    """Hole with a counterbore for an ISO 4762 socket head (the head sits flush).

    `bridge` ("stepped" or "sacrificial") when the head's side lies on the bed."""
    _check_bridge(bridge, up)
    m = metric(size)
    head_depth = m.head_h + p.layer_mm if head_depth is None else head_depth
    hole_d, cb_d = clearance_d(size, p), cbore_d(size, p)
    head = _down_cylinder(cb_d, head_depth, up)
    if bridge == "sacrificial":
        membrane = head_depth + rules.MEMBRANE_LAYERS * p.layer_mm
        hole = head + Pos(0, 0, -membrane) * _down_cylinder(hole_d, depth - membrane)
    else:
        hole = _down_cylinder(hole_d, depth, up) + head
    if bridge == "stepped":
        hole += _stepped_layers(head_depth, cb_d, hole_d, p.layer_mm)
    if bridge is None:   # the sacrificial_bridge rule closes it when it prints upside down
        rules.bridge_candidate(hole, through_d=hole_d, source="fasteners.counterbore_hole")
    return _mating(hole, "free", "counterbore_hole")


def countersunk_hole(size: str, depth: float, p: Profile, up: Up = None) -> Part:
    """Hole for a 90° countersunk screw: a cone from the head diameter down to the hole."""
    return _mating(_countersink(clearance_d(size, p), csk_d(size, p), depth, up), "free", "countersunk_hole")


# Countersunk wood/plug screws with a 90° head: d → head diameter dk.
# Source: DIN 7997 (countersunk wood screws), dk ≈ 2·d. Heads of different brands differ by
# ±0.5 mm: measure if you can and pass head_d explicitly.
WOOD_SCREW_HEAD: dict[float, float] = {3.0: 6.0, 3.5: 7.0, 4.0: 8.0, 4.5: 9.0, 5.0: 10.0, 6.0: 12.0}
WOOD_SCREW_CLEARANCE = 0.4  # added to the thread diameter, like ISO 273 fine, so the thread passes freely and doesn't tear the plastic


def wood_screw_countersunk_hole(d: float, depth: float, p: Profile, head_d: float | None = None,
                                up: Up = None) -> Part:
    """Through hole for a countersunk wood screw of diameter d (mm): the thread passes freely, the head sits flush."""
    return _mating(_countersink(wood_clearance_d(d, p), wood_head_d(d, p, head_d), depth, up), "free",
                   "wood_screw_countersunk_hole")


def _countersink(hole_d: float, head_d: float, depth: float, up: Up = None) -> Part:
    cone_h = (head_d - hole_d) / 2  # 90°: the height equals the difference of the radii
    angle = _up_angle(up)
    if angle is None:
        cone = Pos(0, 0, -cone_h / 2 + EPS / 2) * Cone(hole_d / 2, head_d / 2 + EPS, cone_h + EPS)
    else:   # the cone's roof: lofted from the head's teardrop down to the hole's
        cone = loft([Pos(0, 0, EPS) * _teardrop(head_d + 2 * EPS, angle),
                     Pos(0, 0, -cone_h) * _teardrop(hole_d, angle)])
    return _down_cylinder(hole_d, depth, up) + cone


def chamfer_ring(d: float, size: float | None = None) -> Part:
    """Chamfer on the edge of a hole of diameter d: 45°, `size` wide (eases entry, removes the lip).

    Default max(0.6, 0.1·d): a lead-in that grows with the hole (DFMA, insertion of round parts)."""
    size = max(0.6, 0.1 * d) if size is None else size
    return Pos(0, 0, -size / 2 + EPS / 2) * Cone(d / 2, d / 2 + size + EPS, size + EPS)


def nut_pocket(size: str, p: Profile, depth: float | None = None, slot: float = 0.0,
               up: Up = None, bridge: str | None = None) -> Part:
    """Hexagonal pocket for an ISO 4032 nut (flats along X).

    slot > 0 extends the pocket sideways along +X by that length: a slot to slide the nut in from the side.
    `up` (a pocket in a side face) keeps a flat across `up` and roofs it at 45°: the side flats are
    then 60° from horizontal, a corner up would leave 30° roof faces; `bridge` ("stepped" or
    "sacrificial") is for a pocket whose entry lies on the bed: the layers above it span to the
    screw's clearance hole (the screw hole itself is a separate `clearance_hole`).
    """
    _check_bridge(bridge, up)
    angle = _up_angle(up)
    if angle is not None and slot > 0:
        raise ValueError("a side slot under a nut pocket printed on its side would be a flat ceiling: "
                         "drop the slot or the up")
    m = thread(size)
    s = nut_flats(size, p)
    depth = m.nut_m + p.layer_mm if depth is None else depth
    # RegularPolygon takes the circumscribed circle, s = 2·R·cos30°. Vertices at 0° and 180°, so the
    # flats run along X; with `up` a flat faces up and gets a 45° roof.
    big_r = s / (3 ** 0.5)
    hexagon = RegularPolygon(big_r, 6)
    if angle is not None:
        # one outline, up = +Y before turning: the hexagon with its top flat replaced by a 45° roof
        h = big_r / 2
        # counter-clockwise, so the face's normal is +Z and the extrusion runs up from −depth
        outline = [(big_r, 0), (h, s / 2), (0, s / 2 + h), (-h, s / 2), (-big_r, 0), (-h, -s / 2), (h, -s / 2)]
        hexagon = Rot(0, 0, angle - 90) * Face(Wire.make_polygon([(x, y, 0) for x, y in outline]))
    pocket = Pos(0, 0, -depth) * extrude(hexagon, amount=depth + EPS)
    if slot > 0:
        pocket += Pos(slot / 2, 0, (EPS - depth) / 2) * Box(slot, s, depth + EPS)
    if bridge == "stepped":
        pocket += _stepped_layers(depth, nut_corners(size, p), clearance_d(size, p), p.layer_mm)
    if bridge is None:   # the sacrificial_bridge rule closes the screw hole when it prints upside down
        rules.bridge_candidate(pocket, through_d=clearance_d(size, p), source="fasteners.nut_pocket")
    return _mating(pocket, "free", "nut_pocket")


# A pilot hole for a metric screw to tap its own thread in the plastic: about the thread's minor
# diameter d − 1.0825·P (ISO 724), rounded up so the printed wall does not crack.
# Holds well in a softer plastic (PETG); for frequent disassembly a heat-set insert is better.
# M3 from the pilot coupon 2026-12-03 (PLA): 2.8 tight self-tapping, 2.9 freer; 2.6 was too tight.
# The other sizes are not measured yet (they stay at about 0.87 d, which is tight in PLA).
SELF_TAP_D: dict[str, float] = {"M2": 1.7, "M2.5": 2.1, "M3": 2.8, "M4": 3.4, "M5": 4.3}


def self_tap_hole(size: str, depth: float, up: Up = None) -> Part:
    """A blind pilot hole for a screw that taps its own thread in the plastic (no insert)."""
    key = size.upper()
    if key not in SELF_TAP_D:
        raise ValueError(f"self-tapping pilot for {size} isn't described, there are: {', '.join(SELF_TAP_D)}")
    d = SELF_TAP_D[key]
    if depth < ENGAGE_D * nominal_d(key) - 1e-9:
        note("fasteners", f"self_tap_hole {key} {depth:g} mm deep: under {ENGAGE_D:g} × d = "
                          f"{ENGAGE_D * nominal_d(key):g} mm, the screw may strip the plastic")
    return _mating(_down_cylinder(d, depth, up) + chamfer_ring(d, 0.3), "free", "self_tap_hole")


def vent_width(p: Profile) -> float:
    """A vent groove's width and depth into the wall: two lines, at least 1 mm, so it stays open."""
    return max(1.0, 2 * p.nozzle_mm)


def vent_groove(d: float, depth: float, p: Profile, angle: float = 0.0) -> Part:
    """A square groove down the wall of a Ø`d` hole, `depth` deep, at `angle` degrees from +X about Z:
    the air under a pressed-in part escapes up it. Top at Z = 0, to subtract with the hole."""
    w = vent_width(p)
    groove = Pos(d / 2 + w / 2 - EPS, 0, (EPS - depth) / 2) * Box(w + 2 * EPS, w, depth + EPS)
    return Rot(0, 0, angle) * groove


def insert_hole(size: str, p: Profile, hole_d: float | None = None, length: float | None = None, extra: float = 1.0,
                up: Up = None, vent: bool = False) -> Part:
    """Hole for a heat-set insert: the maker's diameter, depth = insert length + `extra` for displaced plastic.

    No printer clearance is added: the makers' D3 is meant for a printed hole, and the insert has to
    melt into the wall rather than slide in. p is kept for a uniform signature.
    """
    m = metric(size)
    d = m.insert_d if hole_d is None else hole_d
    length = m.insert_l if length is None else length
    if d is None or length is None:
        raise ValueError(f"insert size for {size} isn't described: measure the insert and pass hole_d and length")
    hole = _down_cylinder(d, length + extra, up) + chamfer_ring(d, 0.4)
    if vent:
        hole += vent_groove(d, length + extra, p)
    return _mating(hole, "press", "insert_hole")


# --- checks for _validate ------------------------------------------------------------

ENGAGE_D = 2.0          # a screw into plastic engages at least this many diameters (Smyth)
ACCESS_MM = 16.0        # from a screw's axis to the nearest wall along the driver's way in (DFMA)
ACCESS_REACH = 50.0     # how far out from the entry the driver's way is looked at, mm


def nominal_d(size: str) -> float:
    """A metric screw's nominal diameter: "M3" -> 3.0."""
    try:
        return float(size.upper().lstrip("M"))
    except ValueError:
        raise ValueError(f"{size!r} is not a metric size like M3") from None


def check_engagement(size: str, depth: float, name: str = "") -> None:
    """Raise if a screw goes into plastic less than ENGAGE_D × its diameter (it strips)."""
    need = ENGAGE_D * nominal_d(size)
    if depth < need - 1e-9:
        what = f"{name} " if name else ""
        raise ValueError(f"{what}{size} screw engages {depth:g} mm: at least {need:g} ({ENGAGE_D:g} × d), "
                         "or use a heat-set insert or a nut")


def screw_clearance(body: Part, at: Sequence[float], into: Sequence[float], *, core_d: float = 0.0,
                    reach: float = ACCESS_REACH, need: float = ACCESS_MM) -> float:
    """The free radius round a screw's axis along the driver's way in: from `at` (the hole's mouth on
    the part) back out against `into` (the direction the screw goes), `reach` long. The way widens at
    45° from the mouth to the tested radius, then runs straight: the driver's shaft is thin at the
    tip and the hand is higher, so a low fillet beside the mouth is no obstacle but a tall wall is.
    Nothing of `body` inside `core_d` counts. Capped at `need`; to 0.25 mm."""
    import numpy as np
    from build123d import Plane

    a, d = np.asarray(at, float), np.asarray(into, float)
    d = d / np.linalg.norm(d)
    out = Plane(origin=tuple(a), z_dir=tuple(-d))          # +Z of this plane points out of the part

    r0 = max(core_d / 2, 1.0)                              # the way's radius at the mouth

    def hit(r: float) -> bool:
        if r <= r0:
            return False
        flare = r - r0                                       # 45°: as high as it widens
        way = out * (Pos(0, 0, EPS + flare / 2) * Cone(r0, r, flare)
                     + Pos(0, 0, EPS + flare + (reach - flare) / 2) * Cylinder(r, max(reach - flare, EPS)))
        if core_d > 0:
            way -= out * Pos(0, 0, reach / 2) * Cylinder(core_d / 2, reach + 2 * EPS)
        return (body & way).volume > 1e-6

    if not hit(need):
        return need
    lo, hi = core_d / 2, need
    while hi - lo > 0.25:
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if hit(mid) else (mid, hi)
    return lo


def check_screw_access(body: Part, at: Sequence[float], into: Sequence[float], size: str,
                       *, core_d: float = 0.0, need: float = ACCESS_MM, name: str = "") -> None:
    """Raise if a wall stands nearer than `need` to a screw's axis on the driver's way in, from the
    hole's mouth `at` (on the part's surface) back out against `into`. `core_d`: a Ø round the axis
    to ignore (a boss the driver goes through)."""
    free = screw_clearance(body, at, into, core_d=core_d, need=need)
    if free < need:
        what = f"{name} " if name else ""
        raise ValueError(f"{what}{size} screw at {tuple(round(float(v), 2) for v in at)}: a wall {free:.1f} mm "
                         f"from its axis, a screwdriver wants {need:g}. Move the screw or open a tool channel")
