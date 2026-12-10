"""Checks of a finished mesh before printing (section 6 of the spec).

Checks 1–3 (manifold, volume, bed) fail the build; the others only warn.
Bed, support and overhangs (3, 5, 6) are judged in the print orientation: if the model lies in
the file differently from how it's printed, print_down says which of its sides faces the bed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal, Sequence

import numpy as np
import trimesh

from .config import Profile

Level = Literal["ok", "warn", "fail", "info"]

DEGENERATE_AREA_MM2 = 1e-10
MIN_SANE_SIZE_MM = 5.0
MAX_SANE_SIZE_MM = 1000.0
BASE_Z_TOL_MM = 0.01
MIN_BASE_AREA_MM2 = 1.0
# A narrow base under a tall part: less than this share of the footprint while the part is taller
# than TALL_FACTOR × the width of the contact patch (square root of its area) — it tears off or
# tips over (a "mushroom on a stem").
MIN_BASE_SHARE = 0.10
TALL_FACTOR = 2.0
OVERHANG_DEG = 45.0
OVERHANG_WARN_SHARE = 0.25  # over a quarter of the area steeper than 45°: it won't print without supports
ISLAND_PROBE_MM = 0.05      # slices just above and below an island candidate
ISLAND_MERGE_MM = 1.0       # an island that joins the part within 1 mm (5 layers of 0.2) prints like an overhang
MAX_ISLAND_CANDIDATES = 50  # organic shapes give hundreds of tiny minima; the largest are checked

# Print-quality warnings (never fail): layers with a small section and tall thin walls.
SMALL_LAYER_AREA_MM2 = 200.0  # a layer under this area is slowed by the slicer for cooling
SMALL_LAYER_SHARE = 0.25      # warn when more than this share of the layers is small
THIN_OFFSET_NOZZLES = 1.5     # a region that vanishes under offset(-1.5 nozzle) is thinner than 3 nozzle widths
TALL_THIN_RATIO = 10.0        # warn when thin regions stack over this many times 3 nozzle widths

AXIS_NAMES = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}


def check_id(name: str) -> str:
    """A stable id from a check's display name: "5. Bodies above the bed" -> "bodies_above_bed"."""
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"^\d+\.\s*", "", name).lower()).strip("_")


@dataclass
class Check:
    """One line of the report. `id` is what code matches on (the name and message are for people and
    may be reworded); `data` carries the numbers a consumer needs, e.g. {"count": 3}."""
    name: str
    level: Level
    message: str
    id: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.id:
            self.id = check_id(self.name)


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)

    def add(self, name: str, level: Level, message: str, *, id: str | None = None,
            data: dict[str, Any] | None = None) -> None:
        self.checks.append(Check(name, level, message, id or "", dict(data or {})))

    def get(self, id: str) -> Check | None:
        """The first check with this id, or None."""
        return next((c for c in self.checks if c.id == id), None)

    @property
    def failed(self) -> bool:
        return any(c.level == "fail" for c in self.checks)

    def format(self) -> str:
        marks = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL", "info": "INFO"}
        return "\n".join(f"[{marks[c.level]}] {c.name}: {c.message}" for c in self.checks)


def check_mesh(
    mesh: trimesh.Trimesh,
    profile: Profile,
    expected_bodies: int = 1,
    print_down: str | Sequence[float] | None = None,
) -> Report:
    """print_down: the side of the model that lies on the bed when printed ('-y' or a vector); None — as in the file (−Z)."""
    report = Report()
    _check_manifold(mesh, report)
    _check_volume_and_bodies(mesh, report, expected_bodies)
    printed = orient_for_print(mesh, print_down)
    if print_down is not None:
        report.add("Orientation", "info", f"checks 3, 5, 6 as printed: {_axis_label(print_down)} on the bed")
    _check_fits_bed(printed, profile, report)
    _check_units(mesh, report)
    _check_base(printed, report)
    solid = _SharedSolid(printed)
    _check_support(printed, report, solid)
    _check_ceilings(printed, profile, report)
    _check_overhangs(printed, report)
    _check_round_ceilings(printed, report)
    _check_open_shell(printed, report)
    _check_layer_quality(printed, profile, report, solid)
    return report


