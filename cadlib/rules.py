"""The part compiler's geometry rules: small, safe changes the build makes to every B-rep part.

The build applies them after the model's build(p) and before export, with the part lying on `down`
(PRINT_DOWN, -Z by default) and the face roles the model's marks give (cadlib.roles):

- `bed_chamfer`: the edges of the bed faces get a `p.bed_chamfer_mm` chamfer (`finish.bevel`, 45 deg on
  a vertical wall) against the elephant's foot. Not where the bed face meets a `mating` or `thread`
  face or a strip between a thread's turns (a fit is the owner's to change), and not where the other
  face already leans 45 deg or less from the bed (an existing chamfer, a rounding that runs out
  tangent, a coplanar face). Each body of a part in several bodies gets its own.
- `teardrop`: a horizontal hole (a concave cylinder, its axis within HORIZONTAL_TOL_DEG of square to
  `down`, its faces spanning at least FULL_HOLE_SPAN_DEG round it, Ø up to `p.teardrop_max_d_mm`, not
  `thread`, not a `mating` hole with a `press` or `slide` fit: a roof would lower its grip, and those
  fits come from coupons; a `free` clearance hole is roofed) gets a 45 deg roof pointing up, so it
  prints without support. A hole drawn with `up=` (cadlib.fasteners) already has its roof: its round
  face spans 270 deg and is left alone. A roof that would leave less than `p.min_wall_mm` above it is
  skipped and named in the report.

A model opts out with `RULES_OFF = {"bed_chamfer", ...}` (names from RULE_NAMES). A rule that OCCT
refuses leaves the geometry as it was and says so in its report line: the part never breaks over a rule.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from build123d import Compound, Edge, Face, Shape, ShapeList, Solid, Vector, Wire
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.TopExp import TopExp
from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as _EdgeFaces

from . import finish, roles
from .config import Profile
from .facemesh import tessellate
from .style.log import captured

RULE_NAMES = ("bed_chamfer", "teardrop", "sacrificial_bridge", "overhang_chamfer")
KEEP_SHARP_ROLES = ("mating", "thread")   # a bed edge next to a face with one of these roles keeps its shape
KEEP_ROUND_FITS = ("press", "slide")      # a `mating` hole with one of these fits gets no teardrop roof (ruling P23)

BED_CHAMFER_ANGLE_DEG = 45.0   # a bed edge whose other face leans this far from the bed or less needs no chamfer
ROOF_ANGLE_DEG = 45.0          # a teardrop roof's flanks, from the vertical
HORIZONTAL_TOL_DEG = 1.0       # a hole's axis this close to square to `down` counts as horizontal
FULL_HOLE_SPAN_DEG = 300.0     # a hole's round faces span at least this much: a full hole, not one with a roof
ANGLE_TOL_DEG = 1.0            # slack on BED_CHAMFER_ANGLE_DEG for a face drawn at exactly that angle
AXIS_TOL_MM = 1e-3             # split faces of one hole share their axis and radius within this
ROOF_OVERLAP_MM = 0.01         # the roof tool reaches this far inside the hole, so it never only touches it
ROOF_PROBES = (0.25, 0.5, 0.75)  # where along a hole the material above its roof is probed
THREAD_SECTORS = 8             # a thread face winds round an axis when its points fall in
THREAD_SECTORS_MIN = 6         # at least this many of this many sectors round it


def validate_off(value) -> frozenset[str]:
    """A model's RULES_OFF as a frozenset; ValueError naming an entry that is no rule."""
    if value is None:
        return frozenset()
    if isinstance(value, str) or not isinstance(value, (set, frozenset, list, tuple)):
        raise ValueError(f"RULES_OFF = {value!r}: a set of rule names, e.g. {{'bed_chamfer'}}; "
                         f"rules: {', '.join(RULE_NAMES)}")
    for name in value:
        if name not in RULE_NAMES:
            raise ValueError(f"RULES_OFF: {name!r} is no rule; rules: {', '.join(RULE_NAMES)}")
    return frozenset(value)


