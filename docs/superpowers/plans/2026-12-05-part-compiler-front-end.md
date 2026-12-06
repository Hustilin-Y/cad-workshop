# Part compiler, front end (cad-workshop) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Amendments during execution

The controller's rulings changed what the task text below says. The code and the user docs follow the rulings, not the text: do not "fix" the code back to the text.

- **P5** (Task 1, Step 3): `tessellate` meshes with relative deflection (`BRepMesh_IncrementalMesh(shape.wrapped, linear_tol, True, angular_tol, True)`), not `False`. An absolute 0.02 mm gave 84 % more triangles on rod-cap and a slower build. Relative deflection gives exactly the triangles `export_stl` always made.
- **P6** (Task 1, Step 4): `shape_to_mesh` keeps its old path (OCCT STL, trimesh `process=True`), not `tessellate(shape).mesh`. The frozen `topology.npz` keys and the FEA cache hash that mesh, so changing it would invalidate the owner's frozen results and break `CAD_TOPOLOGY=frozen` on the server.
- **P9** (Task 2, Step 3): the hidden-face rays use the own ray caster `roles._blocked` (r-tree candidates, segments that double in length, Möller-Trumbore in numpy), not `fm.mesh.ray.intersects_any`. Without embree, trimesh's ray candidates explode on the 400-hole plate (minutes against the 10 s budget). Same meaning: any hit ahead of the origin.
- **P13** (Task 2, budget test): `test_many_faces_within_budget` times `classify` only, the tessellation runs outside the timer. The 10 s are for the classifier, the tessellation is Task 1's cost and is paid by the export anyway.
- **P20** (Task 5): the seam groove cuts into +Y behind a face at Y = 0 (the brief's test), not "extending into -Y": a typo in the plan.
- **P23** (Task 6): `teardrop` leaves `mating` holes with a `press` or `slide` fit round (a roof lowers the grip, and those fits come from coupons). Free clearance holes and unmarked horizontal holes get the roof.
- **P25** (Task 7): a convex fillet's overhang chamfer is the 45 deg plane tangent to its arc (legs r * (2 - sqrt 2) at a right-angle edge), not legs of the fillet radius. Legs of r thinned example-bracket's corner wall from 5 to 1.8 mm with no check catching it. A concave fillet keeps legs of r.
- **P27** (Task 8): the role terms of the orientation score count explicit intent only. `cosmetic_on_bed` counts faces a model override marks `cosmetic`, and the seam term applies only to a part with a `seam` face. Otherwise both terms are 0, so unmarked parts rank exactly as before (the automatic `cosmetic` covers nearly every face and would fight the base and islands checks).
- **P31/P32** (Task 10, not in the plan): `bed_chamfer` skips a part with more than `BED_CHAMFER_MAX_EDGES = 300` bed edges and says so. A 998-edge biomech chamfer cost 30 s per build. 300 keeps the chamfer on example-topology-plate (247 edges) and skips the lattices (336 and 998).
- **P34** (final review I1): when OCCT refuses a body's bed edges at once, the edge-by-edge fallback runs only up to `BED_CHAMFER_ONE_BY_ONE_MAX = 24` edges. Over that the rule leaves the part as it is and the report says so. One by one, 296 edges took 53 s and came out ragged. `finish` now finds each edge again with one measurement of the body per change.
- **P35** (final review I2): beside `ROLE_MAX_TRIANGLES`, the role map caps faces (a mesh part's regions) at `ROLE_MAX_FACES = 4000`, and the hidden-face samples and the first probe block of the ray caster go in bounded batches. A faceted STL of 52 042 regions, well under the triangle cap, took 60 s and about 290 MB.
- **P36** (final review I3): every single-part build reports the "Roles" line and the classifier's notes, not only `--print-ready` (spec Stage 3 item 2). The sidecar stays `--print-ready` only. Plain builds find hidden faces too: on the PC `build --all` went from 95 to 106 s (+12 %, under the ruling's 20 %). The rules' own classification is not reused for the line: it skips the hidden rays and describes the part before the rules changed it.
- **P37** (final review I4): the manifest gains an optional top-level key `"rules"` (SCHEMA stays 1) with the rules that changed the part and their counts, `{"bed_chamfer": {"edges": 4}, "teardrop": {"holes": 2}}`, absent when no rule changed anything. The back end needs it for the spec's "no silent changes".

**Goal:** A built single part comes out with every triangle of its 3MF tagged by a face role (bed, mating, thread, cosmetic, hidden, seam) in a sidecar the slicing back end can turn into seam paint, modifiers and per-object settings, plus the automatic geometry rules, the seam channel, role-aware orientation and two quality checks.

**Architecture:** A new per-face tessellator replaces the STL round trip for B-rep parts, so triangles stay grouped by B-rep face and carry a face index. Helpers register role marks by surface signature (surface kind, radius, concave or convex), the model can mark faces directly, and a classifier assigns roles after the geometry rules ran and the print orientation is known. `_build` writes `<name>.roles.json` next to the 3MF, ordered the same way, and the manifest points at it with a new optional key.

**Tech Stack:** Python 3.12, build123d / OCP (OCCT), trimesh (+ rtree for rays), manifold3d, numpy, pytest, uv.

**Spec:** bambu-mcp `docs/superpowers/specs/2026-12-04-print-quality-program-design.md`, Stage 3 items 1-7 (cad-workshop front end). Spike evidence: bambu-mcp branch `spike/roles-3mf`, `docs/print-quality-spike.md`.

## Global Constraints

- Repo rules (CLAUDE.md): everything written into the project is English; `uv` only; paths through `pathlib`; scripts never go online; no numbers in model code (tolerances from `printer.toml`); holes only through `cadlib` helpers; after changing `cadlib/` run `uv run cad.py build --all` as well as the tests; every PR adds `changes/feat-part-compiler.md` (Keep a Changelog headings).
- Branch `feat/part-compiler` from `origin/dev`, PR into `dev`. Commits only as the owner allows; never push without the owner's word.
- Tessellation precision stays `LINEAR_TOL_MM = 0.02`, `ANGULAR_TOL_RAD = 0.1` (`cadlib/export.py`).
- The 3MF stays core 3MF (no Bambu metadata, no paint): the role map is a separate file. Triangle order in the 3MF is the role map's order.
- Manifest stays `SCHEMA = 1`; the new top-level key `"roles"` (file name of the sidecar, or absent) is optional. bambu-mcp's reader is "strict on the fields the service needs, tolerant of extra fields", so it keeps working unchanged.
- Fits stay where they are: helpers keep adding clearance from `printer.toml` and only tag faces. The compiler never offsets a `mating` face.
- Roles v1 cover single parts (`kind: "part"`). Pieces and kits get no sidecar and no `"roles"` key (report line says so).
- Server builds run under MemoryMax 1400M: no second full mesh copy held beside the first; per-triangle data as numpy arrays.
- Role names exactly: `bed`, `mating`, `thread`, `cosmetic`, `hidden`, `seam`. Fit classes exactly: `press`, `slide`, `free`.
- Existing check ids (`islands`, `bodies_above_the_bed`, `overhangs`, `base`) and the manifest's `checks` block stay as they are.

## Decisions taken in this plan (the spec leaves them to the builder)

- **Helper marks by signature, not by position.** Helpers return tools at the origin that the model then moves, so a mark cannot be matched by position. A helper registers the signature of the faces it makes: surface kind (`cylinder`, `cone`, `plane`, `thread`), radius (for cylinders and cones, the radius at the face), and orientation (`concave` for a hole, `convex` for a boss). A final face takes the role of the first registered signature it matches within 1e-3 mm. Two helpers with the same signature and different fits: the stricter fit wins (`press` > `slide` > `free`) and the report says so. Planes are not matched by signature (a counterbore floor stays as the classifier finds it).
- **Model overrides by geometry.** `roles.mark(faces, role)` with build123d faces of the final shape (or a solid whose boundary the faces lie on) matches by position: a final face whose parameter-centre point lies on a marked face (distance <= 1e-3 mm, normals within 5 deg). Overrides beat helper marks, helper marks beat auto rules, a later override beats an earlier one.
- **Hidden** = a face no outside ray reaches: from up to 3 sample points per face, 32 rays over the outward hemisphere, hidden when every sample has >= 90 % of its rays blocked by the part itself.
- **Mesh parts** (remixes, topology meshes): regions instead of faces, by face adjacency with normals within 20 deg. Over `ROLE_MAX_TRIANGLES = 300_000` triangles a part gets no role map (report line), to stay inside the server's memory.
- **Zones**: for every `mating` or `thread` face group the sidecar carries a reinforce zone (the group's bounding box grown by `p.zone_margin_mm`) and `touches_cosmetic` (true when a `cosmetic` triangle lies inside the box), because the spike showed a modifier that cuts a cosmetic face adds seam-like lines; the back end decides what to do with such a zone.

## Review Focus

1. **A part already drawn with `up=` teardrops or `bridge=` membranes** is rebuilt: the automatic rules must leave those holes as they are (no second teardrop, no second membrane). Test in Task 6 and Task 7.
2. **A part whose `PRINT_DOWN` is not -Z** (turned for print): bed, bed chamfer and overhang rules must use the turned direction, and the role map must match the turned 3MF triangle for triangle. Test in Task 4 and Task 6.
3. **Degenerate triangles dropped after tessellation**: face index must shrink in step, or every later range is shifted. Test in Task 1.
4. **A large style or topology part** (thousands of B-rep faces, or a mesh near the cap): the build must not slow down by more than the budget or blow memory; hidden-face rays are the expensive part. Test in Task 2 (budget) and Task 4 (mesh over the cap gets no sidecar).
5. **A boolean that fails in a geometry rule** (OCCT refuses a chamfer or defeaturing): the build goes on with the original geometry and a report note, never a crash. Test in Task 6 and Task 7.

---

### Task 1: Per-face tessellation

**Files:**
- Create: `cadlib/facemesh.py`
- Modify: `cadlib/export.py` (`export_all`, `shape_to_mesh` use it for B-rep shapes, STL and 3MF both written from the `FaceMesh`)
- Test: `tests/test_facemesh.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class FaceMesh: mesh: trimesh.Trimesh; face: numpy.ndarray` (int32, one entry per triangle, the B-rep face index or region index, non-decreasing).
  - `def tessellate(shape: Shape, linear_tol: float = LINEAR_TOL_MM, angular_tol: float = ANGULAR_TOL_RAD) -> FaceMesh`
  - `def from_mesh(mesh: trimesh.Trimesh, angle_deg: float = 20.0) -> FaceMesh` (regions; triangles reordered so each region is contiguous)
  - `def drop_degenerate(fm: FaceMesh) -> FaceMesh` (filters `face` in step)
  - `def reorder(fm: FaceMesh, order: numpy.ndarray) -> FaceMesh` (stable permutation of triangles, used by Task 4)

- [ ] **Step 1: Write the failing tests**

```python
def test_box_with_hole_faces_are_grouped(tmp_path):
    shape = Box(20, 20, 10) - Cylinder(3, 10)
    fm = tessellate(shape)
    assert fm.mesh.is_watertight
    assert len(fm.face) == len(fm.mesh.faces)
    assert (numpy.diff(fm.face) >= 0).all()
    assert set(fm.face.tolist()) == set(range(len(shape.faces())))

def test_volume_matches_the_stl_path():
    shape = Box(20, 20, 10) - Cylinder(3, 10)
    old = shape_to_mesh_via_stl(shape)          # today's path, kept in the test as the reference
    assert tessellate(shape).mesh.volume == pytest.approx(old.volume, rel=0.005)

def test_drop_degenerate_keeps_face_in_step():
    fm = tessellate(Box(10, 10, 10))
    broken = with_one_zero_area_triangle(fm)    # helper in the test file
    kept = drop_degenerate(broken)
    assert len(kept.face) == len(kept.mesh.faces) == len(fm.mesh.faces)

def test_regions_of_a_mesh_cube_are_six():
    fm = from_mesh(trimesh.creation.box((10, 10, 10)))
    assert len(set(fm.face.tolist())) == 6
    assert (numpy.diff(fm.face) >= 0).all()
```

- [ ] **Step 2: Run** `uv run pytest tests/test_facemesh.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `cadlib/facemesh.py`. Mesh the whole shape once with `BRepMesh_IncrementalMesh(shape.wrapped, linear_tol, False, angular_tol, True)` so neighbouring faces share edge points, then walk `TopExp_Explorer(..., TopAbs_FACE)` in `shape.faces()` order, read `BRep_Tool.Triangulation_s(face, loc)`, apply `loc` and flip triangles of `TopAbs_REVERSED` faces. Build one `trimesh.Trimesh(process=False)` then `merge_vertices()` (keeps triangle order). `from_mesh`: `trimesh.graph.connected_components` over `mesh.face_adjacency` filtered by `mesh.face_adjacency_angles < radians(angle_deg)`, then a stable sort by region.
- [ ] **Step 4: Switch `export.py`**: for a build123d `Shape`, `export_all` writes STL (`fm.mesh.export`) and 3MF (`write_3mf(fm.mesh, ...)`) from `drop_degenerate(tessellate(shape))` and returns the `FaceMesh` to the caller; mesh-valued parts keep today's path. `shape_to_mesh` returns `tessellate(shape).mesh`.
- [ ] **Step 5: Run** `uv run pytest -q -m "not slow"` then `uv run cad.py build --all`. Expected: PASS, every part builds; note the wall time of `build --all` before and after in the report (budget: at most 15 % slower).
- [ ] **Step 6: Commit** `Tessellate B-rep parts per face`.

### Task 2: Roles registry and classifier

**Files:**
- Create: `cadlib/roles.py`
- Test: `tests/test_roles.py`

**Interfaces:**
- Consumes: `FaceMesh`, `tessellate`, `from_mesh` (Task 1).
- Produces:
  - `ROLES = ("bed", "mating", "thread", "cosmetic", "hidden", "seam")`, `FITS = ("press", "slide", "free")`
  - `@dataclass(frozen=True) class Signature: kind: str; radius: float | None; concave: bool | None` (kind in `"cylinder" | "cone" | "plane" | "thread"`)
  - `@dataclass(frozen=True) class Mark: role: str; fit: str | None; signature: Signature | None; faces: tuple | None; source: str`
  - `def mark_tool(tool: Shape, role: str, fit: str | None = None, *, source: str) -> Shape` (registers the signatures of the tool's non-planar faces, returns `tool` unchanged; a hole tool's faces become `concave` marks, `boss=True` keyword for convex)
  - `def mark(faces_or_shape, role: str, fit: str | None = None) -> None` (model override, by position)
  - `def drain() -> list[Mark]`
  - `@dataclass(frozen=True) class FaceRole: role: str; fit: str | None; area_mm2: float; reason: str` (reason in `"override" | "helper:<source>" | "auto:bed" | "auto:hidden" | "auto:cosmetic"`)
  - `@dataclass(frozen=True) class RoleMap: faces: tuple[FaceRole, ...]; notes: tuple[str, ...]` with `def areas(self) -> dict[str, float]`
  - `def classify(shape: Shape | None, fm: FaceMesh, marks: list[Mark], down: tuple[float, float, float]) -> RoleMap` (`shape` None for mesh parts: only `auto` rules and position overrides on regions)
- Constants: `MATCH_TOL_MM = 1e-3`, `HIDDEN_RAYS = 32`, `HIDDEN_SAMPLES = 3`, `HIDDEN_BLOCKED = 0.9`, `BED_TOL_MM = 0.05`.

- [ ] **Step 1: Write the failing tests**

```python
def test_bed_cosmetic_and_helper_hole():
    hole = roles.mark_tool(Cylinder(1.7, 10), "mating", "free", source="test")
    part = Box(20, 20, 10) - Pos(5, 0, 0) * hole      # moved after marking
    fm = tessellate(part)
    rm = roles.classify(part, fm, roles.drain(), down=(0, 0, -1))
    by_role = rm.areas()
    assert by_role["bed"] == pytest.approx(20 * 20 - math.pi * 1.7**2, rel=0.01)
    assert by_role["mating"] == pytest.approx(2 * math.pi * 1.7 * 10, rel=0.02)
    assert "hidden" not in by_role

def test_closed_pocket_is_hidden():
    part = Box(20, 20, 20) - Box(6, 6, 6)            # sealed cavity in the middle
    rm = roles.classify(part, tessellate(part), [], down=(0, 0, -1))
    assert rm.areas()["hidden"] == pytest.approx(6 * 6 * 6, rel=0.01)

def test_override_beats_helper_and_auto():
    part = Box(20, 20, 10)
    roles.mark(part.faces().sort_by(Axis.Y)[-1], "seam")
    rm = roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))
    assert rm.areas()["seam"] == pytest.approx(20 * 10, rel=0.01)

