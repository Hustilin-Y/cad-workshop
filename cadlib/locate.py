"""Locating features: where one printed part sits on another (Blanding, Exact Constraint).

A pin pair locates two parts in the plane: the first pin in a round socket takes X and Y, the
second in a slot along the line between the pins takes only the turn about the first. Two round
sockets would fight each other over any pitch error between printed features: the parts bind or
need force. `PinPair` describes the pair, its pins are printed with part A (`kind="printed"`) or
bought (filament, steel dowels, nails: `kind="bought"`, pressed into A).

Frames, as `cadlib.fasteners`: part A's mating face is at Z = 0 facing +Z, `pins()` stand on it and
`press_holes()` go down from it. Part B is turned over about X onto A, so `sockets()` is drawn for B
lying face up with its mating face at Z = 0 (the second pin's Y offset mirrored) and cuts down:
`b -= Pos(x, y, z_face) * sockets(pair, p)` with the same (x, y) as `a += Pos(x, y, z_face) * pins(...)`.

Keying (Norman, DFMA): a symmetric pair also goes on turned 180°. A second pin at least 1 mm
thicker, or off the pin line by a socket's width, makes it go one way only (`PinPair.keyed`).

`seat_bumps()`: three low domes instead of a flat contact face, so a warped face cannot rock.

Fits come from printer.toml: a printed pin in a printed socket `slide_fit_mm`; a bought pin is
pressed into A with `press_fit_mm` and slides in B with `hole_clearance_mm`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from build123d import Box, Cone, Cylinder, Part, Pos, Rot, Sphere

from . import fasteners as f
from . import roles
from .config import Profile

EPS = f.EPS
KINDS = ("printed", "bought")
TIP = 0.5             # chamfer on a printed pin's tip, mm
KEY_DIAMETER = 1.0    # a second pin this much thicker cannot enter the first socket
BUMP_D = 3.0          # seat bump base diameter, mm


@dataclass(frozen=True)
class PinPair:
    pitch: float              # distance between the pins along X, mm
    d: float                  # first pin's diameter, mm
    length: float             # how far the pins reach into B, mm
    kind: str = "printed"     # "printed" with part A, or "bought" and pressed into A
    d2: float | None = None   # second pin's diameter, default d
    offset: float = 0.0       # second pin's Y offset from the pin line (keying), mm

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"kind {self.kind!r}: {' or '.join(KINDS)}")

    @property
    def second_d(self) -> float:
        return self.d if self.d2 is None else self.d2

    @property
    def keyed(self) -> bool:
        """True when the pair cannot go together turned 180° about the middle."""
        return abs(self.second_d - self.d) >= KEY_DIAMETER - 1e-9 or abs(self.offset) >= max(self.d, self.second_d)


def _socket_fit(pair: PinPair, p: Profile) -> float:
    return p.slide_fit_mm if pair.kind == "printed" else p.hole_clearance_mm


def _check(pair: PinPair, p: Profile, require_key: bool) -> None:
    if require_key and not pair.keyed:
        raise ValueError(f"the pin pair is not keyed: it also fits turned 180°. Make the second pin at least "
                         f"{KEY_DIAMETER:g} mm thicker (d2) or move it off the pin line by {max(pair.d, pair.second_d):g} mm (offset)")
    c = _socket_fit(pair, p)
    gap = math.hypot(pair.pitch, pair.offset) - (pair.d + c) / 2 - (pair.second_d + c) / 2 - pitch_slack(p)
    if gap < p.min_wall_mm:
        raise ValueError(f"pitch {pair.pitch:g} mm leaves {gap:.2f} mm of wall between the sockets, "
                         f"min_wall is {p.min_wall_mm:g}: spread the pins")


def pitch_slack(p: Profile) -> float:
    """How much longer the slot is than its pin along the pin line: room for the pitch error
    between two printed features. A starting guess, twice the hole clearance."""
    return 2 * p.hole_clearance_mm


def pins(pair: PinPair, p: Profile, require_key: bool = False) -> Part:
    """The printed pins of part A, standing from Z = 0 up `length`, tips chamfered."""
    if pair.kind != "printed":
        raise ValueError("bought pins are not drawn: cut press_holes() in part A and press the pins in")
    _check(pair, p, require_key)
    if min(pair.d, pair.second_d) < 2 * p.min_wall_mm:
        raise ValueError(f"a printed pin under {2 * p.min_wall_mm:g} mm (2 × min_wall) is too weak and too "
                         "coarse to print round: thicken it or use a bought pin")
    if pair.length <= TIP + p.layer_mm:
        raise ValueError(f"pin length {pair.length:g} mm: needs more than {TIP + p.layer_mm:g} for the tip's chamfer")
    out = None
    for (x, y), d in (((0.0, 0.0), pair.d), ((pair.pitch, pair.offset), pair.second_d)):
        r = d / 2
        pin = Pos(x, y, (pair.length - TIP) / 2) * Cylinder(r, pair.length - TIP)
        pin += Pos(x, y, pair.length - TIP / 2) * Cone(r, r - TIP, TIP)
        out = pin if out is None else out + pin
    return roles.mark_tool(out, "mating", "slide", source="locate.pins", boss=True)   # into a printed socket


def press_holes(pair: PinPair, p: Profile, require_key: bool = False, vent: bool = False) -> Part:
    """Part A's blind holes for bought pins, pressed in: a cutter from Z = 0 down. `vent`: a groove
    down each hole's wall lets the air out (fasteners.vent_groove), on the side away from the other pin."""
    if pair.kind != "bought":
        raise ValueError("printed pins are part of A: add pins() instead")
    _check(pair, p, require_key)
    depth = pair.length + 2 * p.layer_mm
    out = None
    for (x, y), d, away in (((0.0, 0.0), pair.d, 180.0), ((pair.pitch, pair.offset), pair.second_d, 0.0)):
        hole = Pos(x, y, (EPS - depth) / 2) * Cylinder((d + p.press_fit_mm) / 2, depth + EPS)
        if vent:
            hole += Pos(x, y, 0) * f.vent_groove(d + p.press_fit_mm, depth, p, away)
        out = hole if out is None else out + hole
    return roles.mark_tool(out, "mating", "press", source="locate.press_holes")