def apply_rules(shape: Shape, down: tuple[float, float, float], marks: list[roles.Mark], p: Profile,
                off: frozenset[str]) -> tuple[Shape, list[str]]:
    """The part with the rules applied and the report lines, one per rule (applied, off or skipped).

    `down`: the side on the bed, in the model's coordinates. `marks`: the roles drained after build(p).
    `off`: rule names not to apply (validated with `validate_off`). The shape comes back unchanged
    (the same object) when no rule changed it.
    """
    d = np.asarray(down, dtype=float)
    d = d / np.linalg.norm(d)
    if {"bed_chamfer", "teardrop"} <= off:
        return shape, ["bed chamfer off (RULES_OFF)", "teardrop off (RULES_OFF)"]
    faces = list(shape.faces())
    try:
        fm = tessellate(shape)
        rm = roles.classify(shape, fm, marks, tuple(d), find_hidden=False)
    except Exception as e:  # noqa: BLE001 - the rules are an extra: the part builds without them
        return shape, [f"geometry rules skipped: the face roles failed ({type(e).__name__}: {e})"]
    role = [face.role for face in rm.faces]
    fit = [face.fit for face in rm.faces]

    lines: list[str] = []
    out = shape
    if "bed_chamfer" in off:
        lines.append("bed chamfer off (RULES_OFF)")
    else:
        try:
            out, line = _bed_chamfer(out, faces, role, fm, d, p)
        except Exception as e:  # noqa: BLE001
            line = f"bed chamfer skipped: {type(e).__name__}: {e}, geometry unchanged"
        lines.append(line)
    if "teardrop" in off:
        lines.append("teardrop off (RULES_OFF)")
    else:
        try:
            out, more = _teardrop(shape, out, faces, role, fit, fm, d, p)
        except Exception as e:  # noqa: BLE001
            more = [f"teardrop skipped: {type(e).__name__}: {e}, geometry unchanged"]
        lines.extend(more)
    return out, lines


def _count(n, what: str) -> str:
    n = len(n) if not isinstance(n, int) else n
    return f"{n} {what}{'' if n == 1 else 's'}"


# --- bed chamfer -----------------------------------------------------------------------------------

def _bed_chamfer(shape: Shape, faces: list[Face], role: list[str], fm, d: np.ndarray,
                 p: Profile) -> tuple[Shape, str]:
    size = p.bed_chamfer_mm
    if size <= 0:
        return shape, "bed chamfer off (bed_chamfer_mm = 0)"
    # each body on its own: a chamfer on a body inside a compound is refused (it returns every body)
    solids = [Solid(s.wrapped) for s in shape.solids()]
    per_solid, kept = _bed_edges(shape, solids, faces, role, fm, d)
    total = sum(map(len, per_solid))
    sharp = f", {_count(kept, 'edge')} next to mating or thread faces left sharp" if kept else ""
    if total == 0:
        return shape, f"bed chamfer: no bed edge to chamfer{sharp}"
    done = 0
    with captured() as notes:   # bevel's notes on halved and refused edges go into the rule's line
        for k, edges in enumerate(per_solid):
            if not edges:
                continue
            try:
                solids[k], n = finish.bevel(solids[k], edges, size)
            except Exception:  # noqa: BLE001 - OCCT refused: this body stays as it was
                continue
            done += n
    if done == 0:
        return shape, f"bed chamfer skipped: OCCT refused, geometry unchanged{sharp}"
    out = solids[0] if len(solids) == 1 else Compound(solids)
    occt = "; ".join(n.message.split(": ", 1)[-1] for n in notes)
    occt = f" (OCCT: {occt})" if occt else ""
    edges = f"{done} of {_count(total, 'edge')}" if done < total else _count(total, "edge")
    return out, f"bed chamfer {size:g} mm on {edges}{occt}{sharp}"


