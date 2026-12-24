"""Cantilever bracket: a wall plate, an arm and bracing, drawn as an elevation and extruded to depth.

Frame: the plate occupies -plate_t <= x <= 0 (its back, x = -plate_t, lies against the wall), the arm
runs along +X at the top, z from 0 to `height`, the depth runs along Y centred on y = 0. The
elevation lives in Plane.XZ (u = X, v = Z), so every void and lattice cell is a through-cut along Y.

Mounting: keyhole slots in the plate. The screws are set in the wall first, their heads pass the
round entries on the plate's back and the bracket slides down onto them. The heads ride in a channel
inside the plate, so the bracing in front of the plate stays whole and needs no driver access.

Print orientations: "-y" (default) lies the elevation on the bed, every cut is vertical and the load
acts in the layer plane. "-x" stands the bracket on its wall plate: a void between members is then
filled under its roof down to a 45 degree tent, holes get a 45 degree cap and pockets keep flat-top roofs.

Rules of thumb (part 1 has no load calculation): the arm tapers by the dialect's ratio, the bracing
meets the arm at 0.75-0.9 of the reach, relief ribs are 2 x min_wall wide.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np
from build123d import Box, Compound, Cylinder, Edge, Face, Kind, Plane, Pos, Rot, Solid, Vector, Wire, extrude, offset

from cadlib import fasteners
from pathlib import Path

from cadlib.config import PRINTER_TOML, Profile
from cadlib.style.archetypes.elevation import (
    RIB_HEIGHT_LAYERS, RIB_WIDTH_WALLS, ROOF_DEG, THIN_EDGE, band, cap_face, disc, extrude_y, fuse, offset_path, one,
    point_field, poly, round_corners, shift,
)
from cadlib.style.archetypes.types import Archetype, Load, Support, Tunable
from cadlib.style.dialects import Dialect, edge_size, finish_extrusion, get_dialect
from cadlib.style.lattice import LatticeCut, _segments, lattice
from cadlib.style.log import note
from cadlib.style.members import catenary, curved_beam, rib, taper_beam, truss
from cadlib.style.outline import Point, arch, clip_roof
from cadlib.style.plane import in_plane_up

ALLOWED_PRINT_DOWN = ("-y", "-x")

# Archetype ratios (dimensionless, see the module docstring).
GAUDI_BRACE_AT = 0.8       # the catenary brace meets the arm at this share of the reach
GAUDI_BRACE_ROOT = 1.6     # brace width at the plate / root_t
GAUDI_SAG = 0.1            # brace sag / chord length
GAUDI_DROOP = 0.08         # the arm's tip droops by this share of the reach
GOTHIC_STRUT_TO = 0.85     # the buttress strut meets the arm at this share of the reach
GOTHIC_STRUT_W = 0.8       # strut width / root_t
GOTHIC_ARCH_SPAN = 0.25    # pointed window span / reach
GOTHIC_APEX_GAP = 0.4      # solid left between the window's point and the arm's underside / root_t
GOTHIC_FINIAL = 1.2        # spear finial beyond the eye / eye radius
HITECH_NODES_AT = (0.5, 0.9)
HITECH_BAR = 0.3           # truss bar / root_t (floored at 2 x min_wall)
HITECH_NODE = 2.5          # node disc diameter / bar
HITECH_TRI_CELL = 6.0      # arm pocket triangle side / min_wall
HITECH_POCKET = 1 / 3      # pocket depth / bracket depth
WEB_TO = 0.9               # the parametric web meets the arm at this share of the reach
PARAM_SAG = 0.08           # parametric web underside sag / chord length
PARAM_HEX_CELL = 6.5       # hex pitch / min_wall
PARAM_BAR_MAX = 4.0        # thickest hex bar (at the plate-arm corner) / min_wall
PARAM_BORDER = 2.0         # solid border round the hex field / min_wall
BIO_SAG = 0.12             # biomech web underside sag / chord length
BIO_CELL = 5.0             # smallest organic cell (at the plate-arm corner) / min_wall
BIO_BAR_MAX = 3.0          # thickest organic bar (at the corner) / min_wall
BIO_BORDER = 2.0           # solid rim round the organic field / min_wall
BIO_SEED = 0               # organic lattice seed: the same seed, the same bracket
BIO_BEND = 1.5             # rounding where the web meets the arm and the eye / root_t
BIO_OUTER = 0.8            # rounding of the other outer corners / root_t
RIB_RAMP = 1.1             # standing up, a rib's end slopes over this many rib heights (a little under 45 deg)

_SQRT3 = math.sqrt(3.0)
_RIB_MAX_SLOPE = 0.69  # standing up, a relief rib stops where its path runs flatter than ~46 degrees
_XZ = Plane.XZ


@dataclass(frozen=True)
class CantileverSpec:
    reach: float           # arm length from the plate's front face to the tip, mm
    height: float          # plate height, the arm's top is at z = height, mm
    depth: float           # extrusion depth along Y, mm
    root_t: float          # arm thickness at the plate, mm
    plate_t: float         # wall plate thickness, mm
    screw: str = "M4"
    screw_count: int = 2
    tip_hole: str | None = "M4"
    load_n: float = 20.0   # load hung at the tip hole, N (straight down)
    driven: bool = False   # gaudi and hitech: bracing laid out for load_n (cadlib.structure), see cantilever_for_load
    load_along: str = "tip"  # driven: "tip" (hung at the tip hole) or "shelf" (anywhere on the arm: a triangle lattice, a fan)
    shelf_pattern: str = "triangles"  # hitech shelf lattice: "triangles" (a cell per third of the reach) or "isogrid" (two)


@dataclass(frozen=True)
class _Frame:
    """Sizes derived from the spec, the profile and the dialect."""

    spec: CantileverSpec
    p: Profile
    d: Dialect
    up: Point | None       # print "up" in (x, z), None when the elevation lies flat
    tip_t: float
    eye_r: float           # radius of the round eye at the tip, 0 when the arm is thick enough itself
    arm_end: float         # x where the arm's straight part ends (the eye's centre when there is one)
    tip_at: Point          # tip hole centre (or the tip's middle)
    keep_r: float          # keep-out radius round a screw: (hole + 4 x min_wall) / 2
    edge: float            # dialect edge size used by finish_extrusion
    stress: object = None  # load-driven parametric/biomech: points (k, 3) -> (stress MPa, direction (k, 3))
    printer: Path = PRINTER_TOML   # the printer.toml the load-driven lattice reads strengths and safety from

    @property
    def H(self) -> float:
        return self.spec.height

    @property
    def R(self) -> float:
        return self.spec.reach

    @property
    def pt(self) -> float:
        return self.spec.plate_t

    @property
    def t0(self) -> float:
        return self.spec.root_t

    @property
    def rib_w(self) -> float:
        return RIB_WIDTH_WALLS * self.p.min_wall_mm

    def arm_t(self, x: float) -> float:
        return self.t0 + (self.tip_t - self.t0) * min(max(x / self.arm_end, 0.0), 1.0)


@dataclass
class _Elevation:
    solid: Face                      # the elevation with its inherent voids (members fused)
    thin: float                      # the thinnest member: edge finishes stay below half of it
    web: Face | None = None          # the region a web lattice fills (parametric)
    ribs: list[list[Point]] = field(default_factory=list)  # relief rib paths on the +Y face, in (x, z)
    extra: list[Face] = field(default_factory=list)  # pieces fused after the trim (the gothic finial)


@dataclass(frozen=True)
class _Keyhole:
    """A keyhole slot in the plate: the screw's shank ends at z, the head enters `slide` lower."""

    z: float
    slot_w: float          # shank slot through the plate's back layer
    head_r: float          # entry and channel half width
    back: float            # plate layer behind the head (against the wall)
    front: float           # x of the channel's front face
    slide: float           # travel from the entry up to the shank's stop

    @property
    def z_lo(self) -> float:
        return self.z - self.slide - self.head_r

    @property
    def z_hi(self) -> float:
        return self.z + self.head_r


