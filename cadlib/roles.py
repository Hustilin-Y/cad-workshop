"""Face roles: what each face of a finished part is for, so the slicer can treat it accordingly.

Roles: `bed` (lies on the build plate), `mating` (meets another part: a fit), `thread`, `cosmetic`
(seen, the default), `hidden` (no outside ray reaches it), `seam` (where the slicer should put seams).
A `mating` face carries a fit class: `press`, `slide` or `free`.

Three ways to name a role, collected while the model builds and drained afterwards (like the style log):

- Helpers mark their tools by signature: `mark_tool(tool, role, fit, source=...)` registers the
  surface kind (cylinder, cone, thread), radius and orientation of the tool's curved faces. A helper's
  tool is made at the origin and moved by the model, so a position would be stale; a signature is not.
  A hole tool's faces are cut into the part (concave in the result), `boss=True` keeps them convex.
  Planes are never matched by signature (a counterbore floor stays as the classifier finds it).
- The model overrides by position: `mark(faces_or_shape, role, fit)` with faces of the final part, or a
  solid whose boundary they lie on.
- A helper whose faces are planes marks by position too, once the model has placed its tool:
  `mark_at(faces, role, source=...)` ranks as a helper mark (`cadlib.seams` does this). `forget(mark)`
  takes a mark back that has not been drained yet.

`classify` then gives every face of the final shape one role: an override beats a helper mark, a helper
mark beats the automatic rules (bed, then hidden, the rest cosmetic), a later override beats an earlier one.
The strips between a thread's turns (round faces a thread helper cannot mark) take its `thread` role.
Face i of the result is the shape's i-th face as `facemesh.tessellate` walks them (`fm.face == i`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

import numpy as np
from build123d import Face, Shape
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp_Face
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane
from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
from OCP.gp import gp_Pnt, gp_Vec

from .facemesh import FaceMesh

ROLES = ("bed", "mating", "thread", "cosmetic", "hidden", "seam")
FITS = ("press", "slide", "free")  # strictest first: of two marks with one signature, the stricter fit wins

MATCH_TOL_MM = 1e-3        # a signature's radius, or an override's distance, matches within this
HIDDEN_RAYS = 32           # rays over the outward hemisphere from each sample point
HIDDEN_SAMPLES = 3         # sample points per face (its largest triangles)
HIDDEN_BLOCKED = 0.9       # a face is hidden when every sample has at least this share of its rays blocked
BED_TOL_MM = 0.05          # a bed face lies this close to the part's extreme along `down`
ROLE_MAX_TRIANGLES = 300_000  # a mesh part over this gets no role map (the server's memory)
# A part with more faces (or mesh regions) than this gets no role map: the classifier's time and the
# sidecar grow with the faces, not the triangles (32 rays from up to 3 points per face: 1-5 ms a face
# on the PC, 53 450 regions of a faceted mesh took 69 s). The largest today: 1 357 regions
# (example-topology), 616 faces (calibration); at the cap, about 5-20 s on the PC. Ruling P35.
ROLE_MAX_FACES = 4_000

BED_ANGLE_DEG = 1.0        # a bed face's normal is this close to `down`
OVERRIDE_ANGLE_DEG = 5.0   # an overridden face's normal is this close to the marked face's
RAY_OFFSET_MM = 0.01       # hidden-face rays start this far off the face, along its normal
THREAD_UV_SAMPLES = 9      # a thread tool's helical faces are sampled on this grid for their radial span
RAY_PAIR_BATCH = 250_000   # ray-triangle pairs tested at once by the hidden-face rays: ~75 MB of temporaries
RAY_PROBE_RAYS = 64        # the first block of rays per segment round, before the candidates per ray are known
HIDDEN_SAMPLE_BATCH = 2_048   # hidden-face sample points sent to the ray caster at once (x HIDDEN_RAYS rays)
THREAD_SECTORS = 8         # a thread face winds round an axis when its points fall in
THREAD_SECTORS_MIN = 6     # at least this many of this many sectors round it


@dataclass(frozen=True)
class Signature:
    """What a helper's face looks like wherever the model moves it.

    kind: "cylinder", "cone", "plane" or "thread". radius: a cylinder's radius, a cone's reference
    radius (the one its surface was made with), a thread's major radius. concave: a hole (True) or a
    boss (False). minor_radius: a thread's minor radius (its helical faces lie between the two).
    """

    kind: str
    radius: float | None
    concave: bool | None
    minor_radius: float | None = None


@dataclass(frozen=True)
class Mark:
    """A role named for faces: by `signature` (a helper) or by `faces` (a model override, or a helper's
    positional mark when `helper`). `hint` is added to the note when a positional mark matches no face."""

    role: str
    fit: str | None
    signature: Signature | None
    faces: tuple | None
    source: str
    helper: bool = False
    hint: str | None = None


@dataclass(frozen=True)
class FaceRole:
    """reason: "override", "helper:<source>", "auto:bed", "auto:hidden" or "auto:cosmetic"."""

    role: str
    fit: str | None
    area_mm2: float
    reason: str


@dataclass(frozen=True)
class RoleMap:
    """faces[i] is the role of face (or mesh region) i, as `fm.face` numbers them."""

    faces: tuple[FaceRole, ...]
    notes: tuple[str, ...]

    def areas(self) -> dict[str, float]:
        """Area per role in mm², only the roles some face has, in ROLES order."""
        totals: dict[str, float] = {}
        for face in self.faces:
            totals[face.role] = totals.get(face.role, 0.0) + face.area_mm2
        return {role: totals[role] for role in ROLES if role in totals}


_marks: list[Mark] = []


def _check(role: str, fit: str | None) -> None:
    if role not in ROLES:
        raise ValueError(f"unknown face role {role!r}: one of {', '.join(ROLES)}")
    if fit is not None and fit not in FITS:
        raise ValueError(f"unknown fit {fit!r}: one of {', '.join(FITS)}")


def mark_tool(tool: Shape, role: str, fit: str | None = None, *, source: str, boss: bool = False,
              helical_only: bool = False) -> Shape:
    """Register the signatures of the tool's curved faces under `role` and return `tool` unchanged.

    A hole tool (the default) is cut from the part, so its faces end up concave; `boss=True` for a tool
    that is added (a pin, a threaded rod). With `role="thread"` the tool's helical faces register one
    `thread` signature: their radial span about the Z axis (the thread helpers build along Z at the origin).
    `helical_only=True` (with `role="thread"`) registers that signature alone, not the tool's cylinders
    and cones: a threaded tube's outer wall is no thread and would match any plain hole of its radius.
    """
    _check(role, fit)
    if helical_only and role != "thread":
        raise ValueError(f"helical_only marks a thread's helical faces: role {role!r} is not thread")
    concave = not boss
    found: list[Signature] = []
    spans: list[float] = []
    for face in tool.faces():
        surface = BRepAdaptor_Surface(face.wrapped)
        kind = surface.GetType()
        if kind in (GeomAbs_Cylinder, GeomAbs_Cone) and helical_only:
            continue
        if kind == GeomAbs_Cylinder:
            found.append(Signature("cylinder", surface.Cylinder().Radius(), concave))
        elif kind == GeomAbs_Cone:
            found.append(Signature("cone", surface.Cone().RefRadius(), concave))
        elif kind != GeomAbs_Plane and role == "thread":
            spans.extend(_radial_samples(face))
    if spans:
        found.append(Signature("thread", max(spans), concave, minor_radius=min(spans)))
    for signature in found:
        if not any(_same(signature, known) for known in _registered(source, role, fit)):
            _marks.append(Mark(role, fit, signature, None, source))
    return tool


def _registered(source: str, role: str, fit: str | None) -> list[Signature]:
    return [m.signature for m in _marks if m.signature is not None and (m.source, m.role, m.fit) == (source, role, fit)]


def _radial_samples(face: Face) -> list[float]:
    """Distances from the Z axis of a grid of points over the face's parameter box."""
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
    surface = BRep_Tool.Surface_s(face.wrapped)
    out = []
    for u in np.linspace(u0, u1, THREAD_UV_SAMPLES):
        for v in np.linspace(v0, v1, THREAD_UV_SAMPLES):
            point = surface.Value(u, v)
            out.append(math.hypot(point.X(), point.Y()))
    return out