def sockets(pair: PinPair, p: Profile, require_key: bool = False) -> Part:
    """Part B's sockets, B lying face up: a round one for the first pin, a slot along the pin line
    for the second (its Y offset mirrored, as B is turned over about X). A cutter from Z = 0 down,
    entry chamfered."""
    _check(pair, p, require_key)
    c = _socket_fit(pair, p)
    depth = pair.length + 2 * p.layer_mm
    w1, w2 = pair.d + c, pair.second_d + c
    x2, y2 = pair.pitch, -pair.offset
    first = Pos(0, 0, (EPS - depth) / 2) * Cylinder(w1 / 2, depth + EPS) + f.chamfer_ring(w1)
    # the slot: the second socket stretched along the line from the first, by pitch_slack
    angle = math.degrees(math.atan2(y2, x2))
    slack = pitch_slack(p)
    slot = Box(slack, w2, depth + EPS)
    for dx in (-slack / 2, slack / 2):
        slot += Pos(dx, 0, 0) * Cylinder(w2 / 2, depth + EPS)
    second = Pos(x2, y2, (EPS - depth) / 2) * Rot(0, 0, angle) * slot + Pos(x2, y2, 0) * f.chamfer_ring(w2)
    return roles.mark_tool(first + second, "mating", "slide", source="locate.sockets")   # either pin slides in B


def seat_bumps(points: Sequence[tuple[float, float]], p: Profile, d: float = BUMP_D,
               h: float | None = None) -> Part:
    """Three dome-topped bumps standing on Z = 0 at `points`, `h` high (default two layers, rounded
    up to whole layers): the part rests on three points that warp cannot lift."""
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) != 3:
        raise ValueError(f"a seat needs exactly three bumps, got {len(pts)}: three points define a plane")
    (ax, ay), (bx, by), (cx, cy) = pts
    area2 = abs((bx - ax) * (cy - ay) - (cx - ax) * (by - ay))
    span = max(math.dist(pts[i], pts[j]) for i in range(3) for j in range(i + 1, 3))
    if area2 / span < max(d, 5.0):
        raise ValueError("the three bumps lie almost on one line: the part would rock about it, "
                         "spread them into a triangle")
    layer = p.layer_mm
    h = 2 * layer if h is None else h
    h = math.ceil(h / layer - 1e-9) * layer
    a = d / 2
    big_r = (a * a + h * h) / (2 * h)                 # the sphere whose cap is a wide, h high
    out = None
    for x, y in pts:
        cap = Pos(x, y, h - big_r) * Sphere(big_r) & Pos(x, y, h / 2) * Box(d + 1, d + 1, h)
        out = cap if out is None else out + cap
    return out
