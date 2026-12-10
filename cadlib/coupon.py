"""Calibration coupons: a labelled step series of one fit, printed to find its value.

`make(feature, p, ...)` builds the coupon; `uv run cad.py coupon <feature>` builds and checks it like
any model. Each sample steps one value `c` on the diameter, labelled ".05", ".10" …; the owner tries
the samples with the real part (a rod, a magnet, a bolt) and the value that fits goes into the
`printer.toml` key the coupon names.

A new fit is a new feature function registered in FEATURES: it gets the values and its options and
returns the bodies. Layout, labels and wrapping to the bed are shared.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from build123d import Align, Box, Cylinder, Part, Polygon, Pos, Rectangle, Rot, extrude

from . import roles
from .config import Profile
from .magnets import Magnet, magnet, pocket_depth
from .text import label
from .threads import ISO_COARSE_PITCH, internal_thread_tube

PLATE_T = 3.0          # plate thickness for hole and pin samples (hole depth)
PIN_H = 8.0            # pin height above the plate
LABEL_SIZE = 4.0       # label font height
LABEL_GAP = 2.0        # between a sample and its label
EDGE = 4.0             # plate edge to the nearest sample
GAP = 3.0              # between neighbouring samples (wall between holes)
BODY_GAP = 6.0         # between separate bodies on the bed
KEY_RING_WALL = 3.0    # wall of the press/slide key's ring
KEY_BAR_W = 10.0
TAB_L = 12.0           # thread ring's label tab, beyond the ring
TAB_T = 2.0
DEFAULT_MAGNETS = ("5x4", "6x2", "10x3")   # the owner's range: tall small, Gridfinity's 6x2, the largest
PUSH_LEDGE = 0.5       # a magnet pocket keeps at least this ledge per side around the push-out hole
# Printed internal threads below M6 don't build yet (cadlib.threads cannot fuse the turns at those
# pitches); the thread coupon offers the sizes that do.
THREAD_SIZES = ("M6", "M8", "M10", "M12")


@dataclass(frozen=True)
class Coupon:
    name: str          # output file name, e.g. "coupon-magnet-d6x2"
    body: Part
    bodies: int        # separate bodies on the bed
    key: str           # the printer.toml key the result goes to
    how_to: str        # how to try the samples and read the result
    whole: bool = False                  # the values are counts, no plastic correction applies
    goal: object = ("fit", "cheap")      # PRINT_HINTS goal for printing it (None: no goal)
    hints: dict | None = None            # more PRINT_HINTS (infill, brim)
    goes_into: str = ""                  # where the result goes, when it is not a [tolerances] key


@dataclass(frozen=True)
class Feature:
    defaults: tuple[float, float, float]   # from, to, step on the diameter, mm
    key: str
    build: Callable[..., Coupon]
    options: tuple[str, ...] = ()          # the options this feature takes (d, h, size, series)
    stepped: bool = True                   # False: no value series, --from/--to/--step are refused
    fit: bool = True                       # the labels are a clearance for a printer.toml fit key: the
                                           # print manifest names them (a `fit` calibration block)


def values(start: float, stop: float, step: float) -> list[float]:
    """start, start + step … stop (inclusive), rounded to 0.001 mm."""
    if step <= 0:
        raise ValueError(f"--step must be above 0, got {step}")
    if stop < start:
        raise ValueError(f"--from {start} is above --to {stop}")
    n = int(math.floor((stop - start) / step + 1e-6)) + 1
    return [round(start + i * step, 3) for i in range(n)]


def label_text(c: float) -> str:
    """0.05 → ".05", 0 → ".00", 0.075 → ".075", 1.25 → "1.25": as precise as the value, at least 2 places."""
    text = f"{c:.3f}"
    if text.endswith("0"):
        text = text[:-1]
    return text[1:] if text.startswith("0") else text


def _relief(p: Profile) -> float:
    return 3 * p.layer_mm


def _labels(cs: list[float], xy: list[tuple[float, float]], z: float, p: Profile) -> list[Part]:
    return [extrude(Pos(x, y, z) * label(label_text(c), LABEL_SIZE), amount=_relief(p)) for c, (x, y) in zip(cs, xy)]


def _grid(n: int, cell_w: float, cell_d: float, p: Profile, extra_d: float = 0.0) -> list[tuple[float, float]]:
    """Cell centres, rows of as many cells as the bed width holds, first row at the top (+Y)."""
    width, depth, _ = p.usable_volume_mm
    per_row = max(1, int((width - 2 * EDGE) // cell_w))
    rows = math.ceil(n / per_row)
    if rows * cell_d + 2 * EDGE + extra_d > depth:
        fit = per_row * int((depth - 2 * EDGE - extra_d) // cell_d)
        raise ValueError(f"{n} samples don't fit on the bed: at most {fit} at this size, narrow the range")
    cols = min(n, per_row)
    return [((i % per_row - (cols - 1) / 2) * cell_w, -(i // per_row) * cell_d) for i in range(n)]


def _plate(xy: list[tuple[float, float]], cell_w: float, cell_d: float, t: float) -> Part:
    xs = [x for x, _ in xy]
    ys = [y for _, y in xy]
    w = max(xs) - min(xs) + cell_w + 2 * EDGE - 2 * GAP
    d = max(ys) - min(ys) + cell_d + 2 * EDGE - 2 * GAP
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    return Pos(cx, cy, t / 2) * Box(w, d, t)


# --- features ------------------------------------------------------------------------------------


def _fit_tool(r: float, h: float, fit: str, feature: str, boss: bool = False) -> Part:
    """A round hole (or pin) under test, marked `mating` like the helpers' holes: the build's
    geometry rules then treat it as they treat the fit it calibrates (no bed chamfer on its rim)."""
    return roles.mark_tool(Cylinder(r, h), "mating", fit, source=f"coupon.{feature}", boss=boss)


def _hole(cs: list[float], p: Profile, d: float = 8.0, **_) -> Coupon:
    widest = d + max(cs)
    cell_w = max(widest, 2 * LABEL_SIZE) + 2 * GAP
    cell_d = widest + LABEL_GAP + LABEL_SIZE + 2 * GAP
    xy = _grid(len(cs), cell_w, cell_d, p)
    hole_y = (cell_d - 2 * GAP) / 2 - widest / 2
    label_y = hole_y - widest / 2 - LABEL_GAP - LABEL_SIZE / 2
    body = _plate(xy, cell_w, cell_d, PLATE_T)
    body -= [Pos(x, y + hole_y, PLATE_T / 2) * _fit_tool((d + c) / 2, PLATE_T + 1, "free", "hole")
             for c, (x, y) in zip(cs, xy)]
    body += _labels(cs, [(x, y + label_y) for x, y in xy], PLATE_T, p)
    return Coupon(f"coupon-hole-d{d:g}", body, 1, "hole_clearance_mm",
                  f"Push a metal rod or drill shank of exactly {d:g} mm into each hole. The smallest c "
                  "where it goes in freely with a little play and never sticks goes into hole_clearance_mm.")


def _pin_hole(kind: str):
    def build(cs: list[float], p: Profile, d: float = 8.0, **_) -> Coupon:
        widest = d + max(cs)
        cell_w = max(widest, 2 * LABEL_SIZE) + 2 * GAP
        cell_d = 2 * widest + 2 * LABEL_GAP + LABEL_SIZE + 2 * GAP
        ring_r = d / 2 + KEY_RING_WALL
        key_d = 2 * ring_r + BODY_GAP
        xy = _grid(len(cs), cell_w, cell_d, p, extra_d=key_d)
        top = (cell_d - 2 * GAP) / 2
        hole_y, label_y = top - widest / 2, top - widest - LABEL_GAP - LABEL_SIZE / 2
        pin_y = label_y - LABEL_SIZE / 2 - LABEL_GAP - widest / 2
        plate = _plate(xy, cell_w, cell_d, PLATE_T)
        plate -= [Pos(x, y + hole_y, PLATE_T / 2) * _fit_tool((d + c) / 2, PLATE_T + 1, kind, kind)
                  for c, (x, y) in zip(cs, xy)]
        plate += [Pos(x, y + pin_y, PLATE_T + PIN_H / 2) * _fit_tool((d - c) / 2, PIN_H, kind, kind, boss=True)
                  for c, (x, y) in zip(cs, xy)]
        plate += _labels(cs, [(x, y + label_y) for x, y in xy], PLATE_T, p)

        # the key: a ring with an exact d hole and an exact d pin on one bar, below the plate
        bb = plate.bounding_box()
        ky = bb.min.Y - BODY_GAP - ring_r
        x0 = bb.min.X + ring_r
        x1 = max(x0 + 4 * ring_r, x0 + 3 * d)
        key = Pos(x0, ky, PLATE_T / 2) * Cylinder(ring_r, PLATE_T)
        key += Pos((x0 + x1) / 2, ky, PLATE_T / 2) * Box(x1 - x0, KEY_BAR_W, PLATE_T)
        key += Pos(x1, ky, PLATE_T / 2) * Cylinder(ring_r, PLATE_T)
        key -= Pos(x0, ky, PLATE_T / 2) * Cylinder(d / 2, PLATE_T + 1)
        key += Pos(x1, ky, PLATE_T + PIN_H / 2) * Cylinder(d / 2, PIN_H)
        fit = {"press": "goes in with force, holds by itself, no play",
               "slide": "moves freely by hand with almost no play"}[kind]
        return Coupon(f"coupon-{kind}-d{d:g}", plate + key, 2, f"{kind}_fit_mm",
                      f"Push the key's pin into each hole and slide the key's ring onto each pin. The c where "
                      f"the fit {fit} goes into {kind}_fit_mm (holes and pins may differ: report both).")
    return build


def magnet_floor(p: Profile) -> float:
    """Floor under a magnet pocket: a minimum wall, so the push-out hole has something to go through."""
    return p.min_wall_mm


def _magnet_strip(cs: list[float], p: Profile, m: Magnet) -> Part:
    """One strip for one magnet size: its name in the first cell, then a pocket d + c per value."""
    depth = pocket_depth(m, p)
    floor = magnet_floor(p)
    t = floor + depth
    push_d = min(max(2.0, m.d / 3), m.d - 2 * PUSH_LEDGE)   # small magnets keep a ledge to rest on
    widest = m.d + max(cs)
    cell_w = max(widest, 3 * LABEL_SIZE) + 2 * GAP
    cell_d = widest + LABEL_GAP + LABEL_SIZE + 2 * GAP
    xy = _grid(len(cs) + 1, cell_w, cell_d, p)
    name_xy, xy = xy[0], xy[1:]
    hole_y = (cell_d - 2 * GAP) / 2 - widest / 2
    label_y = hole_y - widest / 2 - LABEL_GAP - LABEL_SIZE / 2
    body = _plate([name_xy] + xy, cell_w, cell_d, t)
    body -= [Pos(x, y + hole_y, floor + depth / 2 + 0.5) * Cylinder((m.d + c) / 2, depth + 1) for c, (x, y) in zip(cs, xy)]
    if push_d >= 2 * p.nozzle_mm:   # below about two lines wide it would print closed anyway
        body -= [Pos(x, y + hole_y, t / 2) * Cylinder(push_d / 2, t + 1) for x, y in xy]
    body += _labels(cs, [(x, y + label_y) for x, y in xy], t, p)
    body += extrude(Pos(name_xy[0], name_xy[1] + hole_y, t) * label(m.name, LABEL_SIZE), amount=_relief(p))
    return body


def _magnet(cs: list[float], p: Profile, d: float | None = None, h: float | None = None,
            size: str | None = None, **_) -> Coupon:
    if (d is None) != (h is None):
        raise ValueError("magnet coupon: --d and --h go together (a measured magnet), or use --size 6x2")
    if d is not None and size is not None:
        raise ValueError("magnet coupon: --size or --d/--h, not both")
    if d is not None:
        mags, name = [Magnet(d, h)], f"coupon-magnet-d{d:g}x{h:g}"
    else:
        mags = [magnet(s) for s in (size.split(",") if size else DEFAULT_MAGNETS)]
        name = "coupon-magnet-" + "-".join(m.name for m in mags)
    strips, y = [], 0.0
    for m in mags:
        strip = _magnet_strip(cs, p, m)
        bb = strip.bounding_box()
        strips.append(Pos(-bb.center().X, y - bb.max.Y, 0) * strip)
        y -= bb.size.Y + BODY_GAP
    if -y - BODY_GAP > p.usable_volume_mm[1]:
        raise ValueError(f"{len(mags)} magnet sizes don't fit on the bed in one coupon: split them with --size")
    body = strips[0]
    for strip in strips[1:]:
        body += strip
    return Coupon(name, body, len(mags), "magnet_fit_mm",
                  "Press a magnet into each pocket of its strip by hand (the size is written at the start), "
                  "then push it out through the hole underneath. The c where it goes in with a firm push and "
                  "does not fall out when the coupon is turned over goes into magnet_fit_mm. If the sizes "
                  "disagree by more than 0.05, tell me both.")


def _thread(cs: list[float], p: Profile, size: str = "M8", **_) -> Coupon:
    key = size.upper()
    if key not in THREAD_SIZES:
        small = " (printed threads below M6 don't build yet)" if key in ISO_COARSE_PITCH else ""
        raise ValueError(f"thread {size}{small}: the coupon has {', '.join(THREAD_SIZES)}")
    d = float(key[1:])
    pitch = ISO_COARSE_PITCH[key]
    outer = 2 * d
    length = max(6 * pitch, 5.0)
    cell_w = outer + BODY_GAP
    cell_d = outer + TAB_L + BODY_GAP
    xy = _grid(len(cs), cell_w, cell_d, p)
    rings = []
    for c, (x, y) in zip(cs, xy):
        ring = Pos(x, y, 0) * internal_thread_tube(outer, d + c, pitch, length, tested=True)  # the coupon is the test
        tab_y = y - outer / 2 - TAB_L / 2 + 1
        ring += Pos(x, tab_y, TAB_T / 2) * Box(3 * LABEL_SIZE, TAB_L + 2, TAB_T)
        ring += _labels([c], [(x, tab_y - 0.5)], TAB_T, p)
        rings.append(ring)
    body = rings[0]
    for ring in rings[1:]:
        body += ring
    return Coupon(f"coupon-thread-{key}", body, len(cs), "thread_clearance_mm",
                  f"Screw a real {key} bolt into each ring. The c where it turns by hand all the way with "
                  "little play goes into thread_clearance_mm.")


LEAK_PROFILE = [(15.0, 0.0), (15.0, 25.0)]   # a leak cup: Ø30, 25 high


def leak_labels(cs: list[float]) -> list[str]:
    return [f"{c:g}" for c in cs]


def _leak(cs: list[float], p: Profile, **_) -> Coupon:
    from .vessel import check_lines, vessel

    for c in cs:
        if c != int(c):
            raise ValueError(f"leak coupon: {c:g} lines, wall lines are whole numbers (use --step 2)")
        check_lines(int(c), "leak coupon")
    outer = 2 * LEAK_PROFILE[0][0]
    cell_w = outer + BODY_GAP
    cell_d = outer + TAB_L + BODY_GAP
    xy = _grid(len(cs), cell_w, cell_d, p)
    cups = []
    for c, text, (x, y) in zip(cs, leak_labels(cs), xy):
        cup = Pos(x, y, 0) * vessel(LEAK_PROFILE, p, lines=int(c)).body
        tab_y = y - outer / 2 - TAB_L / 2 + 1
        cup += Pos(x, tab_y, TAB_T / 2) * Box(3 * LABEL_SIZE, TAB_L + 2, TAB_T)
        cup += extrude(Pos(x, tab_y - 0.5, TAB_T) * label(text, LABEL_SIZE), amount=_relief(p))
        cups.append(cup)
    body = cups[0]
    for cup in cups[1:]:
        body += cup
    return Coupon("coupon-leak", body, len(cs), "watertight_lines",
                  "Fill each cup with water to the rim and leave them on a dry paper towel for 24 hours. "
                  "The smallest number of wall lines whose cup and towel stayed dry goes into "
                  "watertight_lines. If even the largest wept, tell me: the plastic or the temperature "
                  "needs a look, not more lines.", whole=True, goal="watertight")


# --- bend: three-point bending bars, a bucket of water at mid-span --------------------------------

BEND_BARS = 5          # bars per series: k is the series minimum or mean - 2 s, five give a usable s
BEND_W = 10.0          # bar width b, mm
BEND_H = 4.0           # bar depth h (the bending depth), mm
BEND_SPAN = 64.0       # support span L, mm
BEND_OVER = 8.0        # bar beyond each support
BEND_MARK_W = 0.6      # span marks: grooves on the side faces around mid-depth only (the neutral axis)
BEND_MARK_DEPTH = 0.4
BEND_MARK_H = 2.0
RIDER_WALL = 3.0       # the rider: a ring around the bar at mid-span with an eye for the bucket's hook
RIDER_T = 6.0
RIDER_PLAY = 1.0
RIDER_EYE = 6.0
BEND_SERIES = {
    "A": "bar lying, strength goal: the strength along the layers as printed",
    "B": "bar standing, strength goal: the strength across the layers as printed (k_z_asprinted)",
    "C": "bar lying, solid (100% infill): splits the shell from the infill, checks the data sheet",
}


def _bend_z() -> float:
    return BEND_W * BEND_H ** 2 / 6


def bend_prediction(p: Profile, series: str) -> float:
    """The break load in N the current printer.toml data predict: F = 4 σ Z / L."""
    from .loads import plastic

    pl = plastic(p.material)
    if pl is None:
        raise ValueError(f"bend coupon: {p.material} has no tensile strength in printer.toml, "
                         "a flexible plastic is not a beam")
    sigma = pl.z_printed if series == "B" else pl.xy
    return 4 * sigma * _bend_z() / BEND_SPAN


def _bend_bar(series: str, p: Profile) -> Part:
    length = BEND_SPAN + 2 * BEND_OVER
    bar = Box(length, BEND_W, BEND_H, align=(Align.CENTER, Align.CENTER, Align.MIN))
    for x in (-BEND_SPAN / 2, 0.0, BEND_SPAN / 2):
        for side in (-1, 1):
            y = side * (BEND_W / 2 - BEND_MARK_DEPTH / 2 + 0.01)
            bar -= Pos(x, y, BEND_H / 2) * Box(BEND_MARK_W, BEND_MARK_DEPTH + 0.02, BEND_MARK_H)
    if series != "B":       # the letter on top, beyond a support where nothing bends
        x = length / 2 - BEND_OVER / 2
        bar += extrude(Pos(x, 0, BEND_H) * label(series, LABEL_SIZE), amount=_relief(p))
        return bar
    bar = Rot(0, -90, 0) * bar          # standing: the length along Z, the depth along X
    bb = bar.bounding_box()
    return Pos(-bb.center().X, -bb.center().Y, -bb.min.Z) * bar


def _rider() -> Part:
    inner_w, inner_h = BEND_W + RIDER_PLAY, BEND_H + RIDER_PLAY
    outer_w, outer_h = inner_w + 2 * RIDER_WALL, inner_h + 2 * RIDER_WALL
    ring = Box(outer_w, outer_h, RIDER_T, align=(Align.CENTER, Align.MIN, Align.MIN))
    ring -= Pos(0, RIDER_WALL, -1) * Box(inner_w, inner_h, RIDER_T + 2, align=(Align.CENTER, Align.MIN, Align.MIN))
    eye_l = RIDER_EYE + 2 * RIDER_WALL
    ring += Pos(0, -eye_l / 2, RIDER_T / 2) * Box(eye_l, eye_l, RIDER_T)
    ring -= Pos(0, -eye_l / 2, RIDER_T / 2) * Cylinder(RIDER_EYE / 2, RIDER_T + 2)
    return ring


def _bend(cs: list[float], p: Profile, series: str = "A", **_) -> Coupon:
    from .loads import plastic

    key = str(series).upper()
    if key not in BEND_SERIES:
        raise ValueError(f"bend coupon: series {series!r}, there are {', '.join(BEND_SERIES)} "
                         "(D and E are readings of A and B, not prints)")
    f_pred = bend_prediction(p, key)
    pitch_y = BEND_W + BODY_GAP
    placed = [Pos(0, (i - (BEND_BARS - 1) / 2) * pitch_y, 0) * _bend_bar(key, p) for i in range(BEND_BARS)]
    y_last = (BEND_BARS - 1) / 2 * pitch_y + BEND_W / 2
    for i in range(2):
        rider = _rider()
        rb = rider.bounding_box()
        x = (i - 0.5) * (rb.size.X + BODY_GAP)
        placed.append(Pos(x - rb.center().X, y_last + BODY_GAP - rb.min.Y, 0) * rider)
    body = placed[0]
    for b in placed[1:]:
        body += b
    pl = plastic(p.material)
    if key == "B":
        sheet = 4 * pl.z * _bend_z() / BEND_SPAN
        compute = (f"k_z_asprinted = F_measured / {sheet:.0f} N (the prediction from the data sheet's "
                   f"{pl.z:g} MPa, without today's factor)")
        goes = f"[materials.{p.material}] k_z_asprinted in printer.toml (tell me the loads, I'll write it)"
    elif key == "A":
        compute = f"k_xy = F_measured / {f_pred:.0f} N: below 1 the prints are weaker than the data sheet"
        goes = f"[materials.{p.material}] as the strength along the layers as printed (tell me the loads)"
    else:
        compute = (f"k_solid = F_measured / {f_pred:.0f} N; series A against C tells the shell from the "
                   "infill (at 10 x 4 the strength goal's walls fill most of the bar, so expect them close)")
        goes = f"[materials.{p.material}] next to series A (tell me the loads)"
    how_to = (
        f"Series {key}: {BEND_SERIES[key]}. Rest each bar on two supports {BEND_SPAN:g} mm apart (the outer "
        f"grooves on the sides), slide a rider to the middle groove and hang a bucket on its eye. Add water "
        f"slowly until the bar breaks, then weigh bucket, water and rider. The current data predict "
        f"{f_pred:.0f} N ({f_pred / 9.81:.1f} kg) in {p.material}. Measure each bar's width b and depth h "
        f"with a caliper first: σ = 3 F L / (2 b h²) with F = kg × 9.81. {compute}. Take k per bar, then the "
        f"series minimum, or mean − 2·s over the five, never the mean. "
        f"Series D (stiffness for FEA): before breaking an A or B bar, hang 20–30% of the predicted load "
        f"and measure the sag y at mid-span against a straight edge: E = F L³ / (48 y I), I = b h³ / 12. "
        f"Series E: weigh every bar and compare with the slicer's estimate (under-extrusion). "
        f"Write down the plastic, colour and spool date with the result.")
    return Coupon(f"coupon-bend-{key.lower()}", body, BEND_BARS + 2, "", how_to, whole=True,
                  goal=None if key == "C" else "strength",
                  hints={"infill_pct": 100} if key == "C" else {"brim": "outer"} if key == "B" else None,
                  goes_into=goes)


# --- shaft: bores for a real shaft, stepped --------------------------------------------------------

SHAFT_PLATE_T = 6.0    # plate thickness for shaft bores: a knob's usual grip on its shaft


def _shaft(cs: list[float], p: Profile, size: str = "pot-6d", **_) -> Coupon:
    from .shafts import LEAD_IN, bore, shaft

    s = shaft(size)
    widest = (s.d + max(cs) + 2 * LEAD_IN) * (math.sqrt(2) if s.kind == "square" else 1.0)
    cell_w = max(widest, 2 * LABEL_SIZE) + 2 * GAP
    cell_d = widest + LABEL_GAP + LABEL_SIZE + 2 * GAP
    xy = _grid(len(cs), cell_w, cell_d, p)
    hole_y = (cell_d - 2 * GAP) / 2 - widest / 2
    label_y = hole_y - widest / 2 - LABEL_GAP - LABEL_SIZE / 2
    body = _plate(xy, cell_w, cell_d, SHAFT_PLATE_T)
    body -= [Pos(x, y + hole_y, SHAFT_PLATE_T) * bore(s, p, SHAFT_PLATE_T + 1, c=c) for c, (x, y) in zip(cs, xy)]
    body += _labels(cs, [(x, y + label_y) for x, y in xy], SHAFT_PLATE_T, p)
    lined = " with the flat lined up" if s.kind == "d" else ""
    return Coupon(f"coupon-shaft-{s.name}", body, 1, "shaft_press_mm",
                  f"Push the real {s.name} shaft ({s.source}) into each bore{lined}. The smallest c where it "
                  "goes in with a firm push and holds by itself is the press fit (shaft_press_mm, for knobs); "
                  "the one where it slides in by hand with almost no play is the slide fit (shaft_slide_mm, "
                  "for hubs with a set screw). Tell me both.",
                  goes_into="[tolerances] shaft_press_mm and shaft_slide_mm in printer.toml (tell me the c of each)")


# --- snap: arms bent to a stop post at stepped strain -------------------------------------------

SNAP_ARM_L = 12.0      # arm length, mm
SNAP_ARM_H = 2.4       # root thickness, tapering to half at the tip (cadlib.snaps), mm
SNAP_WIDTH = 5.0       # the arms' width: the coupon's height on the bed, mm
SNAP_POST_W = 3.0      # stop post thickness, mm
SNAP_POST_L = 1.5      # how far the post reaches back over the tip, mm
SNAP_FRAME = 4.0       # root bar beside the labels, far rail and side rails, mm
SNAP_ROOT = 9.0        # root bar width: room for the labels
SNAP_GAP = 2.0         # air between a post and the next arm, and round the frame's inside


def snap_deflection(pct: float) -> float:
    """The tip deflection that strains the coupon's tapered arm to pct percent (Bayer)."""
    from .snaps import K_TAPERED

    return pct / 100 * K_TAPERED * SNAP_ARM_L ** 2 / SNAP_ARM_H


