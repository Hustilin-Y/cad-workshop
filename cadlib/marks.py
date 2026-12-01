"""Marks that tell people how a part goes (Norman, The Design of Everyday Things): which way it
turns, which side is which, what lines up with what, which step comes first.

Every symbol is a flat sketch in XY about the origin, `size` mm across its longest side:

    arrow(size, p)              a straight arrow pointing +X
    turn_arrow(size, p, ccw)    a 270° arc arrow: turn this way (threads, bayonets; a must on left-hand ones)
    lock(size, p, open=False)   a padlock, closed or open (two ends of a turn or a latch)
    index(size, p)              a triangle pointing +Y: line this up with its partner's mark
    tag(text, size, p)          lettering: L / R, step numbers, sizes such as "M4" or "Ø20"

`relief(sketch, p, mode, layers)` makes it a tool in the `cadlib.fasteners` frame (the face at Z = 0
facing +Z): "emboss" stands `layers` layers above the face (add it), "deboss" sinks as deep (subtract
it). Place it with Pos/Rot like any tool; the part keeps its STEP.

Printability: every stroke is at least two nozzle lines wide (`stroke`), and a symbol or text too
small for that is refused rather than printed as a blob. A mark on a face that lies on the bed
prints mirrored and flat: put marks on the top or the sides.
"""

from __future__ import annotations

import math

from build123d import Circle, Part, Plane, Polygon, Pos, Rectangle, Sketch, extrude, mirror

from .config import Profile
from .text import label

EPS = 0.01
MIN_LINES = 2          # a stroke no thinner than this many nozzle lines
STROKE_SHARE = 0.12    # a symbol's stroke as a share of its size, when that is wider
TEXT_STROKE = 0.15     # the thinnest stem of DejaVu Sans Bold as a share of its size (measured ~0.19 on "I")
MODES = ("emboss", "deboss")


def stroke(size: float, p: Profile) -> float:
    """A symbol's line width: a share of its size, no thinner than two nozzle lines."""
    return max(MIN_LINES * p.nozzle_mm, STROKE_SHARE * size)


def _min_line(p: Profile) -> float:
    return MIN_LINES * p.nozzle_mm


def _check(size: float, needed: float, what: str, p: Profile) -> None:
    if size < needed - 1e-9:
        raise ValueError(f"{what} {size:g} mm is too small for a {p.nozzle_mm:g} nozzle: its lines would be thinner "
                         f"than {MIN_LINES} nozzle lines. Make it at least {needed:.1f} mm")


def arrow(size: float, p: Profile) -> Sketch:
    """A straight arrow `size` long pointing +X, centred on the origin."""
    w = stroke(size, p)
    _check(size, 5 * _min_line(p), "an arrow of", p)
    head_l, head_w = 0.4 * size, max(3 * w, 0.45 * size)
    shaft_l = size - head_l
    shaft = Pos(-size / 2 + shaft_l / 2 + EPS, 0) * Rectangle(shaft_l + 2 * EPS, w)
    x0 = size / 2 - head_l
    head = Polygon((x0, -head_w / 2), (size / 2, 0), (x0, head_w / 2), align=None)
    return shaft + head


def turn_arrow(size: float, p: Profile, ccw: bool = True) -> Sketch:
    """A 270° arc arrow `size` across, centred on the origin: turn anticlockwise (seen from above
    the face), or clockwise with ccw=False."""
    w = stroke(size, p)
    _check(size, 8 * _min_line(p), "a turn arrow of", p)
    head_w = 3 * w
    r = size / 2 - head_w / 2                         # the arc's centre line; the head reaches size / 2
    ring = Circle(r + w / 2) - Circle(r - w / 2)
    gap = Polygon((0, 0), (2 * size, 0), (2 * size, -2 * size), (0, -2 * size), align=None)   # the 4th quadrant
    arc = ring - gap                                  # from 0° anticlockwise round to 270°
    head_l = min(0.35 * size, 0.5 * math.pi * r)      # stays inside the open quadrant
    # the arc ends at 270°, (0, -r), heading +X; the head's base reaches w/2 back into the arc so the
    # two fuse, and its points run anticlockwise so the face's normal is +Z
    back = w / 2
    head = Polygon((-back, -r - head_w / 2), (head_l, -r), (-back, -r + head_w / 2), align=None)
    out = arc + head
    return out if ccw else mirror(out, Plane.XZ)


def lock(size: float, p: Profile, open: bool = False) -> Sketch:
    """A padlock `size` tall (closed), centred on the origin; open: the shackle lifted and swung
    off its right leg, so it reads as unlocked at a glance."""
    w = stroke(size, p)
    _check(size, 8 * _min_line(p), "a lock of", p)
    body_w, body_h = 0.75 * size, 0.55 * size
    body_y = -size / 2 + body_h / 2
    body = Pos(0, body_y) * Rectangle(body_w, body_h)
    if size >= 12 * _min_line(p):                      # room for a keyhole that still prints
        body -= Pos(0, body_y + 0.05 * size) * Circle(max(w, 0.08 * size))
    r = body_w / 2 - w / 2 - 0.08 * size               # the shackle's centre line
    top_of_body = -size / 2 + body_h
    lift = 0.2 * size if open else 0.0
    arc_y = size / 2 - r - w / 2                        # the shackle's top reaches size / 2 when closed
    leg_h = arc_y - top_of_body + EPS
    shackle = Pos(0, arc_y + lift) * ((Circle(r + w / 2) - Circle(r - w / 2))
                                       - Pos(0, -r - w) * Rectangle(2 * (r + w), 2 * (r + w)))
    left = Pos(-r, top_of_body + leg_h / 2 + lift / 2 - EPS) * Rectangle(w, leg_h + lift)
    right_h = leg_h if not open else leg_h * 0.4       # open: the right leg stops short of the body
    right_y = top_of_body + leg_h - right_h / 2 + lift if open else top_of_body + leg_h / 2 - EPS
    right = Pos(r, right_y) * Rectangle(w, right_h + (EPS if open else 0))
    return body + shackle + left + right


def index(size: float, p: Profile) -> Sketch:
    """A triangle `size` wide pointing +Y, centred on the origin: an alignment mark."""
    _check(size, 4 * _min_line(p), "an index mark of", p)
    h = 0.8 * size
    return Polygon((-size / 2, -h / 2), (size / 2, -h / 2), (0, h / 2), align=None)


def tag(text: str, size: float, p: Profile) -> Sketch:
    """Lettering `size` mm (font size), centred: L / R, step numbers, sizes. Refused when its
    thinnest stems would be under two nozzle lines."""
    if not text.strip():
        raise ValueError("an empty tag: give the text to print")
    _check(size, _min_line(p) / TEXT_STROKE, f"text {text!r} at", p)
    return label(text, size)


def relief(sketch: Sketch, p: Profile, mode: str = "emboss", layers: int = 3) -> Part:
    """The mark as a tool with the face at Z = 0: "emboss" stands `layers` layers above it (add it to
    the part), "deboss" sinks as deep (subtract it)."""
    if mode not in MODES:
        raise ValueError(f"mode {mode!r}: {' or '.join(MODES)}")
    if layers < 1:
        raise ValueError(f"layers {layers!r}: at least one layer")
    depth = layers * p.layer_mm
    # dir is explicit: a face whose points run clockwise has its normal down and would extrude into the part
    if mode == "emboss":
        return Pos(0, 0, -EPS) * extrude(sketch, amount=depth + EPS, dir=(0, 0, 1))
    return Pos(0, 0, -depth) * extrude(sketch, amount=depth + EPS, dir=(0, 0, 1))