def test_same_signature_two_fits_takes_the_stricter():
    a = roles.mark_tool(Cylinder(2, 5), "mating", "free", source="a")
    b = roles.mark_tool(Cylinder(2, 5), "mating", "press", source="b")
    part = Box(20, 20, 5) - Pos(-5, 0, 0) * a - Pos(5, 0, 0) * b
    rm = roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))
    assert {f.fit for f in rm.faces if f.role == "mating"} == {"press"}
    assert any("press" in n for n in rm.notes)

def test_turned_part_bed_follows_down():
    part = Box(20, 10, 5)
    rm = roles.classify(part, tessellate(part), [], down=(1, 0, 0))
    assert rm.areas()["bed"] == pytest.approx(10 * 5, rel=0.01)

def test_mesh_part_regions_get_auto_roles():
    fm = from_mesh(trimesh.creation.box((10, 10, 10)))
    rm = roles.classify(None, fm, [], down=(0, 0, -1))
    assert rm.areas()["bed"] == pytest.approx(100, rel=0.01)
    assert rm.areas()["cosmetic"] == pytest.approx(500, rel=0.01)

def test_many_faces_within_budget(within_budget):
    part = a_plate_with_400_holes()                  # helper in the test file
    t = time.perf_counter(); roles.classify(part, tessellate(part), [], down=(0, 0, -1))
    within_budget(time.perf_counter() - t, 10.0)