def cantilever(style: str, spec: CantileverSpec, p: Profile, print_down: str = "-y", *, stress=None,
               solid_web: bool = False, printer: Path = PRINTER_TOML) -> Archetype:
    """A cantilever bracket in the given dialect, see the module docstring for the frame.

    parametric and biomech: `stress` (points (k, 3) -> (stress in MPa, direction (k, 3))) grades the
    lattice by strength instead of by the distance to the plate-arm corner (cantilever_for_load);
    `solid_web` leaves the web uncut, the envelope that stress is solved on."""
    dialect = get_dialect(style)
    if print_down not in ALLOWED_PRINT_DOWN:
        raise ValueError(f"print_down {print_down!r}: the cantilever prints with {' or '.join(ALLOWED_PRINT_DOWN)} down")
    _validate(spec, p)
    g = replace(_frame(spec, p, dialect, print_down), stress=stress, printer=printer)

    keys = _keyholes(g)
    keepouts = [poly(_keyhole_footprint(g, k, p.min_wall_mm)) for k in keys]
    if spec.driven and style not in DRIVEN_STYLES:
        raise ValueError(f"load-driven bracing is {' and '.join(DRIVEN_STYLES)}; parametric and biomech grade their "
                         "lattice by load through cantilever_for_load")
    elev = (_DRIVEN if spec.driven else _BUILDERS)[style](g)
    edge = min(g.edge, THIN_EDGE * elev.thin)
    if edge < g.edge:
        note("cantilever", f"{style}: edge {g.edge:.1f} mm shrunk to {edge:.1f} mm, thinnest member {elev.thin:.1f} mm", "info")
    # A screw boss in front of each channel that pokes out of the plate, so a head never rides in the
    # open. It joins after the 2D rounding (which would round it away) and is kept out of every void.
    # Lying down its corners are vertical edges that get the dialect's finish: the boss runs on past
    # the channel's ends by that finish, so the rounding never thins the wall round the channel.
    finish = max(min(edge_size(dialect, spec.depth, p), edge), p.layer_mm) if g.up is None else 0.0
    bosses = [poly(_keyhole_footprint(g, k, p.min_wall_mm, boss=True, run_on=finish))
              for k in keys if k.front > -p.min_wall_mm]
    voids = [] if g.up is None else [f for w in elev.solid.inner_wires() for f in _printable_void(Face(w), g.up)]
    for b in bosses:
        voids = [f for v in voids for f in (v - b).faces()]
    # Lying down the voids are finished with the outline. Standing up their tent roofs keep a sharp
    # apex, so they are cut after the finish.
    if g.up is None:
        face = round_corners(elev.solid, g.d, g.edge, edge)
        if bosses:
            face = _trim(fuse([face, *bosses]), g)
        body = finish_extrusion(extrude_y(face, spec.depth), dialect, spec.depth, print_down, p, edge)
    else:
        envelope = round_corners(Face(elev.solid.outer_wire()), g.d, g.edge, edge)
        if bosses:
            envelope = _trim(fuse([envelope, *bosses]), g)  # a boss on the outer outline stays too
        body = finish_extrusion(extrude_y(envelope, spec.depth), dialect, spec.depth, print_down, p, edge)
        if voids:
            body = one(body - extrude_y(Compound(voids), spec.depth + 2))

    cut = None if solid_web else _lattice_cut(g, elev, keepouts, print_down, edge)
    if cut is not None and cut.tool is not None:
        body = one(body - _lattice_tool(g, cut))
    for k in keys:
        body = one(body - _keyhole_tool(g, k, print_down))
    if spec.tip_hole is not None:
        body = one(body - _tip_tool(g))
    if dialect.relief_ribs:
        for path in elev.ribs:
            for run in _printable_runs(g, path):
                body = one(body + _rib_solid(g, run, g.rib_w))

    return Archetype(
        solid=body,
        style=style,
        print_down=print_down,
        allowed_print_down=ALLOWED_PRINT_DOWN,
        supports=[Support((-spec.plate_t, 0.0, spec.height / 2), (-1.0, 0.0, 0.0))],
        loads=[Load((g.tip_at[0], 0.0, g.tip_at[1]), (0, 0, -spec.load_n))],
        tunables={
            "root_t": Tunable("root_t", spec.root_t, 2 * p.min_wall_mm, spec.height / 3),
            "plate_t": Tunable("plate_t", spec.plate_t, 2 * p.min_wall_mm, 12.0),
            "depth": Tunable("depth", spec.depth, 10.0, 60.0),
        },
    )


# --- sizes --------------------------------------------------------------------------------------


def _validate(spec: CantileverSpec, p: Profile) -> None:
    if spec.plate_t < 2 * p.min_wall_mm:
        raise ValueError(f"plate_t {spec.plate_t:g} mm is below 2 x min_wall = {2 * p.min_wall_mm:g} mm")
    if spec.root_t < 2 * p.min_wall_mm:
        raise ValueError(f"root_t {spec.root_t:g} mm is below 2 x min_wall = {2 * p.min_wall_mm:g} mm")
    if spec.root_t > spec.height / 3:
        raise ValueError(f"root_t {spec.root_t:g} mm is over a third of the height {spec.height:g} mm")
    if spec.depth < 10:
        raise ValueError(f"depth {spec.depth:g} mm is below 10 mm")
    if spec.reach < 2 * spec.root_t or spec.height < 3 * spec.root_t:
        raise ValueError(f"reach {spec.reach:g} x height {spec.height:g} mm is too small for root_t {spec.root_t:g} mm")
    if spec.screw_count < 1:
        raise ValueError("the cantilever needs at least one screw")
    if spec.load_along not in ("tip", "shelf"):
        raise ValueError(f"load_along {spec.load_along!r}: tip or shelf")
    if spec.shelf_pattern not in ("triangles", "isogrid"):
        raise ValueError(f"shelf_pattern {spec.shelf_pattern!r}: triangles or isogrid")
    head = fasteners.metric(spec.screw).head_d + 2 * p.slide_fit_mm
    if spec.depth < head + 4 * p.min_wall_mm:
        raise ValueError(f"depth {spec.depth:g} mm leaves no wall round a {head:g} mm keyhole for the {spec.screw} head")


def _hole_d(size: str, p: Profile) -> float:
    return fasteners.clearance_d(size, p)


def _frame(spec: CantileverSpec, p: Profile, d: Dialect, print_down: str) -> _Frame:
    up = in_plane_up(_XZ, print_down)
    tip_t = max(spec.root_t * d.taper, 2 * p.min_wall_mm)
    eye_r, arm_end, x_tip = 0.0, spec.reach, spec.reach
    if spec.tip_hole is not None:
        hole = _hole_d(spec.tip_hole, p)
        room = hole / 2 + 2 * p.min_wall_mm  # the hole plus two walls on each side
        if tip_t < 2 * room:
            # A slender arm ends in a round eye that holds the hole; the arm runs into its centre.
            # The gothic eye sits back so its spear finial ends at the reach.
            eye_r = room
            arm_end = x_tip = spec.reach - room * (1 + (GOTHIC_FINIAL if d.name == "gothic" else 0.0))
        else:
            # Room for the hole's 45 degree cap when the arm stands up.
            x_tip = spec.reach - max(room, hole / 2 * math.sqrt(2) + 2 * p.min_wall_mm)
    g = _Frame(
        spec=spec, p=p, d=d, up=up, tip_t=tip_t, eye_r=eye_r, arm_end=arm_end, tip_at=(0.0, 0.0),
        keep_r=(_hole_d(spec.screw, p) + 4 * p.min_wall_mm) / 2,
        edge=edge_size(d, spec.depth, p),
    )
    if d.name == "gaudi":
        z_tip = _gaudi_arm_centre(g, x_tip)
    elif eye_r:
        z_tip = spec.height - eye_r  # the eye's top runs on tangentially into the arm's flat top
    else:
        z_tip = spec.height - g.arm_t(x_tip) / 2
    return replace(g, tip_at=(x_tip, z_tip))


# --- 2D helpers -----------------------------------------------------------------------------------


def _trim(face, g: _Frame) -> Face:
    """Keep the part of `face` inside the bracket's box: nothing behind the wall or below z = 0."""
    box = poly([(-g.pt, 0), (g.R + 1, 0), (g.R + 1, g.H), (-g.pt, g.H)])
    faces = (face & box).clean().faces()
    if len(faces) != 1:
        raise ValueError(f"the {g.d.name} elevation is not one piece ({len(faces)} pieces)")
    return faces[0]