def down_vector(print_down: str | Sequence[float]) -> np.ndarray:
    if isinstance(print_down, str):
        key = print_down.strip().lower()
        key = key if key.startswith(("+", "-")) else "+" + key
        if key not in AXIS_NAMES:
            raise ValueError(f"side {print_down!r}: expected one of {', '.join(AXIS_NAMES)} or a vector (x, y, z)")
        return np.array(AXIS_NAMES[key], float)
    v = np.asarray(print_down, float)
    if v.shape != (3,) or not np.linalg.norm(v):
        raise ValueError(f"print_down {print_down!r}: expected a non-zero vector (x, y, z)")
    return v / np.linalg.norm(v)


def _axis_label(print_down) -> str:
    v = down_vector(print_down)
    for name, axis in AXIS_NAMES.items():
        if np.allclose(v, axis):
            return name.upper()
    return "(" + ", ".join(f"{c:.2f}" for c in v) + ")"


def orient_for_print(mesh: trimesh.Trimesh, print_down: str | Sequence[float] | None) -> trimesh.Trimesh:
    """A copy turned so print_down faces −Z (the bed); without print_down, the mesh itself."""
    if print_down is None:
        return mesh
    turned = mesh.copy()
    turned.apply_transform(trimesh.geometry.align_vectors(down_vector(print_down), [0, 0, -1]))
    return turned


def _check_manifold(mesh: trimesh.Trimesh, report: Report) -> None:
    degenerate = int(np.count_nonzero(mesh.area_faces < DEGENERATE_AREA_MM2))
    problems = []
    if not mesh.is_watertight:
        problems.append("the mesh is not closed (holes or stray edges)")
    if not mesh.is_winding_consistent:
        problems.append("triangle normals point inconsistently")
    if degenerate:
        problems.append(f"degenerate triangles: {degenerate}")
    if problems:
        report.add("1. Mesh", "fail", "; ".join(problems))
    else:
        report.add("1. Mesh", "ok", f"closed, manifold, {len(mesh.faces)} triangles")


def _check_volume_and_bodies(mesh: trimesh.Trimesh, report: Report, expected_bodies: int) -> None:
    volume = float(mesh.volume)
    if volume <= 0:
        report.add("2. Volume", "fail", f"volume {volume:.2f} mm³ (≤ 0, is the mesh inside out?)")
    else:
        report.add("2. Volume", "ok", f"{volume:.1f} mm³ ({volume / 1000:.2f} cm³)")
    parts = mesh.split(only_watertight=False)
    voids = [c for c in parts if c.is_watertight and c.volume < 0]   # inward-facing shells: sealed cavities
    bodies = len(parts) - len(voids)
    if voids:
        sizes = ", ".join(f"{-c.volume:.0f} mm³" for c in sorted(voids, key=lambda c: c.volume)[:3])
        report.add("2. Cavities", "warn", data={"count": len(voids)}, message=
                   f"{len(voids)} sealed cavit{'y' if len(voids) == 1 else 'ies'} inside ({sizes}): the slicer fills "
                   "it with supports or leaves trapped air. Vent it to the outside, or fill it if it was not meant")
    if bodies != expected_bodies:
        report.add("2. Bodies", "warn", f"separate bodies: {bodies}, expected {expected_bodies}")
    else:
        report.add("2. Bodies", "ok", f"separate bodies: {bodies}")
    from .copies import identical

    solids = [c for c in parts if not (c.is_watertight and c.volume < 0)]
    if identical(solids):
        report.add("2. Copies", "warn", id="identical_bodies", data={"count": len(solids)}, message=
                   f"{len(solids)} identical bodies in one object: build one and set COPIES = {len(solids)} in the "
                   "model, so the printer can skip a copy (each copy becomes its own object)")


def _check_fits_bed(mesh: trimesh.Trimesh, profile: Profile, report: Report) -> None:
    size = mesh.extents
    limit = profile.usable_volume_mm
    dims = f"{size[0]:.1f} × {size[1]:.1f} × {size[2]:.1f} mm"
    # The part may be turned 90° on the bed, so XY is compared sorted.
    fits_xy = all(a <= b for a, b in zip(sorted(size[:2]), sorted(limit[:2])))
    if fits_xy and size[2] <= limit[2]:
        report.add("3. Bed", "ok", f"{dims}, fits {limit[0]:g} × {limit[1]:g} × {limit[2]:g}")
    else:
        report.add(
            "3. Bed",
            "fail",
            f"{dims} does not fit {limit[0]:g} × {limit[1]:g} × {limit[2]:g} mm "
            f"(the {profile.printer} bed with a {profile.bed_margin_mm:g} mm margin)",
        )


