"""Vessels for printing: pots, vases and containers from an outer profile.

`vessel(outer, p)` revolves the outer profile, a list of (r, z) points from the bottom edge to the
rim, about Z, and hollows it out. The wall is a whole number of extrusion lines (`lines`, default
`p.watertight_lines`), sized to the slicer's own perimeters (`wall_thickness`), so it fills the wall
with perimeters only and no gap fill or sparse infill between them, which is where water gets
through. The slicer (classic wall generator) lays perimeters in pairs, one around each face of the
wall, so the count is even. The floor is flat, at least `p.min_wall_mm` and five layers.

The vessel prints upright, so every part of the profile stays within 45° of vertical, in or out: a
wall of constant thickness that leans either way overhangs on one of its faces.

A vase is a vessel as it is. A pot adds `drain`, `feet` and a loose `saucer`, or a `reservoir`
base held on by a thread or a bayonet. `double_shell` gives a plain outer sleeve that decor wraps
later; the inner vessel stays the watertight part.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from build123d import Axis, Box, Cylinder, Face, Line, Part, Polyline, Pos, Rot, Spline, Wire, revolve

from .config import Profile
from .threads import external_thread_rod, internal_thread_tube, thread_height

MIN_LINES = 2              # one line is never watertight
FLOOR_LAYERS = 5           # solid layers a floor keeps at least
MAX_LEAN_DEG = 45.0        # the profile's lean from vertical, in or out, printed without supports
SPLINE_SAMPLES = 120       # points a spline profile is checked and offset on
TOP_EXTRA = 1.0            # the cavity runs this far past the rim so the cut is clean
MIN_FOOT_H = 2.0           # feet height: water must get out from under the floor
# Reservoir joint: the pot's bottom JOINT_L mm sit inside the base's mouth.
JOINT_L = 10.0
JOINTS = ("thread", "bayonet")
RES_PITCH = 3.0            # the reservoir thread's pitch: a coarse jar thread, about 3 turns
LUGS = 3                   # bayonet lugs, evenly around
LUG_D = 1.5                # a lug's radial height; its top and bottom slope at 45°
LUG_FLAT = 1.0             # the lug's flat face, between the slopes
LUG_ARC = 8.0              # a lug's length around the wall, mm
TWIST_ARC = 12.0           # how far the pot turns to lock, measured on the wall, mm
LUG_EMBED = 0.5            # a lug's root goes this far into the wall: a volume merge
VENT_W = 3.0               # vent slot width (its roof bridges this)
VENT_H = 6.0               # vent slot height
VENT_GAP = 1.0             # vents stop this far below the pot's bottom and above the base floor
EPS = 1e-6

Pt = tuple[float, float]


@dataclass(frozen=True)
class Vessel:
    outer: tuple[Pt, ...]   # the outer profile (r, z) as built, bottom edge to rim (sampled for a spline)
    inner: tuple[Pt, ...]   # the inside surface (r, z) from the floor to the rim
    wall: float
    floor: float
    body: Part
    drain_area: float = 0.0                       # mm², the drain holes' total
    holes: tuple[tuple[float, float, float], ...] = ()   # drain holes (x, y, d)
    lift: float = 0.0                             # feet height: the profile's z = 0 is at Z = lift

    @property
    def height(self) -> float:
        return self.outer[-1][1]

    @property
    def bottom_r(self) -> float:
        return self.outer[0][0]


def _spacing(width: float, p: Profile) -> float:
    """Centre to centre of two touching lines: the slicer's flow spacing, width - layer (1 - pi/4)."""
    return width - p.layer_mm * (1 - math.pi / 4)


def check_lines(n, what: str = "vessel wall") -> int:
    if isinstance(n, bool) or not isinstance(n, int) or n < MIN_LINES:
        raise ValueError(f"{what}: {n!r} lines, a wall that holds water needs at least {MIN_LINES} lines")
    if n % 2:
        raise ValueError(f"{what}: {n} lines, give an even count: the slicer lays the perimeters in pairs, "
                         "one around each face, and an odd count leaves a gap fill line in the middle")
    return n


