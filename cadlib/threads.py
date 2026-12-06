"""Threads for printing: the turns as one body (a profile swept along a helix).

Two profiles, chosen by `down`:

- `down=None`: metric ISO 68-1, both flanks 30° from the radial plane, height 5H/8 = 0.5413·P.
  A nut's tooth is 7P/8 wide at the root and P/4 at the crest, a bolt's 3P/4 and P/8.
- `down=-1` (default) or `down=+1`: the printable profile. Printed with the axis upright, an ISO
  flank that faces the bed is a 60° overhang: each 0.2 mm layer steps out ~0.35 mm, most of a line
  width, and the turns droop and peel. Here the flank on the `down` side (-Z or +Z of the model as
  it lies on the bed) is 45°, the other stays ISO 30°. The root width stays ISO, so the tooth is a
  little shorter (0.4755·P, 88% of ISO) with a P/8 crest. A printable nut still fits a metal ISO bolt:
  its 30° flank matches the bolt's, its 45° flank only leaves more room in the bolt's groove.

A printed pair must face its 45° flanks at each other in the assembly: the external thread's 45°
flank faces -Z, the internal one's +Z. A jar neck printed upright (down=-1) takes a cap printed
upside down (down=+1). If both parts print the same way up, make one of them ISO (down=None).

An OCCT quirk: swept turns fuse with the sleeve only when they lie entirely within its
height. If the turns are trimmed beforehand or stick out past the end, fuse silently drops them or
returns two bodies. So the tube is built 2 pitches longer at each end,
the turns are fused, and then the finished body is trimmed to height.

Hand and starts (keywords of both builders): `hand="left"` winds the turns the other way, for
parts that must not loosen as they turn (a pedal, a left-hand spindle) or a turnbuckle's second end.
A left-hand thread turned the usual way strips, so it is refused unless the model says it marks
the part (`marked=True`): put `left_mark(size)` (an "L") on a face that stays visible. `starts=N`
winds N turns side by side: the teeth keep the pitch apart, one turn advances N pitches (the lead),
so a lid closes in a fraction of a turn. Both parts of a pair take the same hand and starts.

Small threads: under M8 or with a pitch under 1 mm, printed threads are unreliable (Smyth calls
them impractical under 10 mm; our M8 fit test passed). Such a thread builds, with a warning in the
report to print the `thread` coupon at that size first; `tested=True` says the coupon passed.

A printed thread always needs clearance: pass the diameter with the clearance included
(pass `p=` to internal_thread_tube and it adds p.thread_clearance_mm). Take the clearance from the printer profile.
"""

from __future__ import annotations

import math

from build123d import Box, Cylinder, Helix, Plane, Polygon, Pos, Rot, Sketch, Solid, sweep

from . import roles
from .config import Profile
from .style.log import note
from .text import label

ISO_THREAD_H = 0.541266   # ISO thread height as a share of the pitch (5H/8, H = 0.866P)
ISO_FLANK_DEG = 30.0      # ISO flank angle from the radial plane
PRINT_FLANK_DEG = 45.0    # the flank facing the bed in the printable profile: a 45° overhang
ROOT_W = 0.875            # internal thread: tooth width at the root (major Ø) as a share of the pitch
EXT_CREST_W = 0.125       # external thread: tooth width at the crest (major Ø): P/8
PRINT_CREST_W = 0.125     # printable internal tooth: width at the crest; sets the tooth height
EMBED = 0.2               # the turn's root goes into the wall: a volume merge, not a touch
# ISO metric coarse pitches, ISO 261:1998 (series 1), mm.
ISO_COARSE_PITCH = {"M3": 0.5, "M4": 0.7, "M5": 0.8, "M6": 1.0, "M8": 1.25, "M10": 1.5, "M12": 1.75}
HANDS = ("right", "left")
FLANK_PAST = 0.05         # the flanks run this far into the wall before the root turns square: a corner
                          # exactly on the wall's cylinder sweeps into a tangent edge and the fuse drops the turns