def _check_units(mesh: trimesh.Trimesh, report: Report) -> None:
    largest = float(max(mesh.extents))
    if largest < MIN_SANE_SIZE_MM:
        report.add("4. Units", "warn", f"largest size {largest:.3f} mm: is the model in metres or inches?")
    elif largest > MAX_SANE_SIZE_MM:
        report.add("4. Units", "warn", f"largest size {largest:.0f} mm: is the model in microns, or ×25.4?")
    else:
        report.add("4. Units", "ok", f"plausible scale (largest {largest:.1f} mm)")


def base_area(mesh: trimesh.Trimesh) -> float:
    """Area of the faces lying at the lowest Z and facing down."""
    z_min = mesh.bounds[0][2]
    tri_z = mesh.triangles[:, :, 2]
    on_base = np.all(np.abs(tri_z - z_min) < BASE_Z_TOL_MM, axis=1) & (mesh.face_normals[:, 2] < -0.999)
    return float(mesh.area_faces[on_base].sum())


def footprint_area(mesh: trimesh.Trimesh) -> float:
    """Area of the convex hull of the projection on the bed, mm²: how much room the part takes from above."""
    from scipy.spatial import ConvexHull, QhullError

    try:
        return float(ConvexHull(mesh.vertices[:, :2]).volume)  # a 2D hull's volume is its area
    except QhullError:
        return 0.0


def _check_base(mesh: trimesh.Trimesh, report: Report) -> None:
    area = base_area(mesh)
    if area < MIN_BASE_AREA_MM2:
        report.add(
            "5. Base",
            "warn",
            f"almost no flat base ({area:.2f} mm²): turn the part in the slicer (Lay on Face) or it needs supports",
        )
        return
    footprint = footprint_area(mesh)
    share = area / footprint if footprint else 1.0
    height = float(mesh.extents[2])
    if share < MIN_BASE_SHARE and height > TALL_FACTOR * np.sqrt(area):
        report.add(
            "5. Base",
            "warn",
            f"{area:.1f} mm² on the bed, {share * 100:.0f}% of the part's footprint ({footprint:.0f} mm²) "
            f"at {height:.0f} mm tall: it may tear off or tip over. Turn it (Lay on Face), add a brim or supports",
            data={"area_mm2": area, "share": share},
        )
    else:
        report.add("5. Base", "ok", f"{area:.1f} mm² on the bed ({share * 100:.0f}% of the footprint)",
                   data={"area_mm2": area, "share": share})


class _SharedSolid:
    """The printed mesh as one manifold, built on first use and shared by the checks that slice it."""

    def __init__(self, mesh: trimesh.Trimesh) -> None:
        self._mesh = mesh
        self._solid = None
        self._failed = False

    def get(self):
        """The manifold, or None for an open mesh (check 1 has failed already)."""
        if self._solid is None and not self._failed:
            from .mesh import to_manifold

            try:
                self._solid = to_manifold(self._mesh)
            except ValueError:
                self._failed = True
        return self._solid


def _check_support(mesh: trimesh.Trimesh, report: Report, solid: _SharedSolid | None = None) -> None:
    """Bodies that don't touch the bed, and islands: places where printing starts in the air."""
    floating = floating_bodies(mesh)
    if floating:
        where = ", ".join(f"{h:.1f}" for h in floating[:5])
        report.add(
            "5. Bodies above the bed",
            "warn",
            f"{len(floating)} of the bodies don't touch the bed (bottom at {where} mm): they print only on supports",
            data={"count": len(floating)},
        )
    islands, healed, checked, total = find_islands(mesh, solid)
    notes = []
    if healed:
        notes.append(f"small islands that join the part within {ISLAND_MERGE_MM:g} mm: {healed}")
    if checked < total:
        notes.append(f"checked the {checked} largest of {total} candidates")
    note = f" ({'; '.join(notes)})" if notes else ""
    if islands:
        where = "; ".join(f"Z {h:.1f} mm at ({x:.0f}, {y:.0f})" for x, y, h in islands[:3])
        more = f" and {len(islands) - 3} more" if len(islands) > 3 else ""
        report.add(
            "5. Islands",
            "warn",
            f"places where printing starts in the air: {len(islands)}: {where}{more}. "
            f"Needs supports or another orientation{note}",
            data={"count": len(islands)},
        )
    elif not floating:
        report.add("5. Support", "ok", f"every layer rests on the one below{note}")