def wall_thickness(lines: int, p: Profile) -> float:
    """The wall that the slicer fills with exactly `lines` perimeters (classic wall generator).

    An outer line on each face, inner lines between them: the outer line's edge is the face, the
    outer-to-inner spacing is the mean of the two spacings, inner to inner the inner spacing.
    Checked by slicing (Bambu Studio 02.09.01.70, 0.4 nozzle): 0.797, 1.611 and 2.425 mm came out as
    2, 4 and 6 perimeters."""
    check_lines(lines, "wall")
    ow, iw = p.outer_wall_line_mm, p.inner_wall_line_mm
    if lines == 2:
        return ow + _spacing(ow, p)
    return ow + (_spacing(ow, p) + _spacing(iw, p)) + (lines - 3) * _spacing(iw, p)


def default_floor(p: Profile) -> float:
    return max(p.min_wall_mm, FLOOR_LAYERS * p.layer_mm)


def _xz(pts) -> list[tuple[float, float, float]]:
    return [(r, 0.0, z) for r, z in pts]


def _check_points(outer) -> list[Pt]:
    pts = [(float(r), float(z)) for r, z in outer]
    if len(pts) < 2:
        raise ValueError("vessel profile: give at least two (r, z) points, bottom edge to rim")
    for r, z in pts:
        if not r > 0:
            raise ValueError(f"vessel profile: every point needs r > 0, got ({r:g}, {z:g})")
    if pts[0][1] != 0:
        raise ValueError(f"vessel profile: the first point is the bottom edge at z = 0, got z = {pts[0][1]:g}")
    for (_, z0), (_, z1) in zip(pts, pts[1:]):
        if not z1 > z0:
            raise ValueError(f"vessel profile: z must rise from point to point, {z0:g} then {z1:g}")
    return pts


def _sample_spline(pts: list[Pt]):
    edge = Spline(*_xz(pts))
    samples = []
    for i in range(SPLINE_SAMPLES + 1):
        v = edge.position_at(i / SPLINE_SAMPLES)
        samples.append((v.X, v.Z))
    samples[0], samples[-1] = pts[0], pts[-1]
    return edge, samples


def _check_lean(pts: list[Pt]) -> None:
    limit = math.tan(math.radians(MAX_LEAN_DEG))
    for (r0, z0), (r1, z1) in zip(pts, pts[1:]):
        dr, dz = r1 - r0, z1 - z0
        if dz <= EPS or abs(dr) > dz * limit + EPS:
            way = "out" if dr > 0 else "in"
            raise ValueError(f"vessel profile leans {way} more than {MAX_LEAN_DEG:g}° from vertical at "
                             f"z = {z0:g} (r {r0:g} → {r1:g} over {dz:g} mm): it would print as an "
                             "overhang. Make that part steeper.")


def _offset_in(pts: list[Pt], d: float) -> list[Pt]:
    """The profile moved d towards the axis, square to each segment, corners mitred."""
    lines = []
    for (r0, z0), (r1, z1) in zip(pts, pts[1:]):
        ln = math.hypot(r1 - r0, z1 - z0)
        nr, nz = (z1 - z0) / ln, -(r1 - r0) / ln          # the outward normal
        lines.append(((r0 - d * nr, z0 - d * nz), (r1 - d * nr, z1 - d * nz)))
    out = [lines[0][0]]
    for (a0, a1), (b0, b1) in zip(lines, lines[1:]):
        ar, az = a1[0] - a0[0], a1[1] - a0[1]
        br, bz = b1[0] - b0[0], b1[1] - b0[1]
        den = ar * bz - az * br
        if abs(den) < 1e-9:                                  # collinear: the shared point
            out.append(a1)
            continue
        t = ((b0[0] - a0[0]) * bz - (b0[1] - a0[1]) * br) / den
        out.append((a0[0] + t * ar, a0[1] + t * az))
    out.append(lines[-1][1])
    return out


def _r_at(curve: list[Pt], z: float) -> tuple[int, float]:
    """The segment index and radius where the rising curve crosses height z (extended at the ends)."""
    last = len(curve) - 2
    i = next((k for k in range(last + 1) if z <= curve[k + 1][1]), last)
    (r0, z0), (r1, z1) = curve[i], curve[i + 1]
    return i, r0 + (z - z0) / (z1 - z0) * (r1 - r0)