def mark(faces_or_shape, role: str, fit: str | None = None) -> None:
    """Give faces of the final part a role (an override): a face, faces, or a shape whose faces count.

    A final face takes it when a point inside it lies on a marked face (within MATCH_TOL_MM) with the
    normals within OVERRIDE_ANGLE_DEG. A later override beats an earlier one.
    """
    _check(role, fit)
    faces = tuple(_faces_of(faces_or_shape))
    if not faces:
        raise ValueError("mark() needs at least one face")
    _marks.append(Mark(role, fit, None, faces, "model"))


def mark_at(faces_or_shape, role: str, fit: str | None = None, *, source: str, hint: str | None = None) -> Mark:
    """A helper's mark by position: faces where the model has put them, matched as `mark` matches.

    It ranks as a helper mark: an override beats it, and it takes only faces no override took. The
    returned mark can be taken back with `forget`. `hint` ends the note when it matches no face.
    """
    _check(role, fit)
    faces = tuple(_faces_of(faces_or_shape))
    if not faces:
        raise ValueError("mark_at() needs at least one face")
    placed = Mark(role, fit, None, faces, source, helper=True, hint=hint)
    _marks.append(placed)
    return placed


def forget(placed: Mark) -> bool:
    """Take back a mark `mark_at` returned, if it is still registered (not drained): whether it was."""
    for k, m in enumerate(_marks):
        if m is placed:
            del _marks[k]
            return True
    return False