def floating_bodies(mesh: trimesh.Trimesh) -> list[float]:
    """Heights of the bottoms of bodies that don't touch the bed, lowest first."""
    z_min = mesh.bounds[0][2]
    lows = sorted(float(b.bounds[0][2] - z_min) for b in mesh.split(only_watertight=False))
    return [h for h in lows if h > BASE_Z_TOL_MM]


def find_islands(mesh: trimesh.Trimesh, shared: _SharedSolid | None = None) -> tuple[list[tuple[float, float, float]], int, int, int]:
    """Islands as a slicer sees them: a contour of a layer that doesn't rest on the layer below.

    Candidates are the mesh's "low plateaus": connected areas of one height with no lower neighbour
    and facing down (a pocket floor faces up and is no candidate). A candidate is an island only if
    the slice contour just above it doesn't overlap the slice just below: a ceiling over a niche or
    a figurine's chin rests on the rest of the layer's section, which is a bridge or an overhang.
    Bodies above the bed don't count (they get their own warning). An island that joins the
    supported part of the layer within ISLAND_MERGE_MM (a lip under a chin, a logo detail in a
    niche) prints like an overhang: those are only counted.
    `shared` lets the caller slice one manifold for several checks.
    Returns ([(x, y, height above the bed)], joined, candidates checked, candidates in all).
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    z = mesh.vertices[:, 2]
    z_min = float(z.min())
    n = len(z)
    edges = mesh.edges_unique
    dz = z[edges[:, 0]] - z[edges[:, 1]]
    has_lower = np.zeros(n, bool)
    has_lower[edges[dz > BASE_Z_TOL_MM, 0]] = True
    has_lower[edges[dz < -BASE_Z_TOL_MM, 1]] = True
    flat = np.abs(dz) <= BASE_Z_TOL_MM
    graph = coo_matrix((np.ones(int(flat.sum())), (edges[flat, 0], edges[flat, 1])), shape=(n, n))
    count, label = connected_components(graph, directed=False)

    any_lower = np.zeros(count, bool)
    np.logical_or.at(any_lower, label, has_lower)
    height = np.full(count, np.inf)
    np.minimum.at(height, label, z)
    facing = np.zeros(count)  # sum of area × nz of the faces touching the plateau: < 0 faces down
    weight = mesh.area_faces * mesh.face_normals[:, 2]
    for col in range(3):
        np.add.at(facing, label[mesh.faces[:, col]], weight)
    on_floating = _floating_vertex_mask(mesh)
    floating_comp = np.zeros(count, bool)
    np.logical_or.at(floating_comp, label, on_floating)

    candidates = np.flatnonzero(~any_lower & (height > z_min + BASE_Z_TOL_MM) & (facing < 0) & ~floating_comp)
    total = len(candidates)
    if not total:
        return [], 0, 0, 0
    candidates = candidates[np.argsort(facing[candidates])][:MAX_ISLAND_CANDIDATES]  # largest first
    solid = (shared or _SharedSolid(mesh)).get()
    if solid is None:
        return [], 0, 0, total  # an open mesh: check 1 has failed already

    import manifold3d

    slices: dict[float, object] = {}

    def cut(at: float):
        key = round(at, 4)
        if key not in slices:
            slices[key] = solid.slice(key)
        return slices[key]

    islands, seen, healed = [], set(), 0
    for c in candidates:
        h = float(height[c])
        xy = mesh.vertices[label == c][:, :2].mean(axis=0)
        probe = manifold3d.CrossSection.circle(0.3, 16).translate((float(xy[0]), float(xy[1])))
        part = next((p for p in cut(h + ISLAND_PROBE_MM).decompose() if not (p ^ probe).is_empty()), None)
        if part is None:
            continue
        key = (round(h, 2), tuple(np.round(part.bounds(), 2)))
        if key in seen:
            continue
        seen.add(key)
        below = cut(h - ISLAND_PROBE_MM)
        if (part ^ below).area() > 1e-6:
            continue  # rests on the layer below: a bridge or an overhang
        grown = next((p for p in cut(h + ISLAND_MERGE_MM).decompose() if not (p ^ probe).is_empty()), None)
        if grown is not None and (grown ^ below).area() > 1e-6:
            healed += 1  # joins the part a fraction of a millimetre higher: prints like an overhang
            continue
        islands.append((float(xy[0]), float(xy[1]), h - z_min))
    islands.sort(key=lambda item: item[2])
    return islands, healed, len(candidates), total


def layer_sections(solid, z_min: float, height: float, layer_mm: float, thin_r: float) -> tuple[np.ndarray, np.ndarray]:
    """Per layer (sliced at its middle): the section area and whether a region of it is thin.

    A region is thin when it vanishes under offset(-thin_r). Both come back as numpy arrays; the
    sections themselves are dropped layer by layer.
    """
    import manifold3d

    join = manifold3d.JoinType.Miter
    count = max(1, int(np.ceil(height / layer_mm - 1e-9)))
    area = np.zeros(count)
    thin = np.zeros(count, bool)
    for k in range(count):
        section = solid.slice(z_min + (k + 0.5) * layer_mm)
        if section.is_empty():
            continue
        area[k] = section.area()
        thin[k] = any(part.offset(-thin_r, join).is_empty() for part in section.decompose())
    return area, thin


def _check_layer_quality(mesh: trimesh.Trimesh, profile: Profile, report: Report, shared: _SharedSolid) -> None:
    """Two warnings on the section by layer: many small layers, and tall thin walls."""
    solid = shared.get()
    if solid is None:
        return
    z_min = float(mesh.bounds[0][2])
    height = float(mesh.bounds[1][2]) - z_min
    layer = profile.layer_mm
    area, thin = layer_sections(solid, z_min, height, layer, THIN_OFFSET_NOZZLES * profile.nozzle_mm)
    small = int(np.count_nonzero(area < SMALL_LAYER_AREA_MM2))
    if small > SMALL_LAYER_SHARE * len(area):
        report.add(
            "Small layers",
            "warn",
            f"{small} of {len(area)} layers are under {SMALL_LAYER_AREA_MM2:g} mm2: the slicer slows them for "
            "cooling and the wall may band; print several copies or add a sacrificial tower",
            id="small_layers",
            data={"small": small, "layers": len(area)},
        )
    limit = TALL_THIN_RATIO * 3 * profile.nozzle_mm
    best, start = (0, 0), 0
    for k in range(len(thin) + 1):
        if k < len(thin) and thin[k]:
            continue
        if k - start > best[1] - best[0]:
            best = (start, k)
        start = k + 1
    run = (best[1] - best[0]) * layer
    if run > limit:
        z0, z1 = best[0] * layer, best[1] * layer
        report.add(
            "Thin walls",
            "warn",
            f"walls thinner than {3 * profile.nozzle_mm:g} mm stand {run:.1f} mm tall (Z {z0:.1f} to {z1:.1f} mm): "
            "they wobble while printing and may break; thicken them or print them lying down",
            id="thin_walls",
            data={"height_mm": round(run, 2), "z_mm": [round(z0, 2), round(z1, 2)]},
        )


def _floating_vertex_mask(mesh: trimesh.Trimesh) -> np.ndarray:
    """Vertices of the bodies that don't touch the bed."""
    z = mesh.vertices[:, 2]
    labels = trimesh.graph.connected_component_labels(mesh.face_adjacency, node_count=len(mesh.faces))
    body_low = np.full(labels.max() + 1 if len(labels) else 0, np.inf)
    np.minimum.at(body_low, labels, z[mesh.faces].min(axis=1))
    face_floating = body_low[labels] > z.min() + BASE_Z_TOL_MM
    mask = np.zeros(len(z), bool)
    mask[mesh.faces[face_floating].ravel()] = True
    return mask