def _inner(pts: list[Pt], wall: float, floor: float) -> list[Pt]:
    off = _offset_in(pts, wall)
    top = pts[-1][1]
    if floor >= top - wall:
        raise ValueError(f"vessel {top:g} high has no room inside above a {floor:g} floor")
    i0, r_floor = _r_at(off, floor)
    i1, r_rim = _r_at(off, top)
    inner = [(r_floor, floor), *off[i0 + 1:i1 + 1], (r_rim, top)]
    inner = [q for k, q in enumerate(inner) if k == 0 or q[1] > inner[k - 1][1] + EPS]
    for r, z in inner:
        if r < wall - EPS:
            raise ValueError(f"vessel: the inside narrows to r = {max(r, 0):.2f} at z = {z:.1f}, no room for "
                             f"the rim and a {wall:g} wall; widen the profile there")
    return [*inner, (r_rim, top + TOP_EXTRA)]     # straight up past the rim: a clean cut


def vessel(outer, p: Profile, *, spline: bool = False, lines: int | None = None,
           floor: float | None = None) -> Vessel:
    """A hollow vessel from its outer profile (r, z), bottom edge (z = 0) to rim, open at the top."""
    pts = _check_points(outer)
    n = check_lines(p.watertight_lines if lines is None else lines)
    wall = wall_thickness(n, p)
    least = default_floor(p)
    fl = least if floor is None else float(floor)
    if fl < least - EPS:
        raise ValueError(f"vessel floor {fl:g} mm is thinner than {least:g} (min wall, {FLOOR_LAYERS} layers)")

    if spline and len(pts) > 2:
        edge, built = _sample_spline(pts)
        _check_lean(built)
        top = pts[-1]
        section = Face(Wire([*Polyline(*_xz([(0, top[1]), (0, 0), pts[0]])).edges(), edge,
                             Line(_xz([top])[0], (0, 0, top[1]))]))
    else:
        built = pts
        _check_lean(built)
        section = Face(Wire(Polyline(*_xz([(0, 0), *pts, (0, pts[-1][1])]), close=True)))

    inner = _inner(built, wall, fl)
    cavity_section = Face(Wire(Polyline(*_xz([(0, fl), *inner, (0, inner[-1][1])]), close=True)))
    body = revolve(section, Axis.Z) - revolve(cavity_section, Axis.Z)
    if len(body.solids()) != 1:
        raise RuntimeError(f"vessel came out as {len(body.solids())} bodies")
    return Vessel(tuple(built), tuple(q for q in inner if q[1] <= pts[-1][1] + EPS), wall, fl, body)


def _cut(body: Part, tool: Part) -> Part:
    out = body - tool
    if len(out.solids()) != 1:
        raise RuntimeError(f"vessel came out as {len(out.solids())} bodies")
    return out


def drain(v: Vessel, p: Profile, *, holes: int, d: float, centre: bool = False) -> Vessel:
    """Round drain holes through the floor on a ring, plus one in the centre if asked.

    The ring keeps p.min_wall_mm from the wall and between holes. A drain hole is not a fit, so d is
    the hole as drawn."""
    if v.lift or v.holes:
        raise ValueError("drain: give the holes before feet, and only once")
    if isinstance(holes, bool) or not isinstance(holes, int) or holes < 0 or (holes == 0 and not centre):
        raise ValueError(f"drain: holes = {holes!r}, give a count of 1 or more (or centre=True)")
    if not d > 0:
        raise ValueError(f"drain: hole Ø{d!r} must be above 0")
    gap = p.min_wall_mm
    # the holes keep `gap` from the inside wall at the floor's top and from the outside all the way
    # through the floor: on an outward flare the bottom edge is the narrower one
    pts = list(v.outer)
    outside = min([r for r, z in pts if z <= v.floor] + [_r_at(pts, v.floor)[1]])
    ring = min(v.inner[0][0], outside) - gap - d / 2   # the ring of hole centres
    pts = []                                     # now the hole centres
    if holes:
        if ring < 0 or (centre and ring < d + gap - EPS) or (
                holes > 1 and 2 * ring * math.sin(math.pi / holes) < d + gap - EPS):
            raise ValueError(f"drain: {holes} holes Ø{d:g} don't fit in a floor of r {v.inner[0][0]:.1f} "
                             f"with {gap:g} between them and the wall; use fewer or smaller holes")
        pts = [(ring * math.cos(2 * math.pi * k / holes), ring * math.sin(2 * math.pi * k / holes))
               for k in range(holes)]
    elif ring < 0:
        raise ValueError(f"drain: a centre hole Ø{d:g} doesn't fit in a floor of r {v.inner[0][0]:.1f}")
    if centre:
        pts.append((0.0, 0.0))
    tool = Part()
    for x, y in pts:
        tool += Pos(x, y, v.floor / 2) * Cylinder(d / 2, v.floor + 2)
    area = len(pts) * math.pi * d * d / 4
    return replace(v, body=_cut(v.body, tool), drain_area=area, holes=tuple((x, y, d) for x, y in pts))