def _faces_of(item) -> Iterable[Face]:
    if isinstance(item, Face):
        yield item
    elif isinstance(item, Shape):
        yield from item.faces()
    else:
        for each in item:
            yield from _faces_of(each)


def drain() -> list[Mark]:
    """Returns the marks registered so far and clears the registry."""
    marks = list(_marks)
    _marks.clear()
    return marks


def restore(marks: Iterable[Mark]) -> None:
    """Register marks drained earlier again: a body made before its build clears the registry (a
    coupon) takes its marks into that build."""
    _marks.extend(marks)


def over_cap(triangles: int, faces: int | None = None, what: str = "faces") -> str | None:
    """Why a part gets no roles: its triangles over ROLE_MAX_TRIANGLES, or its faces (`what`: "regions"
    for a mesh part's) over ROLE_MAX_FACES; None when it is within both."""
    if triangles > ROLE_MAX_TRIANGLES:
        return f"{triangles} triangles, over the cap of {ROLE_MAX_TRIANGLES}"
    if faces is not None and faces > ROLE_MAX_FACES:
        return f"{faces} {what}, over the cap of {ROLE_MAX_FACES}"
    return None


def face_count(fm: FaceMesh) -> int:
    """The faces (or mesh regions) `fm` numbers."""
    return int(fm.face.max()) + 1 if len(fm.face) else 0


def classify(shape: Shape | None, fm: FaceMesh, marks: list[Mark], down: tuple[float, float, float],
             *, find_hidden: bool = True) -> RoleMap:
    """One role per face of `shape` (or per region of a mesh part, `shape` None), the part lying on `down`.

    A mesh part takes only overrides (by position, on its regions) and the automatic rules.
    `find_hidden=False` skips the hidden-face rays (the costly part): the faces they would find stay
    `cosmetic`, for a caller that needs only the marked roles and the bed (the geometry rules).
    """
    d = np.asarray(down, dtype=float)
    d = d / np.linalg.norm(d)
    faces = list(shape.faces()) if shape is not None else None
    n = max(len(faces) if faces is not None else 0, int(fm.face.max()) + 1 if len(fm.face) else 0)
    tri_area = fm.mesh.area_faces
    area = np.bincount(fm.face, weights=tri_area, minlength=n)
    groups = _Groups(fm.face, tri_area, n)

    role: list[str | None] = [None] * n
    fit: list[str | None] = [None] * n
    reason: list[str | None] = [None] * n
    notes: list[str] = []

    overrides = [m for m in marks if m.faces is not None and not m.helper]
    placed = [m for m in marks if m.faces is not None and m.helper]
    probes = [_probe(i, faces, fm, groups) for i in range(n)] if overrides or placed else []
    for m in overrides + placed:
        hits = _position_hits(m.faces, probes)
        if not hits:
            notes.append(f"{m.role} mark from {m.source} matched no face" + (f": {m.hint}" if m.hint else ""))
        for i in hits:
            if not m.helper:
                role[i], fit[i], reason[i] = m.role, m.fit, "override"
            elif role[i] is None:
                role[i], fit[i], reason[i] = m.role, m.fit, f"helper:{m.source}"

    helpers = [m for m in marks if m.signature is not None]
    if helpers and faces is None:
        notes.append("helper marks ignored: a mesh part has no B-rep faces to match")
    elif helpers:
        _apply_helpers(helpers, faces, fm, groups, role, fit, reason, notes)
    if faces is not None:
        _tag_thread_strips(faces, fm, groups, role, fit, reason)

    free = np.array([r is None for r in role], dtype=bool)
    bed = bed_faces(fm, d, n) & free
    for i in np.flatnonzero(bed):
        role[i], reason[i] = "bed", "auto:bed"
    free &= ~bed
    hidden = _hidden_faces(fm, groups, free & (area > 0)) if find_hidden else np.zeros(n, dtype=bool)
    for i in range(n):
        if role[i] is None:
            role[i], reason[i] = ("hidden", "auto:hidden") if hidden[i] else ("cosmetic", "auto:cosmetic")

    return RoleMap(tuple(FaceRole(role[i], fit[i], float(area[i]), reason[i]) for i in range(n)), tuple(notes))