def _snap(cs: list[float], p: Profile, **_) -> Coupon:
    from .snaps import root_fillets

    if SNAP_ARM_H / 2 < p.min_wall_mm:
        raise ValueError(f"the snap coupon's arm tip ({SNAP_ARM_H / 2:g} mm) is under min_wall on this nozzle")
    l, h = SNAP_ARM_L, SNAP_ARM_H
    ys = [snap_deflection(c) for c in cs]
    pitch = h + max(ys) + SNAP_POST_W + SNAP_GAP
    x_rail = l + SNAP_GAP
    parts, label_y = [], []
    for i, (c, y) in enumerate(zip(cs, ys)):
        y0 = i * pitch
        parts.append(Polygon((0.0, y0), (l, y0), (l, y0 + h / 2), (0.0, y0 + h), align=None))
        parts += [Pos(0, y0) * f for f in root_fillets(h, -(h / 2) / l)]     # as cadlib.snaps roots its arms
        post_y = y0 + h / 2 + y
        parts.append(Pos((l - SNAP_POST_L + x_rail) / 2, post_y + SNAP_POST_W / 2)
                     * Rectangle(x_rail - (l - SNAP_POST_L), SNAP_POST_W))
        label_y.append(y0 + h / 2)
    y_lo = -SNAP_GAP - SNAP_FRAME
    y_hi = (len(cs) - 1) * pitch + h + max(ys) + SNAP_POST_W + SNAP_GAP + SNAP_FRAME
    x_lo, x_hi = -SNAP_ROOT, x_rail + SNAP_FRAME
    parts.append(Pos(x_lo / 2, (y_lo + y_hi) / 2) * Rectangle(-x_lo, y_hi - y_lo))                 # root bar
    parts.append(Pos((x_rail + x_hi) / 2, (y_lo + y_hi) / 2) * Rectangle(x_hi - x_rail, y_hi - y_lo))  # far rail
    for y_side in (y_lo + SNAP_FRAME / 2, y_hi - SNAP_FRAME / 2):                                  # side rails
        parts.append(Pos((x_lo + x_hi) / 2, y_side) * Rectangle(x_hi - x_lo, SNAP_FRAME))
    face = parts[0]
    for f in parts[1:]:
        face = face + f
    body = extrude(face, amount=SNAP_WIDTH)
    for c, y in zip(cs, label_y):
        body += extrude(Pos(x_lo / 2, y, SNAP_WIDTH) * label(f"{c:g}", LABEL_SIZE * 0.8), amount=_relief(p))
    return Coupon("coupon-snap", body, 1, "",
                  f"Each arm is labelled with the strain (%) its root takes when its tip touches the post beside it "
                  f"({SNAP_ARM_L:g} mm arms, {SNAP_ARM_H:g} mm at the root tapering to half, as cadlib.snaps makes "
                  "them, root fillets included). For snaps opened often: press every tip to its post and let go 20 times. The largest "
                  "strain whose root shows no white mark or crack goes into snap_strain_repeat. For snaps assembled "
                  "once: press each tip to its post once and hold it a minute; the largest clean one goes into "
                  "snap_strain_once. Write it as a fraction (2.5 → 0.025).", whole=True, goal="fit",
                  goes_into=f"[materials.{p.material}] snap_strain_repeat or snap_strain_once in printer.toml")