def feet(v: Vessel, p: Profile, *, h: float = MIN_FOOT_H) -> Vessel:
    """Lifts the vessel on a base cut by a channel under each drain hole, from the centre out
    through the edge, so the water gets out from under the pot.

    Pads would leave the whole floor as one bridge printed in the air; this way only the channels'
    roofs bridge, each as wide as a hole (at most p.max_bridge_mm). The body then starts at Z = 0
    with the profile lifted by h."""
    if not v.holes:
        raise ValueError("feet: the base's channels run under the drain holes, call drain first")
    if v.lift:
        raise ValueError("feet: the vessel has feet already")
    if not h >= MIN_FOOT_H:
        raise ValueError(f"feet: {h!r} mm high, at least {MIN_FOOT_H:g} mm lets the water out")
    d = v.holes[0][2]
    if d > p.max_bridge_mm:
        raise ValueError(f"feet: a Ø{d:g} hole needs a channel that wide, longer than a {p.max_bridge_mm:g} mm "
                         "bridge; use smaller drain holes")
    r = v.bottom_r
    base = Pos(0, 0, h / 2) * Cylinder(r, h)
    ring = [(x, y) for x, y, _ in v.holes if (x, y) != (0.0, 0.0)]
    # a ring hole's channel starts under the hole, so the centre stays on the base (channels meeting
    # there would leave a wide bridge); a centre hole gets its own channel, between two ring holes
    cuts = [(math.degrees(math.atan2(y, x)), math.hypot(x, y) - d / 2) for x, y in ring]
    if len(ring) < len(v.holes):
        mid = cuts[0][0] + 180 / len(ring) if ring else 0.0
        cuts.append((mid, -d / 2))
    for a, start in cuts:
        length = r + 1 - start
        base -= Rot(0, 0, a) * Pos(start + length / 2, 0, h / 2) * Box(length, d, h + 2)
    body = Pos(0, 0, h) * v.body + base
    if len(body.solids()) != 1:
        raise RuntimeError(f"vessel with feet came out as {len(body.solids())} bodies")
    return replace(v, body=body, lift=float(h))


def saucer(v: Vessel, p: Profile, *, depth: float, room: float = 0.0, lines: int | None = None) -> Vessel:
    """A loose dish the pot stands in. Its inside clears the pot's outside by p.slide_fit_mm (plus
    `room`) up to the dish's rim, measured on the feet (the base is the profile's bottom radius)."""
    least = default_floor(p)
    if not depth > least + MIN_FOOT_H:
        raise ValueError(f"saucer: {depth!r} mm deep, give more than {least + MIN_FOOT_H:g}")
    reach = depth - least - v.lift             # how far up the pot's own profile the dish reaches
    r_pot = max([v.bottom_r] + [r for r, z in v.outer if z <= reach]
                + ([_r_at(list(v.outer), reach)[1]] if reach > 0 else []))
    n = p.watertight_lines if lines is None else lines
    r_in = r_pot + p.slide_fit_mm + room
    w = wall_thickness(check_lines(n, "saucer wall"), p)
    s = vessel([(r_in + w, 0), (r_in + w, depth)], p, lines=n)
    return s