```

- [ ] **Step 2: Run** `uv run pytest tests/test_roles.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `cadlib/roles.py`. Module-level mark list drained like `cadlib/style/log.py`. Signature matching reads each final face's surface with `BRepAdaptor_Surface` (cylinder and cone radius, plane) and concavity from the outward normal against the axis; helical faces of `cadlib.threads` are BSpline faces whose radial span lies between the thread's minor and major radius (the helper registers `kind="thread"` with `radius=major/2` and the minor radius in the reason). Bed: planar faces with normal within 1 deg of `down` whose points all lie within `BED_TOL_MM` of the part's extreme along `down`. Hidden: rays with `fm.mesh.ray.intersects_any` from points offset 0.01 mm along the normal. The remaining faces are `cosmetic`. Areas from `fm` triangle areas grouped by `fm.face`.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `Add face roles: marks and classifier`.

### Task 3: Helpers tag the faces they make

**Files:**
- Modify: `cadlib/fasteners.py`, `cadlib/shafts.py`, `cadlib/threads.py`, `cadlib/magnets.py`, `cadlib/locate.py`
- Test: `tests/test_roles_helpers.py`

**Interfaces:**
- Consumes: `roles.mark_tool` (Task 2).
- Produces: helper return values unchanged (same types, same geometry); each registers marks:

| Helper | Role, fit |
|---|---|
| `fasteners.clearance_hole`, `counterbore_hole`, `countersunk_hole`, `wood_screw_countersunk_hole`, `self_tap_hole`, `nut_pocket` | `mating`, `free` |
| `fasteners.insert_hole`, `magnets.pocket` | `mating`, `press` |
| `shafts.bore(fit=...)`, `shafts.stub(fit=...)` (boss) | `mating`, the `fit` argument |
| `locate.pins` (boss), `locate.press_holes`, `locate.sockets` | `mating`, `press` or `slide` as their fit argument says |
| `threads.internal_thread_tube`, `threads.external_thread_rod` (boss) | `thread` |

- [ ] **Step 1: Write the failing tests**, one per row, each building a small part with the helper through `roles.classify` and asserting the helper's role and fit cover the helper's cylindrical (or helical) area within 2 %, e.g.:

```python
def test_counterbore_is_mating_free(profile):
    part = Box(20, 20, 10) - Pos(0, 0, 10) * fasteners.counterbore_hole("M3", 10, profile)
    rm = roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))
    assert {(f.role, f.fit) for f in rm.faces if f.reason.startswith("helper:")} == {("mating", "free")}

def test_external_thread_rod_is_thread():
    rod = threads.external_thread_rod(8, 1.25, 10)
    rm = roles.classify(rod, tessellate(rod), roles.drain(), down=(0, 0, -1))
    assert rm.areas()["thread"] > 0.8 * (rm.areas()["thread"] + rm.areas().get("cosmetic", 0))
```