class _Groups:
    """The triangles of each face, largest first."""

    def __init__(self, face: np.ndarray, tri_area: np.ndarray, n: int):
        self.order = np.lexsort((-tri_area, face))
        self.start = np.searchsorted(face[self.order], np.arange(n + 1))

    def of(self, i: int) -> np.ndarray:
        return self.order[self.start[i]:self.start[i + 1]]


# --- marks by position ---------------------------------------------------------------------------

def _position_hits(marked: tuple, probes: list) -> list[int]:
    """The faces whose probe point lies on one of the marked faces, the normals agreeing."""
    cos_max = math.cos(math.radians(OVERRIDE_ANGLE_DEG))
    boxes = [_grown_box(f) for f in marked]
    hits = []
    for i, probe in enumerate(probes):
        if probe is None:
            continue
        point, normal = probe
        for face, (lo, hi) in zip(marked, boxes):
            if not ((point >= lo).all() and (point <= hi).all()):
                continue
            on = _nearest_on(face, point)
            if on is not None and _normal_at(face, on) @ normal >= cos_max:
                hits.append(i)
                break
    return hits


def _grown_box(face: Face) -> tuple[np.ndarray, np.ndarray]:
    box = face.bounding_box()
    return np.array(tuple(box.min)) - MATCH_TOL_MM, np.array(tuple(box.max)) + MATCH_TOL_MM


def _probe(i: int, faces: list[Face] | None, fm: FaceMesh, groups: _Groups) -> tuple[np.ndarray, np.ndarray] | None:
    """A point inside face i and the face's outward normal there: its largest triangle's centre,
    put back on the B-rep surface (a mesh region keeps the triangle's own point and normal)."""
    tris = groups.of(i)
    if len(tris) == 0:
        return None
    t = tris[0]
    centre = fm.mesh.triangles_center[t]
    if faces is None or i >= len(faces):
        return centre, fm.mesh.face_normals[t]
    face = faces[i]
    uv = _uv_of(face, centre)
    if uv is None:
        return centre, fm.mesh.face_normals[t]
    point, normal = gp_Pnt(), gp_Vec()
    BRepGProp_Face(face.wrapped).Normal(*uv, point, normal)
    return np.array(point.Coord()), _unit(np.array(normal.Coord()))


def _uv_of(face: Face, point: np.ndarray) -> tuple[float, float] | None:
    """The surface parameters of the point's projection on the face's surface (None when it has none)."""
    projector = GeomAPI_ProjectPointOnSurf(gp_Pnt(*map(float, point)), BRep_Tool.Surface_s(face.wrapped))
    return projector.LowerDistanceParameters() if projector.NbPoints() > 0 else None


def _nearest_on(face: Face, point: np.ndarray) -> np.ndarray | None:
    """The nearest point of the (trimmed) face, when it lies within MATCH_TOL_MM of `point`."""
    vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, point))).Vertex()
    dist = BRepExtrema_DistShapeShape(vertex, face.wrapped)
    if not dist.IsDone() or dist.Value() > MATCH_TOL_MM:
        return None
    return np.array(dist.PointOnShape2(1).Coord())