def _band(pts: list[Pt], d0: float, d1: float) -> Part:
    """The solid between the profile moved out by d0 and by d1, from z = 0 to the rim."""
    top = pts[-1][1]
    near, far = _offset_in(pts, -d0), _offset_in(pts, -d1)

    def clip(curve):
        i0, r0 = _r_at(curve, 0)
        i1, r1 = _r_at(curve, top)
        out = [(r0, 0.0), *curve[i0 + 1:i1 + 1], (r1, top)]
        return [q for k, q in enumerate(out) if k == 0 or q[1] > out[k - 1][1] + EPS]

    section = Face(Wire(Polyline(*_xz([*clip(near), *reversed(clip(far))]), close=True)))
    return revolve(section, Axis.Z)


def double_shell(v: Vessel, gap: float, p: Profile) -> Part:
    """A plain sleeve p.min_wall_mm thick, `gap` outside the vessel's outer wall, from the bottom to
    the rim: the surface decor wraps later. The inner vessel stays the watertight part."""
    if not gap >= p.min_wall_mm:
        raise ValueError(f"double shell: gap {gap!r} mm, at least {p.min_wall_mm:g} (one wall) between the shells")
    return Pos(0, 0, v.lift) * _band(list(v.outer), gap, gap + p.min_wall_mm)


@dataclass(frozen=True)
class Reservoir:
    pot: Vessel          # the pot with the joint's male half on its bottom
    base: Part           # the cup the pot's bottom goes into, mouth up
    joint: str
    fit: float           # the joint's clearance: thread_clearance_mm or slide_fit_mm
    seat_z: float        # where the pot's Z = 0 sits in the base, assembled
    base_floor: float    # top of the base's floor
    vents: tuple[tuple[float, float], ...]   # each vent slot's (bottom, top) Z in the base
    twist_deg: float     # turn from entry to locked (bayonet), 0 for the thread


def _cup(r_in: float, r_out: float, depth: float, floor: float) -> Part:
    return (Pos(0, 0, depth / 2) * Cylinder(r_out, depth)
            - Pos(0, 0, floor + (depth - floor + 1) / 2) * Cylinder(r_in, depth - floor + 1))


def _arc_solid(points: list[Pt], start_deg: float, span_deg: float) -> Part:
    section = Face(Wire(Polyline(*_xz(points), close=True)))
    return Rot(0, 0, start_deg) * revolve(section, Axis.Z, span_deg)


def _lug_section(r: float, zc: float, grow: float, inner: float) -> list[Pt]:
    """A lug's (r, z) section on a wall of radius r, its slopes at 45°. `grow` makes the groove that
    takes it (clearance on every face), `inner` is where the section starts (inside the wall)."""
    hb = (2 * LUG_D + LUG_FLAT) / 2 + grow
    return [(inner, zc - hb), (r + grow, zc - hb), (r + LUG_D + grow, zc - hb + LUG_D),
            (r + LUG_D + grow, zc + hb - LUG_D), (r + grow, zc + hb), (inner, zc + hb)]