- [ ] **Step 2: Run** `uv run pytest tests/test_roles_helpers.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement**: each helper wraps its returned tool in `roles.mark_tool(..., source="<module>.<function>")`. Geometry must not change: the existing helper tests must still pass untouched.
- [ ] **Step 4: Run** `uv run pytest -q -m "not slow"`. Expected: PASS.
- [ ] **Step 5: Commit** `Tag the faces cadlib helpers make`.

### Task 4: Role map sidecar, build integration, manifest key, report

**Files:**
- Create: `cadlib/rolemap.py`
- Modify: `cad.py` (`_build`, `_make_part`, `_write_print_manifest`), `cadlib/manifest.py` (`build_manifest` gains `roles: str | None = None`), `cadlib/export.py` (3MF written in role order)
- Test: `tests/test_rolemap.py`, `tests/test_build_manifest.py` (extend)

**Interfaces:**
- Consumes: `FaceMesh`, `reorder` (Task 1), `drain`, `classify`, `RoleMap` (Task 2).
- Produces:
  - Sidecar `out/<name>.roles.json`, UTF-8, LF, `indent=1`, sorted keys, written by `def write_role_map(path: Path, fm: FaceMesh, rm: RoleMap, file: str, file_sha256: str, zones: list[dict]) -> None`:

```json
{
 "schema": 1,
 "file": "part.3mf",
 "file_sha256": "<hex of the 3MF>",
 "triangles": 1234,
 "faces": [{"face": 0, "start": 0, "end": 40, "role": "bed", "fit": null, "area_mm2": 400.0, "reason": "auto:bed"}],
 "areas_mm2": {"bed": 400.0, "cosmetic": 1200.0, "mating": 106.8},
 "zones": [{"role": "mating", "fit": "free", "bbox_mm": [[x0, y0, z0], [x1, y1, z1]], "touches_cosmetic": false}],
 "notes": []
}
```
  `start`/`end` are triangle indices in the 3MF (end exclusive), the ranges cover `0..triangles` exactly once, ordered by role (`ROLES` order) then face, and the 3MF's triangles are written in that order (`reorder`). Coordinates are in the printed orientation (after `PRINT_DOWN`).
  - Manifest top-level `"roles": "<name>.roles.json"` for a part with a role map, absent otherwise. `SCHEMA` stays 1.
  - Build report section `roles` lists area per role in mm2 and %, plus the notes.
  - Profile: `zone_margin_mm` (`printer.toml [rules] zone_margin_mm = 3.0`).

- [ ] **Step 1: Write the failing tests**

```python
def test_print_ready_part_writes_matching_role_map(tmp_path, capsys):
    folder = a_part_with_a_clearance_hole(tmp_path)      # writes model.py, PRINT_DOWN = (0, 0, -1)
    assert cad.main(["build", str(folder), "--print-ready"]) == 0
    out = folder / "out"
    roles = json.loads((out / "part.roles.json").read_text("utf-8"))
    manifest = json.loads((out / "part.print.json").read_text("utf-8"))
    assert manifest["roles"] == "part.roles.json" and manifest["schema"] == 1
    assert roles["file_sha256"] == manifest["file_sha256"]
    mesh = load_mesh(out / "part.3mf")
    assert roles["triangles"] == len(mesh.faces)
    covered = sorted((f["start"], f["end"]) for f in roles["faces"])
    assert covered[0][0] == 0 and covered[-1][1] == roles["triangles"]
    assert all(a[1] == b[0] for a, b in zip(covered, covered[1:]))
    assert "mating" in roles["areas_mm2"]
    assert "roles" in capsys.readouterr().out

def test_turned_part_role_map_matches_turned_3mf(tmp_path):
    folder = a_part_with_print_down(tmp_path, (1, 0, 0))
    cad.main(["build", str(folder), "--print-ready"])
    roles = json.loads((folder / "out/part.roles.json").read_text("utf-8"))
    mesh = load_mesh(folder / "out/part.3mf")
    bed = next(f for f in roles["faces"] if f["role"] == "bed")
    assert numpy.allclose(mesh.triangles[bed["start"]:bed["end"], :, 2], 0, atol=0.01)