def _normal_at(face: Face, point: np.ndarray) -> np.ndarray:
    """The face's outward normal at a point on it (zero when the point does not project)."""
    uv = _uv_of(face, point)
    if uv is None:
        return np.zeros(3)
    p, normal = gp_Pnt(), gp_Vec()
    BRepGProp_Face(face.wrapped).Normal(*uv, p, normal)
    return _unit(np.array(normal.Coord()))


def _unit(v: np.ndarray) -> np.ndarray:
    length = np.linalg.norm(v)
    return v / length if length > 0 else v


# --- helper marks ------------------------------------------------------------------------------

def _same(a: Signature, b: Signature) -> bool:
    def close(x: float | None, y: float | None) -> bool:
        return (x is None) == (y is None) and (x is None or abs(x - y) <= MATCH_TOL_MM)

    return (a.kind == b.kind and a.concave == b.concave
            and close(a.radius, b.radius) and close(a.minor_radius, b.minor_radius))


@dataclass
class _Rule:
    """The marks that share one signature, resolved: the first one's role, the strictest fit among
    the marks with that role."""

    signature: Signature
    marks: list[Mark]
    matched: bool = False

    @property
    def role(self) -> str:
        return self.marks[0].role

    @property
    def fit(self) -> str | None:
        fits = [m.fit for m in self.marks if m.role == self.role and m.fit is not None]
        return min(fits, key=FITS.index) if fits else None

    @property
    def source(self) -> str:
        """The mark whose fit was taken (the first mark when none has a fit)."""
        return next(m.source for m in self.marks if m.role == self.role and m.fit == self.fit)

    def notes(self) -> list[str]:
        out = []
        what = _describe(self.signature)
        fits = {m.fit for m in self.marks if m.role == self.role}
        if len(fits) > 1:
            fits_by = ", ".join(f"{m.fit} ({m.source})" for m in self.marks if m.role == self.role)
            out.append(f"{what}: marked {fits_by}, the stricter fit {self.fit} taken")
        for m in self.marks:
            if m.role != self.role:
                out.append(f"{what}: {m.role} mark from {m.source} lost to {self.role} from {self.marks[0].source}")
        return out


def _describe(s: Signature) -> str:
    side = "hole" if s.concave else "boss"
    if s.kind == "thread":
        return f"thread {side} r{s.minor_radius:.3f}-{s.radius:.3f}"
    return f"{s.kind} {side} r{s.radius:.3f}"


def _rules(helpers: list[Mark]) -> list[_Rule]:
    rules: list[_Rule] = []
    for m in helpers:
        rule = next((r for r in rules if _same(r.signature, m.signature)), None)
        if rule is None:
            rules.append(_Rule(m.signature, [m]))
        else:
            rule.marks.append(m)
    return rules


def _apply_helpers(helpers, faces, fm, groups, role, fit, reason, notes) -> None:
    rules = _rules(helpers)
    threads = [r for r in rules if r.signature.kind == "thread"]
    axes: list[tuple[np.ndarray, np.ndarray, float]] = []   # every cylinder of the part: (origin, direction, radius)
    curved: list[int] = []
    for i, face in enumerate(faces):
        surface = BRepAdaptor_Surface(face.wrapped)
        kind = surface.GetType()
        if kind == GeomAbs_Cylinder:
            geom, name = surface.Cylinder(), "cylinder"
            radius = geom.Radius()
        elif kind == GeomAbs_Cone:
            geom, name = surface.Cone(), "cone"
            radius = geom.RefRadius()
        else:
            if kind != GeomAbs_Plane:
                curved.append(i)
            continue
        origin, direction = np.array(geom.Location().Coord()), np.array(geom.Axis().Direction().Coord())
        if name == "cylinder":
            axes.append((origin, direction, radius))
        if role[i] is not None:
            continue
        concave = _concave(fm, groups.of(i), origin, direction)
        if concave is None:
            continue
        rule = next((r for r in rules if r.signature.kind == name and r.signature.concave == concave
                     and abs(r.signature.radius - radius) <= MATCH_TOL_MM), None)
        if rule is not None:
            _assign(rule, i, role, fit, reason)

    for i in curved if threads else ():
        if role[i] is None:
            rule = _thread_rule(i, threads, axes, fm, groups)
            if rule is not None:
                _assign(rule, i, role, fit, reason)

    for rule in rules:
        if rule.matched:
            notes.extend(rule.notes())


