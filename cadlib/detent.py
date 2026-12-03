"""Detents and end stops for a swivel (Norman: lock-in, lockout and a felt end).

A part turning about Z (a lamp swivel, a knob, a lid) gets notches round its rim; the fixed part
gets a spring arm whose bump drops into a notch and clicks. The arm is a `cadlib.snaps` cantilever
with a 45° lead and a 45° retention face, so it clicks out either way, and its thickness comes from
the plastic's snap strain for parts opened often (fatigue, `snap_strain_repeat`).

    d = Detent(r=20, angles=(0, 45, 90), p=p)           # notches every 45° on a Ø40 rim
    rotor -= notches(d)                                  # the rim's notches, z 0..height
    arm, info = detent_arm(d, length=14, width=6)        # placed: its bump in the notch at 0°
    stator += arm                                        # fuse the arm's root block into the fixed part
    lug, block = lockout(r_in=20, r_out=26, turn=(0, 90), p=p, height=6)   # a hard stop beyond the notches
    rotor += lug; stator += block

The notch depth is the arm's undercut: `p.detent_depth_mm` (printer.toml), never under the slide fit
plus the bite `snaps` asks of any hook (MIN_BITE). Detent coupon 2026-12-03, PLA: .60 to .90 click
after a first break-in turn (the bump yields a little), .45 felt stiff, 1.05 jams; 0.75 is the middle.
The rotor turns on a pin with the print-in-place gap, not the slide fit: a slide-fit bore needed
grease to turn.

Lockout: the rotor's lug can only travel `turn` (degrees, from..to); the stator's block fills the
rest of the circle. Make the stop strong enough for the abuse it invites, or the owner removes it
(Norman).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from build123d import Location, Part, Polygon, Pos, Rot, extrude

from .config import Profile
from .snaps import MIN_BITE, Arm, cantilever

EPS = 0.01
FLANK_DEG = 45.0       # notch flanks and the bump's lead and retention faces
SEG_DEG = 3.0


@dataclass(frozen=True)
class Detent:
    r: float                              # the rim's radius, mm
    angles: tuple[float, ...]             # notch positions, degrees from +X, counter-clockwise
    p: Profile = field(repr=False)
    depth: float | None = None            # notch depth = the arm's undercut; default p.detent_depth_mm
    height: float = 6.0                   # the rim's height along Z (the notches run its full height)

    def __post_init__(self):
        if self.depth is None:
            object.__setattr__(self, "depth", max(self.p.detent_depth_mm, round(self.p.slide_fit_mm + MIN_BITE, 3)))


def _bump(d: Detent, length: float, width: float, thickness: float | None) -> tuple[Part, Arm]:
    # a thin arm: the thickest the strain allows is several mm at a shallow notch, and its thick,
    # tapered root would run into the curving rim. Two walls at the root leave one at the bump.
    t = 2 * d.p.min_wall_mm if thickness is None else thickness
    return cantilever(d.p, undercut=d.depth, length=length, width=width, thickness=t,
                      lead_deg=FLANK_DEG, retain_deg=FLANK_DEG, repeat=True)


def _check_clear(d: Detent, arm: Arm, xc: float, crest_y: float) -> None:
    """The arm's hook side, tangent to the rim, must stay a slide fit outside it all along to the root."""
    r_crest = d.r - d.depth + d.p.slide_fit_mm
    for k in range(1, 41):
        s = xc * k / 40                                    # tangential distance from the notch, towards the root
        x_arm = xc - s                                     # the arm's own x there
        t = arm.thickness - (arm.thickness - arm.tip_thickness) * min(x_arm, arm.length) / arm.length
        face = r_crest + crest_y - t                       # radial position of the hook-side face
        rim = math.sqrt(max(d.r ** 2 - s ** 2, 0.0))
        if s > d.r * 0.05 and face < rim + d.p.slide_fit_mm - 1e-6:
            raise ValueError(f"detent arm: {s:.1f} mm from the notch its face is {rim - face + d.p.slide_fit_mm:.2f} mm "
                             "into the rim: a thinner or shorter arm, or a larger rim")