def overhang_fraction(mesh: trimesh.Trimesh, angle_deg: float = OVERHANG_DEG) -> float:
    """Share of the area overhanging steeper than angle_deg from vertical (not counting faces on the bed)."""
    z_min = mesh.bounds[0][2]
    limit = -np.sin(np.radians(angle_deg))
    down = mesh.face_normals[:, 2] < limit
    on_bed = np.all(np.abs(mesh.triangles[:, :, 2] - z_min) < BASE_Z_TOL_MM, axis=1)
    return float(mesh.area_faces[down & ~on_bed].sum() / mesh.area)


EXPECTED_DELTA_REL_TOL = 0.01  # ±1% of the expected volume change (the spec's criterion)
EXPECTED_DELTA_FLOOR_REL = 0.001  # but no less than 0.1% of the original's volume
NO_EDIT_MM3 = 1e-3              # a remix whose volume moved less than this (and size and place not at all) is unedited


def compare_to_original(
    original: trimesh.Trimesh,
    result: trimesh.Trimesh,
    report: Report,
    expected_delta_mm3: float | None = None,
    rules_delta_mm3: float = 0.0,
) -> None:
    """Check 7: what the remix edit changed, and whether it touched anything else.

    rules_delta_mm3: the volume the build's geometry rules (cadlib.rules) changed on top of the model's
    edit; "did the edit change anything?" and the expected change are about the model's own edit, so
    both are checked with that volume left out.
    """
    v0, v1 = float(original.volume), float(result.volume)
    delta = v1 - v0
    pct = delta / v0 * 100 if v0 else float("nan")
    report.add("7. Volume vs original", "info", f"{v0:.1f} → {v1:.1f} mm³ ({delta:+.1f} mm³, {pct:+.2f}%)")

    e0, e1 = original.extents, result.extents
    dims = " × ".join(f"{a:.2f}" for a in e0) + " → " + " × ".join(f"{b:.2f}" for b in e1)
    changed = [ax for ax, a, b in zip("XYZ", e0, e1) if abs(a - b) > 0.01]
    shift = result.bounds[0] - original.bounds[0]
    moved = np.abs(shift).max() > 0.01
    note = f"size changed along {', '.join(changed)}" if changed else "same size"
    if moved:
        note += f"; moved by ({shift[0]:+.2f}, {shift[1]:+.2f}, {shift[2]:+.2f}) mm"
    report.add("7. Size vs original", "info", f"{dims} mm: {note}")

    edit = delta - rules_delta_mm3
    # the rules' change is a B-rep volume, `delta` a mesh one: allow a share of it for the tessellation
    unchanged = NO_EDIT_MM3 + abs(rules_delta_mm3) * EXPECTED_DELTA_REL_TOL
    if abs(edit) < unchanged and not changed and not moved:
        report.add("7. Edit", "warn", "the result equals the original: did the edit change anything?")
    if expected_delta_mm3 is not None:
        err = abs(edit - expected_delta_mm3)
        # With an expected zero (a move, a turn) 1% of zero is 0: allow a floor share of the original for tessellation noise.
        limit = max(abs(expected_delta_mm3) * EXPECTED_DELTA_REL_TOL, abs(v0) * EXPECTED_DELTA_FLOOR_REL)
        level = "ok" if err <= limit else "warn"
        rules = f", the geometry rules' {rules_delta_mm3:+.1f} mm³ left out" if rules_delta_mm3 else ""
        report.add(
            "7. Expected change",
            level,
            f"expected {expected_delta_mm3:+.1f} mm³, got {edit:+.1f}{rules} (off by {err:.1f}, tolerance ±{limit:.1f})",
        )