def test_kit_has_no_role_map(tmp_path):
    folder = a_part_in_pieces(tmp_path)
    cad.main(["build", str(folder), "--print-ready"])
    assert not list((folder / "out").glob("*.roles.json"))
    assert "roles" not in json.loads(next((folder / "out").glob("*.print.json")).read_text("utf-8"))

def test_mesh_over_the_cap_has_no_role_map(tmp_path, monkeypatch):
    monkeypatch.setattr(roles, "ROLE_MAX_TRIANGLES", 10)
    folder = a_mesh_part(tmp_path)
    cad.main(["build", str(folder), "--print-ready"])
    assert not (folder / "out/part.roles.json").exists()

def test_zone_touching_a_cosmetic_face_is_flagged():
    # a hole close to an outer wall: the grown box reaches the cosmetic face
    ...
    assert zones[0]["touches_cosmetic"] is True
```

- [ ] **Step 2: Run** `uv run pytest tests/test_rolemap.py tests/test_build_manifest.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement**: `_build` clears marks before `run_model` and drains them after (as the style log is drained); `_make_part` keeps the `FaceMesh` from `export_all`, turns it with the `PRINT_DOWN` transform in memory (never re-reads the STL for the 3MF), classifies with the turned down vector `(0, 0, -1)`, reorders, writes the 3MF and the sidecar, and passes `roles` to `build_manifest`. The sidecar is written only with `--print-ready` (like the manifest) and removed as stale on every build. Mesh-valued parts use `from_mesh` and are skipped over `ROLE_MAX_TRIANGLES`.
- [ ] **Step 4: Run** `uv run pytest -q -m "not slow"` and `uv run cad.py build --all`. Expected: PASS. Create `changes/feat-part-compiler.md` with an Added line for the sidecar and the optional manifest key (later tasks append their lines).
- [ ] **Step 5: Commit** `Write the role map sidecar and reference it from the manifest`.

### Task 5: Seam channel feature

**Files:**
- Create: `cadlib/seams.py`
- Test: `tests/test_seams.py`
- Modify: `.claude/skills/cad/SKILL.md` (one line in the helpers list)

**Interfaces:**
- Consumes: `roles.mark_tool` (Task 2), `Profile`.
- Produces: `def seam_channel(height: float, p: Profile, *, width: float | None = None, depth: float | None = None) -> Part`: a vertical square groove tool (top at Z=height, bottom at Z=0, cut into a face lying in the XZ plane at Y=0, extending into -Y), width and depth default to `3 * p.nozzle_mm`, refused (`ValueError`) under `2 * p.nozzle_mm`. Its faces are marked `seam` (concave planes cannot be signature-matched, so the tool registers a positional mark that `classify` resolves after the model moves it: the tool returns a `SeamTool` whose `.at(loc)` both moves it and records the location; plain `Pos * tool` is refused by a clear error in `classify` notes when the seam mark finds no face).

- [ ] **Step 1: Write the failing tests**

```python
def test_seam_channel_faces_are_seam(profile):
    tool = seams.seam_channel(20, profile)
    part = Box(30, 30, 20, align=(Align.CENTER, Align.MIN, Align.MIN)) - tool.at(Pos(0, 0, 0))
    rm = roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))
    w = 3 * profile.nozzle_mm
    assert rm.areas()["seam"] == pytest.approx(3 * w * 20, rel=0.02)

def test_too_narrow_channel_is_refused(profile):
    with pytest.raises(ValueError):
        seams.seam_channel(20, profile, width=profile.nozzle_mm)
```

- [ ] **Step 2: Run** `uv run pytest tests/test_seams.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `cadlib/seams.py` and the positional seam mark in `roles`.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `Add the seam channel feature`. (Switching `calibration/quality-seam` to it waits for cad-workshop PR #61 to land in `dev`; note it in the changes fragment as a follow-up.)

### Task 6: Geometry rules: bed chamfer and teardrop holes

**Files:**
- Create: `cadlib/rules.py`
- Modify: `cad.py` (`_build` applies rules after `run_model`, before export), `cadlib/config.py` + `printer.toml` (`[rules] bed_chamfer_mm = 0.4`, `teardrop_max_d_mm = 20.0`)
- Test: `tests/test_rules.py`

**Interfaces:**
- Consumes: `Mark`, `drain` results (Task 2), `finish.bevel`, `Profile`.
- Produces:
  - `RULE_NAMES = ("bed_chamfer", "teardrop", "sacrificial_bridge", "overhang_chamfer")`
  - `def apply_rules(shape: Shape, down: tuple[float, float, float], marks: list[Mark], p: Profile, off: frozenset[str]) -> tuple[Shape, list[str]]` (the list is the report lines, one per applied or skipped rule, e.g. `"bed chamfer 0.4 mm on 4 edges"`, `"teardrop on 2 holes"`, `"bed chamfer skipped: OCCT refused, geometry unchanged"`)
  - Model attribute `RULES_OFF = {"bed_chamfer", ...}` (optional set of rule names), validated against `RULE_NAMES` with a `UserError` naming the bad entry.

Rules in this task:
- **bed_chamfer**: edges of the bed faces (as `classify` finds them for `down`) get a 45 deg `finish.bevel` of `p.bed_chamfer_mm`, except edges shared with a face matched by a `mating` mark (the spec: not on mating faces without the owner's say).
- **teardrop**: concave cylindrical faces whose axis is horizontal for `down` (within 1 deg), whose angular span is >= 300 deg (a full hole, so holes already drawn with `up=` are left alone) and whose diameter is <= `p.teardrop_max_d_mm`, and not `thread`, get a 45 deg roof prism cut along the hole's axis over the face's extent, pointing against `down`.

- [ ] **Step 1: Write the failing tests**

```python
def test_bed_chamfer_on_a_plain_box(profile):
    out, lines = rules.apply_rules(Box(20, 20, 10), (0, 0, -1), [], profile, frozenset())
    assert out.volume == pytest.approx(20 * 20 * 10 - 4 * 20 * profile.bed_chamfer_mm**2 / 2, rel=0.01)
    assert any(l.startswith("bed chamfer") for l in lines)