def reservoir(v: Vessel, p: Profile, *, depth: float, joint: str = "thread", vents: int = 6,
              lines: int | None = None) -> Reservoir:
    """A base cup under the pot that catches the drained water, held on by a thread or a bayonet,
    with vent slots in its wall so the water under the pot dries out instead of standing.

    The pot's bottom JOINT_L mm go into the base's mouth, so its wall must be straight there. Both
    parts print upright, the base mouth up. The thread pairs an ISO profile on the pot with the
    printable one in the base (cadlib.threads: a printable nut fits an ISO bolt; two printable
    halves printed the same way up collide), clearance p.thread_clearance_mm on the diameter. A
    45° ledge under the base's thread stops the pot at its seat, so it cannot screw down onto the
    vents; it reaches in only to the pot's wall, so the drain holes stay open. The
    pot's turns overhang 60° on their under side, short (1.6 mm) and in the open, where they print. The bayonet has
    LUGS lugs with 45° slopes in L grooves, clearance p.slide_fit_mm on every face."""
    if joint not in JOINTS:
        raise ValueError(f"reservoir joint {joint!r}: there are {', '.join(JOINTS)}")
    if v.lift:
        raise ValueError("reservoir: the pot stands in its base, not on feet; leave feet out")
    pts = list(v.outer)
    if not (pts[1][0] == pts[0][0] and pts[1][1] >= JOINT_L - EPS):
        raise ValueError(f"reservoir: the pot's wall must be straight for its bottom {JOINT_L:g} mm "
                         "(the joint sits there); make the first profile segment vertical and that tall")
    n = check_lines(p.watertight_lines if lines is None else lines, "reservoir wall")
    wall = wall_thickness(n, p)
    floor = default_floor(p)
    seat = depth - JOINT_L
    r = v.bottom_r
    # the thread base's stop: a ledge under the thread the pot's bottom edge lands on, its underside
    # at 45° (printed mouth up), reaching in to the pot's wall so the drain holes stay open
    stop_in = r - v.wall
    stop_h = 0.0
    if joint == "thread":
        stop_h = thread_height(RES_PITCH, None) + p.thread_clearance_mm / 2 + v.wall
    least = floor + 2 * VENT_GAP + VENT_H + stop_h
    if seat < least - EPS:
        raise ValueError(f"reservoir: {depth:g} mm deep leaves no room for water and vents under the pot, "
                         f"give at least {least + JOINT_L:g}")
    pot_body = v.body
    if joint == "thread":
        fit = p.thread_clearance_mm
        th = thread_height(RES_PITCH, None)
        major = 2 * (r + th)
        ring = external_thread_rod(major, RES_PITCH, JOINT_L, down=None)
        ring = ring - Pos(0, 0, JOINT_L / 2) * Cylinder(r - v.wall / 2, JOINT_L + 2)
        pot_body = pot_body + ring
        bore = major / 2 + fit / 2
        r_out = bore + wall
        base = _cup(bore, r_out, depth, floor)
        ledge = [(bore + 0.2, seat - (bore + 0.2 - stop_in)), (bore + 0.2, seat), (stop_in, seat)]
        base = base + revolve(Face(Wire(Polyline(*_xz(ledge), close=True))), Axis.Z)
        # the base's turns sit half a pitch (half a turn) off the pot's, between them
        tube = internal_thread_tube(2 * r_out - wall, 2 * bore, RES_PITCH, JOINT_L)
        base = base + Pos(0, 0, seat) * Rot(0, 0, 180) * tube
        twist = 0.0
    else:
        fit = p.slide_fit_mm
        r_in = r + fit
        r_out = r + LUG_D + 2 * fit + wall
        base = _cup(r_in, r_out, depth, floor)
        lug_deg = math.degrees(LUG_ARC / r)
        fit_deg = math.degrees(fit / r)
        twist = math.degrees(TWIST_ARC / r)
        zc = JOINT_L / 2
        hb = (2 * LUG_D + LUG_FLAT) / 2 + fit
        half = lug_deg / 2 + fit_deg
        for k in range(LUGS):
            a = 360 * k / LUGS
            pot_body = pot_body + _arc_solid(_lug_section(r, zc, 0, r - LUG_EMBED), a - lug_deg / 2, lug_deg)
            groove = _lug_section(r, seat + zc, fit, r_in - 1)
            slot = [(r_in - 1, seat + zc - hb), (r + LUG_D + fit, seat + zc - hb),
                    (r + LUG_D + fit, depth + 1), (r_in - 1, depth + 1)]
            base = base - _arc_solid(groove, a - half, twist + 2 * half)
            base = base - _arc_solid(slot, a - half, 2 * half)
    vent_z = (seat - stop_h - VENT_GAP - VENT_H, seat - stop_h - VENT_GAP)
    for k in range(vents):
        a = 360 * k / vents + 180 / vents
        base = base - Rot(0, 0, a) * Pos(r_out - wall, 0, sum(vent_z) / 2) * Box(4 * wall + 2 * LUG_D, VENT_W, VENT_H)
    for name, body in (("pot", pot_body), ("base", base)):
        if len(body.solids()) != 1:
            raise RuntimeError(f"reservoir {name} came out as {len(body.solids())} bodies")
    return Reservoir(replace(v, body=pot_body), base, joint, fit, seat, floor,
                     tuple(vent_z for _ in range(vents)), twist)
