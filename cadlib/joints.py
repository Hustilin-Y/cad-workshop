"""Printed joints that hold an angle: the toothed rosette.

`rosette(teeth, r, p, thickness=...)` is a disc with Hirth-like radial teeth facing +Z, its back
face at Z = -thickness. Every flank is a plane through the axis point, so two discs mesh over the
whole face in any step of `360 / teeth` degrees. One shape is both halves: `mated(part, teeth,
step)` turns a copy over and half a pitch round onto it (the teeth are a triangle wave in the
angle, and a triangle wave shifted by half its period is its own negative). The crests are cut to
`trunc` of their height, so the flanks touch and the crests never bottom out.

A bolt through the centre (`bolt="M6"`, through `cadlib.fasteners`) clamps the pair; loosen it, turn,
tighten. Print the toothed face up (the back on the bed, or the part lying so the teeth face up):
then the flanks are slopes facing up and print at any angle. 45° is the lamp-arm's angle, kept as
the default. Without a bolt a small relief hole stays on the axis, where all the flanks meet in one
point (OCCT would leave an invalid solid there).

The geometry comes from the owner's lamp-arm hinge (parts/lamp-arm/arm.py, 36 teeth, R 22), made
into parameters; that part keeps its own copy.
"""

from __future__ import annotations

import math

from build123d import Cone, Cylinder, Keep, Part, Plane, Polygon, Pos, Rot, Vector, extrude, split

from . import fasteners as f
from .config import Profile

MIN_TEETH = 6
ROOT_MARGIN = 1.0      # the cutting sectors reach this far past the rim
CENTRE_RELIEF = 1.0    # radius of the hole on the axis when there is no bolt hole


def pitch_deg(teeth: int) -> float:
    return 360.0 / teeth


def _slope(teeth: int, flank_deg: float) -> float:
    """Crest height above the mid-plane per mm of radius (the root is as far below)."""
    return math.radians(pitch_deg(teeth) / 2) * math.tan(math.radians(flank_deg)) / 2


def tooth_height(teeth: int, r: float, flank_deg: float = 45.0) -> float:
    """Crest to root at radius r, before the crests are cut."""
    return 2 * _slope(teeth, flank_deg) * r


def _flank_normal(crest_deg: float, root_deg: float, slope: float) -> Vector:
    a, b = math.radians(crest_deg), math.radians(root_deg)
    n = Vector(math.cos(a), math.sin(a), slope).cross(Vector(math.cos(b), math.sin(b), -slope))
    return n if n.Z > 0 else -n


def _sector(center_deg: float, half_deg: float, r: float, z0: float, z1: float) -> Part:
    rb = r / math.cos(math.radians(half_deg)) + ROOT_MARGIN
    a, b = math.radians(center_deg - half_deg), math.radians(center_deg + half_deg)
    tri = Polygon((0, 0), (rb * math.cos(a), rb * math.sin(a)), (rb * math.cos(b), rb * math.sin(b)), align=None)
    return Pos(0, 0, z0) * extrude(tri, amount=z1 - z0)


def _over_teeth(teeth: int, r: float, slope: float) -> list[Part]:
    """What lies above the tooth surface: one convex piece per root, a sector cut by its two flanks."""
    half = pitch_deg(teeth) / 2
    zb = slope * (r + 3) + 2
    pieces = []
    for k in range(teeth):
        root = k * 2 * half + half
        piece = _sector(root, half, r + ROOT_MARGIN, -zb, zb)
        for side in (-1, 1):
            n = _flank_normal(root + side * half, root, slope)
            piece = split(piece, bisect_by=Plane(origin=(0, 0, 0), z_dir=n), keep=Keep.TOP)
        pieces.append(piece)
    return pieces


def rosette(teeth: int, r: float, p: Profile, *, thickness: float, bolt: str | None = None,
            flank_deg: float = 45.0, trunc: float = 0.75) -> Part:
    """A toothed disc of radius r, teeth up (crests at 0°, 1 pitch, …), back at Z = -thickness."""
    if isinstance(teeth, bool) or not isinstance(teeth, int) or teeth < MIN_TEETH:
        raise ValueError(f"rosette: {teeth!r} teeth, give a whole number of at least {MIN_TEETH}")
    if not 0 < trunc < 1:
        raise ValueError(f"rosette: trunc {trunc!r} must be between 0 and 1")
    arc = 2 * math.pi * r / teeth
    if arc < 2 * p.min_wall_mm:
        raise ValueError(f"rosette: {teeth} teeth on R {r:g} leave a {arc:.2f} mm pitch at the rim, under "
                         f"two walls ({2 * p.min_wall_mm:g}); use fewer teeth or a larger disc")
    if thickness < p.min_wall_mm:
        raise ValueError(f"rosette: thickness {thickness!r} behind the teeth is under {p.min_wall_mm:g} (min wall)")
    slope = _slope(teeth, flank_deg)
    top = slope * r + 0.5
    disc = Pos(0, 0, (top - thickness) / 2) * Cylinder(r, top + thickness)
    disc -= _over_teeth(teeth, r, slope)
    rc = 2 * r
    cut_h = trunc * slope * rc
    disc -= Pos(0, 0, cut_h / 2) * Cone(0, rc, cut_h)        # keep z ≤ trunc · slope · radius
    if bolt is not None:
        d = f.metric(bolt).clear_fine + p.hole_clearance_mm
        if d / 2 + p.min_wall_mm > r / 2:
            raise ValueError(f"rosette: a {bolt} hole leaves too little toothed face on R {r:g}")
        disc -= Pos(0, 0, (top - thickness) / 2) * Cylinder(d / 2, top + thickness + 2)
    else:
        disc -= Pos(0, 0, (top - thickness) / 2) * Cylinder(CENTRE_RELIEF, top + thickness + 2)
    solids = disc.solids()
    if len(solids) != 1 or not disc.is_valid:
        raise RuntimeError(f"rosette came out as {len(solids)} bodies (valid: {disc.is_valid})")
    return disc


def mated(part: Part, teeth: int, step: int = 0) -> Part:
    """A copy of a rosette turned over onto it, meshed, `step` pitches round."""
    return Rot(0, 0, pitch_deg(teeth) * (step + 0.5)) * Rot(180, 0, 0) * part
