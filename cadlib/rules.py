"""The part compiler's geometry rules: small, safe changes the build makes to every B-rep part.

The build applies them after the model's build(p) and before export, with the part lying on `down`
(PRINT_DOWN, -Z by default) and the face roles the model's marks give (cadlib.roles):

- `bed_chamfer`: the edges of the bed faces get a `p.bed_chamfer_mm` chamfer (`finish.bevel`, 45 deg on
  a vertical wall) against the elephant's foot. Not where the bed face meets a `mating` or `thread`
  face or a strip between a thread's turns (a fit is the owner's to change), and not where the other
  face already leans 45 deg or less from the bed (an existing chamfer, a rounding that runs out
  tangent, a coplanar face). Each body of a part in several bodies gets its own. A part with more than
  BED_CHAMFER_MAX_EDGES bed edges (a lattice or biomech skin) is left as it is and the report says so:
  OCCT would take tens of seconds on it. When OCCT refuses a body's edges at once, they go one by one
  only up to BED_CHAMFER_ONE_BY_ONE_MAX of them; more, and the part is left as it is, the report says so.
- `teardrop`: a horizontal hole (a concave cylinder, its axis within HORIZONTAL_TOL_DEG of square to
  `down`, its faces spanning at least FULL_HOLE_SPAN_DEG round it, Ø up to `p.teardrop_max_d_mm`, not
  `thread`, not a `mating` hole with a `press` or `slide` fit: a roof would lower its grip, and those
  fits come from coupons; a `free` clearance hole is roofed) gets a 45 deg roof pointing up, so it
  prints without support. A hole drawn with `up=` (cadlib.fasteners) already has its roof: its round
  face spans 270 deg and is left alone. A roof that would leave less than `p.min_wall_mm` above it is
  skipped and named in the report.
- `sacrificial_bridge`: a counterbore or nut pocket cut with `bridge=None` registers a bridge candidate
  (`bridge_candidate`: its through hole's Ø and its step's area). Where the part has such a step facing
  `down` (the pocket's entry on the bed, the step a ceiling round the hole), a membrane of
  MEMBRANE_LAYERS layers closes the hole at the step, as `bridge="sacrificial"` leaves it: the step
  then prints as a whole ceiling, and the membrane is drilled or pushed through after printing.
- `overhang_chamfer`: a fillet (a cylinder or torus blend tangent to the two faces it joins, spanning
  less than a half turn) whose lowest normal points more than OVERHANG_ANGLE_DEG below horizontal is
  removed (`BRepAlgoAPI_Defeaturing`) and the restored edge gets a chamfer (`finish.bevel`): a concave
  fillet's of legs equal to its radius (it adds a gusset), a convex fillet's tangent to the arc at its
  middle (legs r * CONVEX_CHAMFER_FACTOR at a right-angle edge), so the part never loses more material
  than the fillet took. Not a fillet that is or touches a `mating` or `thread` face or a thread's strip.
  It runs first, so the rules after it see the chamfer.

A model opts out with `RULES_OFF = {"bed_chamfer", ...}` (names from RULE_NAMES). A rule that OCCT
refuses leaves the geometry as it was and says so in its report line: the part never breaks over a rule.
`run_rules` also counts what each rule changed (`RulesResult.applied`), for the print manifest's "rules" key.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from build123d import Compound, Edge, Face, Plane, Shape, ShapeList, Solid, Vector, Wire
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing
from OCP.BRepGProp import BRepGProp_Face
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Torus
from OCP.gp import gp_Pnt, gp_Vec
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

BED_CHAMFER_MAX_EDGES = 300    # more bed edges than this (a lattice or biomech skin) and the chamfer is skipped: OCCT takes ~10 s on 336, ~30 s on 1000
# When OCCT refuses a body's bed edges at once (an edge with no room for the chamfer), they go one by one
# only up to this many; more and the chamfer is skipped: one by one, 296 edges took 53 s and came out
# ragged (a chamfered edge's neighbours can no longer be found). The most today: 10 (example-styles). P34.
BED_CHAMFER_ONE_BY_ONE_MAX = 24
BED_CHAMFER_ANGLE_DEG = 45.0   # a bed edge whose other face leans this far from the bed or less needs no chamfer
ROOF_ANGLE_DEG = 45.0          # a teardrop roof's flanks, from the vertical
HORIZONTAL_TOL_DEG = 1.0       # a hole's axis this close to square to `down` counts as horizontal
FULL_HOLE_SPAN_DEG = 300.0     # a hole's round faces span at least this much: a full hole, not one with a roof
ANGLE_TOL_DEG = 1.0            # slack on BED_CHAMFER_ANGLE_DEG for a face drawn at exactly that angle
AXIS_TOL_MM = 1e-3             # split faces of one hole share their axis and radius within this
ROOF_OVERLAP_MM = 0.01         # the roof tool reaches this far inside the hole, so it never only touches it
ROOF_PROBES = (0.25, 0.5, 0.75)  # where along a hole the material above its roof is probed

MEMBRANE_LAYERS = 2            # a sacrificial bridge's membrane, in layers (as fasteners' bridge="sacrificial")
STEP_DOWN_TOL_DEG = 1.0        # a counterbore's step faces `down` within this
STEP_AREA_TOL = 0.01           # a step's area matches its candidate's within this share
OVERHANG_ANGLE_DEG = 45.0      # a fillet whose lowest normal points further below horizontal is chamfered
TANGENT_TOL_DEG = 1.0          # a blend's normal and its neighbour's agree within this along their edge
BLEND_MAX_SPAN_DEG = 180.0     # a blend's arc spans less than this; a hole or a boss spans more
BLEND_UV_SAMPLES = 9           # a blend's normals are sampled on this grid for the lowest one
DEFEATURE_ONE_BY_ONE_MAX = 12  # when the batched removal is refused, at most this many fillets go one by one
# A convex fillet at a right-angle edge becomes a chamfer of legs r * (2 - sqrt 2): the 45 deg plane
# tangent to the arc at its middle. Legs of r would cut inside the arc and thin the wall behind it (an
# L bracket's corner went from 5 to 1.8 mm); tangent, the part keeps all the fillet's material (P25).
CONVEX_CHAMFER_FACTOR = 2 - math.sqrt(2)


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


# --- bridge candidates: a module-level registry, drained after build(p) like the roles marks ---------

@dataclass(frozen=True)
class BridgeCandidate:
    """A counterbore or nut pocket that may print upside down: its through hole's Ø and the area of
    its step round that hole (the tool's outline at the step, less the hole), mm and mm²."""

    through_d: float
    step_area: float
    source: str


_bridges: list[BridgeCandidate] = []


def bridge_candidate(tool: Shape, *, through_d: float, source: str) -> Shape:
    """Register `tool` (a pocket tool at the origin, its entry at Z = 0, going down -Z) as a bridge
    candidate for the `sacrificial_bridge` rule and return it unchanged. Its step is its shallowest
    planar face facing -Z; `through_d` the screw hole that goes on from there."""
    candidate = BridgeCandidate(through_d, _step_area(tool, through_d), source)
    if not any(c.source == candidate.source and abs(c.through_d - candidate.through_d) <= AXIS_TOL_MM
               and math.isclose(c.step_area, candidate.step_area, rel_tol=STEP_AREA_TOL) for c in _bridges):
        _bridges.append(candidate)
    return tool


def drain_bridges() -> list[BridgeCandidate]:
    """The bridge candidates registered so far; clears the registry."""
    out = list(_bridges)
    _bridges.clear()
    return out


def restore_bridges(candidates: Sequence[BridgeCandidate]) -> None:
    """Register candidates drained earlier again (a coupon made before its build, as roles.restore)."""
    _bridges.extend(candidates)


def _step_area(tool: Shape, through_d: float) -> float:
    """The area of the tool's step round the through hole: the outline of its shallowest faces facing
    -Z, less a Ø `through_d` disc."""
    down = [f for f in tool.faces() if BRepAdaptor_Surface(f.wrapped).GetType() == GeomAbs_Plane
            and f.normal_at(f.center()).Z < -math.cos(math.radians(STEP_DOWN_TOL_DEG))]
    if not down:
        return 0.0
    level = max(f.center().Z for f in down)
    outline = sum(Face(f.outer_wire()).area for f in down if abs(f.center().Z - level) <= AXIS_TOL_MM)
    return outline - math.pi * (through_d / 2) ** 2


# --- the rules -----------------------------------------------------------------------------------

LABELS = {"bed_chamfer": "bed chamfer", "teardrop": "teardrop", "sacrificial_bridge": "sacrificial bridge",
          "overhang_chamfer": "overhang chamfer"}
# What each rule counts in the manifest's "rules" key: {"bed_chamfer": {"edges": 4}, ...}
UNITS = {"bed_chamfer": "edges", "teardrop": "holes", "sacrificial_bridge": "counterbores",
         "overhang_chamfer": "fillets"}


@dataclass(frozen=True)
class RulesResult:
    """What the rules did to a part.

    shape: the part (the same object when no rule changed it). lines: the report lines, in RULE_NAMES
    order, one or more per rule (applied, off or skipped). applied: the rules that changed the part and
    how many things each changed, `{name: {UNITS[name]: n}}` with n > 0 (the manifest's "rules" key);
    the counts are the ones the lines name.
    """

    shape: Shape
    lines: list[str]
    applied: dict[str, dict[str, int]]


def apply_rules(shape: Shape, down: tuple[float, float, float], marks: list[roles.Mark], p: Profile,
                off: frozenset[str], bridges: Sequence[BridgeCandidate] = ()) -> tuple[Shape, list[str]]:
    """(the part with the rules applied, the report lines): `run_rules` without the counts."""
    result = run_rules(shape, down, marks, p, off, bridges)
    return result.shape, result.lines


def run_rules(shape: Shape, down: tuple[float, float, float], marks: list[roles.Mark], p: Profile,
              off: frozenset[str], bridges: Sequence[BridgeCandidate] = ()) -> RulesResult:
    """The part with the rules applied, the report lines and the counts of what changed.

    `down`: the side on the bed, in the model's coordinates. `marks`: the roles drained after build(p).
    `off`: rule names not to apply (validated with `validate_off`). `bridges`: the bridge candidates
    drained after build(p) (`drain_bridges`). The shape comes back unchanged (the same object) when no
    rule changed it. The lines come in RULE_NAMES order; overhang_chamfer runs first, the rest on its result.
    """
    d = np.asarray(down, dtype=float)
    d = d / np.linalg.norm(d)
    lines: dict[str, list[str]] = {name: [f"{LABELS[name]} off (RULES_OFF)"] for name in RULE_NAMES if name in off}
    done: dict[str, int] = {}

    def result(out: Shape) -> RulesResult:
        return RulesResult(out, [line for name in RULE_NAMES for line in lines[name]],
                           {name: {UNITS[name]: done[name]} for name in RULE_NAMES if done.get(name, 0) > 0})

    if len(lines) == len(RULE_NAMES):
        return result(shape)
    try:
        base, faces, role, fit = shape, *_faces_and_roles(shape, marks, d)
    except Exception as e:  # noqa: BLE001 - the rules are an extra: the part builds without them
        return RulesResult(shape, [f"geometry rules skipped: the face roles failed ({type(e).__name__}: {e})"], {})

    out = shape
    if "overhang_chamfer" not in off:
        try:
            out, lines["overhang_chamfer"], done["overhang_chamfer"] = _overhang_chamfer(shape, faces, role, d)
        except Exception as e:  # noqa: BLE001
            lines["overhang_chamfer"] = [f"overhang chamfer skipped: {type(e).__name__}: {e}, geometry unchanged"]
        if out is not shape:
            try:   # the rules after it work on the chamfered part's faces
                base, faces, role, fit = out, *_faces_and_roles(out, marks, d)
            except Exception as e:  # noqa: BLE001
                rest = f"skipped: the face roles failed after the overhang chamfer ({type(e).__name__}: {e})"
                for name in RULE_NAMES:
                    lines.setdefault(name, [f"{LABELS[name]} {rest}"])
                return result(out)

    if "bed_chamfer" not in off:
        try:
            out, line, done["bed_chamfer"] = _bed_chamfer(out, faces, role, d, p)
        except Exception as e:  # noqa: BLE001
            line = f"bed chamfer skipped: {type(e).__name__}: {e}, geometry unchanged"
        lines["bed_chamfer"] = [line]
    if "teardrop" not in off:
        try:
            out, lines["teardrop"], done["teardrop"] = _teardrop(base, out, faces, role, fit, d, p)
        except Exception as e:  # noqa: BLE001
            lines["teardrop"] = [f"teardrop skipped: {type(e).__name__}: {e}, geometry unchanged"]
    if "sacrificial_bridge" not in off:
        try:
            out, lines["sacrificial_bridge"], done["sacrificial_bridge"] = _sacrificial_bridge(
                base, out, faces, role, bridges, d, p)
        except Exception as e:  # noqa: BLE001
            lines["sacrificial_bridge"] = [f"sacrificial bridge skipped: {type(e).__name__}: {e}, geometry unchanged"]
    return result(out)


def merge_applied(applied: Sequence[dict[str, dict[str, int]]]) -> dict[str, dict[str, int]]:
    """The counts of several parts (`RulesResult.applied`) added up, rule by rule, in RULE_NAMES order."""
    total: dict[str, int] = {}
    for one in applied:
        for name, counts in one.items():
            total[name] = total.get(name, 0) + counts[UNITS[name]]
    return {name: {UNITS[name]: total[name]} for name in RULE_NAMES if total.get(name, 0) > 0}


def _faces_and_roles(shape: Shape, marks: list[roles.Mark], d: np.ndarray):
    """(faces, role per face, fit per face) of the shape lying on `d`. The strips between a thread's
    turns come back `thread` (roles.classify tags them), so the rules keep them as they are."""
    rm = roles.classify(shape, tessellate(shape), marks, tuple(d), find_hidden=False)
    return list(shape.faces()), [face.role for face in rm.faces], [face.fit for face in rm.faces]


def _count(n, what: str) -> str:
    n = len(n) if not isinstance(n, int) else n
    return f"{n} {what}{'' if n == 1 else 's'}"


# --- bed chamfer -----------------------------------------------------------------------------------

def _bed_chamfer(shape: Shape, faces: list[Face], role: list[str], d: np.ndarray,
                 p: Profile) -> tuple[Shape, str, int]:
    """(the part, the report line, how many edges got the chamfer)."""
    size = p.bed_chamfer_mm
    if size <= 0:
        return shape, "bed chamfer off (bed_chamfer_mm = 0)", 0
    # each body on its own: a chamfer on a body inside a compound is refused (it returns every body)
    solids = [Solid(s.wrapped) for s in shape.solids()]
    per_solid, kept = _bed_edges(shape, solids, faces, role, d)
    total = sum(map(len, per_solid))
    sharp = f", {_count(kept, 'edge')} next to mating or thread faces left sharp" if kept else ""
    if total == 0:
        return shape, f"bed chamfer: no bed edge to chamfer{sharp}", 0
    if total > BED_CHAMFER_MAX_EDGES:
        return shape, (f"bed chamfer skipped: {total} bed edges, over the limit of {BED_CHAMFER_MAX_EDGES} "
                       f"(RULES_OFF to silence){sharp}"), 0
    done = 0
    with captured() as notes:   # bevel's notes on halved and refused edges go into the rule's line
        for k, edges in enumerate(per_solid):
            if not edges:
                continue
            try:
                solids[k], n = finish.bevel(solids[k], edges, size, one_by_one_max=BED_CHAMFER_ONE_BY_ONE_MAX)
            except finish.OneByOneLimit:
                return shape, (f"bed chamfer skipped: OCCT refused {_count(edges, 'bed edge')} at once, over the "
                               f"one-by-one limit of {BED_CHAMFER_ONE_BY_ONE_MAX} (RULES_OFF to silence), "
                               f"geometry unchanged{sharp}"), 0
            except Exception:  # noqa: BLE001 - OCCT refused: this body stays as it was
                continue
            done += n
    if done == 0:
        return shape, f"bed chamfer skipped: OCCT refused, geometry unchanged{sharp}", 0
    out = solids[0] if len(solids) == 1 else Compound(solids)
    occt = "; ".join(n.message.split(": ", 1)[-1] for n in notes)
    occt = f" (OCCT: {occt})" if occt else ""
    edges = f"{done} of {_count(total, 'edge')}" if done < total else _count(total, "edge")
    return out, f"bed chamfer {size:g} mm on {edges}{occt}{sharp}", done


def _bed_edges(shape: Shape, solids: list[Solid], faces: list[Face], role: list[str],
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
            if role[other[0]] in KEEP_SHARP_ROLES:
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


def _teardrop(original: Shape, shape: Shape, faces: list[Face], role: list[str], fit: list[str | None],
              d: np.ndarray, p: Profile) -> tuple[Shape, list[str], int]:
    """Roof the horizontal holes of `original` (whose faces, roles and fits these are) in `shape`, the
    part as the rules before have left it; (the part, the report lines, how many holes got a roof)."""
    holes, thin, tight = _roofable_holes(original, faces, role, fit, d, p)
    out, lines, done = _cut_roofs(shape, holes, d)
    if tight:
        left = f", {_count(tight, 'press/slide hole')} left round"
        if lines and lines[0].startswith("teardrop on"):
            lines[0] += left
        else:
            lines.insert(0, f"teardrop: no horizontal hole to roof{left}")
    if thin:
        lines.append(f"teardrop skipped on {_count(thin, 'hole')}: less than min_wall_mm "
                     f"({p.min_wall_mm:g} mm) above the roof (at {_where(thin)})")
    return out, lines or ["teardrop: no horizontal hole to roof"], done


def _roofable_holes(shape: Shape, faces: list[Face], role: list[str], fit: list[str | None],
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
    full = [h for h in holes if h.span_deg >= FULL_HOLE_SPAN_DEG and not any(role[i] == "thread" for i in h.faces)]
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


def _cut_roofs(shape: Shape, holes: list[_Hole], d: np.ndarray) -> tuple[Shape, list[str], int]:
    """Cut the roofs, all at once, else hole by hole; the report lines (none without holes) and how
    many roofs went in."""
    if not holes:
        return shape, [], 0
    shape, done, refused = _apply_tools(shape, holes, [_roof(h, d) for h in holes], "cut")
    lines = [f"teardrop on {_count(done, 'hole')}"] if done else []
    if refused:
        lines.append(f"teardrop skipped on {_count(refused, 'hole')}: OCCT refused, geometry unchanged "
                     f"(at {_where(refused)})")
    return shape, lines, done


def _apply_tools(shape: Shape, items: list, tools: list[Solid], op: str) -> tuple[Shape, int, list]:
    """`op` ("cut" or "fuse") with all the tools at once, else tool by tool, each refused one left out:
    (the shape, how many tools went in, the items whose tool was refused). `items[k]` goes with `tools[k]`."""
    result = _boolean(shape, tools, op)
    if result is not None:
        return result, len(tools), []
    done, refused = 0, []
    for item, tool in zip(items, tools):
        result = _boolean(shape, [tool], op)
        if result is None:
            refused.append(item)
        else:
            shape, done = result, done + 1
    return shape, done, refused


def _boolean(shape: Shape, tools: list[Solid], op: str) -> Shape | None:
    """shape cut by or fused with the tools (`op`: "cut" or "fuse") when that is as many valid solids
    as before, else None."""
    try:
        result = getattr(shape, op)(*tools)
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


# --- sacrificial bridge ----------------------------------------------------------------------------

@dataclass
class _Step:
    """An upside-down step round a through hole: where the hole's axis meets it, up (against `down`),
    the hole's radius and how far the hole reaches up from the step."""

    point: np.ndarray
    up: np.ndarray
    radius: float
    reach: float

    def centre(self) -> np.ndarray:
        return self.point


def _sacrificial_bridge(base: Shape, shape: Shape, faces: list[Face], role: list[str],
                        bridges: Sequence[BridgeCandidate], d: np.ndarray, p: Profile) -> tuple[Shape, list[str], int]:
    """Close the through hole at each upside-down step of `base` (whose faces and roles these are) in
    `shape`, the part as the rules before have left it; (the part, the report lines, how many steps
    got a membrane)."""
    steps = _upside_down_steps(base, faces, role, bridges, d)
    if not steps:
        return shape, ["sacrificial bridge: no upside-down counterbore"], 0
    shape, done, refused = _apply_tools(shape, steps, [_membrane(s, p) for s in steps], "fuse")
    lines = [_bridge_line(done)] if done else []
    if refused:
        lines.append(f"sacrificial bridge skipped on {_count(refused, 'counterbore')}: OCCT refused, "
                     f"geometry unchanged (at {_where(refused)})")
    return shape, lines, done


def _bridge_line(n: int) -> str:
    return f"sacrificial bridge on {_count(n, 'counterbore')} (drill or push through after printing)"


def _upside_down_steps(shape: Shape, faces: list[Face], role: list[str], bridges: Sequence[BridgeCandidate],
                       d: np.ndarray) -> list[_Step]:
    """Where a candidate's step faces `down`: a concave cylinder of the candidate's through Ø (within
    roles.MATCH_TOL_MM), its axis along `down` (within STEP_DOWN_TOL_DEG), sharing an edge with a plane
    whose normal is `down` (within STEP_DOWN_TOL_DEG), which is no bed face and whose area is the
    candidate's step area (within STEP_AREA_TOL). Each step once, however many candidates match it."""
    if not bridges:
        return []
    index = {hash(face): i for i, face in enumerate(faces)}
    owners = _EdgeFaces()
    TopExp.MapShapesAndAncestors_s(shape.wrapped, TopAbs_EDGE, TopAbs_FACE, owners)
    square = math.cos(math.radians(STEP_DOWN_TOL_DEG))
    steps: list[_Step] = []
    for i, face in enumerate(faces):
        hole = _concave_cylinder(face)
        if hole is None:
            continue
        origin, axis, radius = hole
        sizes = [c for c in bridges if abs(c.through_d / 2 - radius) <= roles.MATCH_TOL_MM]
        if not sizes or abs(axis @ d) < square:
            continue
        for edge in face.edges():
            if not owners.Contains(edge.wrapped):
                continue
            for j in {index.get(hash(Face(g))) for g in owners.FindFromKey(edge.wrapped)} - {None, i}:
                floor = faces[j]
                if (role[j] == "bed" or BRepAdaptor_Surface(floor.wrapped).GetType() != GeomAbs_Plane
                        or roles._normal_at(floor, np.array(tuple(edge.position_at(0.5)))) @ d < square
                        or not any(math.isclose(floor.area, c.step_area, rel_tol=STEP_AREA_TOL) for c in sizes)):
                    continue
                up = -d
                point = origin + ((np.array(tuple(floor.center())) - origin) @ axis) * axis
                reach = max((np.array(tuple(v)) - point) @ up for v in face.vertices())
                if reach > AXIS_TOL_MM and not any(np.linalg.norm(s.point - point) <= AXIS_TOL_MM for s in steps):
                    steps.append(_Step(point, up, radius, reach))
    return steps


def _concave_cylinder(face: Face) -> tuple[np.ndarray, np.ndarray, float] | None:
    """(a point on the axis, the axis, the radius) when the face is a concave cylinder (a hole's wall)."""
    surface = BRepAdaptor_Surface(face.wrapped)
    if surface.GetType() != GeomAbs_Cylinder:
        return None
    cylinder = surface.Cylinder()
    origin = np.array(cylinder.Location().Coord())
    axis = np.array(cylinder.Axis().Direction().Coord())
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
    point = np.array(surface.Value((u0 + u1) / 2, (v0 + v1) / 2).Coord())
    radial = point - origin - ((point - origin) @ axis) * axis
    if np.array(tuple(face.normal_at(Vector(*point)))) @ radial >= 0:
        return None
    return origin, axis, cylinder.Radius()


def _membrane(step: _Step, p: Profile) -> Solid:
    """MEMBRANE_LAYERS layers across the hole from the step up (less where the hole is shorter), a
    little wider than the hole, so it never only touches its wall."""
    height = min(MEMBRANE_LAYERS * p.layer_mm, step.reach)
    plane = Plane(origin=tuple(step.point), z_dir=tuple(step.up))
    return Solid.make_cylinder(step.radius + ROOF_OVERLAP_MM, height, plane)


# --- overhang chamfer ------------------------------------------------------------------------------

@dataclass
class _Blend:
    """A fillet facing down: face `face` of the part, its radius, the chamfer's legs, its centre."""

    face: int
    radius: float
    size: float
    point: np.ndarray

    def centre(self) -> np.ndarray:
        return self.point


def _overhang_chamfer(shape: Shape, faces: list[Face], role: list[str], d: np.ndarray) -> tuple[Shape, list[str], int]:
    """(the part, the report lines, how many fillets became chamfers)."""
    blends, kept = _overhanging_blends(shape, faces, role, d)
    left = f", {kept} next to mating or thread faces left round" if kept else ""
    if not blends:
        return shape, [f"overhang chamfer: no fillet facing down{left}"], 0
    solids = [Solid(s.wrapped) for s in shape.solids()]
    owner = {hash(face): k for k, solid in enumerate(solids) for face in solid.faces()}
    done: list[_Blend] = []
    refused: list[_Blend] = []
    for k in range(len(solids)):
        mine = [b for b in blends if owner.get(hash(faces[b.face])) == k]
        if mine:
            solids[k], ok, bad = _replace_blends(solids[k], mine, faces)
            done += ok
            refused += bad
    refused += [b for b in blends if hash(faces[b.face]) not in owner]
    if not done:
        return shape, [f"overhang chamfer skipped on {_count(refused, 'fillet')}: OCCT refused, geometry unchanged "
                       f"(at {_where(refused)}){left}"], 0
    sizes = ", ".join(f"r {r:g} mm: chamfer {c:.2f} mm"
                      for r, c in sorted({(round(b.radius, 2), round(b.size, 2)) for b in done}))
    lines = [f"overhang chamfer on {_count(done, 'fillet')} ({sizes}){left}"]
    if refused:
        lines.append(f"overhang chamfer skipped on {_count(refused, 'fillet')}: OCCT refused, those fillets kept "
                     f"(at {_where(refused)})")
    return (solids[0] if len(solids) == 1 else Compound(solids)), lines, len(done)


def _overhanging_blends(shape: Shape, faces: list[Face], role: list[str],
                        d: np.ndarray) -> tuple[list[_Blend], int]:
    """The fillets to chamfer, and how many fillets facing down a mating or thread face keeps round."""
    owners = _EdgeFaces()
    TopExp.MapShapesAndAncestors_s(shape.wrapped, TopAbs_EDGE, TopAbs_FACE, owners)
    index = {hash(face): i for i, face in enumerate(faces)}
    steep = math.sin(math.radians(OVERHANG_ANGLE_DEG + ANGLE_TOL_DEG))
    blends, kept = [], 0
    for i, face in enumerate(faces):
        arc = _blend_arc(face)
        if arc is None or _lowest(face, d) <= steep:
            continue
        near = [index[h] for h in map(hash, _tangent_faces(face, owners)) if h in index]
        if len(near) < 2:
            continue     # no blend: a hole, a boss, a rounded end
        if any(role[j] in KEEP_SHARP_ROLES for j in (i, *near)):
            kept += 1
            continue
        radius, span, convex = arc
        blends.append(_Blend(i, radius, _chamfer_legs(radius, span, convex), np.array(tuple(face.center()))))
    return blends, kept


def _blend_arc(face: Face) -> tuple[float, float, bool] | None:
    """(radius, the arc's span in radians, convex) of a cylinder or a torus blend (a torus: its minor
    circle) whose arc spans under BLEND_MAX_SPAN_DEG; None for any other face."""
    surface = BRepAdaptor_Surface(face.wrapped)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
    u, v = (u0 + u1) / 2, (v0 + v1) / 2
    point = np.array(surface.Value(u, v).Coord())
    if surface.GetType() == GeomAbs_Cylinder:
        geom = surface.Cylinder()
        radius, span = geom.Radius(), u1 - u0
        base, axis = np.array(geom.Location().Coord()), np.array(geom.Axis().Direction().Coord())
        centre = base + ((point - base) @ axis) * axis                  # the axis, level with the point
    elif surface.GetType() == GeomAbs_Torus:
        geom = surface.Torus()
        radius, span = geom.MinorRadius(), v1 - v0
        base, axis = np.array(geom.Location().Coord()), np.array(geom.Axis().Direction().Coord())
        radial = point - base - ((point - base) @ axis) * axis
        centre = base + geom.MajorRadius() * radial / np.linalg.norm(radial)   # the tube's centre circle
    else:
        return None
    if math.degrees(span) >= BLEND_MAX_SPAN_DEG - ANGLE_TOL_DEG:
        return None
    convex = np.array(tuple(face.normal_at(Vector(*point)))) @ (point - centre) > 0
    return radius, span, bool(convex)


def _chamfer_legs(radius: float, span: float, convex: bool) -> float:
    """The legs of the chamfer that replaces a fillet of `radius` whose arc spans `span` radians.

    Concave: the radius. Convex: the chamfer tangent to the arc at its middle. At a right-angle edge
    (span 90 deg) that is radius * CONVEX_CHAMFER_FACTOR; at another angle the same tangent plane,
    r (1 - cos(span/2)) / (sin(span/2) cos(span/2)), so an obtuse edge's chamfer never cuts into the arc
    either."""
    if not convex:
        return radius
    if abs(math.degrees(span) - 90.0) <= ANGLE_TOL_DEG:
        return radius * CONVEX_CHAMFER_FACTOR
    half = span / 2
    return radius * (1 - math.cos(half)) / (math.sin(half) * math.cos(half))


def _lowest(face: Face, d: np.ndarray) -> float:
    """The largest share of `down` in the face's normal, over a BLEND_UV_SAMPLES grid of its parameters."""
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
    prop = BRepGProp_Face(face.wrapped)
    best = -1.0
    for u in np.linspace(u0, u1, BLEND_UV_SAMPLES):
        for v in np.linspace(v0, v1, BLEND_UV_SAMPLES):
            point, normal = gp_Pnt(), gp_Vec()
            prop.Normal(u, v, point, normal)
            n = np.array(normal.Coord())
            length = np.linalg.norm(n)
            if length > 0:
                best = max(best, float(n @ d / length))
    return best


def _tangent_faces(face: Face, owners) -> list[Face]:
    """The other faces that meet the face along an edge, tangent to it there (normals within
    TANGENT_TOL_DEG at the edge's middle), not on the face's own surface (a split blend's other part)."""
    tangent = math.cos(math.radians(TANGENT_TOL_DEG))
    out: list[Face] = []
    for edge in face.edges():
        if not owners.Contains(edge.wrapped):
            continue
        point = np.array(tuple(edge.position_at(0.5)))
        for g in owners.FindFromKey(edge.wrapped):
            if g.IsSame(face.wrapped) or any(g.IsSame(o.wrapped) for o in out):
                continue
            other = Face(g)
            if _same_surface(face, other):
                continue
            if roles._normal_at(face, point) @ roles._normal_at(other, point) >= tangent:
                out.append(other)
    return out


def _same_surface(a: Face, b: Face) -> bool:
    """Whether two cylinders or two tori lie on one surface (one blend split in parts)."""
    sa, sb = BRepAdaptor_Surface(a.wrapped), BRepAdaptor_Surface(b.wrapped)
    if sa.GetType() != sb.GetType() or sa.GetType() not in (GeomAbs_Cylinder, GeomAbs_Torus):
        return False
    ga, gb = (sa.Cylinder(), sb.Cylinder()) if sa.GetType() == GeomAbs_Cylinder else (sa.Torus(), sb.Torus())
    radii = ((ga.Radius(), gb.Radius()),) if sa.GetType() == GeomAbs_Cylinder else (
        (ga.MajorRadius(), gb.MajorRadius()), (ga.MinorRadius(), gb.MinorRadius()))
    if any(abs(x - y) > AXIS_TOL_MM for x, y in radii):
        return False
    axis = np.array(ga.Axis().Direction().Coord())
    if np.linalg.norm(np.cross(axis, gb.Axis().Direction().Coord())) > AXIS_TOL_MM:
        return False
    offset = np.array(gb.Location().Coord()) - np.array(ga.Location().Coord())
    if sa.GetType() == GeomAbs_Cylinder:
        offset = offset - (offset @ axis) * axis      # any point of the axis will do
    return np.linalg.norm(offset) <= AXIS_TOL_MM


def _replace_blends(solid: Solid, blends: list[_Blend], faces: list[Face]) -> tuple[Solid, list[_Blend], list[_Blend]]:
    """The solid with its blends chamfered: all at once, else one by one (at most
    DEFEATURE_ONE_BY_ONE_MAX of them); (solid, the blends done, the blends refused)."""
    whole = _chamfer_blends(solid, [faces[b.face] for b in blends], [b.radius for b in blends],
                            [b.size for b in blends])
    if whole is not None:
        return whole, blends, []
    done, refused = [], []
    for k, blend in enumerate(blends):
        if k >= DEFEATURE_ONE_BY_ONE_MAX:
            refused += blends[k:]
            break
        face = _find_face(solid, faces[blend.face])
        one = None if face is None else _chamfer_blends(solid, [face], [blend.radius], [blend.size])
        if one is None:
            refused.append(blend)
        else:
            solid = one
            done.append(blend)
    return solid, done, refused


def _chamfer_blends(body: Solid, blends: list[Face], radii: list[float], sizes: list[float]) -> Solid | None:
    """Remove the blend faces (of these radii) and chamfer each restored edge with legs `sizes`; None
    when OCCT refuses any step (the defeaturing, or a chamfer at less than its full size)."""
    try:
        owners = _EdgeFaces()
        TopExp.MapShapesAndAncestors_s(body.wrapped, TopAbs_EDGE, TopAbs_FACE, owners)
        joined = [_tangent_faces(face, owners) for face in blends]
        if any(len(near) < 2 for near in joined):
            return None
        made = _defeature(body, blends)
        if made is None:
            return None
        result, algo = made
        # a removed blend changes the volume by less than its area times its radius
        if abs(result.volume - body.volume) > sum(f.area * r for f, r in zip(blends, radii)):
            return None
        by_size: dict[float, list[Edge]] = {}
        for near, size in zip(joined, sizes):
            edges = _restored_edges(algo, near)
            if not edges:
                return None
            by_size.setdefault(size, []).extend(edges)
        out = result
        for size, edges in by_size.items():
            current = [finish._find_edge(out, e) for e in edges]
            if any(e is None for e in current):
                return None
            out, n = finish.bevel(out, current, size, strict=True)
            if n != len(current):
                return None
        return out
    except Exception:  # noqa: BLE001 - OCCT refused: the caller keeps the fillet
        return None


def _defeature(body: Solid, blends: list[Face]) -> tuple[Solid, BRepAlgoAPI_Defeaturing] | None:
    """The body without the blend faces (its neighbours extended to meet), and the algorithm for its
    history; None when OCCT refuses or the result is not one valid solid."""
    algo = BRepAlgoAPI_Defeaturing()
    algo.SetShape(body.wrapped)
    for face in blends:
        algo.AddFaceToRemove(face.wrapped)
    algo.SetRunParallel(False)
    algo.SetToFillHistory(True)
    algo.Build()
    if not algo.IsDone():
        return None
    solids = Shape.cast(algo.Shape()).solids()
    if len(solids) != 1 or not solids[0].is_valid:
        return None
    return Solid(solids[0].wrapped), algo


def _restored_edges(algo: BRepAlgoAPI_Defeaturing, near: list[Face]) -> list[Edge]:
    """The edges where the images of two of a removed blend's neighbours meet now."""
    def images(face: Face) -> list[Face]:
        if algo.IsDeleted(face.wrapped):
            return []
        modified = list(algo.Modified(face.wrapped))
        return [Shape.cast(m) for m in modified] if modified else [face]

    edges_of = [[e for img in images(face) for e in img.edges()] for face in near]
    out: list[Edge] = []
    for a in range(len(edges_of)):
        for b in range(a + 1, len(edges_of)):
            for e in edges_of[a]:
                if any(e.wrapped.IsSame(o.wrapped) for o in edges_of[b]) and not any(
                        e.wrapped.IsSame(o.wrapped) for o in out):
                    out.append(e)
    return out


def _find_face(body: Solid, face: Face) -> Face | None:
    """The body's face on the same surface kind, centre and area as `face` (after other blends went)."""
    kind = BRepAdaptor_Surface(face.wrapped).GetType()
    centre, area = face.center(), face.area
    for f in body.faces():
        if (BRepAdaptor_Surface(f.wrapped).GetType() == kind and (f.center() - centre).length <= AXIS_TOL_MM
                and abs(f.area - area) <= AXIS_TOL_MM):
            return f
    return None