def _flanks(down: int | None) -> tuple[float, float]:
    """Tangents of the lower (-Z) and upper (+Z) flank angles."""
    if down not in (None, -1, 1):
        raise ValueError(f"down must be -1, +1 or None (ISO), got {down!r}")
    iso, printed = math.tan(math.radians(ISO_FLANK_DEG)), math.tan(math.radians(PRINT_FLANK_DEG))
    return (printed if down == -1 else iso), (printed if down == 1 else iso)


def thread_height(pitch: float, down: int | None = -1) -> float:
    """Radial height of the turns: ISO 5H/8, or the shorter printable tooth."""
    if down is None:
        return ISO_THREAD_H * pitch
    lo, hi = _flanks(down)
    return (ROOT_W - PRINT_CREST_W) * pitch / (lo + hi)


def minor_diameter(major_d: float, pitch: float, down: int | None = -1) -> float:
    """Minor diameter of the thread (at the crests of the nut's turns, the core of a bolt)."""
    return major_d - 2 * thread_height(pitch, down)


def left_mark(size_mm: float) -> Sketch:
    """The "L" that marks a left-hand thread, size_mm high: extrude it as a relief or cut it in."""
    return label("L", size_mm)


def _check_turns(hand: str, starts: int, marked: bool) -> None:
    if hand not in HANDS:
        raise ValueError(f"hand {hand!r}: {' or '.join(HANDS)}")
    if not isinstance(starts, int) or starts < 1:
        raise ValueError(f"starts {starts!r}: a whole number of turns side by side, 1 or more")
    if hand == "left" and not marked:
        raise ValueError('a left-hand thread turned the usual way strips: mark the part (cadlib.threads.left_mark, '
                         'an "L" on a visible face) and pass marked=True')


SMALL_D = 8.0          # thread Ø under this (mm) is unproven in print without the coupon
SMALL_PITCH = 1.0      # nor a pitch under this


def _check_small(major_d: float, pitch: float, tested: bool, what: str) -> None:
    """A warning in the build report for a thread too small to trust without the coupon."""
    if tested or (major_d >= SMALL_D - 0.1 and pitch >= SMALL_PITCH):
        return
    why = " and ".join(x for x in (f"Ø{major_d:g} under {SMALL_D:g}" if major_d < SMALL_D - 0.1 else "",
                                   f"pitch {pitch:g} under {SMALL_PITCH:g}" if pitch < SMALL_PITCH else "") if x)
    note("threads", f"{what} {why}: small printed threads often bind or strip. Print the thread coupon "
                    f"at this size first (cad.py coupon thread), then pass tested=True")


def _margin(pitch: float, starts: int) -> float:
    """How far past each end the body is built before trimming: every start's turns must cover it."""
    return 2 * pitch * starts + (starts - 1) * pitch


def _ridges(points: list[tuple[float, float]], radius: float, pitch: float, z0: float, z1: float,
            hand: str, starts: int) -> list[Solid]:
    """The turns: the (r, z) profile swept along a helix of lead starts × pitch, roughly from z0 to
    z1, once per start, the starts spread evenly round the axis."""
    profile = Plane.XZ * Polygon(*points, align=None)
    helix = Helix(pitch=pitch * starts, height=z1 - z0, radius=radius, lefthand=hand == "left")
    turn = (Pos(0, 0, z0) * sweep(profile, path=helix, is_frenet=True)).solids()[0]
    return [turn if k == 0 else Rot(0, 0, 360 * k / starts) * turn for k in range(starts)]


def _fuse(body: Solid, ridges: list[Solid], what: str) -> Solid:
    fused = body
    for ridge in ridges:
        fused = fused.fuse(ridge)
        if len(fused.solids()) != 1:
            raise RuntimeError(f"the turns did not fuse with the {what}")
        fused = fused.solids()[0]
    if fused.volume < body.volume + 0.5 * sum(r.volume for r in ridges):
        raise RuntimeError(f"the turns did not fuse with the {what}")   # OCCT may drop turns silently
    return fused