def _assign(rule: _Rule, i: int, role, fit, reason) -> None:
    role[i], fit[i], reason[i] = rule.role, rule.fit, f"helper:{rule.source}"
    rule.matched = True


def _radial(points: np.ndarray, origin: np.ndarray, direction: np.ndarray) -> np.ndarray:
    """Vectors from the axis to the points, square to it."""
    rel = points - origin
    return rel - np.outer(rel @ direction, direction)


def _concave(fm: FaceMesh, tris: np.ndarray, origin: np.ndarray, direction: np.ndarray) -> bool | None:
    """Whether the face's outward normal points towards the axis (a hole), area-weighted over its triangles."""
    if len(tris) == 0:
        return None
    radial = _radial(fm.mesh.triangles_center[tris], origin, direction)
    length = np.linalg.norm(radial, axis=1)
    ok = length > 0
    if not ok.any():
        return None
    outward = np.einsum("ij,ij->i", fm.mesh.face_normals[tris][ok], radial[ok] / length[ok, None])
    return float(np.dot(fm.mesh.area_faces[tris][ok], outward)) < 0


def _thread_rule(i: int, threads: list[_Rule], axes, fm: FaceMesh, groups: _Groups) -> _Rule | None:
    """A helical face of a thread: all its points between the thread's minor and major radius about
    the axis of a cylinder of the part at one of those radii (the core between the turns, or the bore)."""
    tris = groups.of(i)
    if len(tris) == 0:
        return None
    points = fm.mesh.vertices[np.unique(fm.mesh.faces[tris])]
    for rule in threads:
        lo, hi = rule.signature.minor_radius - MATCH_TOL_MM, rule.signature.radius + MATCH_TOL_MM
        for origin, direction, radius in axes:
            if not lo <= radius <= hi:
                continue
            r = np.linalg.norm(_radial(points, origin, direction), axis=1)
            if r.min() >= lo and r.max() <= hi and _concave(fm, tris, origin, direction) == rule.signature.concave:
                return rule
    return None


def _tag_thread_strips(faces: list[Face], fm: FaceMesh, groups: _Groups, role, fit, reason) -> None:
    """Give the strips between a thread's turns the role, fit and reason of the thread face they lie in.

    A thread helper marks only its helical faces: the strips between the turns (the root, the crest) are
    plain cylinders or cones it cannot mark by signature, as a threaded tube's wall would match any hole
    of its radius. A strip: a round face no mark took, a `thread` face winding round its axis (points in
    at least THREAD_SECTORS_MIN of THREAD_SECTORS sectors round it) over the same stretch, the strip's
    radii between the thread face's. The geometry rules read the role, so they keep strips as they are.
    """
    threads = [j for j, r in enumerate(role) if r == "thread"]
    if not threads:
        return
    for i, face in enumerate(faces):
        if role[i] is None:
            j = _strip_of(face, groups.of(i), threads, fm, groups)
            if j is not None:
                role[i], fit[i], reason[i] = "thread", fit[j], reason[j]


