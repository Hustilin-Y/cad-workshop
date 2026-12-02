"""A bayonet: lugs on a plug, L-slots in its socket, a quarter-turn or less to lock (Norman).

    b = Bayonet(d=40, p=p)                 # plug Ø40, three lugs, 30° to lock, turning clockwise seen from the mouth
    plug += Pos(0, 0, z_lugs) * lugs(b)    # the lugs' bottom at z = 0, round the plug's axis (Z)
    socket -= Pos(0, 0, z_mouth) * slots(b)   # mouth at z = 0, going down (-Z)

The plug goes into the socket mouth-first: each lug drops down its entry, then the plug turns
clockwise (seen looking into the mouth, from +Z) along the channel to the end stop, where a small
detent bump clicks it into place.

From Norman, The Design of Everyday Things:
- Key only when the orientation matters (`keyed=True`: the first lug and its entry are half as wide
  again, so it goes in one way only). Otherwise equal lugs, nothing to get wrong.
- A felt end: an end stop plus a detent bump (`detent`, mm of interference, UNVERIFIED: coupon it).
- The entry is chamfered so a lug finds its slot. Put an index mark on both halves (cadlib.marks).

Printing: the plug stands with its lugs' 45° undersides, the socket stands mouth up: the channel's
roof is a short overhang the depth of a lug. Gaps are p.slide_fit_mm all round.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from build123d import Cone, Cylinder, Part, Polygon, Pos, Rot, extrude

from .config import Profile

EPS = 0.01
KEY_WIDTH = 1.5          # a keyed bayonet's first lug, as a share of the others
SEG_DEG = 3.0            # arcs are drawn with points this far apart
CHAMFER = 1.0            # the socket mouth's 45° lead-in, mm
BUMP_W = 1.0             # the detent bump's length round the channel, mm


@dataclass(frozen=True)
class Bayonet:
    d: float                     # the plug's diameter (the socket's bore is d + 2 gap)
    p: Profile = field(repr=False)
    lugs: int = 3
    lug_w: float | None = None   # a lug's width round the rim, mm (default d / 6)
    lug_h: float = 1.5           # how far a lug stands out, mm
    lug_t: float = 3.0           # a lug's height along the axis, mm
    turn: float = 30.0           # degrees from entry to locked
    entry_depth: float = 6.0     # from the socket's mouth to the channel's floor, mm
    keyed: bool = False
    detent: float = 0.3          # the bump's interference in the channel, mm (0: none)

    @property
    def gap(self) -> float:
        return self.p.slide_fit_mm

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
    if b.entry_depth < b.lug_t + 2 * b.gap:
        raise ValueError(f"bayonet: entry_depth {b.entry_depth:g} is under the lug's {b.lug_t:g} + gaps")


def lugs(b: Bayonet) -> Part:
    """The plug's lugs, their bottom at z = 0, round the axis (Z): add them to the plug. Each lug's
    underside is a 45° cone, so the plug prints standing without support."""
    check(b)
    r = b.d / 2
    out = None
    for a, w in zip(b.angles(), b.lug_widths()):
        half = _deg(w, r) / 2
        lug = _sector(r - 0.5, r + b.lug_h, a - half, a + half, 0, b.lug_t)
        tall = b.lug_t + 1.0                              # radius r + z: a 45° underside from the plug's surface
        lug &= Pos(0, 0, -0.5) * Cone(r - 0.5, r - 0.5 + tall, tall, align=None)
        out = lug if out is None else out + lug
    return out


def slots(b: Bayonet) -> Part:
    """The socket's cutter, mouth at z = 0 going down: the bore (d + 2 gap) to the channel's floor,
    for each lug an entry from the mouth down to the channel, the channel turning clockwise
    (seen from +Z) by `turn`, an end stop, a detent bump just short of the end, and a 45° chamfer
    round the mouth."""
    check(b)
    r, g = b.d / 2, b.gap
    r_in, r_out = r + g, r + b.lug_h + g
    floor = -b.entry_depth
    cut = Pos(0, 0, floor / 2 + EPS / 2) * Cylinder(r_in, b.entry_depth + EPS)
    cut += Pos(0, 0, -CHAMFER) * Cone(r_in, r_in + CHAMFER + EPS, CHAMFER + EPS, align=None)  # the mouth's 45° chamfer
    ch_lo, ch_hi = floor, floor + b.lug_t + 2 * g
    for a, w in zip(b.angles(), b.lug_widths()):
        half = _deg(w + 2 * g, r) / 2
        cut += _sector(r_in - EPS, r_out, a - half, a + half, floor, EPS)         # the entry, open at the mouth
        cut += _sector(r_in - EPS, r_out, a - half - b.turn, a + half, ch_lo, ch_hi)   # the channel, clockwise
        if b.detent > 0:
            # a bump on the channel's floor just before the locked place: the lug rides over it and drops in
            stop = a - b.turn
            bump = _sector(r_in, r_out, stop + half, stop + half + _deg(BUMP_W, r), ch_lo, ch_lo + b.detent)
            cut -= bump
    return cut
