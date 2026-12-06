"""Grip: texture that says how a part is handled (Norman, The Design of Everyday Things).

The form of a grip picks the motion, so each tool is for one motion, and goes only where the hand
acts (a one-sided pad also tells which way up the part is held):

    fluted_knob(d, height, p)     a round knob that turns: the knob itself, grooves with rounded edges
    flutes(d, height, p)          the grooves alone, as a cutter (their edges stay sharp)
    ribs(width, length, p)        a pad that is pressed or slid along: low ribs across the motion
    finger_groove(length, p)      a lid that slides: a shallow dish with no overhang, it can only be pushed

Every tool is in the `cadlib.fasteners` frame: the face at Z = 0, facing +Z. `flutes` and
`finger_groove` go down into the part (subtract them), `ribs` stand on the face (add them). Place
them with Pos/Rot.

Printing: flutes run along Z, so a knob printed standing gets them as plain vertical walls; ribs and
a finger groove belong on a face that is on top in print (on a side face, turn the ribs to run
vertically). Every land, rib and groove is at least two nozzle lines wide, and a rib stands a whole
number of layers.

The pitches and sizes are UNVERIFIED starting points for fingers, not measured on prints yet.
"""

from __future__ import annotations

import math

from build123d import Box, Circle, Cylinder, Part, Pos, Rot, Sketch, extrude, offset

from .config import Profile
from .layers import snap

EPS = 0.01
MIN_LINES = 2           # every rib, land and groove at least this many nozzle lines wide
FLUTE_PITCH = 3.0       # a knob's flutes, centre to centre round the rim, mm
RIB_PITCH = 2.5         # a pad's ribs, centre to centre, mm
RIB_LAYERS = 3          # a rib's height in layers (0.6 mm on 0.2 mm layers)
FINGER_W = 16.0         # a finger groove's width across the motion: a fingertip
FINGER_DEPTH = 1.5      # its depth at the middle


def _min_w(p: Profile) -> float:
    return MIN_LINES * p.nozzle_mm


def flute_count(d: float, p: Profile, pitch: float = FLUTE_PITCH) -> int:
    """Flutes round a Ø`d` knob: as many as fit at `pitch`, at least 6."""
    return max(6, round(math.pi * d / pitch))


def flutes(d: float, height: float, p: Profile, pitch: float = FLUTE_PITCH, n: int | None = None) -> Part:
    """Round-bottomed grooves down the side of a Ø`d` knob, `height` long from Z = 0 down: subtract
    them from the knob (its axis on Z). A flute is a third of the pitch deep and two thirds wide;
    the land between two flutes and the flute itself are at least two nozzle lines."""
    if d <= 0 or height <= 0:
        raise ValueError("flutes: d and height must be positive")
    n = flute_count(d, p, pitch) if n is None else n
    step = math.pi * d / n               # the pitch actually used round the rim
    r = step / 3                         # flute radius: 2r wide, r deep, a land of step - 2r
    if step - 2 * r < _min_w(p):                        # the land, a third of the step, is the narrower
        raise ValueError(f"flutes: {n} round a Ø{d:g} knob leave {step:.2f} mm each, under "
                         f"{3 * _min_w(p):.1f} for a land two lines wide: fewer flutes or a larger knob")
    if r > d / 4:
        raise ValueError(f"flutes: Ø{d:g} is too small for {n} flutes")
    one = Pos(d / 2, 0, (EPS - height) / 2) * Cylinder(r, height + EPS)
    out = None
    for k in range(n):
        f = Rot(0, 0, 360.0 * k / n) * one
        out = f if out is None else out + f
    return out


EDGE_R = 0.6            # a knob's flute edges are rounded this much: sharp ones cut the hand when turned hard


def fluted_knob(d: float, height: float, p: Profile, pitch: float = FLUTE_PITCH, n: int | None = None,
                edge_r: float = EDGE_R) -> Part:
    """A round knob Ø`d`, `height` along Z from z = 0, with flutes down its side whose edges are rounded
    by `edge_r` (test plate 2026-12-05: sharp lands cut the hand). Fuse a shaft bore or a base to it."""
    if d <= 0 or height <= 0:
        raise ValueError("fluted_knob: d and height must be positive")
    n = flute_count(d, p, pitch) if n is None else n
    step = math.pi * d / n
    r = step / 3
    if step - 2 * r < _min_w(p):
        raise ValueError(f"fluted_knob: {n} flutes round Ø{d:g} leave lands under two lines: fewer flutes or a larger knob")
    rr = min(edge_r, (step - 2 * r) / 3)
    section = Sketch() + Circle(d / 2)
    for k in range(n):
        a = math.radians(360.0 * k / n)
        section -= Pos(d / 2 * math.cos(a), d / 2 * math.sin(a)) * Circle(r)
    section = offset(offset(section, amount=-rr), amount=rr)      # an opening: rounds the land edges
    return extrude(section, amount=height)


def ribs(width: float, length: float, p: Profile, pitch: float = RIB_PITCH, layers: int = RIB_LAYERS) -> Part:
    """Low ribs on a `width` × `length` pad centred on the origin, each running along X, spaced along Y
    (so a finger sliding along Y meets them): add them to the face. Rib width two nozzle lines,
    height `layers` layers."""
    if width <= 0 or length <= 0:
        raise ValueError("ribs: width and length must be positive")
    if layers < 1:
        raise ValueError("ribs: at least one layer high")
    w = _min_w(p)
    if pitch < 2 * w:
        raise ValueError(f"ribs: pitch {pitch:g} leaves no gap two lines wide between {w:.1f} mm ribs")
    count = max(1, int((length - w) // pitch) + 1)
    h = snap(layers * p.layer_mm, p)
    span = (count - 1) * pitch
    out = None
    for k in range(count):
        rib = Pos(0, -span / 2 + k * pitch, (h - EPS) / 2) * Box(width, w, h + EPS)
        out = rib if out is None else out + rib
    return out


def finger_groove(length: float, p: Profile, width: float = FINGER_W, depth: float = FINGER_DEPTH) -> Part:
    """A shallow dish across a lid, `length` along X, `width` across (Y), `depth` deep in the middle,
    from Z = 0 down: subtract it. A circular segment with no undercut, so a finger can push the lid
    along Y but finds nothing to pull on, and on a top face it prints with no overhang."""
    if min(length, width, depth) <= 0:
        raise ValueError("finger_groove: length, width and depth must be positive")
    if depth >= width / 2:
        raise ValueError(f"finger_groove: {depth:g} deep in {width:g} wide would undercut: under {width / 2:g}")
    r = (width ** 2 / 4 + depth ** 2) / (2 * depth)       # the circle through both edges and the bottom
    dish = Pos(0, 0, r - depth) * Rot(0, 90, 0) * Cylinder(r, length)
    return dish & (Pos(0, 0, (EPS - depth) / 2) * Box(length, width + 2, depth + EPS))   # nothing above the face