def _strip_of(face: Face, tris: np.ndarray, threads: list[int], fm: FaceMesh, groups: _Groups) -> int | None:
    """The thread face (of `threads`) the round face (its triangles `tris`) lies between the turns of."""
    surface = BRepAdaptor_Surface(face.wrapped)
    kind = surface.GetType()
    if kind not in (GeomAbs_Cylinder, GeomAbs_Cone) or len(tris) == 0:
        return None
    geom = surface.Cylinder() if kind == GeomAbs_Cylinder else surface.Cone()
    base, axis = np.array(geom.Location().Coord()), np.array(geom.Axis().Direction().Coord())
    side = np.cross(axis, [1.0, 0, 0] if abs(axis[0]) < 0.9 else [0, 1.0, 0])
    side /= np.linalg.norm(side)

    def about(t: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(radius, position along the axis, angle round it) of the mesh points of triangles `t`."""
        rel = fm.mesh.vertices[np.unique(fm.mesh.faces[t])] - base
        along = rel @ axis
        radial = rel - np.outer(along, axis)
        angle = np.arctan2(radial @ np.cross(axis, side), radial @ side)
        return np.linalg.norm(radial, axis=1), along, angle

    r, along, _ = about(tris)
    for j in threads:
        t = groups.of(j)
        if len(t) == 0:
            continue
        tr, talong, tangle = about(t)
        sectors = np.unique(np.floor((tangle + np.pi) / (2 * np.pi) * THREAD_SECTORS).astype(int) % THREAD_SECTORS)
        if (len(sectors) >= THREAD_SECTORS_MIN
                and tr.min() - MATCH_TOL_MM <= r.min() and r.max() <= tr.max() + MATCH_TOL_MM
                and talong.min() - MATCH_TOL_MM <= along.max() and along.min() <= talong.max() + MATCH_TOL_MM):
            return j
    return None


# --- automatic rules -----------------------------------------------------------------------------

def bed_faces(fm: FaceMesh, d: np.ndarray, n: int) -> np.ndarray:
    """Faces flat on `down` (every triangle's normal within BED_ANGLE_DEG) and all within BED_TOL_MM of
    the part's extreme along it: one bool per face of `n`. `d` is a unit vector. The classifier's bed
    test, which `orient` repeats for each side it tries."""
    along = fm.mesh.vertices @ d
    lowest = along[fm.mesh.faces].min(axis=1)
    flat = (fm.mesh.face_normals @ d >= math.cos(math.radians(BED_ANGLE_DEG))) | (fm.mesh.area_faces <= 0)
    ok = flat & (lowest >= along.max() - BED_TOL_MM)
    bad = np.bincount(fm.face, weights=~ok, minlength=n)
    tris = np.bincount(fm.face, minlength=n)
    return (bad == 0) & (tris > 0)


def _hemisphere() -> np.ndarray:
    """HIDDEN_RAYS directions spread evenly over the +Z hemisphere (a Fibonacci spiral, equal areas)."""
    k = np.arange(HIDDEN_RAYS)
    z = 1 - (k + 0.5) / HIDDEN_RAYS
    phi = k * math.pi * (3 - math.sqrt(5))
    s = np.sqrt(1 - z**2)
    return np.column_stack((s * np.cos(phi), s * np.sin(phi), z))


def _hidden_faces(fm: FaceMesh, groups: _Groups, candidates: np.ndarray) -> np.ndarray:
    """Faces whose every sample point (up to HIDDEN_SAMPLES largest triangles) has at least
    HIDDEN_BLOCKED of its HIDDEN_RAYS rays blocked by the part itself.

    The samples go rank by rank, so a face drops out at its first open sample (most faces at the first),
    and HIDDEN_SAMPLE_BATCH at a time, so the rays' arrays stay bounded however many faces there are.
    """
    hidden = candidates & (np.bincount(fm.face, minlength=len(candidates)) > 0)
    local = _hemisphere()
    for rank in range(HIDDEN_SAMPLES):
        faces = [i for i in np.flatnonzero(hidden) if len(groups.of(i)) > rank]
        samples = np.array([groups.of(i)[rank] for i in faces], dtype=np.int64)
        samples = samples[fm.mesh.area_faces[samples] > 0]
        if len(samples) == 0:
            break
        for start in range(0, len(samples), HIDDEN_SAMPLE_BATCH):
            batch = samples[start:start + HIDDEN_SAMPLE_BATCH]
            open_ = _open_samples(fm.mesh, batch, local)
            hidden[fm.face[batch[open_]]] = False
    return hidden


def _open_samples(mesh, samples: np.ndarray, local: np.ndarray) -> np.ndarray:
    """Whether each sample triangle's centre sees out: under HIDDEN_BLOCKED of its rays (the hemisphere
    `local` turned to its normal) blocked by the mesh."""
    normal = mesh.face_normals[samples]
    origin = mesh.triangles_center[samples] + RAY_OFFSET_MM * normal
    # an orthonormal frame per sample, the hemisphere's Z along the normal
    helper = np.where(np.abs(normal[:, :1]) < 0.9, [[1.0, 0, 0]], [[0, 1.0, 0]])
    t1 = np.cross(normal, helper)
    t1 /= np.linalg.norm(t1, axis=1)[:, None]
    t2 = np.cross(normal, t1)
    dirs = local[None, :, :1] * t1[:, None] + local[None, :, 1:2] * t2[:, None] + local[None, :, 2:] * normal[:, None]
    hit = _blocked(mesh, np.repeat(origin, HIDDEN_RAYS, axis=0), dirs.reshape(-1, 3))
    return hit.reshape(-1, HIDDEN_RAYS).mean(axis=1) < HIDDEN_BLOCKED


def _blocked(mesh, origins: np.ndarray, dirs: np.ndarray) -> np.ndarray:
    """Whether each ray hits the mesh.

    `mesh.ray.intersects_any` bounds each whole ray by the mesh's box along its main axis only, so a
    ray along a wide plate tests most of its triangles; here each ray walks out in segments that double
    in length, the triangles near each segment come from the mesh's r-tree, and a ray stops at its
    first hit or where it leaves the mesh's box.

    Memory stays bounded: the rays go to the r-tree in blocks sized from the candidates per ray seen so
    far (at most doubling), and the pairs are tested RAY_PAIR_BATCH at a time. The first block of each
    round, before any count is known, is RAY_PROBE_RAYS rays, fewer on a big mesh: no more rays than
    RAY_PAIR_BATCH pairs would hold if each ray met every triangle (at least one ray).
    """
    lo, hi = mesh.bounds
    with np.errstate(divide="ignore", invalid="ignore"):
        inv = 1.0 / dirs
        far = np.nanmin(np.maximum((lo - origins) * inv, (hi - origins) * inv), axis=1)   # where it leaves the box
    tree = mesh.triangles_tree
    triangles = mesh.triangles
    probe = max(min(RAY_PROBE_RAYS, RAY_PAIR_BATCH // max(len(triangles), 1)), 1)
    hit = np.zeros(len(origins), dtype=bool)
    active = np.flatnonzero(far > 0)
    t0, step = 0.0, max(float(np.linalg.norm(hi - lo)) / 64, RAY_OFFSET_MM)
    while len(active):
        t1 = t0 + step
        start, size = 0, probe
        while start < len(active):
            block = active[start:start + size]
            start += len(block)
            a = origins[block] + dirs[block] * t0
            b = origins[block] + dirs[block] * np.minimum(t1, far[block])[:, None]
            ids, counts = tree.intersection_v(np.minimum(a, b) - RAY_OFFSET_MM, np.maximum(a, b) + RAY_OFFSET_MM)
            _test_pairs(hit, block, counts.astype(np.int64), ids, origins, dirs, triangles)
            per_ray = max(len(ids) / len(block), 1.0)
            size = int(min(2 * size, max(RAY_PAIR_BATCH / per_ray, 1)))
        active = active[~hit[active] & (far[active] > t1)]
        t0, step = t1, 2 * step
    return hit


def _test_pairs(hit: np.ndarray, block: np.ndarray, counts: np.ndarray, ids: np.ndarray,
                origins: np.ndarray, dirs: np.ndarray, triangles: np.ndarray) -> None:
    """Mark the rays of `block` that hit one of their candidates (`counts[k]` ids each, in order),
    RAY_PAIR_BATCH pairs at a time (a single ray with more candidates goes alone)."""
    ends = np.cumsum(counts)
    i = 0
    while i < len(block):
        first = ends[i - 1] if i else 0
        j = max(int(np.searchsorted(ends, first + RAY_PAIR_BATCH, side="right")), i + 1)
        rays = np.repeat(block[i:j], counts[i:j])
        ok = _ray_hits(origins[rays], dirs[rays], triangles[ids[first:ends[j - 1]]])
        hit[rays[ok]] = True
        i = j


def _ray_hits(origin: np.ndarray, direction: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Möller-Trumbore, pair by pair: whether ray k hits triangle k ahead of its origin."""
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    p = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, p)
    ok = np.abs(det) > 1e-12
    inv = np.divide(1.0, det, out=np.zeros_like(det), where=ok)
    s = origin - tri[:, 0]
    u = np.einsum("ij,ij->i", s, p) * inv
    q = np.cross(s, e1)
    v = np.einsum("ij,ij->i", direction, q) * inv
    t = np.einsum("ij,ij->i", e2, q) * inv
    return ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0)