def test_no_bed_chamfer_next_to_a_mating_face(profile): ...
def test_teardrop_on_a_horizontal_hole(profile):
    part = Box(20, 20, 20) - Rot(0, 90, 0) * Cylinder(3, 20)
    out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, frozenset({"bed_chamfer"}))
    assert out.volume < part.volume
    assert "teardrop on 1 hole" in lines

def test_existing_up_teardrop_left_alone(profile):
    part = Box(20, 20, 20) - fasteners.clearance_hole("M3", 20, profile, up=(0, 0, 1)).rotate(Axis.Y, 90)
    _, lines = rules.apply_rules(part, (0, 0, -1), [], profile, frozenset({"bed_chamfer"}))
    assert not any(l.startswith("teardrop on") for l in lines)

def test_turned_part_uses_down(profile):
    _, lines = rules.apply_rules(Box(20, 10, 5), (1, 0, 0), [], profile, frozenset({"teardrop"}))
    assert "bed chamfer 0.4 mm on 4 edges" in lines

def test_refused_chamfer_keeps_geometry(profile, monkeypatch):
    monkeypatch.setattr(finish, "bevel", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("OCCT")))
    out, lines = rules.apply_rules(Box(20, 20, 10), (0, 0, -1), [], profile, frozenset())
    assert out.volume == pytest.approx(4000) and any("skipped" in l for l in lines)

def test_unknown_rule_name_is_a_user_error(tmp_path): ...
```

- [ ] **Step 2: Run** `uv run pytest tests/test_rules.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `cadlib/rules.py`, the profile fields, and the `_build` call (rules run on B-rep parts only; mesh parts get a report line "geometry rules: mesh part, skipped"). The build report gets a `rules` section with the lines.
- [ ] **Step 4: Run** `uv run pytest -q -m "not slow"` and `uv run cad.py build --all`. Expected: PASS. Parts whose volume changes are expected (bed chamfer everywhere); list the parts whose build now fails, if any, in the report.
- [ ] **Step 5: Commit** `Apply bed chamfer and teardrop rules`.

### Task 7: Geometry rules: sacrificial bridge and overhang chamfer

**Files:**
- Modify: `cadlib/rules.py`, `cadlib/fasteners.py` (counterbore and nut pocket register a bridge candidate mark), `tests/test_rules.py`

**Interfaces:**
- Consumes: Task 6 `apply_rules`; `fasteners._stepped_layers` / the existing `"sacrificial"` membrane code.
- Produces:
  - `roles.Mark` gains no fields: the bridge candidate is a separate registry `rules.bridge_candidate(tool: Shape, *, through_d: float, source: str) -> Shape` called by `counterbore_hole` and `nut_pocket` when `bridge is None`.
  - **sacrificial_bridge**: for a candidate whose step annulus faces `down` (an upside-down counterbore after orientation), union a membrane of two layers (`2 * p.layer_mm`) closing the through hole at the step, like `bridge="sacrificial"` does. Report line `"sacrificial bridge on N counterbores (drill or push through after printing)"`.
  - **overhang_chamfer**: fillet faces (cylindrical or toroidal blend faces between two others) whose lowest normal points more than 45 deg below horizontal for `down` are removed with `BRepAlgoAPI_Defeaturing` and the restored edge gets a `finish.bevel` of the fillet radius. On any OCCT failure the original fillet stays and the report says so.