def _bed_edges(shape: Shape, solids: list[Solid], faces: list[Face], role: list[str], fm,
               d: np.ndarray) -> tuple[list[list[Edge]], int]:
    """The edges to chamfer, a list per solid of `shape` (`solids`, in its order), and how many bed
    edges a mating or thread face keeps sharp."""
    index = {hash(face): i for i, face in enumerate(faces)}
    owners = _EdgeFaces()
    TopExp.MapShapesAndAncestors_s(shape.wrapped, TopAbs_EDGE, TopAbs_FACE, owners)
    leaning = math.cos(math.radians(BED_CHAMFER_ANGLE_DEG + ANGLE_TOL_DEG))
    out, kept = [], 0
    for solid in solids:
        chosen = []
        for edge in solid.edges():
            if not owners.Contains(edge.wrapped):
                continue
            near = {index[h] for h in map(hash, map(Face, owners.FindFromKey(edge.wrapped))) if h in index}
            bed = [i for i in near if role[i] == "bed"]
            other = [i for i in near if role[i] != "bed"]
            if not bed or len(other) != 1:
                continue      # not a bed edge, or one between two bed faces (or a seam)
            if role[other[0]] in KEEP_SHARP_ROLES or _thread_strip(other[0], faces, role, fm):
                kept += 1
                continue
            normal = np.array(tuple(faces[other[0]].normal_at(edge.center())))
            if normal @ d >= leaning:
                continue      # the other face already leans out over the bed: chamfered, rounded or flat
            chosen.append(edge)
        out.append(chosen)
    return out, kept


# --- teardrop ----------------------------------------------------------------------------------

@dataclass
class _Hole:
    """One horizontal hole: its round faces (a cylinder may come split in parts) on one axis.

    `base` is the axis's point nearest the origin, `axis` its unit direction; the faces reach from
    `base + s0 * axis` to `base + s1 * axis`."""

    base: np.ndarray
    axis: np.ndarray
    radius: float
    s0: float
    s1: float
    span_deg: float
    faces: list[int] = field(default_factory=list)

    def joins(self, other: "_Hole") -> bool:
        return (abs(self.radius - other.radius) <= AXIS_TOL_MM
                and np.linalg.norm(np.cross(self.axis, other.axis)) <= AXIS_TOL_MM
                and np.linalg.norm(self.base - other.base) <= AXIS_TOL_MM
                and self.s0 < other.s1 - AXIS_TOL_MM and other.s0 < self.s1 - AXIS_TOL_MM)

    def centre(self) -> np.ndarray:
        return self.base + (self.s0 + self.s1) / 2 * self.axis


def _teardrop(original: Shape, shape: Shape, faces: list[Face], role: list[str], fit: list[str | None], fm,
              d: np.ndarray, p: Profile) -> tuple[Shape, list[str]]:
    """Roof the horizontal holes of `original` (whose faces, roles, fits and mesh these are) in `shape`,
    the part as the rules before have left it."""
    holes, thin, tight = _roofable_holes(original, faces, role, fit, fm, d, p)
    out, lines = _cut_roofs(shape, holes, d)
    if tight:
        left = f", {_count(tight, 'press/slide hole')} left round"
        if lines and lines[0].startswith("teardrop on"):
            lines[0] += left
        else:
            lines.insert(0, f"teardrop: no horizontal hole to roof{left}")
    if thin:
        lines.append(f"teardrop skipped on {_count(thin, 'hole')}: less than min_wall_mm "
                     f"({p.min_wall_mm:g} mm) above the roof (at {_where(thin)})")
    return out, lines or ["teardrop: no horizontal hole to roof"]


def _roofable_holes(shape: Shape, faces: list[Face], role: list[str], fit: list[str | None], fm,
                    d: np.ndarray, p: Profile) -> tuple[list[_Hole], list[_Hole], list[_Hole]]:
    """The holes to roof, those skipped for thin material above the roof, and those left round for
    their fit (a `mating` face with a KEEP_ROUND_FITS fit: a roof would lower its grip)."""
    holes: list[_Hole] = []
    for i, face in enumerate(faces):
        hole = _horizontal_hole(face, d, p)
        if hole is None:
            continue
        hole.faces.append(i)
        joined = next((h for h in holes if h.joins(hole)), None)
        if joined is None:
            holes.append(hole)
        else:
            joined.s0, joined.s1 = min(joined.s0, hole.s0), max(joined.s1, hole.s1)
            joined.span_deg = min(joined.span_deg + hole.span_deg, 360.0)
            joined.faces.append(i)
    full = [h for h in holes if h.span_deg >= FULL_HOLE_SPAN_DEG
            and not any(_thread_strip(i, faces, role, fm) for i in h.faces)]
    roofable, thin, tight = [], [], []
    for h in full:
        if any(role[i] == "mating" and fit[i] in KEEP_ROUND_FITS for i in h.faces):
            tight.append(h)
        else:
            (roofable if _room_above(shape, h, d, p) else thin).append(h)
    return roofable, thin, tight


