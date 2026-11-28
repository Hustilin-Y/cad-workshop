"""Mounts: ways to attach a part to something, as tools a model unions onto its own body.

- `board_clamp(thickness, p)`: a C-jaw for the edge of a board (a shelf, a table top), press-on or
  tightened by a screw.
- `pipe_clamp(d, p, kind="snap" | "split")`: a ring for a pipe or rod, snapped on or in two halves.
- `bolt_pattern(name, depth, p)`: the holes of a bought mounting pad, as a cutting tool.
- `ball(size, p)`: a ball for ball-and-socket arms, 1" or 1.5".
- `opengrid_plate(cells_x, cells_y, p)`: a back plate with openGrid snaps to put any mount on a board.

Clamps are drawn as a profile in XY extruded along Z from 0 to the width: they print lying on that
profile, so the jaws and rings have no overhangs. Their screw holes then run along Y, horizontal in
print: small round holes, which print without supports. Fits come from the profile, holes and nut
pockets from `cadlib.fasteners`.
"""

from __future__ import annotations

import math

from build123d import Box, Cone, Cylinder, Part, Polygon, Pos, Rot, Sphere, extrude

from . import fasteners as f
from .config import Profile

# board clamp
BOARD_DEPTH = 20.0     # how far the jaws reach over the board
BOARD_WIDTH = 20.0     # along the board's edge (the extrusion, Z)
JAW = 4.0              # jaw and spine thickness
LIP_L = 4.0            # press-on: the lip at each jaw's tip, along X
CLIP_GRIP = 0.6        # press-on: the lips close the gap to thickness - this. A starting guess: boards
                       # vary by ±0.3 mm, so a clip needs much more than a press fit; tune with --set
# pipe clamp
PIPE_WIDTH = 15.0      # along the pipe (Z)
PIPE_WALL = 3.0        # ring wall
SNAP_OPENING = 0.8     # the snap ring's opening, as a share of the pipe's Ø (under 1: it grips)
SPLIT_GAP = 1.0        # between the split halves on the pipe, closed by the screws: the bore grips
KINDS = ("snap", "split")


def _prism(points, width: float) -> Part:
    return extrude(Polygon(*points, align=None), amount=width, dir=(0, 0, 1))   # +Z whatever the winding


def _screw_along_y(tool: Part, x: float, y: float, z: float) -> Part:
    """A fasteners tool (top at Z = 0, going −Z) turned to enter at height y and go +Y."""
    return Pos(x, y, z) * Rot(90, 0, 0) * tool


def board_clamp(thickness: float, p: Profile, *, depth: float = BOARD_DEPTH, width: float = BOARD_WIDTH,
                jaw: float = JAW, screw: str | None = None, grip: float = CLIP_GRIP) -> Part:
    """A C-jaw over a board's edge. The board's faces are Y = ±gap/2, its edge at X = 0, the spine
    behind it (X < 0), the jaws reach to X = depth.

    gap = thickness + p.slide_fit_mm. Without a screw it presses on: a lip at each jaw's tip closes
    the gap to thickness - grip, chamfered at 45° so the board pushes past it. With a screw ("M5")
    the lower jaw gets a hole and a nut pocket opening into the gap: the screw, turned in from
    outside, pushes the board up and the nut down onto the pocket's floor."""
    if not thickness > 0:
        raise ValueError(f"board clamp: board thickness {thickness!r} must be above 0")
    if screw is None and not 0 < grip < thickness / 2:
        raise ValueError(f"board clamp: grip {grip!r} must be above 0 and under half the board thickness")
    if jaw < p.min_wall_mm:
        raise ValueError(f"board clamp: jaw {jaw!r} mm is under the {p.min_wall_mm:g} min wall")
    g = thickness + p.slide_fit_mm
    low = jaw
    if screw is not None:
        m = f.metric(screw)
        low = max(jaw, m.nut_m + p.layer_mm + p.min_wall_mm)
    body = (Pos(-jaw / 2, (jaw - low) / 2, width / 2) * Box(jaw, g + jaw + low, width)
            + Pos(depth / 2, g / 2 + jaw / 2, width / 2) * Box(depth, jaw, width)
            + Pos(depth / 2, -g / 2 - low / 2, width / 2) * Box(depth, low, width))
    if screw is None:
        bump = (p.slide_fit_mm + grip) / 2
        lip = [(depth, g / 2 + 0.01), (depth - bump, g / 2 - bump), (depth - LIP_L, g / 2 - bump),
               (depth - LIP_L - bump, g / 2 + 0.01)]
        body = body + _prism(lip, width) + _prism([(x, -y) for x, y in reversed(lip)], width)
    else:
        y_out = -g / 2 - low
        x, z = depth / 2, width / 2
        if width < m.nut_s / math.sqrt(3) * 2 + 2 * p.min_wall_mm:
            raise ValueError(f"board clamp: width {width:g} is too narrow for a {screw} nut pocket and its walls")
        # the pocket enters from the gap side (-Y)
        body = body - Pos(x, -g / 2, z) * Rot(-90, 0, 0) * f.nut_pocket(screw, p)
        body = body - _screw_along_y(f.clearance_hole(screw, low + 1, p), x, y_out, z)
    if len(body.solids()) != 1:
        raise RuntimeError(f"board clamp came out as {len(body.solids())} bodies")
    return body