def external_thread_rod(major_d: float, pitch: float, length: float, down: int | None = -1, *,
                        hand: str = "right", starts: int = 1, marked: bool = False, tested: bool = False) -> Solid:
    """A rod with an external thread Ø major_d over its whole height, `length` high (from Z = 0).

    The core is the minor diameter; the turns reach major_d. For a printed pair, give the internal
    thread the clearance (internal_thread_tube(..., major_d, ..., p=p) adds thread_clearance_mm) and
    keep this one nominal. `down`, `hand`, `starts`, `marked`, `tested`: see the module docstring.
    """
    _check_turns(hand, starts, marked)
    _check_small(major_d, pitch, tested, "external thread")
    margin = _margin(pitch, starts)
    z0, z1 = -margin, length + margin
    h = thread_height(pitch, down)
    lo, hi = _flanks(down)
    core_r, crest_r = major_d / 2 - h, major_d / 2
    c = EXT_CREST_W * pitch / 2
    f = FLANK_PAST
    z_lo, z_hi = -c - (h + f) * lo, c + (h + f) * hi
    points = [(core_r - EMBED, z_lo), (core_r - f, z_lo), (crest_r, -c),
              (crest_r, c), (core_r - f, z_hi), (core_r - EMBED, z_hi)]
    tall = Pos(0, 0, (z0 + z1) / 2) * Cylinder(core_r, z1 - z0)
    fused = _fuse(tall.solids()[0], _ridges(points, core_r, pitch, z0 + pitch, z1 - pitch, hand, starts), "rod")
    trimmed = fused.intersect(Pos(0, 0, length / 2) * Box(major_d + 2, major_d + 2, length))
    solids = trimmed.solids()
    if len(solids) != 1:
        raise RuntimeError(f"after trimming the threaded rod fell apart into {len(solids)} bodies")
    return roles.mark_tool(solids[0], "thread", source="threads.external_thread_rod", boss=True)


def internal_thread_tube(outer_d: float, major_d: float, pitch: float, length: float,
                         down: int | None = -1, p: Profile | None = None, *, hand: str = "right",
                         starts: int = 1, marked: bool = False, tested: bool = False) -> Solid:
    """A tube Ø outer_d, `length` high (from Z = 0), with an internal thread Ø major_d over its whole height.

    Give the printer profile `p` and major_d is the nominal size: `thread_clearance_mm` is added here.
    Without it major_d is taken as given (the clearance already in). `down`, `hand`, `starts`,
    `marked`, `tested`: see the module docstring.
    """
    _check_small(major_d, pitch, tested, "internal thread")
    if p is not None:
        major_d += p.thread_clearance_mm
    if outer_d <= major_d:
        raise ValueError(f"outer Ø{outer_d} must be larger than the thread Ø{major_d}")
    _check_turns(hand, starts, marked)
    margin = _margin(pitch, starts)
    z0, z1 = -margin, length + margin
    h = thread_height(pitch, down)
    lo, hi = _flanks(down)
    root_r, crest_r = major_d / 2, major_d / 2 - h
    w = ROOT_W * pitch / 2
    f = FLANK_PAST
    z_lo, z_hi = -w - f * lo, w + f * hi
    points = [(root_r + EMBED, z_lo), (root_r + f, z_lo), (crest_r, -w + h * lo),
              (crest_r, w - h * hi), (root_r + f, z_hi), (root_r + EMBED, z_hi)]
    tall = Pos(0, 0, (z0 + z1) / 2) * (Cylinder(outer_d / 2, z1 - z0) - Cylinder(major_d / 2, z1 - z0))
    fused = _fuse(tall.solids()[0], _ridges(points, root_r, pitch, z0 + pitch, z1 - pitch, hand, starts), "tube")
    trimmed = fused.intersect(Pos(0, 0, length / 2) * Box(outer_d + 2, outer_d + 2, length))
    solids = trimmed.solids()
    if len(solids) != 1:
        raise RuntimeError(f"after trimming the threaded tube fell apart into {len(solids)} bodies")
    # the turns alone: the tube's outer wall is no thread (and would match a plain hole of its radius)
    return roles.mark_tool(solids[0], "thread", source="threads.internal_thread_tube", helical_only=True)