def _horizontal_hole(face: Face, d: np.ndarray, p: Profile) -> _Hole | None:
    """The face as a hole when it is a concave cylinder, Ø up to teardrop_max_d_mm, its axis horizontal."""
    surface = BRepAdaptor_Surface(face.wrapped)
    if surface.GetType() != GeomAbs_Cylinder:
        return None
    cylinder = surface.Cylinder()
    radius = cylinder.Radius()
    if 2 * radius > p.teardrop_max_d_mm + AXIS_TOL_MM:
        return None
    axis = np.array(cylinder.Axis().Direction().Coord())
    if abs(axis @ d) > math.sin(math.radians(HORIZONTAL_TOL_DEG)):
        return None
    origin = np.array(cylinder.Location().Coord())
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
    point = np.array(surface.Value((u0 + u1) / 2, (v0 + v1) / 2).Coord())
    radial = point - origin - ((point - origin) @ axis) * axis
    if np.array(tuple(face.normal_at(Vector(*point)))) @ radial >= 0:
        return None   # a boss, not a hole
    # one direction per axis line, so that split faces of one hole compare
    flip = next(c for c in axis if abs(c) > AXIS_TOL_MM) < 0
    if flip:
        axis, v0, v1 = -axis, -v1, -v0
    shift = origin @ axis
    return _Hole(origin - shift * axis, axis, radius, v0 + shift, v1 + shift, math.degrees(u1 - u0))


def _thread_strip(i: int, faces: list[Face], role: list[str], fm) -> bool:
    """Whether face i is part of a thread: marked `thread`, or a round face (cylinder or cone) lying
    between a thread's turns. The strips between the turns (the root, the crest) are plain cylinders
    the thread helpers do not mark, as a threaded tube's wall would match any hole of its radius.

    A strip: a `thread` face winds round its axis (points in at least THREAD_SECTORS_MIN of
    THREAD_SECTORS sectors round it), over the same stretch, and the strip's radii lie between the
    thread face's.
    """
    if role[i] == "thread":
        return True
    if "thread" not in role:
        return False
    surface = BRepAdaptor_Surface(faces[i].wrapped)
    kind = surface.GetType()
    if kind not in (GeomAbs_Cylinder, GeomAbs_Cone):
        return False
    geom = surface.Cylinder() if kind == GeomAbs_Cylinder else surface.Cone()
    base, axis = np.array(geom.Location().Coord()), np.array(geom.Axis().Direction().Coord())
    side = np.cross(axis, [1.0, 0, 0] if abs(axis[0]) < 0.9 else [0, 1.0, 0])
    side /= np.linalg.norm(side)

    def about(face: int) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        """(radius, position along the axis, angle round it) of the face's mesh points."""
        tris = np.flatnonzero(fm.face == face)
        if len(tris) == 0:
            return None
        rel = fm.mesh.vertices[np.unique(fm.mesh.faces[tris])] - base
        along = rel @ axis
        radial = rel - np.outer(along, axis)
        angle = np.arctan2(radial @ np.cross(axis, side), radial @ side)
        return np.linalg.norm(radial, axis=1), along, angle

    strip = about(i)
    if strip is None:
        return False
    r, along, _ = strip
    for j in (j for j, rj in enumerate(role) if rj == "thread"):
        thread = about(j)
        if thread is None:
            continue
        tr, talong, tangle = thread
        sectors = np.unique(np.floor((tangle + np.pi) / (2 * np.pi) * THREAD_SECTORS).astype(int) % THREAD_SECTORS)
        if (len(sectors) >= THREAD_SECTORS_MIN
                and tr.min() - AXIS_TOL_MM <= r.min() and r.max() <= tr.max() + AXIS_TOL_MM
                and talong.min() - AXIS_TOL_MM <= along.max() and along.min() <= talong.max() + AXIS_TOL_MM):
            return True
    return False