def split_hole_x(d: float, p: Profile, screw: str) -> float:
    """X of the split clamp's screw holes (±)."""
    return (d + p.slide_fit_mm) / 2 + PIPE_WALL + _hex_corner(screw, p)


def _hex_corner(screw: str, p: Profile) -> float:
    """Centre to corner of a nut pocket (its corners point along X)."""
    return (f.metric(screw).nut_s + p.slide_fit_mm) / math.sqrt(3)


def pipe_clamp(d: float, p: Profile, *, width: float = PIPE_WIDTH, wall: float = PIPE_WALL,
               kind: str = "snap", screw: str = "M4"):
    """A clamp for a pipe or rod of Ø d along Z, bore d + p.slide_fit_mm.

    snap: one ring open at +Y, the opening SNAP_OPENING · d across, so the pipe snaps in past its
    middle; a flat foot at -Y to mount it by. Returns the part.
    split: two halves meeting at Y = 0 with SPLIT_GAP between them, ears with screw holes at ±X, a
    nut pocket under the lower half and the screw's head on the upper. Returns (lower, upper)."""
    if kind not in KINDS:
        raise ValueError(f"pipe clamp kind {kind!r}: there are {', '.join(KINDS)}")
    if not d > 0:
        raise ValueError(f"pipe clamp: Ø{d!r} must be above 0")
    if wall < p.min_wall_mm:
        raise ValueError(f"pipe clamp: wall {wall!r} mm is under the {p.min_wall_mm:g} min wall")
    r = (d + p.slide_fit_mm) / 2
    ro = r + wall
    z = width / 2
    bore = Pos(0, 0, z) * Cylinder(r, width + 2)
    if kind == "snap":
        ring = Pos(0, 0, z) * Cylinder(ro, width) + Pos(0, -(ro + r) / 2, z) * Box(2 * ro, ro - r, width)
        half = SNAP_OPENING * d / 2
        ring = ring - bore - Pos(0, ro, z) * Box(2 * half, 2 * ro, width + 2)
        if len(ring.solids()) != 1:
            raise RuntimeError(f"pipe clamp came out as {len(ring.solids())} bodies")
        return ring
    x_h = split_hole_x(d, p, screw)
    outer = x_h + _hex_corner(screw, p) + p.min_wall_mm
    g = SPLIT_GAP / 2
    lower = Pos(0, -(ro + g) / 2, z) * Box(2 * outer, ro - g, width) - bore
    upper = Pos(0, (ro + g) / 2, z) * Box(2 * outer, ro - g, width) - bore
    for x in (-x_h, x_h):
        hole = f.clearance_hole(screw, 2 * ro + 2, p)
        lower = lower - _screw_along_y(hole, x, -ro - 1, z) - _screw_along_y(f.nut_pocket(screw, p), x, -ro, z)
        upper = upper - _screw_along_y(hole, x, -ro - 1, z)
    for name, part in (("lower", lower), ("upper", upper)):
        if len(part.solids()) != 1:
            raise RuntimeError(f"pipe clamp {name} half came out as {len(part.solids())} bodies")
    return lower, upper


# --- bolt patterns of bought pads ---------------------------------------------------

# name: (screw, hole centres). Sources:
#   vesa-75, vesa-100: VESA FDMI / MIS-D, 75 × 75 and 100 × 100 mm, M4 screws (VESA mount, Wikipedia
#     table of the standard; Ergotron's VESA standard page).
#   amps: 4 holes on a 38 × 30 mm rectangle (Arkon and Bulletpoint pages on the AMPS pattern). No
#     source found gives the screw size, so it is passed in (`screw=`), never assumed.
#   camera: one 1/4"-20 UNC screw, the camera and tripod thread (sizes in cadlib.fasteners.INCH).
PATTERNS: dict[str, tuple[str | None, list[tuple[float, float]]]] = {
    "vesa-75": ("M4", [(x, y) for x in (-37.5, 37.5) for y in (-37.5, 37.5)]),
    "vesa-100": ("M4", [(x, y) for x in (-50.0, 50.0) for y in (-50.0, 50.0)]),
    "amps": (None, [(x, y) for x in (-19.0, 19.0) for y in (-15.0, 15.0)]),
    "camera": ("1/4-20", [(0.0, 0.0)]),
}