def _arm(g: _Frame) -> Face:
    x0 = -g.pt / 2
    return poly([(x0, g.H), (g.arm_end, g.H), (g.arm_end, g.H - g.tip_t), (x0, g.H - g.arm_t(x0))])


def _plate(g: _Frame) -> Face:
    return poly([(-g.pt, 0), (0, 0), (0, g.H), (-g.pt, g.H)])


def _eye(g: _Frame) -> list[Face]:
    """The round eye at the tip; standing up, its underside comes to a 45 degree point so it prints."""
    if g.eye_r <= 0:
        return []
    if g.up is None:
        return [disc(g.tip_at, g.eye_r)]
    n = 64
    circle = [(g.eye_r * math.cos(2 * math.pi * k / n), g.eye_r * math.sin(2 * math.pi * k / n)) for k in range(n)]
    down = (-g.up[0], -g.up[1])
    return [poly(shift(clip_roof(circle, down, ROOF_DEG), g.tip_at))]


def _printable_void(void: Face, up: Point) -> list[Face]:
    """The largest part of a void under a 45 degree tent (towards `up`), so its roof needs no support.

    Unlike an opening, a void is bounded by members: its roof is filled down to the tent instead of
    being cut up into a point. The tent's apex is tried at points around the void, the roomiest wins.
    """
    a, b = _segments(void, _XZ)
    span = float(np.ptp(np.concatenate([a, b]), axis=0).max()) * 4
    t = math.tan(math.radians(ROOF_DEG))
    ux, uz = up
    sx, sz = uz, -ux  # sideways, perpendicular to up
    best: list[Face] = []
    best_area = 0.0
    for apex in a[:: max(1, len(a) // 48)]:
        ax, az = float(apex[0]), float(apex[1])
        tent = poly([
            (ax, az),
            (ax + (-ux * span + sx * span / t), az + (-uz * span + sz * span / t)),
            (ax + (-ux * span - sx * span / t), az + (-uz * span - sz * span / t)),
        ])
        common = void & tent
        faces = common.faces() if common is not None else []
        area = sum(f.area for f in faces)
        if area > best_area:
            best, best_area = faces, area
    return best


# --- dialects -------------------------------------------------------------------------------------


def _gothic(g: _Frame) -> _Elevation:
    """A flying buttress under a pointed window.

    A straight strut runs from the plate's foot to the arm near its tip. Above it, against the
    plate, a pointed (two-centred, equilateral) window rises to a sharp point just under the arm,
    with a solid spandrel beside it. The arm ends in an eye with a spear finial. Nervure ribs on
    the +Y face follow the window's head, the strut and the arm's lower edge.
    """
    w = max(GOTHIC_STRUT_W * g.t0, 2 * g.p.min_wall_mm)
    x0 = -g.pt / 2
    xe = min(GOTHIC_STRUT_TO * g.R, g.arm_end - g.eye_r - 2 * w)
    s0, s1 = (x0, w / 2), (xe, g.H - g.arm_t(xe) / 2)
    strut = band(s0, s1, w)
    # The strut's upper edge, the window's floor: z on it at x.
    du, dv = s1[0] - s0[0], s1[1] - s0[1]
    slope = dv / du
    lift = w / 2 * math.hypot(du, dv) / du

    def strut_top(x: float) -> float:
        return s0[1] + slope * (x - s0[0]) + lift

    span = GOTHIC_ARCH_SPAN * g.R
    rise = span * _SQRT3 / 2
    apex_z = g.H - g.arm_t(span / 2) - GOTHIC_APEX_GAP * g.t0
    spring = apex_z - rise
    head = [(u + span / 2, v + spring) for u, v in arch("pointed", span, rise, n=32)]  # right springer -> left
    if spring < strut_top(span) + w:
        raise ValueError(f"the gothic window does not fit above the strut: make the bracket taller than {g.H:g} mm")
    window = [(span, strut_top(span)), *head, (0.0, strut_top(0.0))]
    solid = _trim(fuse([_plate(g), _arm(g), strut, _spandrel(g, s0, s1, w), *_eye(g), *_finial(g)]), g)
    solid = max((solid - poly(window)).faces(), key=lambda f: f.area)

    off = g.edge + g.rib_w / 2 + 0.3  # a rib stays clear of the edge chamfer
    hood = [(x, z) for x, z in offset_path(head, -off)]  # the window head, offset into the spandrel
    strut_rib = [(0.0 + off, strut_top(off) - lift), (xe - w, strut_top(xe - w) - lift)]
    arm_rib = [(span / 2, g.H - g.arm_t(span / 2) + off)]
    x_stop = g.arm_end - g.eye_r - g.rib_w
    while g.arm_t(x_stop) < off + g.rib_w / 2 + g.edge:
        x_stop -= 1.0
    arm_rib.append((x_stop, g.H - g.arm_t(x_stop) + off))
    return _Elevation(solid, min(g.pt, g.tip_t, w), ribs=[hood, strut_rib, arm_rib])


def _spandrel(g: _Frame, s0: Point, s1: Point, w: float) -> Face:
    """Everything above the strut, below the arm and in front of the plate (the window is cut from it)."""
    return poly([s0, s1, (s1[0], g.H - 0.5), (s0[0], g.H - 0.5)])


def _finial(g: _Frame) -> list[Face]:
    """The gothic spear finial beyond the eye: its flanks are steep enough to print standing up."""
    if g.d.name != "gothic" or g.eye_r <= 0:
        return []
    x, z = g.tip_at
    r = g.eye_r
    return [poly([(x + 0.4 * r, z + 0.8 * r), (g.R, z), (x + 0.4 * r, z - 0.8 * r)])]


# The gaudi arm keeps its own builder instead of members.curved_beam: curved_beam makes both sides
# splines, and the 3D rounding along a spline top tessellated into a sliver triangle that the strict
# overhang check counted. An arc top rounds into a torus, which tessellates cleanly. The underside is
# an arc too: OCCT's rounding along the spline underside left a fold 0.004 mm thick on the face that
# the thin wall check counted (PETG fits of 2026-12-08). The arc through three points of the tapered
# underside stays within 0.005 mm of it from the plate to the tip.
def _gaudi_top_circle(g: _Frame) -> tuple[float, float, float]:
    """(cx, cz, r) of the arc the gaudi arm's top follows: level at the plate, drooping to the tip."""
    droop = GAUDI_DROOP * g.R
    x0, x1 = -g.pt, g.arm_end
    # Centre straight below the plate end, so the arc leaves the plate level: r^2 = (x1-x0)^2 + (r-droop)^2.
    r = ((x1 - x0) ** 2 + droop**2) / (2 * droop)
    return x0, g.H - r, r


def _gaudi_top(g: _Frame, x: float) -> float:
    cx, cz, r = _gaudi_top_circle(g)
    return cz + math.sqrt(max(r * r - (x - cx) ** 2, 0.0))


def _gaudi_arm_centre(g: _Frame, x: float) -> float:
    return _gaudi_top(g, x) - g.arm_t(x) / 2


def _gaudi_arm(g: _Frame) -> Face:
    """The arm: an arc on top, an arc underside `arm_t` below it, square ends."""
    x0, x1 = -g.pt, g.arm_end
    xm = (x0 + x1) / 2
    top = Edge.make_three_point_arc(*(Vector(x, 0, _gaudi_top(g, x)) for x in (x0, xm, x1)))
    # arm_t's taper carried on into the plate (where arm_t stays at t0), so one arc fits the whole underside
    taper = lambda x: g.t0 + (g.tip_t - g.t0) * x / g.arm_end   # noqa: E731
    under = Edge.make_three_point_arc(*(Vector(x, 0, _gaudi_top(g, x) - taper(x)) for x in (x1, xm, x0)))
    ends = [Edge.make_line(top @ 1, under @ 0), Edge.make_line(under @ 1, top @ 0)]
    face = Face(Wire([top, ends[0], under, ends[1]]))
    return face if face.normal_at().Y > 0 else -face


def _gaudi(g: _Frame) -> _Elevation:
    arm = _gaudi_arm(g)
    xe = GAUDI_BRACE_AT * g.R
    s, e = (-g.pt / 2, 0.0), (xe, _gaudi_arm_centre(g, xe))
    chord = math.hypot(e[0] - s[0], e[1] - s[1])
    centre = catenary(s, e, GAUDI_SAG * chord, n=16)
    widths = list(np.linspace(GAUDI_BRACE_ROOT * g.t0, g.t0, len(centre)))
    brace = curved_beam(centre, widths, p=g.p)
    # The plate stops inside the arm, whose arc top then runs on from the plate's back without a step.
    plate = poly([(-g.pt, 0), (0, 0), (0, g.H - g.t0 / 2), (-g.pt, g.H - g.t0 / 2)])
    solid = _trim(fuse([plate, arm, brace, *_eye(g)]), g)
    return _Elevation(solid, min(g.pt, g.tip_t, widths[-1]))


def _hitech(g: _Frame) -> _Elevation:
    bar = max(2 * g.p.min_wall_mm, HITECH_BAR * g.t0)
    node_d = HITECH_NODE * bar
    # The foot node sits on the plate face. The arm nodes sit on the arm's centre line, so the
    # diagonals run straight into the arm and their discs stay inside its outline: nothing bulges
    # below the arm, the junction is the 2D rounding's small fillet.
    arm_nodes = [(f * g.R, g.H - g.arm_t(f * g.R) / 2) for f in HITECH_NODES_AT]
    if node_d > min(g.t0, g.tip_t) - 2 * g.p.min_wall_mm:
        raise ValueError(f"hitech node {node_d:g} mm does not fit inside the {min(g.t0, g.tip_t):g} mm arm")
    nodes = [(0.0, bar)] + arm_nodes
    frame = truss(nodes, [(0, 1), (0, 2)], bar, node_d, p=g.p)
    solid = _trim(fuse([_plate(g), _arm(g), frame, *_eye(g)]), g)
    return _Elevation(solid, min(g.pt, g.tip_t, bar))


def _parametric(g: _Frame) -> _Elevation:
    """A web under a sagging spline, its whole field perforated by a graded hex lattice."""
    solid, web = _web(g, PARAM_SAG)
    return _Elevation(solid, min(g.pt, g.tip_t), web=web)


def _web(g: _Frame, sag: float, from_back: bool = False) -> tuple[Face, Face]:
    """(solid, web): plate, arm and a web under a sagging spline from the plate's foot to the arm.

    from_back starts the spline at the plate's back corner (so the foot has no step) and ends it just
    inside the arm (so it crosses the arm's underside cleanly instead of leaving a sliver).
    """
    xe = min(WEB_TO * g.R, g.arm_end - g.eye_r - 4 * g.edge)
    if from_back:
        s, e = (-g.pt, 0.0), (xe, g.H - g.arm_t(xe) + 0.5)
    else:
        s, e = (-g.pt / 2, 0.0), (xe, g.H - g.arm_t(xe))
    chord = math.hypot(e[0] - s[0], e[1] - s[1])
    under = catenary(s, e, sag * chord, n=16)
    top = g.H if from_back else g.H - 0.5  # from the back corner the fill also forms the plate's top
    fill = poly(under + [(xe, top), (s[0], top)])
    # Starting at the back corner, the fill already holds the plate; a plate rectangle would stick out
    # below the spline at the plate's front foot.
    parts = [_arm(g), fill, *_eye(g)] if from_back else [_plate(g), _arm(g), fill, *_eye(g)]
    solid = _trim(fuse(parts), g)
    web = max((fill - _arm(g) - _plate(g)).faces(), key=lambda f: f.area)
    return solid, web


def _biomech(g: _Frame) -> _Elevation:
    """A web filled with the organic cell lattice: irregular rounded cells, finest at the plate-arm corner.

    The whole silhouette speaks the same language: every corner is rounded in 2D, the bends where the
    web meets the arm with BIO_BEND x root_t, the outer corners with BIO_OUTER x root_t. Only the wall
    face stays flat: its two corners take at most the keyholes' margin, so the keyholes sit on flat.
    """
    solid, web = _web(g, BIO_SAG, from_back=True)
    # The keyholes keep 4 x min_wall from the plate's ends. Standing on the wall face the corners
    # at the bed would hang if rounded: they keep the bed chamfer instead.
    wall_r = 4 * g.p.min_wall_mm * 0.8 if g.up is None else 0.0

    def radius(pos: Vector, convex: bool) -> float:
        if not convex:
            return BIO_BEND * g.t0
        return wall_r if pos.X < -g.pt + 0.1 else BIO_OUTER * g.t0

    solid = round_corners(solid, g.d, g.edge, 0.0, radius=radius)
    return _Elevation(solid, min(g.pt, g.tip_t), web=web)


_BUILDERS = {"gothic": _gothic, "gaudi": _gaudi, "hitech": _hitech, "parametric": _parametric, "biomech": _biomech}


# --- load-driven bracing (roadmap 7a): the layout from cadlib.structure ----------------------------

DRIVEN_STYLES = ("gaudi", "hitech")
DRIVEN_NODE = 1.8          # hitech node disc / the widest bar at the node
DRIVEN_WEB = 0.8           # the wedge between a member and the arm is filled where it narrows below this share of root_t
TUNE_ROUNDS = 2
STRAIGHT_BOW = 0.1         # a line of thrust bowing less than this share of the strut's width is drawn straight
FOOT_CLEAR = 4            # a member's lower edge at the wall stays this many min_walls above the bed
SAFETY_MARGIN = 0.05       # the safety is read off a one-decimal report line: 2.96 shows as 3.0
ACUTE_DEG = 40.0           # two members leaving a node closer than this get the corner between them filled
ACUTE_GAP = 4              # ... out to where the air between them is this many min_walls wide
CRUMB = 6                  # a void smaller than a square of this many min_walls is filled


def _layout_material(g: _Frame):
    """The plastic's allowable stresses for the layout: strength over the safety factor, the
    weaker direction when the bracket stands (its bars then cross the layers)."""
    from cadlib.loads import plastic, safety_target
    from cadlib.structure.layout import Material

    pl = plastic(g.p.material, g.printer)
    if pl is None:
        raise ValueError(f"a load-driven {g.d.name} bracket needs the strength of {g.p.material}: "
                         "printer.toml has none")
    moduli = [e for e in (pl.young_xy, pl.young_z) if e is not None]
    if not moduli:
        raise ValueError(f"a load-driven {g.d.name} bracket needs young_*_mpa of {g.p.material} in printer.toml")
    sf = safety_target(g.printer)
    strength = pl.xy if g.up is None else min(pl.xy, pl.z_printed)
    return Material(strength / sf, strength / sf, min(moduli) / sf, g.p.density_g_cm3,
                    2 * g.p.min_wall_mm, g.spec.depth)


def _check_widths(g: _Frame, widths: list[float]) -> None:
    """A bar wider than the arm: the bracket is too small for its load (and OCCT's rounding fails
    on bars that swallow their neighbours)."""
    widest = max(widths)
    if widest > g.t0:
        raise ValueError(f"{g.d.name}: {g.spec.load_n:g} N needs bars {widest:.1f} mm wide, wider than the "
                         f"{g.t0:g} mm arm: make root_t, depth or the plastic larger")


def _into_plate(g: _Frame, centre: list[Point]) -> list[Point]:
    """A member starting on the wall runs on into the plate along its own line: one starting on the
    plate's face would leave a sliver where its side crosses the bed or the plate's edge."""
    if abs(centre[-1][0]) < 1e-9 and abs(centre[0][0]) > 1e-9:
        return list(reversed(_into_plate(g, list(reversed(centre)))))
    (x0, z0), (x1, z1) = centre[0], centre[1]
    if abs(x0) > 1e-9:
        return centre
    back = g.pt / 2
    return [(x0 - back, z0 - back * (z1 - z0) / (x1 - x0))] + centre[1:]


def _driven_bars(g: _Frame) -> list:
    """The load layout's members for the dialect (cadlib.structure.layout), the arm's own left out.

    gaudi's strut stands on the bed at the wall. A hitech bar's end on the wall sits high enough that
    its whole width bears on the plate, FOOT_CLEAR walls above the bed (a thinner notch under it leaves the bed's chamfer and the rounding fighting
    over a sliver): laid out once from the thinnest bar, then again from the members' own widths."""
    from cadlib.structure.layout import bracket

    mat = _layout_material(g)
    clear = FOOT_CLEAR * g.p.min_wall_mm
    foot = mat.min_width / 2 + clear
    shelf = g.spec.load_along == "shelf"
    bars = []
    for _ in range(2):
        if g.d.name == "hitech" or shelf:
            bars = [b for b in bracket("truss" if g.d.name == "hitech" else "arch", reach=g.R, height=g.H, foot=foot,
                                       tip=g.tip_at, load_n=g.spec.load_n, mat=mat, top_free=True,
                                       along=g.spec.load_along, pattern=g.spec.shelf_pattern)
                    if not b.along_top]
        else:
            # gaudi's strut stands on the bed at the wall, the way the proportional gaudi does: no
            # strip of plate face left under it for the corner rounding to whittle down
            return bracket("arch", reach=g.R, height=g.H, foot=0.0, tip=g.tip_at, load_n=g.spec.load_n, mat=mat)
        need = foot
        for b in bars:
            (x0, z0), (x1, z1) = sorted([b.centre[0], b.centre[-1]])
            if abs(x0) < 1e-9:
                cos = (x1 - x0) / math.hypot(x1 - x0, z1 - z0)
                need = max(need, b.widths[0] / 2 / max(cos, 0.2) + clear)
        if need <= foot + 1e-9:
            break
        foot = need
    if shelf and g.d.name == "gaudi":
        # the fan's top ends onto the drooping arm's centre line: the grid's top row is level
        z1 = g.tip_at[1]
        onto = lambda c: (c[0], _gaudi_arm_centre(g, c[0])) if math.isclose(c[1], z1) else c   # noqa: E731
        bars = [replace(b, centre=[onto(c) for c in b.centre]) for b in bars]
    return bars


def _wedge(g: _Frame, centre: list[Point], widths: list[float], under, mid) -> Face | None:
    """Fill the wedge between a member and the arm it meets at a sharp angle, from where the gap to
    the arm's underside `under(x)` closes below DRIVEN_WEB of root_t up to the arm's middle `mid(x)`:
    a long thin wedge of air leaves walls and roundings OCCT cannot make (a spandrel)."""
    if centre[-1][1] < under(centre[-1][0]):
        return None                                        # the member does not reach the arm
    k = next((i for i, (x, z) in enumerate(centre) if under(x) - (z + widths[i] / 2) < DRIVEN_WEB * g.t0), None)
    if k is None or k >= len(centre) - 1:
        return None
    # three corners: a polygon through many samples of a curved arm gives OCCT short edges to round
    pts = [centre[k], centre[-1], (centre[k][0], mid(centre[k][0]))]
    (ax, az), (bx, bz), (cx, cz) = pts
    if abs((bx - ax) * (cz - az) - (cx - ax) * (bz - az)) / 2 < g.p.min_wall_mm ** 2:
        return None          # a steep member leaves no wedge: a sliver face breaks the fuse
    return poly(pts)


def _gusset(g: _Frame, node: Point, arms: list[tuple[Point, float]]) -> Face | None:
    """A gusset plate where two or more bars meet: the convex hull of the bars' ends, each run
    DRIVEN_NODE of its width along the bar, kept inside the bracket's box. A hull, not a disc: two
    bars leaving a node a few degrees apart cross their edges right at it, and a disc then grazes
    those crossings into edges OCCT cannot round."""
    if len(arms) < 2:
        return None
    from scipy.spatial import ConvexHull

    pts = []
    for other, w in arms:
        u = np.subtract(other, node)
        length = float(np.linalg.norm(u))
        u /= length
        n = np.array([-u[1], u[0]])
        reach = min(DRIVEN_NODE * w, length / 2)
        for d in (0.0, reach):
            for side in (-1, 1):
                pts.append(np.asarray(node) + d * u + side * w / 2 * n)
    pts = np.array(pts)
    lo = np.array([-g.pt / 2, g.p.min_wall_mm])                  # stay inside the plate and off the bed
    hi = np.array([g.R, g.H - g.p.min_wall_mm])
    pts = np.clip(pts, lo, hi)
    hull = pts[ConvexHull(pts).vertices]
    return poly([tuple(map(float, q)) for q in hull])


def _acute_fills(g: _Frame, node: Point, arms: list[tuple[Point, float]]) -> list[Face]:
    """Fill the corner between two members that leave `node` at an acute angle, out to where the air
    between their sides is ACUTE_GAP walls wide (or to the nearer member's end). A needle of air
    between them leaves walls and roundings OCCT cannot make: it crashed on a shelf truss whose web
    met the bottom chord at 8 degrees."""
    gap = ACUTE_GAP * g.p.min_wall_mm
    rays = []
    for other, w in arms:
        u = np.subtract(other, node)
        length = float(np.linalg.norm(u))
        if length > 1e-9:
            rays.append((math.atan2(u[1], u[0]), u / length, length, w))
    rays.sort(key=lambda r: r[0])
    fills = []
    for (a1, u1, l1, w1), (a2, u2, l2, w2) in zip(rays, rays[1:]):
        theta = a2 - a1
        if theta < 1e-6 or theta >= math.radians(ACUTE_DEG):
            continue
        reach = min((w1 / 2 + w2 / 2 + gap) / (2 * math.sin(theta / 2)), l1, l2)
        tri = [node, tuple(np.asarray(node) + reach * u1), tuple(np.asarray(node) + reach * u2)]
        fills.append(poly([tuple(map(float, q)) for q in tri]))
    return fills


def _fill_crumbs(g: _Frame, face: Face) -> Face:
    """Fill the voids too small to read as a cell or to round (under CRUMB walls across, as a square):
    a lattice clipped by the chord and the wall leaves such crumbs at its edges. It only adds material
    to the designed members."""
    crumb = (CRUMB * g.p.min_wall_mm) ** 2
    small = [Face(w) for w in face.inner_wires() if Face(w).area < crumb]
    for hole in small:
        face = face + hole
    return _trim(face, g) if small else face


def _hitech_driven(g: _Frame) -> _Elevation:
    """hitech with the least-volume truss for the tip load: straight bars sized by their forces,
    a disc at every node, the arm as the top chord."""
    bars = _driven_bars(g)                               # the arm is the top chord, not among them
    _check_widths(g, [w for b in bars for w in b.widths])
    parts, ends = [], {}
    under = lambda x: g.H - g.arm_t(x)                     # noqa: E731
    mid = lambda x: g.H - g.arm_t(x) / 2                   # noqa: E731
    for b in bars:
        a, e = b.centre[0], b.centre[-1]
        if a[1] > e[1]:
            a, e = e, a                                    # low end first
        line = [(a[0] + (e[0] - a[0]) * t, a[1] + (e[1] - a[1]) * t) for t in np.linspace(0, 1, 17)]
        w = b.widths[0]
        start = _into_plate(g, line)
        parts.append(taper_beam(start[0], start[-1], w, w, p=g.p))
        web = _wedge(g, line, [w] * len(line), under, mid)
        if web is not None:
            parts.append(web)
        for pt, other in ((a, e), (e, a)):
            key = (round(pt[0], 6), round(pt[1], 6))
            ends.setdefault(key, []).append((other, w))
    plates = [gusset for node, arms in ends.items() if (gusset := _gusset(g, node, arms)) is not None]
    plates += [f for node, arms in ends.items() for f in _acute_fills(g, node, arms)]
    solid = _fill_crumbs(g, _trim(fuse([_plate(g), _arm(g), *parts, *plates, *_eye(g)]), g))
    what = f"the shelf lattice ({g.spec.shelf_pattern})" if g.spec.load_along == "shelf" else "the load layout"
    note("cantilever", f"hitech: {len(bars)} bar{'' if len(bars) == 1 else 's'} from {what}, widths "
                       f"{min(min(b.widths) for b in bars):.1f}-{max(max(b.widths) for b in bars):.1f} mm", "info")
    return _Elevation(solid, min(g.pt, g.tip_t, *(min(b.widths) for b in bars)))


def _gaudi_fan(g: _Frame) -> _Elevation:
    """gaudi for a shelf load: struts that only push, fanning from one heel on the wall to the arm,
    each as wide as its largest force, a gusset where struts meet."""
    bars = _driven_bars(g)
    _check_widths(g, [w for b in bars for w in b.widths])
    under = lambda x: _gaudi_top(g, x) - g.arm_t(x)          # noqa: E731
    mid = lambda x: _gaudi_arm_centre(g, x)                   # noqa: E731
    parts, ends = [], {}
    for b in bars:
        a, e = sorted([b.centre[0], b.centre[-1]], key=lambda c: c[1])      # low end first
        w = b.widths[0]
        line = [(a[0] + (e[0] - a[0]) * t, a[1] + (e[1] - a[1]) * t) for t in np.linspace(0, 1, 17)]
        start = _into_plate(g, line)
        parts.append(taper_beam(start[0], start[-1], w, w, p=g.p))
        web = _wedge(g, line, [w] * len(line), under, mid)
        if web is not None:
            parts.append(web)
        for pt, other in ((a, e), (e, a)):
            ends.setdefault((round(pt[0], 6), round(pt[1], 6)), []).append((other, w))
    plates = [gusset for node, arms in ends.items() if (gusset := _gusset(g, node, arms)) is not None]
    plates += [f for node, arms in ends.items() for f in _acute_fills(g, node, arms)]
    plate = poly([(-g.pt, 0), (0, 0), (0, g.H - g.t0 / 2), (-g.pt, g.H - g.t0 / 2)])
    solid = _trim(fuse([plate, _gaudi_arm(g), *parts, *plates, *_eye(g)]), g)
    note("cantilever", f"gaudi: a fan of {len(bars)} strut{'' if len(bars) == 1 else 's'} for a shelf load, "
                       f"{max(-b.force for b in bars):.0f} N at most, "
                       f"{min(b.widths[0] for b in bars):.1f}-{max(b.widths[0] for b in bars):.1f} mm wide", "info")
    return _Elevation(solid, min(g.pt, g.tip_t, *(b.widths[0] for b in bars)))


def _gaudi_driven(g: _Frame) -> _Elevation:
    """gaudi with the strut on the line of thrust from the wall's foot to the tip, as wide as its
    force needs at each point; for a shelf load a fan of struts (_gaudi_fan)."""
    if g.spec.load_along == "shelf":
        return _gaudi_fan(g)
    (bar,) = _driven_bars(g)
    _check_widths(g, bar.widths)
    centre = [(float(x), float(z)) for x, z in bar.centre]
    widths = list(bar.widths)
    (xa, za), (xb, zb) = centre[0], centre[-1]
    bow = max(abs(z - (za + (zb - za) * (x - xa) / (xb - xa))) for x, z in centre)
    if bow < STRAIGHT_BOW * max(widths):
        # a tip load's line of thrust is straight: a straight strut, no spline edges for OCCT to round
        ends = _into_plate(g, [centre[0], centre[-1]])
        strut = taper_beam(ends[0], ends[-1], max(widths), max(widths), p=g.p)
    else:
        strut = curved_beam(_into_plate(g, centre), widths, p=g.p)
    parts = [_gaudi_arm(g), strut]
    web = _wedge(g, centre, widths, lambda x: _gaudi_top(g, x) - g.arm_t(x), lambda x: _gaudi_arm_centre(g, x))
    if web is not None:
        parts.append(web)
    plate = poly([(-g.pt, 0), (0, 0), (0, g.H - g.t0 / 2), (-g.pt, g.H - g.t0 / 2)])
    solid = _trim(fuse([plate, *parts, *_eye(g)]), g)
    note("cantilever", f"gaudi: strut on the line of thrust, {-bar.force:.0f} N, "
                       f"{min(bar.widths):.1f}-{max(bar.widths):.1f} mm wide", "info")
    return _Elevation(solid, min(g.pt, g.tip_t, min(bar.widths)))


SHELF_CASES = (("third", 1 / 3), ("two-thirds", 2 / 3), ("tip", 1.0))   # cadlib.structure.layout.SHELF_AT


def _declared(g: _Frame):
    """The bracket's LOADS and SUPPORT for the checks: the tip load, or for a shelf the same load at a
    third, two thirds and the tip of the reach as three cases, on the arm's middle line."""
    from types import SimpleNamespace

    from cadlib.loads import loads_of

    x1, z1 = g.tip_at
    if g.spec.load_along != "shelf":
        raw = [{"n": g.spec.load_n, "at": (x1, 0.0, z1), "dir": "-z", "class": "short"}]
    else:
        def mid(x: float) -> float:
            return _gaudi_arm_centre(g, x) if g.d.name == "gaudi" else g.H - g.arm_t(x) / 2

        raw = [{"n": g.spec.load_n, "at": (share * x1, 0.0, z1 if share == 1.0 else mid(share * x1)), "dir": "-z",
                "class": "short", "case": name} for name, share in SHELF_CASES]
    return loads_of(SimpleNamespace(LOADS=raw, SUPPORT="-x"))


def _tip_safety(a: Archetype, spec: CantileverSpec, p: Profile, print_down: str, path: Path = PRINTER_TOML) -> float:
    """The beam estimate's safety factor of the built bracket under its load: the tip load, or the
    worst of the shelf cases."""
    from cadlib.checks import Report
    from cadlib.export import shape_to_mesh
    from cadlib.loads import check_loads

    declared = _declared(_frame(spec, p, get_dialect(a.style), print_down))
    r = Report()
    check_loads(r, declared, shape_to_mesh(a.solid), p.material, print_down, layer=p.layer_mm, path=path)
    msg = next(c.message for c in r.checks if c.name == "Load")
    return float(msg.split("safety ×")[1].split(" ")[0]) if "safety ×" in msg else math.inf


def cantilever_for_load(style: str, spec: CantileverSpec, p: Profile, print_down: str = "-y", *,
                        printer: Path = PRINTER_TOML) -> Archetype:
    """A load-driven bracket for spec.load_n (at the tip, or anywhere on the arm with load_along
    "shelf"). gaudi and hitech: the bracing from the layout, then the arm's root_t raised
    (TUNE_ROUNDS times at most, within its Tunable) until the beam estimate reaches the safety
    factor. parametric and biomech: the lattice graded by the FEA stress (_lattice_for_load). The
    final safety goes into the style notes.

    Deprecated (roadmap 7d): `cadlib.topology.styled(style, ...)` lays out any part by its load and
    draws it in the dialect; this bracket-only layout stays one more phase as a fallback."""
    from cadlib.loads import safety_target

    note("cantilever", "cantilever_for_load is deprecated: tp.styled(style, domain, p, LOADS, SUPPORT, "
                       "planar=True, ...) lays out any part by its load in the dialect (cadlib.topology)", "info")
    if style in LATTICE_STYLES:
        return _lattice_for_load(style, spec, p, print_down, printer)
    if style not in DRIVEN_STYLES:
        raise ValueError(f"load-driven layouts are {', '.join(DRIVEN_STYLES + LATTICE_STYLES)}, not {style}")
    target = safety_target(printer)
    spec = replace(spec, driven=True)
    hi = spec.height / 3                                  # root_t's Tunable range
    for _ in range(3):                                    # an arm at least as wide as its widest bar
        g = replace(_frame(spec, p, get_dialect(style), print_down), printer=printer)
        widest = max(w for b in _driven_bars(g) for w in b.widths)
        if widest <= spec.root_t or spec.root_t >= hi - 1e-6:
            break
        grown = min(hi, widest * 1.1)
        note("cantilever", f"{style}: {spec.load_n:g} N needs {widest:.1f} mm bars, root_t {spec.root_t:.1f} → "
                           f"{grown:.1f} mm", "info")
        spec = replace(spec, root_t=grown)
    a = cantilever(style, spec, p, print_down, printer=printer)
    for _ in range(TUNE_ROUNDS):
        factor = _tip_safety(a, spec, p, print_down, printer)
        tun = a.tunables["root_t"]
        if factor >= target + SAFETY_MARGIN or spec.root_t >= tun.hi - 1e-6:
            break
        grown = min(tun.hi, spec.root_t * math.sqrt(target / factor) * 1.05)   # σ falls with t²
        note("cantilever", f"{style}: safety ×{factor:.1f} under {spec.load_n:g} N, root_t "
                           f"{spec.root_t:.1f} → {grown:.1f} mm", "info")
        spec = replace(spec, root_t=grown)
        a = cantilever(style, spec, p, print_down, printer=printer)
    final = _tip_safety(a, spec, p, print_down, printer)
    short = final < target + SAFETY_MARGIN
    note("cantilever", f"{style}: beam estimate safety ×{final:.1f} (target ×{target:g}) with root_t "
                       f"{spec.root_t:.1f} mm" + (": not reached, raise depth or root_t, or take a stronger "
                                                  "plastic" if short else ""), "warn" if short else "info")
    return a

_DRIVEN = {"gaudi": _gaudi_driven, "hitech": _hitech_driven}
LATTICE_STYLES = ("parametric", "biomech")
BIO_STRETCH = 1.6           # load-driven biomech: holes this much longer along the principal stress than across


def _lattice_for_load(style: str, spec: CantileverSpec, p: Profile, print_down: str, printer: Path) -> Archetype:
    """parametric or biomech with the lattice graded by strength: the bracket with its web solid is
    solved (cadlib.fea.stress_field, cached in out/fea-cache; the envelope of the shelf cases), then
    the web is cut by the stress there. biomech's cells sit over a triangulated base and stretch
    along the principal stress, so their bars run on the load path."""
    from cadlib import fea
    from cadlib.export import shape_to_mesh
    from cadlib.loads import safety_target

    spec = replace(spec, driven=False)                    # driven is the bracing layouts' switch
    if not fea.available():
        raise RuntimeError(f"a load-driven {style} lattice is graded by FEA: install it with uv sync --group fea")
    from cadlib.style.log import drain

    earlier = drain()
    envelope = cantilever(style, spec, p, print_down, solid_web=True, printer=printer)
    drain()                                               # the envelope's own notes would show twice
    for n in earlier:
        note(n.tool, n.message, n.level)
    g = _frame(spec, p, get_dialect(style), print_down)
    # solved for the elevation's plane (XZ) whatever the print orientation: the field's "in the layer
    # plane" is then the bracket's own plane, where the arm bends and the web carries it
    field = fea.stress_field(shape_to_mesh(envelope.solid), _declared(g), p.material, "-y",
                             cache_dir=printer.parent / "out" / "fea-cache", path=printer)

    def stress(pts):
        in_plane, _, direction = field.sample(pts)
        return in_plane, direction

    a = cantilever(style, spec, p, print_down, stress=stress, printer=printer)
    target = safety_target(printer)
    final = _tip_safety(a, spec, p, print_down, printer)
    short = final < target + SAFETY_MARGIN
    peak = float(np.percentile(field.in_plane, 99.5))   # the max sits on the load points' singularities
    note("cantilever", f"{style}: lattice graded by the FEA stress (p99.5 {peak:.1f} MPa"
                       f"{', shelf cases' if spec.load_along == 'shelf' else ''}); beam estimate safety ×{final:.1f} "
                       f"(target ×{target:g})" + (": not reached, raise depth or root_t" if short else ""),
         "warn" if short else "info")
    return a


# --- mounting: keyhole slots ------------------------------------------------------------------------


def _keyholes(g: _Frame) -> list[_Keyhole]:
    """Keyholes spread over the plate's height, the top one as high as the plate allows (it takes the pull)."""
    m = fasteners.metric(g.spec.screw)
    head_r = (m.head_d + 2 * g.p.slide_fit_mm) / 2
    back = 2 * g.p.min_wall_mm
    proto = _Keyhole(
        z=0.0, slot_w=_hole_d(g.spec.screw, g.p), head_r=head_r, back=back,
        front=-g.pt + back + m.head_h + g.p.slide_fit_mm, slide=2 * head_r,
    )
    margin = 4 * g.p.min_wall_mm  # the same for every dialect, so the wall screws do not move with the style
    z_top = g.H - margin - proto.head_r
    z_bottom = margin + proto.slide + proto.head_r
    n = g.spec.screw_count
    # Neighbours keep their keep-out discs apart and leave a wall between their footprints.
    pitch = max(2 * g.keep_r, proto.z_hi - proto.z_lo + 2 * g.p.min_wall_mm)
    if (n - 1) * pitch > z_top - z_bottom:
        need = (n - 1) * pitch + z_bottom + g.H - z_top
        raise ValueError(f"no room for {n} {g.spec.screw} keyholes on a {g.H:g} mm plate: they need {need:.0f} mm")
    zs = [z_top] if n == 1 else list(np.linspace(z_top, z_bottom, n))
    return [replace(proto, z=float(z)) for z in zs]


def _keyhole_footprint(g: _Frame, k: _Keyhole, grow: float, boss: bool = False, run_on: float = 0.0) -> list[Point]:
    """The keyhole's outline in the elevation (x, z), grown by `grow`; with boss, the pad round its
    channel, which runs on `run_on` further past the channel's ends (room for its corner finish)."""
    x1 = max(k.front, 0.0) + grow if boss else k.front + grow
    x0 = -g.pt / 2 if boss else -g.pt
    lo, hi = k.z_lo - grow - run_on, k.z_hi + grow + run_on
    return [(x0, lo), (x1, lo), (x1, hi), (x0, hi)]


def _keyhole_tool(g: _Frame, k: _Keyhole, print_down: str):
    """Slot for the shank through the back layer, a round entry for the head, a channel the head slides in.

    The ends are square: a round end lying horizontal in print would hang. Lying down (-y) the round
    entry is horizontal too and gets a 45 degree cap towards +Y.
    """
    x_wall = -g.pt - 1
    z_entry = k.z - k.slide
    slot_len = k.slide + k.slot_w / 2
    slot = Pos((x_wall + (-g.pt + k.back + 0.01)) / 2, 0, z_entry + slot_len / 2) * Box(
        -g.pt + k.back + 0.01 - x_wall, k.slot_w, slot_len
    )
    channel_len = k.slide + k.head_r
    channel = Pos((-g.pt + k.back + k.front) / 2, 0, z_entry + channel_len / 2) * Box(
        k.front - (-g.pt + k.back), 2 * k.head_r, channel_len
    )
    reach = k.front - x_wall
    entry = Pos(x_wall + reach / 2, 0, z_entry) * Rot(0, 90, 0) * Cylinder(k.head_r, reach)
    tool = slot + channel + entry
    plane = Plane(origin=(x_wall, 0, z_entry), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
    up = in_plane_up(plane, print_down)
    if up is not None:
        tool = tool + extrude(cap_face(2 * k.head_r, up, plane), amount=reach)
        tool = tool + _lip_ramp(g, k, up, z_entry, slot_len)
    return tool


def _lip_ramp(g: _Frame, k: _Keyhole, up: Point, z_entry: float, slot_len: float) -> Solid:
    """Lying down, the lip over the slot gets a 46 degree underside instead of a flat ceiling.

    The lip holds the head against the plate. Seen along the slot, its underside climbs from the
    slot's edge at the head's face (x = -plate_t + back) towards the wall face at a slope steeper
    than 45 degrees, so it prints as a roof. The head still bears on the full lip at the channel.
    """
    sign = 1.0 if up[0] > 0 else -1.0  # +Y up: the lip over +Y; -Y up: over -Y
    x_face = -g.pt + k.back
    x_wall = -g.pt - 1
    t = math.tan(math.radians(ROOF_DEG))
    rise = (x_face - x_wall) * t
    y_slot = sign * k.slot_w / 2
    tri = [
        Vector(x_face + 0.01, y_slot, z_entry),
        Vector(x_wall, y_slot, z_entry),
        Vector(x_wall, y_slot + sign * rise, z_entry),
    ]
    return Solid.extrude(Face(Wire.make_polygon(tri, close=True)), Vector(0, 0, slot_len))


# --- lattices and relief ----------------------------------------------------------------------------


def _lattice_cut(g: _Frame, elev: _Elevation, keepouts: list[Face], print_down: str, edge: float) -> LatticeCut | None:
    """The dialect's lattice: parametric's graded hex field in the web, hitech's triangle pockets on the arm."""
    if g.d.name in ("parametric", "biomech"):
        organic = g.d.name == "biomech"
        border = (BIO_BORDER if organic else PARAM_BORDER) * g.p.min_wall_mm
        cell = (BIO_CELL if organic else PARAM_HEX_CELL) * g.p.min_wall_mm
        # The field follows the web's outline: the web inset by a solid border.
        region = max(offset(elev.web, -border, kind=Kind.ARC).faces(), key=lambda f: f.area)
        plane = Plane(region)
        bar_max = (BIO_BAR_MAX if organic else PARAM_BAR_MAX) * g.p.min_wall_mm
        up = in_plane_up(plane, print_down)
        if g.stress is None:
            field, shaped = _corner_field(g, region, plane, cell), {}
        else:
            field = _strength_field(g, cell, bar_max, "tri" if organic else "hex")
            shaped = {"topology": "delaunay", "stretch": BIO_STRETCH,
                      "direction": lambda x, y, z: tuple(g.stress(np.array([[x, y, z]]))[1][0])} if organic else {}
        if organic:
            return lattice(
                region, g.p, kind="organic", cell=cell, bar_max=bar_max,
                field=field, keepout=keepouts, up=up, seed=BIO_SEED, **shaped,
            )
        return lattice(
            region, g.p, kind="hex", cell=cell, bar_max=bar_max,
            field=field, keepout=keepouts, up=up,
        )
    if g.d.name == "hitech":
        # Blind triangle pockets along the arm's +Y face (up in print lying down, so seen in use).
        x0 = g.edge + g.p.min_wall_mm
        x1 = g.tip_at[0] - _hole_d(g.spec.tip_hole, g.p) / 2 - 2 * g.p.min_wall_mm if g.spec.tip_hole else g.arm_end - edge
        z0, z1 = g.H - min(g.t0, g.tip_t) + edge, g.H - edge
        face = _side_rect(g, x0, x1, z0, z1)
        if g.up is None:
            # Lying down the grid's rows run along the arm and the grid is centred on the region's box,
            # which puts a row boundary on the band's middle. A 1 mm tail below the band (too narrow
            # for a cell) moves the box half a row down, so one row of alternating triangles fills the band.
            row = HITECH_TRI_CELL * g.p.min_wall_mm * _SQRT3 / 2
            face = (face + _side_rect(g, x0, x0 + 1.0, z0 - row, z0 + 0.1)).faces()[0]
        return lattice(
            face, g.p, kind="tri", cell=HITECH_TRI_CELL * g.p.min_wall_mm, keepout=keepouts,
            up=in_plane_up(Plane(face), print_down),
        )
    return None


def _strength_field(g: _Frame, cell: float, bar_max: float, kind: str):
    """field(x, y, z): the bar a cell needs for the FEA stress there (cadlib.lattice_field), the
    plastic's strength over the safety factor, the weaker direction when the bracket stands."""
    from cadlib.lattice_field import stress_field_for_lattice
    from cadlib.loads import plastic, safety_target

    pl = plastic(g.p.material, g.printer)
    if pl is None:
        raise ValueError(f"a load-driven {g.d.name} lattice needs the strength of {g.p.material}: printer.toml has none")
    strength = pl.xy if g.up is None else min(pl.xy, pl.z_printed)
    return stress_field_for_lattice(lambda pts: g.stress(pts)[0], strength, safety=safety_target(g.printer), cell=cell,
                                    bar_min=g.p.min_wall_mm, bar_max=bar_max, kind=kind)


def _corner_field(g: _Frame, region: Face, plane: Plane, cell: float):
    """field(x, y, z): 1 nearest the plate-arm corner, where the bending peaks, 0 at the far end of the region."""
    return point_field(region, plane, (0.0, g.H - g.t0), cell)


def _side_rect(g: _Frame, x0: float, x1: float, z0: float, z1: float) -> Face:
    """A rectangle on the +Y face whose own plane runs u along X (make_rect keeps the given axes)."""
    centre = ((x0 + x1) / 2, g.spec.depth / 2, (z0 + z1) / 2)
    return Face.make_rect(x1 - x0, z1 - z0, Plane(origin=centre, x_dir=(1, 0, 0), z_dir=(0, 1, 0)))


def _side_plane(g: _Frame) -> Plane:
    """The +Y face as a sketch plane: u = X, v = -Z (its normal points out of the face)."""
    return Plane(origin=(0, g.spec.depth / 2, 0), x_dir=(1, 0, 0), z_dir=(0, 1, 0))


def _lattice_tool(g: _Frame, cut: LatticeCut):
    if g.d.name == "hitech":
        depth = HITECH_POCKET * g.spec.depth
        return extrude(Pos(0, 0.5, 0) * cut.tool, amount=depth + 0.5, dir=(0, -1, 0))
    return extrude_y(cut.tool, g.spec.depth + 2)


def _rib_solid(g: _Frame, path: list[Point], width: float) -> Solid:
    """A relief rib on the +Y face along an (x, z) path.

    Standing up (the +Y face is then a wall) both ends are cut back at a slope a little steeper than
    45 degrees, so no end is a flat shelf hanging out of the wall.
    """
    h = RIB_HEIGHT_LAYERS * g.p.layer_mm
    solid = rib([(u, -v) for u, v in path], width, h, _side_plane(g), p=g.p)
    if g.up is None:
        return solid
    for end, before in ((path[0], path[1]), (path[-1], path[-2])):
        solid = one(solid - _ramp_cutter(g, end, before, width, h))
    return solid


def _ramp_cutter(g: _Frame, end: Point, before: Point, width: float, h: float) -> Solid:
    """A wedge that trims a rib's end to a slope rising from the wall at the end over RIB_RAMP x h."""
    d = np.array([end[0] - before[0], end[1] - before[1]])
    d /= np.linalg.norm(d)
    side = np.array([-d[1], d[0]])
    y0 = g.spec.depth / 2
    run = RIB_RAMP * h

    def at(along: float, lift: float, across: float) -> Vector:
        x, z = np.array(end) + d * along + side * across
        return Vector(float(x), y0 + lift, float(z))

    a = width / 2 + 1
    tri = [at(1.0, -1.0 / RIB_RAMP, -a), at(-run, h, -a), at(1.0, h + 1, -a)]
    face = Face(Wire.make_polygon(tri, close=True))
    return Solid.extrude(face, Vector(float(side[0]), 0, float(side[1])) * (2 * a))


def _printable_runs(g: _Frame, path: list[Point]) -> list[list[Point]]:
    """The parts of a rib path that stand steep enough to print when the +Y face is a wall.

    Lying down every rib prints on top and the whole path is one run.
    """
    if g.up is None:
        return [path]
    runs, cur = [], [path[0]]
    for a, b in zip(path, path[1:]):
        d = np.array(b) - np.array(a)
        up = np.array(g.up)
        steep = abs(float(d @ np.array([up[1], -up[0]]))) <= _RIB_MAX_SLOPE * float(np.linalg.norm(d))
        if steep:
            cur.append(b)
        else:
            if len(cur) >= 2:
                runs.append(cur)
            cur = [b]
    if len(cur) >= 2:
        runs.append(cur)
    return [r for r in runs if math.dist(r[0], r[-1]) > 3 * RIB_RAMP * RIB_HEIGHT_LAYERS * g.p.layer_mm]


# --- shared tools -----------------------------------------------------------------------------------


def _tip_tool(g: _Frame):
    x, z = g.tip_at
    d = g.spec.depth
    hole = Pos(x, -(d / 2 + 1), z) * Rot(90, 0, 0) * fasteners.clearance_hole(g.spec.tip_hole, d + 2, g.p)
    if g.up is None:
        return hole
    cap = cap_face(_hole_d(g.spec.tip_hole, g.p), g.up, Plane(origin=(x, 0, z), x_dir=(1, 0, 0), z_dir=(0, -1, 0)))
    return hole + extrude_y(cap, d + 2)