def _up(hole: _Hole, d: np.ndarray) -> np.ndarray:
    """Up across the hole: against `down`, square to its axis."""
    up = -(d - (d @ hole.axis) * hole.axis)
    return up / np.linalg.norm(up)


def _room_above(shape: Shape, hole: _Hole, d: np.ndarray, p: Profile) -> bool:
    """Whether material reaches at least min_wall_mm above the roof's apex along the hole."""
    up = _up(hole, d)
    lift = hole.radius / math.cos(math.radians(ROOF_ANGLE_DEG)) + p.min_wall_mm
    solids = shape.solids()
    for f in ROOF_PROBES:
        probe = hole.base + (hole.s0 + f * (hole.s1 - hole.s0)) * hole.axis + lift * up
        if not any(s.is_inside(Vector(*probe)) for s in solids):
            return False
    return True


def _roof(hole: _Hole, d: np.ndarray) -> Solid:
    """The roof over the hole: between its two 45 deg flanks (tangent to the hole) and the hole, a
    little inside it, from s0 to s1."""
    up = _up(hole, d)
    side = np.cross(hole.axis, up)
    a = math.radians(ROOF_ANGLE_DEG)
    r, inner = hole.radius, hole.radius - ROOF_OVERLAP_MM
    c = hole.base + hole.s0 * hole.axis

    def at(radius: float, sign: float) -> Vector:
        return Vector(*(c + radius * (math.cos(a) * up + sign * math.sin(a) * side)))

    apex = Vector(*(c + r / math.cos(a) * up))
    wire = Wire([
        Edge.make_line(apex, at(r, 1)),
        Edge.make_line(at(r, 1), at(inner, 1)),
        Edge.make_three_point_arc(at(inner, 1), Vector(*(c + inner * up)), at(inner, -1)),
        Edge.make_line(at(inner, -1), at(r, -1)),
        Edge.make_line(at(r, -1), apex),
    ])
    return Solid.extrude(Face(wire), Vector(*((hole.s1 - hole.s0) * hole.axis)))


def _cut_roofs(shape: Shape, holes: list[_Hole], d: np.ndarray) -> tuple[Shape, list[str]]:
    """Cut the roofs, all at once, else hole by hole; the report lines (none without holes)."""
    if not holes:
        return shape, []
    tools = [_roof(h, d) for h in holes]
    cut = _cut(shape, tools)
    if cut is not None:
        return cut, [f"teardrop on {_count(holes, 'hole')}"]
    done, refused = 0, []
    for hole, tool in zip(holes, tools):
        cut = _cut(shape, [tool])
        if cut is None:
            refused.append(hole)
        else:
            shape, done = cut, done + 1
    lines = [f"teardrop on {_count(done, 'hole')}"] if done else []
    if refused:
        lines.append(f"teardrop skipped on {_count(refused, 'hole')}: OCCT refused, geometry unchanged "
                     f"(at {_where(refused)})")
    return shape, lines


def _cut(shape: Shape, tools: list[Solid]) -> Shape | None:
    """shape minus the tools when that is as many valid solids as before, else None."""
    try:
        result = shape.cut(*tools)
    except Exception:  # noqa: BLE001 - OCCT raises various exceptions on a failed boolean
        return None
    if isinstance(result, ShapeList):
        result = Compound(list(result))
    solids = result.solids()
    if len(solids) != len(shape.solids()) or not all(s.is_valid for s in solids):
        return None
    return solids[0] if len(solids) == 1 else result


def _where(holes: list[_Hole], limit: int = 3) -> str:
    pts = [f"({c[0]:.1f}, {c[1]:.1f}, {c[2]:.1f})" for c in (h.centre() for h in holes[:limit])]
    more = f" and {len(holes) - limit} more" if len(holes) > limit else ""
    return ", ".join(pts) + more