CEILING_COS = np.cos(np.radians(20))  # a face within 20° of facing straight down is a ceiling
CEILING_BRIDGE_FACTOR = 2.0            # spans up to this many max_bridge_mm still bridge (a P2S bridges ~20 mm)
CEILING_MIN_AREA = 50.0                # mm²: smaller ceilings (a hole's top, a chamfer) are left to the slicer


def ceilings(mesh: trimesh.Trimesh, max_span: float) -> list[tuple[float, float, float]]:
    """Flat downward faces above the bed too wide to bridge: (narrow span, wide span, Z) per patch.

    A cantilever (a slab sticking out sideways from a wall) is attached along one edge only, so the
    islands check never sees it start in the air, and as a share of the area it can stay small; but its
    underside is one flat ceiling, wider than any bridge, over nothing."""
    z_min = mesh.bounds[0][2]
    down = mesh.face_normals[:, 2] < -CEILING_COS
    above = mesh.triangles[:, :, 2].min(axis=1) > z_min + BASE_Z_TOL_MM
    idx = np.nonzero(down & above)[0]
    if len(idx) == 0:
        return []
    keep = set(idx.tolist())
    pairs = [(a, b) for a, b in mesh.face_adjacency if a in keep and b in keep]
    groups = trimesh.graph.connected_components(pairs, nodes=idx, min_len=1)
    out = []
    for g in groups:
        g = np.asarray(list(g))
        if mesh.area_faces[g].sum() < CEILING_MIN_AREA:
            continue
        pts = mesh.triangles[g].reshape(-1, 3)
        span = np.ptp(pts[:, :2], axis=0)
        narrow, wide = float(span.min()), float(span.max())
        if narrow > max_span:
            out.append((narrow, wide, float(pts[:, 2].min() - z_min)))   # height above the bed
    return sorted(out, key=lambda c: -c[0] * c[1])