def _crest(arm: Arm, p: Profile) -> tuple[float, float, float]:
    """(x start, x end, y) of the arm's crest flat in its own frame (cadlib.snaps' outline)."""
    flat_end = arm.length + 2 * p.min_wall_mm
    return arm.length, flat_end, arm.tip_thickness + arm.undercut


def notches(d: Detent, crest: float | None = None) -> Part:
    """Cutters for the rotor's rim: a trapezoid notch at each angle, its floor `depth` deep and as wide
    as the bump's crest plus a slide fit each side, its flanks at 45°, z 0..height."""
    g = d.p.slide_fit_mm
    half = (2 * d.p.min_wall_mm if crest is None else crest) / 2 + g
    floor = d.r - d.depth
    top = d.r + 1.0
    out = None
    for a in d.angles:
        spread = half + (top - floor) / math.tan(math.radians(FLANK_DEG))
        face = Polygon((floor, -half), (top, -spread), (top, spread), (floor, half), align=None)
        cut = Rot(0, 0, a) * Pos(0, 0, -EPS) * extrude(face, amount=d.height + 2 * EPS)
        out = cut if out is None else out + cut
    return out


def detent_arm(d: Detent, length: float, width: float, at: float | None = None,
               thickness: float | None = None) -> tuple[Part, Arm]:
    """The spring arm on the stator, placed so its bump sits in the notch at `at` (default the first
    angle) with a slide fit to the notch floor, the arm running tangent to the rim (towards
    clockwise from the notch), its hook facing the axis. z 0..width. `thickness` at the root, default
    two walls (the strain check of cadlib.snaps still applies). Returns (part, Arm)."""
    part, arm = _bump(d, length, width, thickness)
    x0, x1, y = _crest(arm, d.p)
    xc = (x0 + x1) / 2
    _check_clear(d, arm, xc, y)
    r_crest = d.r - d.depth + d.p.slide_fit_mm             # where the relaxed crest sits: the notch floor + gap
    a = d.angles[0] if at is None else at
    # the arm's +X runs along the rim's +Y (tangent), its hook side +Y towards the axis (-X): Rot 90° about Z
    place = Rot(0, 0, a) * Pos(r_crest + y, -xc, 0) * Rot(0, 0, 90)
    return place * part, arm


def lockout(r_in: float, r_out: float, turn: tuple[float, float], p: Profile, height: float,
            lug_deg: float = 15.0) -> tuple[Part, Part]:
    """A hard stop: (the rotor's lug, the stator's block). The lug, `lug_deg` wide round its centre at
    0° on the rotor, travels from turn[0] to turn[1] degrees (counter-clockwise positive); the block
    fills the rest of the ring r_in..r_out, a slide fit clear of the lug at both ends. z 0..height."""
    a0, a1 = turn
    if not a0 <= 0 <= a1:
        raise ValueError(f"lockout: the lug starts at 0°, so turn {turn} must run from ≤ 0 to ≥ 0")
    r_mid = (r_in + r_out) / 2
    gap_deg = math.degrees(p.slide_fit_mm / r_mid)
    half = lug_deg / 2
    lo, hi = a1 + half + gap_deg, a0 - half - gap_deg + 360       # the block, counter-clockwise from lo to hi
    if hi - lo < lug_deg:
        raise ValueError(f"lockout: turn {turn} leaves {hi - lo:.0f}° for the block, under the lug's {lug_deg:g}°")
    return _sector(r_in, r_out, -half, half, height), _sector(r_in, r_out, lo, hi, height)


def _sector(r_in: float, r_out: float, a0: float, a1: float, height: float) -> Part:
    n = max(2, math.ceil((a1 - a0) / SEG_DEG))
    arc = [a0 + (a1 - a0) * k / n for k in range(n + 1)]
    pts = [(r_out * math.cos(math.radians(a)), r_out * math.sin(math.radians(a))) for a in arc]
    pts += [(r_in * math.cos(math.radians(a)), r_in * math.sin(math.radians(a))) for a in reversed(arc)]
    return extrude(Polygon(*pts, align=None), amount=height)