def bolt_pattern(name: str, depth: float, p: Profile, *, screw: str | None = None, nut: bool = False) -> Part:
    """The holes of a bought mounting pad as a cutting tool: top at Z = 0 (the face the pad sits on),
    `depth` down, centred on (0, 0). `nut=True` adds a nut pocket at the far face (Z = -depth) for each."""
    if name not in PATTERNS:
        raise ValueError(f"bolt pattern {name!r}: there are {', '.join(PATTERNS)}")
    size, centres = PATTERNS[name]
    size = screw or size
    if size is None:
        raise ValueError(f"bolt pattern {name!r}: no source gives its screw size, pass screw= (measure the pad)")
    m = f.thread(size)
    if nut and depth < m.nut_m + p.layer_mm + p.min_wall_mm:
        raise ValueError(f"bolt pattern: {depth:g} mm is too thin for a {size} nut pocket and a wall above it")
    tool = Part()
    for x, y in centres:
        tool += Pos(x, y, 0) * f.clearance_hole(size, depth + f.EPS, p)
        if nut:
            tool += Pos(x, y, -depth) * Rot(180, 0, 0) * f.nut_pocket(size, p)
    return tool


# --- ball ---------------------------------------------------------------------------

# The two common sizes of ball-and-socket arms: 1" (25.4 mm) and 1.5" (38.1 mm) balls.
BALLS = {"1in": 25.4, "1.5in": 38.1}
NECK_SHARE = 0.5      # neck Ø as a share of the ball's: passes the arms' socket openings, stays stiff


def _ball_r(size: str) -> float:
    if size not in BALLS:
        raise ValueError(f"ball {size!r}: there are {', '.join(BALLS)}")
    return BALLS[size] / 2


def ball_centre(size: str, *, neck: float = 8.0) -> float:
    """Z of the ball's centre above its base."""
    r = _ball_r(size)
    t = r / math.sqrt(2)
    return neck + (t - NECK_SHARE * r) + t


def ball(size: str, p: Profile, *, neck: float = 8.0) -> Part:
    """A ball for ball-and-socket arms on a neck, standing on Z = 0, printed upright. Below 45°
    latitude a sphere overhangs, so a 45° cone tangent there carries it down to the neck."""
    r = _ball_r(size)
    if neck < 0:
        raise ValueError(f"ball: neck {neck!r} mm must not be negative")
    rn = NECK_SHARE * r
    if 2 * rn < p.min_wall_mm:
        raise ValueError("ball: neck thinner than a wall")
    t = r / math.sqrt(2)
    zc = ball_centre(size, neck=neck)
    zt = zc - t
    cone_h = t - rn
    body = Pos(0, 0, zc) * Sphere(r) + Pos(0, 0, zt - cone_h / 2) * Cone(rn, t, cone_h)
    if neck > 0:
        body += Pos(0, 0, (neck + 0.01) / 2) * Cylinder(rn, neck + 0.01)   # overlaps the cone a hair
    if len(body.solids()) != 1:
        raise RuntimeError(f"ball came out as {len(body.solids())} bodies")
    return body


# --- openGrid back ---------------------------------------------------------------------


def opengrid_plate(cells_x: int, cells_y: int, p: Profile, *, lite: bool = False) -> Part:
    """A back plate cells_x × cells_y openGrid cells, BACK_MM thick, with a snap on each cell.

    `cadlib.opengrid`'s convention: the back face is Z = 0, the snaps stand up to the wall (+Z), the
    plate lies below (-Z), +Y is up on the wall. Union a mount onto its front face (Z = -BACK_MM)."""
    from . import opengrid as og

    for name, n in (("cells_x", cells_x), ("cells_y", cells_y)):
        if isinstance(n, bool) or not isinstance(n, int) or n < 1:
            raise ValueError(f"openGrid plate: {name} = {n!r}, at least one whole cell")
    w, h = cells_x * og.PITCH, cells_y * og.PITCH
    plate = Pos(0, 0, -og.BACK_MM / 2) * Box(w, h, og.BACK_MM)
    for x, y in og.grid_positions(w, h):
        plate += Pos(x, y, 0) * og.snap(lite=lite)
    return plate