def _check_ceilings(mesh: trimesh.Trimesh, profile: Profile, report: Report) -> None:
    found = ceilings(mesh, CEILING_BRIDGE_FACTOR * profile.max_bridge_mm)
    if found:
        where = "; ".join(f"{a:.0f} × {b:.0f} mm at Z {z:.1f}" for a, b, z in found[:3])
        report.add("5. Ceilings", "warn", data={"count": len(found)}, message=
                   f"flat undersides over air, too wide to bridge: {where}. A slab sticking out sideways "
                   "prints only on supports: turn the part or split it")


ROUND_STEEP_COS = np.cos(np.radians(OVERHANG_DEG)) + 0.01   # steeper than 45° (a teardrop's roof is exactly 45°)
ROUND_SIDE_SIN = np.sin(np.radians(20))   # the roof must slope at least this far to both sides of its top
ROUND_AXIS_Z = 0.3            # |axis · up| under this: the hole lies along the bed
ROUND_WARN_D = 6.0            # holes up to this Ø bridge with a little sag (screw holes): info only
ROUND_MAX_D = 30.0            # wider is a vault or an arch, not a hole: the overhangs check owns it
ROUND_MIN_LEN = 1.0           # mm along the axis: shorter patches are chamfers and edges


def round_ceilings(mesh: trimesh.Trimesh) -> list[tuple[float, float, float]]:
    """Tops of round holes lying along the bed, without a 45° roof: (≈ diameter, length, Z) each.

    Overhanging faces steeper than 45° joined across concave edges, i.e. the inside of a hole; a
    rounded underside of the part is convex and never joins. The patch must turn about an axis that
    lies along the bed and slope down to both sides of its top (a one-sided concave fillet does not),
    and be at most ROUND_MAX_D across."""
    z_min = mesh.bounds[0][2]
    steep = mesh.face_normals[:, 2] < -ROUND_STEEP_COS
    above = mesh.triangles[:, :, 2].min(axis=1) > z_min + BASE_Z_TOL_MM
    idx = np.nonzero(steep & above)[0]
    if len(idx) == 0:
        return []
    keep = np.zeros(len(mesh.faces), bool)
    keep[idx] = True
    adj = mesh.face_adjacency
    joined = keep[adj[:, 0]] & keep[adj[:, 1]] & (~mesh.face_adjacency_convex | (mesh.face_adjacency_angles < 1e-3))
    groups = trimesh.graph.connected_components(adj[joined], nodes=idx, min_len=1)
    out = []
    for g in groups:
        g = np.asarray(list(g))
        n = mesh.face_normals[g]
        axis = np.linalg.svd(n, full_matrices=False)[2][-1]      # normals of a cylinder are ⟂ to its axis
        if abs(axis[2]) > ROUND_AXIS_Z:
            continue
        across = np.cross(axis, [0, 0, 1])
        across /= np.linalg.norm(across)
        side = n @ across                                        # where each face's normal leans, across the axis
        if side.min() > -ROUND_SIDE_SIN or side.max() < ROUND_SIDE_SIN:
            continue                                             # flat, or sloping to one side only
        pts = mesh.triangles[g].reshape(-1, 3)
        length = float(np.ptp(pts @ axis))
        if length < ROUND_MIN_LEN:
            continue
        chord = float(np.ptp(pts @ across))
        half = np.radians(90 - OVERHANG_DEG)                     # the band past 45° spans ±45° about the top
        d = chord / np.sin(half)                                 # chord = 2 r sin(45°)
        if d > ROUND_MAX_D:
            continue
        out.append((d, length, float(pts[:, 2].max() - z_min)))
    return sorted(out, key=lambda c: -c[0])