# --- friction: ramps at stepped angles and a block -------------------------------------------

RAMP_L = 30.0          # a ramp's base, mm
RAMP_T = 12.0          # its thickness: the coupon's height on the bed, mm
RAMP_GAP = 4.0
FRICTION_BLOCK = (10.0, 10.0, 12.0)   # the sliding block, printed standing: its sides are walls


def _friction(cs: list[float], p: Profile, **_) -> Coupon:
    """Ramps standing on the bed, their slopes vertical walls drawn by perimeters (as a ratchet's face
    or a snap's side), each labelled with its angle on top, and a block whose sides are walls too."""
    body = None
    per_row = max(1, int((p.usable_volume_mm[0] - 2 * EDGE) // (RAMP_L + RAMP_GAP)))
    row_h = RAMP_L * math.tan(math.radians(max(cs))) + RAMP_GAP
    for i, a in enumerate(cs):
        x, y = (i % per_row) * (RAMP_L + RAMP_GAP), -(i // per_row) * row_h
        h = RAMP_L * math.tan(math.radians(a))
        ramp = extrude(Polygon((x, y), (x + RAMP_L, y), (x, y + h), align=None), amount=RAMP_T)
        ramp -= extrude(Pos(x + RAMP_L / 4, y + h / 4, RAMP_T - _relief(p)) * label(f"{a:g}", LABEL_SIZE * 0.8),
                        amount=_relief(p) + 0.01)
        body = ramp if body is None else body + ramp
    bx, by, bz = FRICTION_BLOCK
    rows = (len(cs) - 1) // per_row + 1
    body += Pos(bx / 2, -(rows - 1) * row_h - BODY_GAP - by / 2, bz / 2) * Box(bx, by, bz)   # below the ramps
    return Coupon("coupon-friction", body, len(cs) + 1, "",
                  "Lay each ramp on its long base side, slope up, and put the block on the slope on one of its "
                  "sides, its layer lines running down the slope (as a ratchet's or a snap's face meets its "
                  "partner). Start at the lowest angle: the first angle where the block slides off by itself from "
                  "rest is the friction angle. tan of it goes into friction_mu (12.5° → 0.22, 15° → 0.27, "
                  "17.5° → 0.32, 20° → 0.36, 22.5° → 0.41, 25° → 0.47). Tell me the angle.",
                  whole=True, goal="fit",
                  goes_into=f"[materials.{p.material}] friction_mu in printer.toml (tan of the angle)")


# --- detent: rotors with stepped notch depth on pins, a spring arm each ------------------------

DETENT_R = 12.0
DETENT_H = 5.0
DETENT_PIN_D = 6.0
DETENT_BASE_T = 2.0


def _detent(cs: list[float], p: Profile, **_) -> Coupon:
    from .detent import Detent, detent_arm, notches

    pitch_x = 2 * DETENT_R + 28.0
    per_row = max(1, int((p.usable_volume_mm[0] - 2 * EDGE) // pitch_x))
    pitch_y = 2 * DETENT_R + 24.0
    stator_rows = (len(cs) - 1) // per_row + 1
    parts, rotors = None, None
    for i, c in enumerate(cs):
        cx, cy = (i % per_row) * pitch_x, -(i // per_row) * pitch_y
        d = Detent(r=DETENT_R, angles=(0, 45, 90, 135, 180, 225, 270, 315), p=p, depth=c, height=DETENT_H)
        arm, _ = detent_arm(d, length=12.0, width=DETENT_H)
        # the stator: a base plate with an axle pin, the arm standing on the plate
        base = Pos(cx + 6, cy - 2, DETENT_BASE_T / 2) * Box(2 * DETENT_R + 24, 2 * DETENT_R + 20, DETENT_BASE_T)
        pin = Pos(cx, cy, DETENT_BASE_T + (DETENT_H + 1) / 2) * Cylinder(DETENT_PIN_D / 2, DETENT_H + 1)
        stator = base + pin + Pos(cx, cy, DETENT_BASE_T) * arm
        stator += extrude(Pos(cx - DETENT_R + 3, cy - DETENT_R - 6, DETENT_BASE_T) * label(label_text(c), LABEL_SIZE),
                          amount=_relief(p))
        parts = stator if parts is None else parts + stator
        # the rotor, printed beside: notched rim, a slide-fit bore for the pin
        rotor = Pos(0, 0, DETENT_H / 2) * Cylinder(DETENT_R, DETENT_H) - notches(d)
        rotor -= Pos(0, 0, DETENT_H / 2) * Cylinder((DETENT_PIN_D + p.print_in_place_gap_mm) / 2 + 0.05, DETENT_H + 1)   # turns: a slide fit needed grease
        # its depth debossed on top, between the bore and the rim: rotors come off the plate and get mixed up
        rotor -= extrude(Pos(0, DETENT_R / 2 + 0.5, DETENT_H - _relief(p)) * label(label_text(c), LABEL_SIZE * 0.8),
                         amount=_relief(p) + 0.01)
        rx = (i % per_row) * pitch_x
        ry = -stator_rows * pitch_y - (i // per_row) * (2 * DETENT_R + BODY_GAP)
        rotor = Pos(rx, ry, 0) * rotor
        rotors = rotor if rotors is None else rotors + rotor
    return Coupon("coupon-detent", parts + rotors, 2 * len(cs), "",
                  "Each stator and its rotor are labelled with the notch depth. Put the rotor with the same label on its pin, "
                  "notches at the spring arm's bump, and turn it by hand both ways a few times. The depth that "
                  "clicks clearly into every notch and turns without forcing goes to detent_depth_mm; "
                  "say too if the arm whitens at its root.",
                  whole=True, goal="fit", goes_into="[tolerances] detent_depth_mm in printer.toml (tell me the depth)")


# --- pilot: self-tapping screw pilots at stepped diameters -------------------------------------

PILOT_DEPTH = 8.0


def _pilot(cs: list[float], p: Profile, size: str = "M3", **_) -> Coupon:
    """Blind pilots of the stated diameters (no clearance added: the screw cuts its own thread), each
    PILOT_DEPTH deep (over 2 × d), in a block."""
    widest = max(cs)
    cell_w = max(widest, 2 * LABEL_SIZE) + 2 * GAP + 2
    cell_d = widest + LABEL_GAP + LABEL_SIZE + 2 * GAP
    xy = _grid(len(cs), cell_w, cell_d, p)
    t = PILOT_DEPTH + 2.0
    hole_y = (cell_d - 2 * GAP) / 2 - widest / 2
    label_y = hole_y - widest / 2 - LABEL_GAP - LABEL_SIZE / 2
    body = _plate(xy, cell_w, cell_d, t)
    body -= [Pos(x, y + hole_y, t - PILOT_DEPTH / 2 + 0.01) * Cylinder(c / 2, PILOT_DEPTH + 0.02) for c, (x, y) in zip(cs, xy)]
    body += [extrude(Pos(x, y + label_y, t) * label(f"{c:.1f}", LABEL_SIZE), amount=_relief(p)) for c, (x, y) in zip(cs, xy)]
    return Coupon(f"coupon-pilot-{size}", body, 1, "",
                  f"Drive a real {size} self-tapping (or machine) screw into each hole with a screwdriver. The "
                  "smallest diameter that takes the screw all the way without cracking the plastic or a "
                  "wrist-breaking torque, and holds when you pull on it, is the pilot for self_tap_hole.",
                  whole=True, goal="fit", goes_into=f"cadlib.fasteners SELF_TAP_D['{size}'] (tell me the diameter)")


FEATURES: dict[str, Feature] = {
    "hole": Feature((0.0, 0.5, 0.1), "hole_clearance_mm", _hole, ("d",)),
    "press": Feature((0.0, 0.25, 0.05), "press_fit_mm", _pin_hole("press"), ("d",)),
    "slide": Feature((0.05, 0.4, 0.05), "slide_fit_mm", _pin_hole("slide"), ("d",)),   # 2026-12-02: .15 already free
    "magnet": Feature((0.0, 0.3, 0.05), "magnet_fit_mm", _magnet, ("d", "h", "size")),
    "thread": Feature((0.1, 0.4, 0.05), "thread_clearance_mm", _thread, ("size",)),   # 2026-12-02: .20 had a tiny play
    "leak": Feature((2.0, 6.0, 2.0), "watertight_lines", _leak, fit=False),            # line counts
    "bend": Feature((0.0, 0.0, 1.0), "", _bend, ("series",), stepped=False, fit=False),
    "shaft": Feature((0.0, 0.45, 0.05), "shaft_press_mm", _shaft, ("size",)),
    "snap": Feature((1.0, 4.0, 0.5), "", _snap, fit=False),                           # strain in percent
    "friction": Feature((10.0, 35.0, 2.5), "", _friction, fit=False),                 # ramp angles
    "detent": Feature((0.60, 1.05, 0.15), "", _detent, fit=False),   # from just over the least bite snaps allows at a 0.25 slide fit
    "pilot": Feature((2.4, 3.0, 0.1), "", _pilot, ("size",), fit=False),               # pilot diameters
}


def fit_features() -> list[str]:
    """The features whose samples go into the print manifest as a `fit` calibration block."""
    return [name for name, f in FEATURES.items() if f.stepped and f.fit and f.key]


def series(feature: str, start: float | None = None, stop: float | None = None,
           step: float | None = None) -> list[float]:
    """The values a coupon steps through: the given range, else the feature's own."""
    if feature not in FEATURES:
        raise ValueError(f"no coupon {feature!r}, there are: {', '.join(FEATURES)}")
    lo, hi, st = FEATURES[feature].defaults
    return values(lo if start is None else start, hi if stop is None else stop, st if step is None else step)


def samples(cs: list[float]) -> list[dict]:
    """The `samples` of a fit coupon's calibration block: the printed label and the value of each."""
    return [{"label": label_text(c), "value": c} for c in cs]


def make(feature: str, p: Profile, *, start: float | None = None, stop: float | None = None,
         step: float | None = None, **opts) -> Coupon:
    """The coupon for one feature; start/stop/step default to the feature's own range."""
    if feature not in FEATURES:
        raise ValueError(f"no coupon {feature!r}, there are: {', '.join(FEATURES)}")
    f = FEATURES[feature]
    if not f.stepped and any(v is not None for v in (start, stop, step)):
        raise ValueError(f"the {feature} coupon has no value series: --from, --to and --step don't apply")
    cs = series(feature, start, stop, step)
    opts = {k: v for k, v in opts.items() if v is not None}
    for name, value in opts.items():
        if name not in f.options:
            raise ValueError(f"--{name} is not used by the {feature} coupon (it takes: "
                             f"{', '.join('--' + o for o in f.options) or 'no size options'})")
        if name in ("d", "h") and not value > 0:
            raise ValueError(f"--{name} must be above 0, got {value}")
    return f.build(cs, p, **opts)
