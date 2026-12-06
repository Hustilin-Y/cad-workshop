"""A bayonet: lugs on a plug, L-slots in its socket, a quarter-turn or less to lock (Norman).

    b = Bayonet(d=40, p=p)                 # plug Ø40, three lugs, 30° to lock, turning clockwise seen from the mouth
    plug += Pos(0, 0, z_lugs) * lugs(b)    # the lugs' bottom at z = 0, round the plug's axis (Z)
    socket -= Pos(0, 0, z_mouth) * slots(b)   # mouth at z = 0, going down (-Z)

The plug goes into the socket mouth-first: each lug drops down its entry, then the plug turns
clockwise (seen looking into the mouth, from +Z) along the channel to the end stop. Over the last
of the turn the channel's ceiling ramps down at RAMP_DEG, so the locked lug is wedged against the
floor: no play up and down, and the slope is under the friction angle, so it does not
turn itself loose (test plate 2026-12-05: a channel a gap taller than the lug, with a 0.3 mm detent
bump, wobbled up and down and unscrewed itself, the bump never clicked). The roof's 45° underside
sags and the bore prints small, so the printed pair is tighter than the model: v3, 2026-12-05, jammed
6° into the turn, where the model still left 0.16 mm, at preloads 0, 0.1 and 0.2 alike. So the model
leaves `lock_gap` over the lug at the end of the turn and the print closes it: v4, 2026-12-06, .10
and .15 jammed on the way, .20 closed tight with no play (`bayonet_lock_gap_mm`, printer.toml).

From Norman, The Design of Everyday Things:
- Key only when the orientation matters (`keyed=True`: the first lug and its entry are half as wide
  again, so it goes in one way only). Otherwise equal lugs, nothing to get wrong.
- A felt end: an end stop, and the wedge tightening as the plug turns (`lock_gap`).
- The entry is chamfered so a lug finds its slot. Put an index mark on both halves (cadlib.marks).

Printing: the plug stands with its lugs' 45° undersides, the socket stands mouth up and the channel's
roof rises at 45° from its outer wall towards the bore, so neither needs support. The plug turns, so the gaps are
p.print_in_place_gap_mm, and the channel is as tall as the lug plus a gap above and below until
the wedge.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from build123d import Cone, Cylinder, Part, Polygon, Pos, Rot, Solid, Vector, Wire, extrude

from .config import Profile

EPS = 0.01
KEY_WIDTH = 1.5          # a keyed bayonet's first lug, as a share of the others
SEG_DEG = 3.0            # arcs are drawn with points this far apart
CHAMFER = 1.0            # the socket mouth's 45° lead-in, mm
RAMP_DEG = 10.0          # the wedge's slope round the channel: under PLA's friction angle (μ 0.32, 17.7°),
                         # so a locked plug does not turn itself loose


@dataclass(frozen=True)
class Bayonet:
    d: float                     # the plug's diameter (the socket's bore is d + 2 gap)
    p: Profile = field(repr=False)
    lugs: int = 3
    lug_w: float | None = None   # a lug's width round the rim, mm (default d / 6)
    lug_h: float = 1.5           # how far a lug stands out, mm
    lug_t: float = 3.0           # a lug's height along the axis at its outer edge, mm
    turn: float = 30.0           # degrees from entry to locked
    entry_depth: float = 6.0     # from the socket's mouth to the channel's floor, mm
    keyed: bool = False
    lock_gap: float | None = None  # the model's clearance over the lug at the end of the turn, mm, which
                                   # the print closes; default p.bayonet_lock_gap_mm (printer.toml)

    def __post_init__(self):
        if self.lock_gap is None:
            object.__setattr__(self, "lock_gap", self.p.bayonet_lock_gap_mm)

    @property
    def gap(self) -> float:
        # the plug turns in its socket: the print-in-place gap, not the slide fit (test plate 2026-12-05:
        # with the slide fit the lugs went down their entries but would not turn)
        return self.p.print_in_place_gap_mm

    @property
    def width(self) -> float:
        return self.d / 6 if self.lug_w is None else self.lug_w

    def lug_widths(self) -> list[float]:
        w = self.width
        return [w * KEY_WIDTH if (self.keyed and i == 0) else w for i in range(self.lugs)]

    def angles(self) -> list[float]:
        """Each lug's centre, degrees from +X, counter-clockwise."""
        return [360.0 * i / self.lugs for i in range(self.lugs)]


def _deg(width: float, r: float) -> float:
    return math.degrees(width / r)


def _sector(r_in: float, r_out: float, a0: float, a1: float, z0: float, z1: float) -> Part:
    """An annular sector between radii r_in and r_out, from a0 to a1 degrees, z0 to z1."""
    n = max(2, math.ceil((a1 - a0) / SEG_DEG))
    arc = [a0 + (a1 - a0) * k / n for k in range(n + 1)]
    pts = [(r_out * math.cos(math.radians(a)), r_out * math.sin(math.radians(a))) for a in arc]
    pts += [(r_in * math.cos(math.radians(a)), r_in * math.sin(math.radians(a))) for a in reversed(arc)]
    return Pos(0, 0, z0) * extrude(Polygon(*pts, align=None), amount=z1 - z0)