- [ ] **Step 1: Write the failing tests**: `test_upside_down_counterbore_gets_membrane` (membrane volume ≈ π·(d/2)²·2·layer within 5 %), `test_counterbore_with_bridge_argument_left_alone`, `test_counterbore_facing_up_left_alone`, `test_bottom_fillet_becomes_chamfer` (a box with a 3 mm fillet on a bottom edge, down -Z: the face count of cylinders drops by one, volume within 2 % of the chamfered box), `test_top_fillet_stays`, `test_defeaturing_failure_keeps_fillet`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q -m "not slow"` and `uv run cad.py build --all`. Expected: PASS.
- [ ] **Step 5: Commit** `Apply sacrificial bridge and overhang chamfer rules`.

### Task 8: Role-aware orientation

**Files:**
- Modify: `cadlib/orient.py` (`evaluate`, `rank_orientations`, `Orientation`), `cad.py` (`cmd_orient` passes roles and `LOAD_DIR`)
- Test: `tests/test_orient.py` (extend)

**Interfaces:**
- Consumes: `FaceMesh`, `Mark`, `classify` (Task 2).
- Produces:
  - `def evaluate(mesh, down, profile, roles: tuple[FaceMesh, list[Mark], Shape | None] | None = None, load_dir: tuple[float, float, float] | None = None) -> Orientation`; `rank_orientations(mesh, profile, roles=None, load_dir=None)`.
  - `Orientation` gains `cosmetic_on_bed: float` (share of cosmetic area that would be bed), `seam_reach: float` (share of the part's height where a hidden or seam face exists), `load_across_layers: float` (|cos| between `load_dir` and `down`).
  - New constants: `PENALTY_COSMETIC_BED = 30`, `PENALTY_NO_SEAM_ZONE = 10`, `PENALTY_LOAD = 20`; score adds `PENALTY_COSMETIC_BED * cosmetic_on_bed + PENALTY_NO_SEAM_ZONE * (1 - seam_reach) + PENALTY_LOAD * load_across_layers`. Without roles and load the score is exactly today's.
  - Optional model attribute `LOAD_DIR = (x, y, z)` (validated: a non-zero vector).

- [ ] **Step 1: Write the failing tests**: `test_score_unchanged_without_roles` (all existing orient tests pass unchanged, plus one equality check on a sample mesh), `test_cosmetic_face_kept_off_the_bed` (a plate whose one big face is marked `cosmetic` by override and the other `hidden`: the best orientation puts the hidden face down), `test_seam_zone_reachable` (a part with a seam channel on one side: orientations where the channel runs vertically rank above ones where it lies flat), `test_load_dir_prefers_layers_along_the_load`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.** For each candidate `down`, `classify` is re-run only for the bed (the other roles do not depend on `down`), so a part is classified once plus one bed pass per candidate.
- [ ] **Step 4: Run** `uv run pytest tests/test_orient.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `Score orientations by roles and load direction`.

### Task 9: Quality checks: small layer area, tall thin walls

**Files:**
- Modify: `cadlib/checks.py` (`check_mesh` gains two checks)
- Test: `tests/test_checks.py` (extend)

**Interfaces:**
- Consumes: `to_manifold`, `CrossSection` slices as `find_islands` uses them.
- Produces two WARN-level checks (never fail), ids `small_layers` and `thin_walls`, each with `data`:
  - `small_layers`: slices every `p.layer_mm`; a layer is small when its section area is under `SMALL_LAYER_AREA_MM2 = 200`; WARN when small layers are over `SMALL_LAYER_SHARE = 0.25` of all layers. Message (English, as the other checks): `"N of M layers are under 200 mm2: the slicer slows them for cooling and the wall may band; print several copies or add a sacrificial tower"`. `data = {"small": N, "layers": M}`.
  - `thin_walls`: a section region that vanishes under `offset(-1.5 * p.nozzle_mm)` is thin; WARN when thin regions stack over a height above `TALL_THIN_RATIO = 10` times `3 * p.nozzle_mm`. `data = {"height_mm": h, "z_mm": [z0, z1]}`.

- [ ] **Step 1: Write the failing tests**: `test_small_column_warns` (an 8x8x40 column on a 20x20x1 base: `small_layers` WARN), `test_big_box_no_small_layers`, `test_tall_thin_fin_warns` (a 0.8 mm fin 30 mm tall on a base), `test_short_thin_fin_ok` (same fin 3 mm tall), `test_manifest_checks_block_unchanged` (the manifest `checks` keys stay exactly as today).
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `uv run pytest -q -m "not slow"`. Expected: PASS.
- [ ] **Step 5: Commit** `Warn about small layers and tall thin walls`.

### Task 10: Docs, changes fragment, full build

**Files:**
- Modify: `.claude/skills/cad/SKILL.md` (roles API: `roles.mark`, `seams.seam_channel`, `RULES_OFF`, `LOAD_DIR`, the role report), `.claude/skills/cad/references/design-knowledge.md` (one short section: roles, why fits stay in helpers, the cosmetic-zone caveat from the spike), `templates/part_model.py` (commented `RULES_OFF` and `LOAD_DIR` lines), `changes/feat-part-compiler.md`
- Test: none new

- [ ] **Step 1:** Write the docs. The changes fragment lists Added (per-face tessellation, roles and sidecar, rules, seam channel, orientation terms, two checks) and Changed (bed chamfer now applied by default on rebuild, how to turn it off).
- [ ] **Step 2: Run** `uv run pytest -q` (full, including slow) and `uv run cad.py build --all`. Expected: PASS. Paste both summary lines into the report.
- [ ] **Step 3: Commit** `Document part roles and compiler rules`.
