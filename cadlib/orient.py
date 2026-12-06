"""Print orientation finder: which side of a part should go on the bed.

Candidates are the six axis directions and the largest flat facets of the convex hull (a part
lies stably only on a hull facet). Each candidate is turned onto the bed and scored with the same
support checks the build report uses: islands, bodies above the bed, a narrow base, overhangs.
The score is a ranking aid, not a verdict: the user still chooses in the slicer.

With the part's face roles (`cadlib.roles`) the score also keeps faces the model marked `cosmetic` off
the bed and prefers sides where the seam zone (`seam` faces, and `hidden` ones the seam can sit on too)
reaches up the whole height; with a load direction (the model's `LOAD_DIR`) it prefers layers along the
load. The role terms count only what the model asked for: a cosmetic override (the classifier makes
almost every face cosmetic by itself, which would only favour small footprints) and a part with at least
one seam face. A part without such marks, and without a load direction, scores exactly as without roles.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import trimesh
from build123d import Shape

from .checks import (
    AXIS_NAMES,
    MIN_BASE_AREA_MM2,
    MIN_BASE_SHARE,
    OVERHANG_WARN_SHARE,
    TALL_FACTOR,
    base_area,
    find_islands,
    floating_bodies,
    footprint_area,
    orient_for_print,
    overhang_fraction,
)
from .config import Profile
from .facemesh import FaceMesh
from .roles import ROLE_MAX_TRIANGLES, Mark, bed_faces, classify

HULL_FACETS = 12          # largest hull facets tried besides the six axes
SAME_DIRECTION_DEG = 2.0  # candidates closer than this are one candidate

# Score weights: lower total is better. An island or a floating body almost always means supports,
# so they outweigh everything else; a narrow base risks the print tearing off; overhang share and
# height break ties (less support material, fewer layers).
PENALTY_ISLAND = 40.0
PENALTY_FLOATING = 40.0
PENALTY_NARROW_BASE = 30.0
PENALTY_PER_OVERHANG_PERCENT = 1.0
PENALTY_HEIGHT = 5.0      # × height / largest extent
PENALTY_BASE_SHARE = 10.0  # × (1 − base share)
PENALTY_COSMETIC_BED = 30.0  # × share of the cosmetic-marked area on the bed
PENALTY_NO_SEAM_ZONE = 10.0  # × share of the height no seam or hidden face reaches (a part with seam faces)
PENALTY_LOAD = 20.0       # × |cos| between LOAD_DIR and down: 1 pulls the layers apart

LOAD_ACROSS_NOTE_DEG = 45.0  # a side gets the "load across the layers" note when the load is this close to down
CLASSIFY_DOWN = (0.0, 0.0, -1.0)  # the roles are classified once on this side; only the bed changes with the side


@dataclass
class Orientation:
    down: tuple[float, float, float]
    label: str
    fits_bed: bool
    height_mm: float
    base_mm2: float
    base_share: float
    overhang_share: float
    islands: int
    floating: int
    score: float
    notes: list[str] = field(default_factory=list)
    cosmetic_on_bed: float = 0.0     # share of the cosmetic-marked area that lies on the bed (0 without such marks)
    seam_reach: float = 1.0          # share of the height a seam or hidden face reaches (1 without seam faces)
    load_across_layers: float = 0.0  # |cos| between LOAD_DIR and down (0 without LOAD_DIR)

    @property
    def print_down(self) -> str:
        """The value to put into a model as PRINT_DOWN."""
        for name, axis in AXIS_NAMES.items():
            if np.allclose(self.down, axis, atol=1e-6):
                return f'"{name}"'
        return "(" + ", ".join(f"{c:.3f}" for c in self.down) + ")"


def label_for(down) -> str:
    v = np.asarray(down, float)
    for name, axis in AXIS_NAMES.items():
        if np.allclose(v, axis, atol=1e-6):
            return name.upper()
    return "(" + ", ".join(f"{c:+.2f}" for c in v) + ")"


def candidate_downs(mesh: trimesh.Trimesh, facets: int = HULL_FACETS) -> list[np.ndarray]:
    """Directions to try as "down": the six axes, then hull facets by area, without near-duplicates."""
    found = [np.array(axis, float) for axis in AXIS_NAMES.values()]
    try:
        hull = mesh.convex_hull
        areas = hull.facets_area
        normals = hull.facets_normal
        for i in np.argsort(-areas)[:facets]:
            found.append(np.asarray(normals[i], float))
    except (ValueError, IndexError):
        pass  # flat or degenerate hull: the axes are enough
    unique: list[np.ndarray] = []
    limit = np.cos(np.radians(SAME_DIRECTION_DEG))
    for v in found:
        v = v / np.linalg.norm(v)
        if all(float(v @ u) < limit for u in unique):
            unique.append(v)
    return unique


@dataclass(frozen=True)
class RoleFaces:
    """What the role terms need, from one classification: per face its area, whether the model marked
    it cosmetic, and whether it is in the seam zone (None when the part has no seam face)."""

    fm: FaceMesh
    area: np.ndarray
    cosmetic: np.ndarray
    seam_zone: np.ndarray | None


def marks_matter(marks: list[Mark]) -> bool:
    """Whether the marks can change a score: a cosmetic override or a seam mark (helper or not)."""
    return any(m.role == "seam" or (m.role == "cosmetic" and m.faces is not None and not m.helper) for m in marks)


def role_faces(roles: tuple[FaceMesh, list[Mark], Shape | None] | None) -> RoleFaces | None:
    """Classify the part once (hidden faces only when it has a seam mark: they extend the seam zone).
    None when the roles cannot change a score: no roles, no mark that matters, or a mesh over
    ROLE_MAX_TRIANGLES."""
    if roles is None:
        return None
    fm, marks, shape = roles
    if len(fm.face) > ROLE_MAX_TRIANGLES or not marks_matter(marks):
        return None
    seam_marked = any(m.role == "seam" for m in marks)
    rm = classify(shape, fm, marks, CLASSIFY_DOWN, find_hidden=seam_marked)
    area = np.array([f.area_mm2 for f in rm.faces])
    cosmetic = np.array([f.role == "cosmetic" and f.reason == "override" for f in rm.faces], dtype=bool)
    seam = np.array([f.role == "seam" for f in rm.faces], dtype=bool)
    zone = (seam | np.array([f.role == "hidden" for f in rm.faces], dtype=bool)) if seam.any() else None
    if not cosmetic.any() and zone is None:
        return None
    return RoleFaces(fm, area, cosmetic, zone)


def _cosmetic_on_bed(rf: RoleFaces, d: np.ndarray) -> float:
    total = float(rf.area[rf.cosmetic].sum())
    if total <= 0:
        return 0.0
    bed = bed_faces(rf.fm, d, len(rf.area))
    return float(rf.area[rf.cosmetic & bed].sum()) / total


def _seam_reach(rf: RoleFaces, d: np.ndarray) -> float:
    """The share of the part's height (along `d`) covered by the seam zone's triangles, overlaps counted once."""
    along = rf.fm.mesh.vertices @ d
    height = float(along.max() - along.min())
    tris = along[rf.fm.mesh.faces[rf.seam_zone[rf.fm.face]]]
    if height <= 0 or len(tris) == 0:
        return 0.0
    lo, hi = tris.min(axis=1), tris.max(axis=1)
    order = np.argsort(lo)
    lo, hi = lo[order], hi[order]
    reach = np.maximum.accumulate(hi)
    starts = np.flatnonzero(np.r_[True, lo[1:] > reach[:-1]])   # a new run where a gap opens
    covered = float((np.maximum.reduceat(hi, starts) - lo[starts]).sum())
    return min(covered / height, 1.0)


def load_direction(value) -> tuple[float, float, float] | None:
    """The model's LOAD_DIR as a unit vector (None when absent). Raises ValueError unless it is three
    finite numbers, not all zero."""
    if value is None:
        return None
    try:
        v = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        v = None
    if isinstance(value, str) or v is None or v.shape != (3,) or not np.isfinite(v).all() or not np.linalg.norm(v):
        raise ValueError(f"LOAD_DIR {value!r}: expected a non-zero vector (x, y, z)")
    return tuple(float(c) for c in v / np.linalg.norm(v))


def evaluate(mesh: trimesh.Trimesh, down, profile: Profile,
             roles: tuple[FaceMesh, list[Mark], Shape | None] | None = None,
             load_dir: tuple[float, float, float] | None = None) -> Orientation:
    """One candidate side scored. `roles`: (the part's per-face mesh, its marks, its B-rep or None for a
    mesh part), in the coordinates of `mesh`. `load_dir`: the direction of the load (its sign is ignored)."""
    return _evaluate(mesh, down, profile, role_faces(roles), load_direction(load_dir))


def _evaluate(mesh: trimesh.Trimesh, down, profile: Profile, rf: RoleFaces | None,
              load_dir: tuple[float, float, float] | None) -> Orientation:
    printed = orient_for_print(mesh, tuple(down))
    size = printed.extents
    limit = profile.usable_volume_mm
    fits = all(a <= b for a, b in zip(sorted(size[:2]), sorted(limit[:2]))) and size[2] <= limit[2]
    area = base_area(printed)
    footprint = footprint_area(printed)
    share = area / footprint if footprint else 1.0
    height = float(size[2])
    narrow = area < MIN_BASE_AREA_MM2 or (share < MIN_BASE_SHARE and height > TALL_FACTOR * np.sqrt(max(area, 1e-9)))
    overhang = overhang_fraction(printed)
    floating = len(floating_bodies(printed))
    islands, _, _, _ = find_islands(printed)

    notes = []
    if not fits:
        notes.append("does not fit the bed")
    if floating:
        notes.append(f"{floating} body(ies) above the bed")
    if islands:
        notes.append(f"{len(islands)} island(s)")
    if narrow:
        notes.append("narrow base")
    if overhang > OVERHANG_WARN_SHARE:
        notes.append("heavy overhangs")

    v = np.asarray(down, float)
    d = v / np.linalg.norm(v)
    cosmetic_on_bed = _cosmetic_on_bed(rf, d) if rf is not None else 0.0
    seam_reach = _seam_reach(rf, d) if rf is not None and rf.seam_zone is not None else 1.0
    load_across = abs(float(np.dot(load_dir, d))) if load_dir is not None else 0.0
    if round(cosmetic_on_bed, 2) > 0:   # as the note shows it, in whole percent
        notes.append(f"{cosmetic_on_bed:.0%} of the cosmetic faces on the bed")
    if round(seam_reach, 2) < 1:
        notes.append(f"seam zone over {seam_reach:.0%} of the height")
    if load_across > np.cos(np.radians(LOAD_ACROSS_NOTE_DEG)):
        notes.append("load across the layers")

    score = (
        PENALTY_ISLAND * len(islands)
        + PENALTY_FLOATING * floating
        + (PENALTY_NARROW_BASE if narrow else 0.0)
        + PENALTY_PER_OVERHANG_PERCENT * overhang * 100
        + PENALTY_HEIGHT * height / max(float(max(mesh.extents)), 1e-9)
        + PENALTY_BASE_SHARE * (1 - min(share, 1.0))
    )
    # each term is 0.0 without its marks or LOAD_DIR, and x + 0.0 == x: a plain score stays bit for bit
    score += PENALTY_COSMETIC_BED * cosmetic_on_bed + PENALTY_NO_SEAM_ZONE * (1 - seam_reach) + PENALTY_LOAD * load_across
    return Orientation(
        down=tuple(float(c) for c in d),
        label=label_for(v),
        fits_bed=fits,
        height_mm=height,
        base_mm2=area,
        base_share=share,
        overhang_share=overhang,
        islands=len(islands),
        floating=floating,
        score=score,
        notes=notes,
        cosmetic_on_bed=cosmetic_on_bed,
        seam_reach=seam_reach,
        load_across_layers=load_across,
    )


def rank_orientations(mesh: trimesh.Trimesh, profile: Profile,
                      roles: tuple[FaceMesh, list[Mark], Shape | None] | None = None,
                      load_dir: tuple[float, float, float] | None = None) -> list[Orientation]:
    """All candidates, best first; ones that don't fit the bed go last. The part is classified once,
    then each candidate takes one bed pass (see `evaluate` for `roles` and `load_dir`)."""
    rf = role_faces(roles)
    load = load_direction(load_dir)
    results = [_evaluate(mesh, d, profile, rf, load) for d in candidate_downs(mesh)]
    return sorted(results, key=lambda o: (not o.fits_bed, o.score))


def print_ready(mesh: trimesh.Trimesh, print_down) -> trimesh.Trimesh:
    """A copy turned so print_down faces the bed and standing on Z = 0: export it to slice as is."""
    turned = orient_for_print(mesh, print_down)
    if turned is mesh:
        turned = mesh.copy()
    turned.apply_translation((0, 0, -turned.bounds[0][2]))
    return turned