def _check_round_ceilings(mesh: trimesh.Trimesh, report: Report) -> None:
    found = round_ceilings(mesh)
    if not found:
        return
    wide = [c for c in found if c[0] > ROUND_WARN_D]
    where = "; ".join(f"≈Ø{d:.0f} × {l:.0f} mm at Z {z:.1f}" for d, l, z in (wide or found)[:3])
    more = f" (+{len(found) - 3} more)" if len(found) > 3 else ""
    if wide:
        report.add("6. Round ceilings", "warn", data={"count": len(found), "wide": len(wide)}, message=
                   f"holes lying along the bed with a round top: {where}{more}. Over Ø{ROUND_WARN_D:g} the top "
                   "sags and the hole comes out small: give the cadlib.fasteners tool up= (a 45° teardrop roof)")
    else:
        report.add("6. Round ceilings", "info", data={"count": len(found), "wide": 0}, message=
                   f"small holes lying along the bed: {where}{more}. They bridge with a little sag; "
                   "up= on the cadlib.fasteners tool gives them a teardrop roof if they must fit")


OPEN_RIM_SHARE = 0.35        # an open end: material under this share of the footprint at that end
OPEN_FLOOR_SHARE = 0.7       # the other end closed: at least this share
OPEN_MIN_H = 8.0             # shallower than this is a plate, not a box
OPEN_RECT = 0.85             # footprint hull over its bounding box: a box, not a round cup


def _loop_area(loop: np.ndarray) -> float:
    x, y = loop[:, 0], loop[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _inside(pt: np.ndarray, loop: np.ndarray) -> bool:
    """Even-odd ray cast: is pt inside the closed loop."""
    x, y = pt
    xs, ys = loop[:, 0], loop[:, 1]
    xn, yn = np.roll(xs, -1), np.roll(ys, -1)
    cross = (ys > y) != (yn > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = xs + (y - ys) * (xn - xs) / (yn - ys)
    return bool(np.count_nonzero(cross & (x < xi)) % 2)


def _section_area(mesh: trimesh.Trimesh, z: float) -> float:
    """Material area of the section at height z: loops inside an odd number of others are holes."""
    from .preview import section_loops

    loops = section_loops(mesh, "z", z)
    total = 0.0
    for i, lp in enumerate(loops):
        depth = sum(_inside(lp[0], other) for j, other in enumerate(loops) if j != i)
        total += abs(_loop_area(lp)) * (-1 if depth % 2 else 1)
    return max(total, 0.0)


def open_shell(mesh: trimesh.Trimesh) -> str | None:
    """"top" or "bottom" when the part, as printed, is a box-like tray open at that end (a rim there,
    a floor at the other end), else None. Round cups are left alone: a closed ring is stiff in twist."""
    lo, hi = mesh.bounds
    h = float(hi[2] - lo[2])
    if h < OPEN_MIN_H:
        return None
    pts = mesh.vertices[:, :2]
    try:
        from scipy.spatial import ConvexHull
        hull = float(ConvexHull(pts).volume)
    except Exception:  # noqa: BLE001
        return None
    box = float((hi[0] - lo[0]) * (hi[1] - lo[1]))
    if box <= 0 or hull / box < OPEN_RECT:
        return None
    near = min(0.5, h * 0.05)
    bottom, top = _section_area(mesh, lo[2] + near) / hull, _section_area(mesh, hi[2] - near) / hull
    if top < OPEN_RIM_SHARE and bottom > OPEN_FLOOR_SHARE:
        return "top"
    if bottom < OPEN_RIM_SHARE and top > OPEN_FLOOR_SHARE:
        return "bottom"
    return None


def _check_open_shell(mesh: trimesh.Trimesh, report: Report) -> None:
    side = open_shell(mesh)
    if side is None:
        return
    report.add("Open shell", "info",
               f"a box open at the {side} as printed twists easily (an open box is a mechanism in twist). "
               "If it must hold its shape, close the open face: a lid that locates on it, X ribs, "
               "corner gussets or an inner flange at three corners",
               id="open_shell", data={"side": side})


def _check_overhangs(mesh: trimesh.Trimesh, report: Report) -> None:
    frac = overhang_fraction(mesh)
    text = f"{frac * 100:.1f}% of the area overhangs steeper than {OVERHANG_DEG:g}°"
    if frac > OVERHANG_WARN_SHARE:
        report.add("6. Overhangs", "warn", f"{text}: it won't print without supports, or turn the part",
                   data={"share": frac})
    else:
        report.add("6. Overhangs", "info", text, data={"share": frac})