def check(b: Bayonet) -> None:
    """Raise when the lugs, their entries and channels don't fit round the rim, or a lug is too thin."""
    p, r = b.p, b.d / 2
    if b.lugs < 2:
        raise ValueError("bayonet: at least two lugs (one would tilt)")
    if b.lug_h < 2 * p.nozzle_mm or b.lug_t < 3 * p.layer_mm:
        raise ValueError(f"bayonet: a lug {b.lug_h:g} × {b.lug_t:g} mm is too small to print and to hold")
    spacing = 360.0 / b.lugs
    for w in b.lug_widths():
        need = _deg(w + 2 * b.gap, r) + b.turn + _deg(w + 2 * b.gap, r)   # entry, travel, the lug locked
        if need >= spacing - _deg(2 * p.min_wall_mm, r):
            raise ValueError(f"bayonet: {b.lugs} lugs {w:g} mm wide turning {b.turn:g}° need {need:.0f}° each, "
                             f"there are {spacing:.0f}: fewer or narrower lugs, or a smaller turn")
    ramp = math.degrees((2 * b.gap - b.lock_gap) / math.tan(math.radians(RAMP_DEG)) / r)
    if b.lock_gap >= 2 * b.gap:
        raise ValueError(f"bayonet: lock_gap {b.lock_gap:g} leaves no ramp: under 2 gaps ({2 * b.gap:g})")
    if b.turn - ramp < _deg(min(b.lug_widths()) / 2, r):
        raise ValueError(f"bayonet: the wedge's ramp takes {ramp:.0f}° of the {b.turn:g}° turn, leaving under half a "
                         "lug locked: a larger turn or a larger lock_gap")
    if b.entry_depth < b.lug_t + b.lug_h + 2 * b.gap:
        raise ValueError(f"bayonet: entry_depth {b.entry_depth:g} is under the lug's {b.lug_t + b.lug_h:g} + gaps")


def lugs(b: Bayonet) -> Part:
    """The plug's lugs, their bottom at z = 0, round the axis (Z): add them to the plug. Each lug's
    underside is a 45° cone, so the plug prints standing without support, and its top a 45° cone the
    other way, lug_t high at its outer edge and lug_t + lug_h at the plug."""
    check(b)
    r = b.d / 2
    out = None
    for a, w in zip(b.angles(), b.lug_widths()):
        half = _deg(w, r) / 2
        top = b.lug_t + b.lug_h                           # at the plug's surface
        lug = _sector(r - 0.5, r + b.lug_h, a - half, a + half, 0, top)
        tall = top + 1.0                                  # radius r + z: a 45° underside from the plug's surface
        lug &= Pos(0, 0, -0.5) * Cone(r - 0.5, r - 0.5 + tall, tall, align=None)
        # and a 45° top, lug_t high at the lug's outer edge, parallel to the channel's roof: the wedge
        # bears on the whole face and centres the plug (a flat top met the roof along one edge only)
        lug &= Cone(r + b.lug_h + b.lug_t, r - 0.5, top + 0.5, align=None)
        out = lug if out is None else out + lug
    return out


def _channel(b: Bayonet, a0: float, a1: float, r_in: float, r_out: float, floor: float, height) -> Part:
    """A channel from a0 to a1 degrees, floor up to `height(angle)` at the outer wall, its roof rising
    at 45° from the outer wall to the bore: printed mouth up, each layer of the roof rests on the one
    below (test plate 2026-12-05: rising the other way it drooped). Ruled through radial sections, so
    a ceiling that changes with the angle is a smooth ramp, not steps."""
    rise = r_out - r_in
    n = max(2, math.ceil((a1 - a0) / SEG_DEG))
    wires = []
    for k in range(n + 1):
        a = a0 + (a1 - a0) * k / n
        c, s_ = math.cos(math.radians(a)), math.sin(math.radians(a))
        h = height(a)
        rz = [(r_in, floor), (r_out, floor), (r_out, h), (r_in, h + rise)]
        wires.append(Wire.make_polygon([Vector(r * c, r * s_, z) for r, z in rz], close=True))
    return Part(Solid.make_loft(wires, ruled=True).wrapped)


def slots(b: Bayonet) -> Part:
    """The socket's cutter, mouth at z = 0 going down: the bore (d + 2 gap) to the channel's floor,
    for each lug an entry from the mouth down to the channel, the channel turning clockwise
    (seen from +Z) by `turn` to an end stop, its ceiling ramping down over the last of the turn to
    wedge the lug against the floor (`lock_gap`), and a 45° chamfer round the mouth."""
    check(b)
    r, g = b.d / 2, b.gap
    r_in, r_out = r + g, r + b.lug_h + g
    floor = -b.entry_depth
    # ceiling heights at the outer wall; the lug's outer edge, a gap inside it, then has 2 gaps above it
    # free and `lock_gap` locked (the plug's bottom resting on the floor)
    free, locked = floor + b.lug_t + g, floor + b.lug_t + b.lock_gap - g
    ramp = math.degrees((free - locked) / math.tan(math.radians(RAMP_DEG)) / r)
    cut = Pos(0, 0, floor / 2 + EPS / 2) * Cylinder(r_in, b.entry_depth + EPS)
    for a, w in zip(b.angles(), b.lug_widths()):
        half = _deg(w + 2 * g, r) / 2
        lo = a - half - b.turn                               # the end stop
        r0, r1 = lo + b.turn - ramp, a - half                # the ramp, down towards the stop

        def height(t, r0=r0, r1=r1):
            if t <= r0:
                return locked
            if t >= r1:
                return free
            return locked + (free - locked) * (t - r0) / (r1 - r0)

        cut += _sector(r_in - EPS, r_out, a - half, a + half, floor, EPS)        # the entry, open at the mouth
        for c0, c1 in ((lo, r0), (r0, r1), (r1, a + half)):                    # locked, the ramp, the free run
            cut += _channel(b, c0, c1, r_in - EPS, r_out, floor, height)
    # the mouth's 45° chamfer last: fused before the channels, OCC dropped a roof whose top reached
    # into the chamfer's cone
    cut += Pos(0, 0, -CHAMFER) * Cone(r_in, r_in + CHAMFER + EPS, CHAMFER + EPS, align=None)
    return cut
