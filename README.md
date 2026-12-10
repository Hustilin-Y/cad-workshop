# CAD workshop

[![tests](https://github.com/Hustilin-Y/cad-workshop/actions/workflows/tests.yml/badge.svg)](https://github.com/Hustilin-Y/cad-workshop/actions/workflows/tests.yml)

Parametric parts and remixes of other people's models for 3D printing on a Bambu Lab P2S. Models are written as code (build123d, manifold3d), built with one command, checked, and delivered as STEP, STL and 3MF with a PNG preview. You print them yourself: open the file in Bambu Studio.

It works best through Claude Code: open this folder and ask, for example, "make a holder for …" or "rework this STL: …". The workflow is in the skill [.claude/skills/cad](.claude/skills/cad/SKILL.md) and in [CLAUDE.md](CLAUDE.md).

## Setup

All it needs is [uv](https://docs.astral.sh/uv/). It installs Python 3.12 and the packages inside the project folder:

```bash
uv sync
```

```bash
uv run pytest
```

`uv run pytest` runs everything, a few minutes on the PC. The heaviest style tests (every dialect of the hanger kit, the long-span splits, every cantilever variant, the build-time budgets) are marked `slow`: `uv run pytest -m "not slow"` leaves them out for a quick round. The build-time budgets are wall-clock asserts tuned on the PC: on a slower machine set `CAD_PERF_FACTOR=3` to give them three times the time, or `CAD_SKIP_PERF=1` to skip them.

The first run after installing can take a few minutes on Windows while Defender scans the new files. After that a build takes seconds.

## Commands

| Command | What it does |
|---|---|
| `uv run cad.py new part <name>` | create `parts/<name>/` from the template |
| `uv run cad.py new remix <name> <file>` | create `remix/<name>/`: the original is copied into `source/` read-only, and `inspect` runs right away |
| `uv run cad.py build <folder>` | build: STEP, STL, 3MF, PNG, the 3D preview and the check report in `<folder>/out/` |
| `uv run cad.py build <folder> --topo` | a load-driven part (`cadlib.topology`): the full optimisation instead of the preliminary one, frozen in `topology.npz` |
| `uv run cad.py mesh-preview <folder>` or `--all` | the light 3D preview (`out/<name>.preview.bin`) from built 3MFs, without rebuilding |
| `uv run cad.py build --all` | build every model, one line each; the failures in full |
| `uv run cad.py preview <folder or file>` | only the PNG (`--section x/y/z` adds a section). A part in colours is drawn as one body, a part in pieces is refused (`build` draws each piece) |
| `uv run cad.py check <file>` | checks of any STL, 3MF or STEP, someone else's too |
| `uv run cad.py inspect <file>` | size, volume, bodies, base, flat faces |
| `uv run cad.py orient <folder or file>` | best sides to print on: a table, a PNG of each and the `PRINT_DOWN` line to use. A part in colours is ranked as one body, a part in pieces is refused |
| `uv run cad.py coupon <feature>` | a calibration coupon in `calibration/coupons/out/`: `hole`, `press`, `slide`, `magnet` (`--size 5x4,10x3`, default 5x4, 6x2, 10x3), `thread` (`--size M8`), `leak` (walls of 2, 4, 6 perimeters for `watertight_lines`), `bend` (`--series A`, `B` or `C`: five bars for a bucket of water, the plastic's strength as printed), `shaft` (`--size pot-6d`: bores for a real shaft), `snap` (arms bent to a stop at 1 to 4% strain: the plastic's snap-fit strain), `friction` (ramps at 10 to 35° and a block: the plastic's `friction_mu`), `detent` (swivel rotors with notches 0.60 to 1.05 mm deep: `detent_depth_mm`), `pilot` (`--size M3`: self-tapping pilot holes 2.4 to 3.0 mm for `cadlib.fasteners` `SELF_TAP_D`); `--from/--to/--step` set the range: at most 30 values, each within 0..2 mm (what bambu-mcp takes), checked before the coupon is built |
| `uv run cad.py probe <folder>` | a fit probe: builds the part print-ready, then cuts it to the zones of its mating and thread faces (`out/<name>.roles.json`, grown by `zone_margin_mm`; `--margin` adds more, `--height` keeps only the lowest so many mm of each piece, a few turns of a long thread) and writes `out/<name>-probe.3mf`, its PNG and its print manifest with the part's own slicer settings (no manifest when a piece fails its checks: exit 1). Print it first and try it on the mating object: a few grams and minutes instead of the whole part |
| `uv run cad.py names <folder> <list> [--param NAME]` | one model, a list of texts: a copy per value with that text in the parameter, each checked as a kit part, all laid out on as few plates as fit, one `out/<NAME>-names.3mf` and one manifest (see [Personalised items](#personalised-items)) |
| `uv run cad.py kit <folder>` | a set of parts in one 3MF for Bambu Studio: every part its own object, turned with `PRINT_DOWN` on the bed, a plate each (as `<folder>/kit.py` lists them; parts that don't fit the bed together are first turned in plan (long sides along X, then Y), and only then split onto more plates; the build says which). Each part gets the same checks as `build`, a remix's original and `EXPECTED_VOLUME_DELTA` included; only the 3MF re-check and FEA are build-only. Then a DFA summary: the part count against the parts that say in `SEPARATE_BECAUSE` why they are separate (`moves`, `material`, `assembly`, `print`; the base part, first in `kit.py`, always counts), bought parts from `FASTENERS = {kit: {fastener: count}}` in `kit.py`, a warning on two different parts of nearly the same size and volume unless one says in `DISTINCT_BY` what tells them apart, and a warning on a part under 6 mm long or 2 mm thick (hard to pick up and place) |
| `uv run cad.py order new <slug>` | open a customer order `orders/<yyyy-mm-dd>-<slug>/` (`--customer NAME`), see [Orders](#orders) |
| `uv run cad.py order list` | every order: id, status, customer, deadline, parts |
| `uv run cad.py order quote <id> [--dry-run]` | the order's price from `printer.toml` `[pricing]` and the parts' `HARDWARE` at `hardware.toml` prices, written to `quote_uah`, see [Orders](#orders) |
| `uv run cad.py order sheet <id>` / `order approve <id> [--words TEXT]` | the customer's approval sheet (a PNG) and the recorded yes, see [Orders](#orders) |
| `uv run cad.py assembly <folder>` | the parts of a set put together as in use (`ASSEMBLY = {name: [(part folder, (dx, dy, dz)), ...]}` in `<folder>/kit.py`): `out/<name>.assembly.png` and the Mini App's 3D preview, to see how they fit before printing. A part in colours is drawn as one body, a part in pieces is refused |

Build flags:
- `--nozzle 0.6`, `--material petg`: another nozzle or plastic for one build.
- `--set NAME=VALUE` changes a model parameter for one run without editing the file: `--set WIDTH=45 --set LOGO=False`, or a shared module's, `--set hanger.ROUND_R=2`. A parameter computed from a set one at import (`OUTER_FILLET = INNER_FILLET + THICKNESS` at the top of the model) is computed again, and the build prints `recomputed OUTER_FILLET = ...`; one also given with `--set` keeps the given value.
- `--print-ready` exports STL and 3MF turned so the `PRINT_DOWN` side lies on the bed: open them in the slicer and print as they are. STEP keeps the design orientation.

## Adding a part

1. `uv run cad.py new part phone-stand`
2. In `parts/phone-stand/model.py` set the parameters at the top (mm) and the geometry in `build(p)`. Take clearances from `p` and screw holes from `cadlib.fasteners`; for a size in `_validate` or your own geometry use its sizes with the clearance already in (`clearance_d`, `cbore_d`, `csk_d`, `nut_flats`, `nut_corners`, `wood_clearance_d`, `wood_head_d`) instead of adding `p.hole_clearance_mm` by hand, and pass `p=p` to `internal_thread_tube` with the nominal thread size. A thread under M8 or with a pitch under 1 mm builds with a warning to print the `thread` coupon at that size first (`tested=True` once it passed). A hole or nut pocket that lies along the bed takes `up=` (the bed's up in the tool's axes, before you turn it) and gets a 45° roof, a counterbore or nut pocket that opens onto the bed takes `bridge="stepped"` (or `"sacrificial"`) so the layers above it bridge cleanly. Two checks for `_validate` or the end of `build`: `check_engagement(size, depth)` wants a screw into plastic at least 2 × its diameter deep (`self_tap_hole` warns in the report when its pilot is shorter), and `check_screw_access(body, mouth, into, size)` wants 16 mm from a screw's axis to any wall on the screwdriver's way in (the way flares at 45° from the hole's mouth, so a low fillet beside it is fine, a tall wall is not). A blind hole something is pressed into takes `vent=True` (`insert_hole`, `locate.press_holes`, `magnets.pocket`, `shafts.bore`): a groove down its wall, two lines wide, lets the trapped air out so the pin, magnet or shaft goes all the way in. Example: [parts/example-bracket](parts/example-bracket/model.py).
3. `uv run cad.py build parts/phone-stand`, look at `out/phone-stand.png` and the report.
4. Open `out/phone-stand.3mf` (or the STL) in Bambu Studio, check it shows no mesh warnings, then print.

## Reworking someone else's model

1. `uv run cad.py new remix holder-fix C:\Users\<you>\Downloads\holder.stl`
2. Put the link, the author and the licence into `remix/holder-fix/SOURCE.md`. The build reports it in a `Licence` line and warns when it forbids commercial use or changes (CC BY-NC, CC BY-ND, a platform's standard digital file licence, all rights reserved) or is missing. `order list` flags an order with such a remix among its `parts`. Both are warnings only: nothing is blocked, the owner decides.
3. In `remix.py` describe the edits with `cadlib.mesh`: `subtract` (holes, slots), `add`, `cut`, `scale`, `rotate`, `mirror`. Example: [remix/example-stub](remix/example-stub/remix.py).
4. `uv run cad.py build remix/holder-fix`. The report compares the result with the original and checks that the original itself is unchanged.

Other people's files in `remix/*/source/` never go into git, and neither does an archive or model file (`.zip`, `.3mf`, `.stl`, `.step` and the like) dropped anywhere else under `remix/`: bring it in with `new remix`.

## Style

`cadlib.style` gives visible parts an architectural look and keeps them printable: every opening and lattice cell is built to print without support (nothing steeper than 45°, bridges no longer than `max_bridge_mm` in [printer.toml](printer.toml) and anchored at both ends).

Five dialects, chosen with the `STYLE` parameter at the top of a model (`--set STYLE='gaudi'` tries one without editing):

| Dialect | Look |
|---|---|
| `gothic` | pointed arches, flying-buttress struts, nervure ribs in relief, a finial, chamfered edges |
| `gaudi` | catenary curves and large soft roundings |
| `hitech` | trusses with round joints, a triangle lattice, crisp thin members |
| `parametric` | hex lattice with bars that thicken where the load is |
| `biomech` | a generic sci-fi biomechanical look: irregular organic cells with tendon-like bars, flowing rounded silhouette |

The toolkit, for any part you compose yourself:
- `lattice.lattice(region, p, kind="hex"|"tri"|"organic")`: cutters for a flat region (organic cells are seeded Voronoi-like, so every build is the same). The bars are graded by any `field(x, y, z) -> 0..1`, called with the world coordinates of each cell centre, so a stress field sampled on the part plugs in unchanged.
- `strip.strip_lattice(centre, widths, p, kind="organic"|"tri"|"oval"|"hex"|"arch", border=, cell=, bar_min=, bar_max=, field=, skip=)`: cells chained along a beam drawn by `members.curved_beam(centre, widths)`, so a member 20-30 mm wide is openwork all along, round its bends too, where `lattice` (made for wide panels) leaves it mostly solid. The count across follows the width (one row in a narrow member, more in a wide one); `organic` is Voronoi pebbles (biomech), `tri` a Warren truss (hitech), `oval` a chain of ovals (gaudi), `hex` a honeycomb (parametric), `arch` a row of pointed lancet windows (gothic). `strip.moment_field(load_at, load_dir, reach)` grades the bars by the bending moment a load puts on each point, so they thicken where the beam works hardest; `strip.l_centre` and `strip.densify` draw an L or any polyline as a smooth centreline. Lay the elevation on the bed: the cells are straight through-cuts.
- `outline`: `arch` (pointed, round, catenary, oval) and `opening`. An opening in a wall that stands upright in print gets its roof clipped to 45° (upright organic holes use a 46° tent instead).
- `members`: tapered and curved beams, trusses, relief ribs.
- `joints`: a `dovetail` with a snap detent. The slide axis is vertical in print and the socket mouth faces up.
- Dropped or shrunk cosmetics are listed in the build report as "Style" lines.

Two archetypes (whole-part generators) on top:
- Cantilever bracket: [parts/example-styles](parts/example-styles/README.md), `uv run cad.py build parts/example-styles --set STYLE='biomech'`. Keyhole slots for wall mounting.
- Hanger kit: [parts/example-hanger-kit](parts/example-hanger-kit/README.md), `uv run cad.py kit parts/example-hanger-kit`. A mount and two arms joined by dovetails, one object each in the 3MF. An arm longer than the bed is split automatically into dovetailed segments.

Results stay B-rep, so STEP is exported. The strict printability helpers live in `tests/style_checks.py` and run in the tests only: the build checks below are unchanged. In the print orientation, at most 1 mm² of faces steeper than 45° outside a 1 mm bed band, where horizontal patches anchored at both ends with a span up to `max_bridge_mm` count as bridges. Minimum wall: rays cast inward from surface samples (about four per mm²) measure the wall only where they leave through an opposite face (normals within about 37° of antiparallel, so corners and fillets are not walls), and at most 1 mm² of surface may be thinner than 0.95 × `min_wall_mm`.

## Checks in a build

1. The mesh is closed and manifold, with no degenerate triangles. **Error.**
2. The volume is above 0; the number of bodies is as expected. Volume ≤ 0 is an **error**, extra bodies a warning. Several identical bodies are a warning of their own: declare `COPIES` instead (see [Copies of one part](#copies-of-one-part)). A sealed cavity inside (an inward-facing shell) is a warning of its own, not a body: the slicer fills it with supports or traps air, so vent it or fill it.
3. The part fits the 256 × 256 × 256 bed with a 5 mm margin. **Error.**
4. Plausible scale: the size is between 5 and 1000 mm. Otherwise a warning: the model may be in inches or metres.
5. Support, warnings:
   - there is a flat base, and under a tall part it isn't too narrow (less than 10% of the footprint while the part is taller than twice the width of the contact patch: it tears off or tips over);
   - every body stands on the bed;
   - no islands: places where a layer starts in the air, as a slicer sees them. A small island that joins the part within 1 mm is only mentioned.
   - no ceilings: flat undersides (within 20° of facing down) over air, wider than twice `max_bridge_mm` both ways. A slab that sticks out sideways from a wall is no island and can be a small share of the area, yet it prints only on supports.
6. Share of overhangs steeper than 45°; above 25% it's a warning.
   Round ceilings: the top of a hole lying along the bed, steeper than 45° (a cylinder's inside, found by its concave edges, so rounded undersides don't count). Up to Ø6 it's mentioned (screw holes bridge with a little sag), wider it's a warning. A teardrop roof (`up=` on the `cadlib.fasteners` tool) clears it. Shown only when found, judged in the print orientation.
   Open shell: a box-like tray, as printed, with only a rim at one end and a floor at the other (round cups are left out: a closed ring is stiff in twist). An open box twists easily, so it's mentioned with the cures: a lid that locates on it, X ribs, corner gussets or an inner flange at three corners. Shown only when found.
7. For a remix: the change in volume and size against the original, and the original's hash.
8. Print quality, warnings only: `small_layers` when over a quarter of the layers have a section under 200 mm² (the slicer slows them down to cool, which shows on the surface), and `thin_walls` when regions thinner than 3 nozzle widths (they vanish under an offset of 1.5 nozzle widths) stack taller than 10 times that width (a fin or a pin that wobbles while it prints). Both share one sliced section of the part with the islands check. They stay out of the print manifest's `checks` block.

Checks 3, 5, 6 and 8 are judged in the print orientation. If a model is printed on a side other than its bottom in the file, `model.py` sets `PRINT_DOWN = "-y"` (the side that goes on the bed); for someone else's file use `check <file> --down -y`. The files themselves are not turned (unless you build with `--print-ready`).

The report ends with the weight: grams of plastic at the infill share from `printer.toml` (shells + infill, about ±20% of the slicer's figure) and the solid mass as an upper bound. With `price_per_kg` set for the material it also shows the cost.

If any **error** check fails, `build` exits with code 1.

## Face roles and geometry rules (the part compiler)

Every face of a part gets a role: `bed` (on the build plate), `mating` (meets another part, with a fit: `press`, `slide` or `free`), `thread`, `cosmetic` (seen, the default), `hidden` (no outside ray reaches it) or `seam` (where the slicer should hide its seams). The `cadlib` helpers (`fasteners`, `magnets`, `shafts`, `threads`, `locate`, the coupons) tag the cylinders, cones and threads they cut, wherever the model moves them, and the strips between a thread's turns count as thread too. Planar faces are never matched, so a planar fit (a D-shaft flat, a nut pocket, a square bore) is marked by the model: `roles.mark(faces, "mating", "slide")`. `cadlib.seams.seam_channel(h, p).at(loc)` cuts a vertical groove whose walls are `seam`. A mesh part (a remix, a topology mesh) gets roles by regions of nearly flat neighbours instead of faces. Every build of a single part reports a `Roles` line with the area per role and the classifier's notes (a mark that matched no face, two fits on one hole).

`build --print-ready` also writes the role map `out/<name>.roles.json` beside the 3MF (schema 1, UTF-8, sorted keys): the 3MF's triangles come face by face in role order, and the sidecar gives each face its triangle range (`start`, `end`), role, fit, area and the reason for its role, the area per role, the classifier's notes and a reinforce zone per group of `mating` or `thread` faces (its box grown by `[rules] zone_margin_mm`, flagged `touches_cosmetic` when it reaches a cosmetic face). Parts in pieces, kits and parts over 300 000 triangles or 4 000 faces (mesh regions) get no role map, and the report says why.

The build also applies four geometry rules to every B-rep part after `build(p)` and before export, lying on `PRINT_DOWN`, and lists what each did in `Rules` lines:

- `bed_chamfer`: a `[rules] bed_chamfer_mm` (0.4) chamfer on the edges of the bed faces against the elephant's foot, never next to a `mating` or `thread` face. A part with over 300 bed edges (a lattice) is left sharp, and so is one where OCCT refuses more than 24 of a body's edges at once.
- `teardrop`: a 45° roof pointing up on horizontal holes up to `[rules] teardrop_max_d_mm` (20), so they print without support. Press and slide holes, threads and holes drawn with `up=` stay as they are, and a roof with less than `min_wall_mm` above it is skipped.
- `sacrificial_bridge`: a counterbore or nut pocket cut without `bridge=` whose step faces down on the bed gets a two-layer membrane over its screw hole, drilled or pushed through after printing.
- `overhang_chamfer`: a fillet facing down more than 45° becomes a 45° chamfer (a convex one tangent to its arc, so the part loses no material), never at a `mating` or `thread` face.

A model turns rules off with `RULES_OFF = {"bed_chamfer", "teardrop"}` (any of the four names). A rule OCCT refuses leaves the geometry as it was and says so. `EXPECTED_VOLUME_DELTA` checks the model's own edit, the rules' volume left out.

## Tolerances and calibration

Tolerances and the nozzle (0.2 / 0.4 / 0.6 / 0.8) and plastic (PLA, PETG, ABS, ASA, TPU) profiles are in [printer.toml](printer.toml). The values are starting points. To fit them to your printer, print the tolerance gauge (`uv run cad.py build calibration`) for plastic-in-plastic fits and the fit-test plate (`uv run cad.py build calibration/fit-test`) for screws, shafts and threads against metal, and follow [the instructions](calibration/README.md). For any single fit, `uv run cad.py coupon <feature>` makes a labelled step series of it ([calibration/coupons](calibration/coupons/README.md)); the build names the `printer.toml` key the result goes to. Magnet pockets (`cadlib.magnets`) use `magnet_fit_mm` on the magnet's nominal diameter.

What a part carries: `LOADS = [{"kg": 5, "at": (120, 0, 10), "dir": "-z", "class": "held"}]` (or `"n": 50`) and `SUPPORT = "-x"` (a cantilever held at its -X end) or `("-x", "+x")` (a beam on two supports). The build cuts the mesh square to the beam axis all along the beam (up to 400 sections, clear of a 12-layer band at a held end), takes each section's second moments and the largest bending stress from the full moment r × F plus the pull along the axis, and compares it with the plastic's tensile strength in `printer.toml` (Bambu data sheets: along the layers X-Y, across them Z, by the angle between the beam axis and the print's up from `PRINT_DOWN`). The `Load` line gives the safety factor: WARN under `[loads] safety_factor` (3), FAIL under 1. `Layers` warns when the bending pulls the layers apart and names a `PRINT_DOWN` that lays the beam flat, `Creep` warns for PLA under a held load. It is a beam estimate (`cadlib/loads.py`): no deflection or stress raisers at holes and corners. TPU has no strength data, so its loads are not checked.

A load's `"class"` says how long it acts: `short` (the default, the report says so), `repeated`, `held` (months; `"held": True` is the same) or `cyclic` with `"cycles": N`. Each class may use a share of the strength (`[loads.duration]`: 1, 1, 0.3, and 0.2 at a million cycles, 0.1 for PLA, Basquin in between; the held and cyclic shares are unverified), every load counts as its force over its share. Across the layers the check takes the data sheet's Z strength times `k_z_asprinted` (0.75 until the `bend` coupon's series B measures it). The section is the printed shell, not a solid: walls, top and bottom skins and infill from the print goal's weakest variant in bambu-mcp (`[shell.<goal>]`, `cadlib/shell.py`), the infill counting by its stiffness only. A compressed slender beam gets a `Buckling` line (Euler, K = 2 for a cantilever). Sharp inside corners, or ones with a fillet under about half the wall, get a `Corners` warning with their positions.

`build <part> --fea` adds a finite element check (`cadlib/fea.py`, the optional `uv sync --group fea`: scikit-fem, pyamg, pytetwild, pyvista): quadratic tetrahedra, the held end clamped, the stress normal to the layers against the Z strength and the larger one in the layer plane against X-Y, a 99.5th percentile away from the clamp, the loads and the inside corners, on two mesh sizes. It takes minutes on a real part, so the result is cached in `out/<name>.fea.json` (solved again when the mesh, the loads, the layer, the `[fea]` settings or the plastic's stiffness or strengths change, a measured `k_z_asprinted` too); a plain build and `build --all` never run it.

Load-driven style (`cadlib.structure`, deprecated: a new styled load-driven part goes through `tp.styled`, below): `cantilever_for_load("hitech" | "gaudi", spec, p)` lays the bracing out for `spec.load_n` at the tip instead of by proportions. hitech gets the least-volume truss (a ground-structure linear programme, Michell's optimum; the arm is its top chord), each bar sized for strength and buckling; gaudi gets a strut on the line of thrust (the moment analogy: Hooke's hanging chain turned over, with the strut's own weight), as wide as its force needs. The arm's `root_t` starts at least as wide as the widest bar and is raised once or twice towards the safety factor of the beam estimate; a style note warns when it is not reached. A load that needs bars wider than the arm is refused with what to change. A shelf bracket, whose load may stand anywhere on the arm, takes `load_along="shelf"`: the layout carries the full load at a third, two thirds and the tip of the reach, one at a time (the arm spans between them), and prices every printed bar at least at its minimum width. hitech then gets a lattice of equilateral triangles in the triangle under the arm (`shelf_pattern="triangles"`, a cell per third of the reach, or `"isogrid"`, two), every member drawn and sized for its share of the forces, gaudi a fan of struts that only push from one heel on the wall. In `parts/example-styles`: `--set STYLE='hitech' --set DRIVEN=True`, plus `--set LOAD_ALONG='shelf'` for a shelf and `--set SHELF_PATTERN='isogrid'` for the finer lattice.

parametric and biomech are graded by the FEA instead (`cantilever_for_load("parametric" | "biomech", ...)`, needs `uv sync --group fea`): the bracket is solved with its web solid (`cadlib.fea.stress_field`, cached in `out/fea-cache/`; for a shelf the envelope of the three cases), and each cell gets the bar its stress needs (`cadlib/lattice_field.py`: the relative density a cell of the plastic needs at that stress, Gibson-Ashby, unverified until the bend coupon's series C). parametric keeps its hex; biomech's organic cells sit over a triangulated base (`lattice(..., topology="delaunay")`, a web that carries load as a truss) and stretch 1.6 times along the principal stress, so the bars run on the load path. In `parts/example-styles`: `--set STYLE='biomech' --set DRIVEN=True`.

Load-driven shape for any part (`cadlib.topology`, roadmap 7c): `tp.optimize(domain, p, LOADS, SUPPORT, keep=[...], avoid=[...], print_down=PRINT_DOWN)` decides where material goes inside any solid (a free block or the part's own outline) so the part is as stiff as it can be for its volume, and sizes that volume until a voxel stress estimate sits at the safety factor (the per-layer criterion and load classes of the checks, the plastic from `material=` or the profile) and the sag at each load's point, under the load as it acts, is within `[topology] sag_share` of its lever (its distance to the nearest support; 1%, L/100, the owner's choice) or `max_sag=` mm (`max_sag=False`: strength only). Whichever is shorter sets the volume, and the report says which. `keep` solids stay material (seats, mating faces, a shelf rest), `avoid` solids stay empty and are cut again exactly from the result (holes from `cadlib.fasteners`, a screwdriver channel). Supports may be regions (`cadlib.regions`: `hole(centre, axis, d)` holds a screw bore radially and along the screw, so one screw is a pivot and a moment needs two; `face("-x", fix="x")`, `box(lo, hi)`), and `build --fea` holds the same regions (a bore by springs on its wall, radial and along the screw, as the optimiser does). The method: SIMP on a voxel grid (our own code on numpy and scipy, a multigrid-preconditioned CG), a density filter for the thinnest member (twice `min_wall_mm`), a Heaviside projection, Langelaar's additive-manufacturing filter so every surface rests on the layer below within 45° on the `PRINT_DOWN` side (`overhang=False` turns it off), the method of moving asymptotes, load cases summed, `symmetry="y"` mirrored. The result is a smooth mesh (marching tetrahedra through Manifold, voids filled, loose islands dropped, no STEP) or, with `planar=True` for a flat part printed lying, a B-rep outline extruded through the slab, with STEP. The first build of new inputs runs a preliminary optimisation (coarse, about a minute or two), `build --topo` the full one (`[topology]` in `printer.toml`: about 10 minutes for a planar part and 35 for the 3D example on an i7-8700K, FEA correction included); both are frozen in `topology.npz` beside the model, keyed by a hash of every input (the profile's hole clearances too, so `--material petg` and the default build freeze separately), so later builds take seconds. On the workshop server set `CAD_TOPOLOGY=frozen`: a missing result is then an error instead of a long run. CI's `build --all` runs the same way, and a test checks that each example's committed `topology.npz` holds the key of every build of it that reads the file (the topology examples: the default and `--material petg`; `example-styles`: the four `DRIVEN` dialects), so a change to an example, to `printer.toml` or to anything else the key hashes needs a refreeze: build the example again (`--topo` where it held a full result) and commit the file. The voxel safety only sizes the volume: with the `fea` group, `--topo` checks its result by P2 FEA and corrects the volume once when that misses the target (the voxel estimate under-reads the tension across the layers in 3D), and `build --fea` gives the verdict for any build. The strengths stay unverified until the bend coupon prints. Examples: `parts/example-topology` (a shelf bracket from a block, printed standing on its wall plate) and `parts/example-topology-plate` (a flat shelf bracket, planar).

Planar mode works in any plane: `plane="yz"` or `"xz"` for an elevation that stands in Y-Z or X-Z (the slab's thickness along the third axis). Styled load-driven parts (roadmap 7d): `tp.styled(style, domain, p, LOADS, SUPPORT, ...)` takes the same keywords as `tp.optimize` and draws the optimised layout in a dialect (`cadlib/topology/skins/`). `hitech`: the least-volume truss inside the optimised outline (the ground-structure LP of `cadlib.structure.truss`, struts sized for strength and buckling with the safety factor, rigid joints drawn as node discs). `gaudi`: the same truss with its struts drawn as bowed arches and its ties straight, inside corners rounded; `gaudi-arches` asks for compression only and falls back to ties, with a style note, when arches alone cannot carry the load. `parametric` and `biomech`: a hex or organic lattice graded by the voxel stress (Gibson-Ashby, unverified for prints) inside an envelope sized for three times the safety and with members three cells wide; cells that need more than 80% density stay solid. In 3D, `parametric` is a gyroid sheet graded by the stress inside the envelope, a skin with a window into every channel (mesh, no STEP). `plain` is the optimised outline as is. The lattice skins are heavier than `plain` (the look costs material, the owner's call): they widen slender members just enough for one row of cells (within the design domain, said in a note) and chain cells along them (`cadlib.style.strip.strip_lattice` on the members' centrelines, found by thinning the outline), and cut a panel lattice where the outline is wide. When the optimised outline is a single bending member (a light load), hitech and gaudi let their bars reach two, four grid steps past it, at last over the whole domain, and say so. Each skin freezes its own result (the FEA correction in `--topo` checks the skinned body). `parts/example-styles` builds `--set DRIVEN=True` through `tp.styled`. `cantilever_for_load` is deprecated (a style note says so) and goes in the phase after 7d.

Skin looks (roadmap 7e). For a flat part, the skins now draw a few deliberate members instead of the raw outline:
- The frame. The optimised outline is thinned to its centrelines and reduced to key points (ends, junctions, real bends; `skins/skeleton.py`). The least-volume truss on those points keeps two or three bars, sized for force and buckling at the safety factor.
- Width. Each member is at least the style's floor (4.5% of the domain's diagonal, 7 mm on a 120 × 90 bracket) and is rounded up to 0.5 mm. The load widens it past the floor.
- The dialects:
  - `plain`: the members smooth, with rounded joints;
  - `hitech`: straight bars with node discs;
  - `hitech-warren` (an option): the same bars and an even Warren web between them, which stiffens and is decoration;
  - `gaudi`: the strut as one arch, with a straight tie.
- `parametric` and `biomech`: the same frame, with every panel it encloses filled by an even lattice. Hex cells sit on a grid shifted to keep the most whole cells. Organic cells are seeded evenly and relaxed (Lloyd), all of one size. The cell is 1.2 floors, the bars are the print minimum: the members carry the load, the panels none. A frame that encloses no panel (a post, an arm) falls back to the 7d member lattice.

Snap-fits (`cadlib.snaps`): `part, arm = cantilever(p, undercut=1.0, length=20, width=6)` makes an arm with its hook and a root block to fuse into the part (`length` runs to the load point, where the hook's crest starts; the hook and its lead-in run on beyond; the root has fillets of half the thickness); without `thickness` the arm is the thickest the plastic's allowable strain takes (`snap_strain_repeat` in `printer.toml` for snaps opened and closed often, the default; `snap_strain_once` with `repeat=False`). It bends in the layer plane: print it lying, the strain then runs along the layers. `catch(arm, p)` is the lip of the mating part. `check_snap(report, arm, material)` gives the strain against the allowable (WARN above 80%, FAIL above it, the plastics that would pass), the forces to snap in and out (Bayer's formulas) and a `Layers` warning for an arm standing up (half the strain allowed). PETG takes these strains best. The strains are unverified starting values until the `snap` coupon.

Detents and end stops (`cadlib.detent`, after Norman): `d = Detent(r, angles, p)`; `rotor -= notches(d)` cuts trapezoid notches with 45° flanks round a swivel's rim, `arm, info = detent_arm(d, length, width)` places a `cadlib.snaps` arm on the stator, tangent to the rim with its bump (45° lead and retention, so it clicks out either way) in the notch at the first angle. The arm is two walls thick by default, and one whose tapered root would run into the curving rim is refused. The notch depth defaults to `detent_depth_mm` in `printer.toml` (0.75 mm, measured with the `detent` coupon on 2026-12-03 in PLA), never under the slide fit plus the hook bite `snaps` asks for. `lug, block = lockout(r_in, r_out, turn=(from, to), p, height)` is a hard stop: the rotor's lug travels only `turn`, the stator's block fills the rest of the ring.

Bayonets (`cadlib.bayonet`, after Norman): `b = Bayonet(d, p, lugs=3, turn=30, keyed=False)`; `plug += Pos(0, 0, z) * lugs(b)` (45° undersides and 45° tops, the plug prints standing) and `socket -= Pos(0, 0, z_mouth) * slots(b)` (an entry per lug from the mouth, a channel turning clockwise seen from the mouth to an end stop, a 45° roof growing from the outer wall so the socket prints mouth up without support, a 45° lead-in round the mouth). Over the last of the turn the channel's ceiling ramps down at 10°, under PLA's friction angle, and wedges the lug: no play, and it does not unscrew itself. The model leaves `bayonet_lock_gap_mm` (printer.toml) over the lug at the end, which the print closes. Gaps are `print_in_place_gap_mm`. `keyed=True` makes the first lug half as wide again so it goes in one way only: use it only when the orientation matters. `check(b)` refuses lugs that do not fit round the rim with their travel and the ramp. Put an index mark (`cadlib.marks.index`) on both halves.

Print-in-place mechanisms (`cadlib.mechanisms`, after Sclater): `a, b = knuckle_hinge(p, length, d, knuckles=3)` is a hinge along X with its axis at d/2, both halves on the bed: knuckles alternate A, B, A, A's 45° cone pins sit in B's cone sockets (no support, no bridge), each half has a bar on the bed to fuse its leaf to, and they turn about 180° before the bars meet. The gap is `print_in_place_gap_mm` in `printer.toml`, at least one layer (`hinge_gap(p)`): 0.20 from a hinge series in PLA (0.15 had to be pushed free, 0.25 and up loose); work a new hinge free after printing. A model with one needs `EXPECTED_BODIES = 2`.

Four-bar linkages (`cadlib.linkage`, after Sclater): `fb = FourBar(ground, crank, coupler, rocker)` (pivot to pivot, mm); `kind(fb)` gives Grashof's class (crank-rocker, double-crank, double-rocker, change-point, triple-rocker), `transmission_angles(fb)` and `rocker_swing(fb)` the numbers, and `check_crank_rocker(fb)` in `_validate` refuses a crank that can't turn fully (it must be the shortest link and shortest + longest ≤ the other two) or a transmission angle under 40° (common practice, not from the book), returning the rocker's swing.

Ratchets (`cadlib.ratchet`, after Sclater): `g = layout(teeth, r, depth, p, contact_angle=)`, `ratchet_wheel(g, thickness, bore=)` (turns freely clockwise, locks counter-clockwise seen from +Z) and `pawl(g, p, arm, width, thickness, pin="M3")`, its pivot on the tangent at the contact so the arm is square to the radius, its arm clear of the tips' circle and only its nose in the tooth gap, shaped to the locking face. The face leans over the gap by an undercut with tan α > μ so the tooth pulls the pawl in (default atan(1.5 μ), μ = `snaps.FRICTION`, unverified); `check_ratchet(g)` refuses less. Plastic teeth need to be big: for finer steps use several pawls a fraction of a pitch apart.

Flexure blades (`cadlib.flexure`, Blanding): `part, b = blade(p, length, width, thickness, lay="flat" | "standing")` is a thin sheet along +X from a root block, its thickness on the print grid (whole layers lying flat, whole nozzle lines standing with the hinge line vertical) with root fillets. `check_blade(b, material, angle, cycles=10000, length_axis=, print_down=, end_load=)` refuses a bend whose stress σ = E·t/2·θ/L passes the plastic's strength along the layers times its fatigue share for those cycles (`k_cyclic_1e6`, unverified), a blade standing on its end in print (bending would peel the layers) and an end load at the Euler buckling load, and notes the stress share and the stiffness ratio 4 (L/t)². `max_angle`, `stop_gap` (where to put the limit stop) and `euler_load` give the numbers for `_validate`. PETG bends furthest; PLA hinges take only a few degrees.

Shafts (`cadlib.shafts`): `bore(shaft("pot-6d"), p, depth, fit="press")` cuts a hole for a standard shaft, `stub(...)` makes a printed shaft of the same profile. The profiles come from data sheets: `pot-6d` and `pot-6k18` (6 mm potentiometer and encoder shafts, D and 18-tooth knurled), `nema17-5d` (stepper), `n20-3d` (micro gear motor), `square-8` (door handle spindle). A bore takes the real metal shaft, so its fit has keys of its own: `shaft_press_mm` for a knob pressed on or `shaft_slide_mm` for a hub with a set screw (`set_screw="M3", hub_r=...`: a screw onto the flat and a nut pocket with a slot to drop the nut in; `min_hub_r` gives the smallest hub, a screw wider than the flat is refused, so `n20-3d` takes an M2). A printed stub is plastic and takes the printed-pin fits `press_fit_mm` / `slide_fit_mm`. Printed holes come out under size while printed pins keep close to nominal, and metal does not give, so a real shaft in a printed bore and a printed pin in a printed hole are calibrated apart. The `shaft` coupon steps the bore's clearance on the real shaft.

Contact zones: a load acts where the owner puts it, through a zone given in its `LOADS` entry. The kinds:
- `"contact": {"kind": "pad", "length": 120}`: a board resting on the part (the default kind). A flat strip of that length, centred on `at` and square to the load, across the part's thickness.
- `{"kind": "face", "size": 12}`: a push on an end face or a screw seat, a square patch.
- `{"kind": "eye", "d": 5}`: a pin or hook. A ring round `at` with a hole of Ø d plus the hole clearance, and the pin bears on the ring's loaded half. It is opt-in: a shelf that carries a board from above has a pad, not an eye.

`tp.optimize` and `tp.styled` keep the zone solid, 2.5 min walls deep, and spread the force over it (and so does `build --fea`). No point load, no stress peak at the tip. In a styled frame, a pad's load enters at the pad's two ends, and the members along the pad are widened for the board's bending between them. Without `contact` a load acts at its point as before.

Load cases: a `LOADS` entry with `"case": "tip"` acts only in that case, one without a case in every case. The beam estimate and `build --fea` check each case alone and report the worst by name; a shelf is three cases, not three loads at once.

Where a part lives: `ENVIRONMENT = "car-dash"` in a model (presets in `printer.toml` `[environments.*]`: room 30, outdoor-sun 60, boat-sun 65, car-cabin 70, car-dash 90 °C) or `SERVICE_TEMP_C = 65`. The build checks the plastic's HDT (at 0.45 MPa, from the maker's data sheet) minus `[service] margin_c` (10 °C) against it: a FAIL names the plastics that pass, sun presets add a UV warning for plastics other than ASA. The plastic checked is `PRINT_HINTS["material"]` if the model names one, else `--material` (`cadlib/service.py`). TPU has no HDT data and no calibrated fits.

## openGrid and Multiconnect

`cadlib.opengrid` puts an openGrid interface on a part's back: a Multiconnect slot (`multiconnect_slot`, open end down, with an optional snap-in detent and entry flare) to lower onto an official Multiconnect snap in a board, or an openGrid snap (`snap`, full or Lite) to clip straight into a board cell. Cells are 28 mm (`grid_positions`). The sizes are the openGrid standard, clearances included, so they don't follow `printer.toml`. Print the test pieces (`uv run cad.py build calibration/opengrid`, about 10 g) and try them on a board first.

`cadlib.mounts` attaches a part to something: `board_clamp(thickness, p, screw=None)` is a C-jaw over a board's edge (gap `thickness + slide_fit_mm`; press-on with lips that grip by `grip`, 0.6 mm to start, or a screw with a nut pocket opening into the gap), `pipe_clamp(d, p, kind="snap" | "split")` a ring for a pipe (snap: open to `0.8 d`; split: two halves on screws with nut pockets, bore `d + slide_fit_mm`), `bolt_pattern(name, depth, p, screw=, nut=)` the holes of a bought pad (`vesa-75`, `vesa-100` with M4, `amps` 38 × 30 with the screw size given, `camera` 1/4"-20 with an optional nut pocket), `ball("1in" | "1.5in", p)` a ball for ball-and-socket arms on a 45° cone and neck, and `opengrid_plate(cells_x, cells_y, p)` a back plate with openGrid snaps (openGrid by David D, CC BY). `cadlib.joints.rosette(teeth, r, p, thickness=, bolt=)` is a Hirth-like toothed disc that holds an angle in steps of `360 / teeth`; `mated(part, teeth, step)` places its other half.

`cadlib.locate` sets where one printed part sits on another. `PinPair(pitch, d, length, kind="printed" | "bought", d2=, offset=)` is two pins, `pins(pair, p)` stands them on part A (printed) or `press_holes(pair, p)` cuts holes to press bought pins into (filament, steel dowels), and `sockets(pair, p)` cuts part B, turned over onto A: one round socket and one slot along the pin line, so a pitch error between printed features never binds (two round holes would). A second pin 1 mm thicker (`d2`) or off the line (`offset`) keys the pair so it goes together one way only (`pair.keyed`, `require_key=True`). `seat_bumps(points, p)` puts three low domes under a face instead of a flat contact, so warp cannot make it rock.

`cadlib.marks` tells people how a part goes: `arrow(size, p)`, `turn_arrow(size, p, ccw=)` (which way to turn, a must on a left-hand thread), `lock(size, p, open=)`, `index(size, p)` (line this up with its partner) and `tag(text, size, p)` (L / R, step numbers, sizes such as "M4"). Each is a flat sketch; `relief(sketch, p, "emboss" | "deboss", layers=3)` makes it a tool with the face at Z = 0, placed with Pos/Rot like a fastener, so the part keeps its STEP. Strokes are at least two nozzle lines wide, and a mark too small for that is refused. Put marks on the top or the sides: on the bed they print mirrored.

`cadlib.grip` is texture that says how a part is handled, only where the hand acts: `flutes(d, height, p)` grooves down the side of a round knob that turns, `ribs(width, length, p)` low ribs on a pad that is pressed or slid along (a whole number of layers high), and `finger_groove(length, p)` a shallow dish with no undercut for a lid that slides (it can only be pushed, and prints on a top face with no overhang). Same frame as the fasteners: face at Z = 0; flutes and the groove are subtracted, ribs added. Every rib, land and groove is at least two nozzle lines wide. Pitches and sizes are unverified starting points.

`cadlib.vessel` makes pots and vases from an outer profile: `vessel(outer, p, spline=False)` revolves a list of (r, z) points, bottom edge to rim, and hollows it with a wall the slicer fills with whole perimeters (`lines`, an even count, default `watertight_lines`; `wall_thickness(lines, p)` from the slicer's wall line widths `outer_wall_line_mm` / `inner_wall_line_mm` per nozzle in `printer.toml`, checked by slicing) and a floor of at least `min_wall_mm` and 5 layers. Every part of the profile stays within 45° of vertical, in or out (a tilted wall overhangs on one face). `drain(v, p, holes=, d=, centre=)` cuts drain holes in the floor and reports their area, `feet(v, p, h=)` lifts the pot on a base cut by a channel under each hole (pads would leave the floor as one bridge), `saucer(v, p, depth=)` makes a loose dish that clears the pot by `slide_fit_mm`, `reservoir(v, p, depth=, joint="thread" | "bayonet", vents=)` makes a base the pot's straight bottom screws or twists into, with vent slots so the water under the pot dries out (thread: ISO on the pot, printable in the base, `thread_clearance_mm`; bayonet: three 45° lugs in L grooves, `slide_fit_mm`), and `double_shell(v, gap, p)` gives a plain outer sleeve for decor. A vessel that holds water uses `PRINT_HINTS` goal `watertight`. The `leak` coupon (cups with walls of 2, 4 and 6 perimeters) sets `watertight_lines`. Print it with the `watertight` goal: bambu-mcp then allows 5 wall loops a face, so every cup's wall is perimeters only.

`cadlib.gridfinity` makes Gridfinity for a drawer: `drawer_base(inside_x, inside_y, p)` fits whole 42 mm cells into the drawer's inside size, fills the rest with a solid rim, leaves `slide_fit_mm` to the walls plus `gridfinity_joint_mm` per joint, and splits the base into pieces that fit the bed (laid side by side, the drawer holds them). `bin_body(cells_x, cells_y, units, p, ...)` makes bins: compartments, a label shelf with debossed text, magnet pockets, or a solid insert with tool pockets (`Pocket`: rect, circle, slot, finger notch). The standard's sizes and clearances are kept, so bins from others fit. A model whose `build(p)` returns pieces `[(name, body, count), ...]` builds each piece (`out/<name>-<piece>.*`) and one `out/<name>.3mf` with a plate per copy.

## Parts in colours

A part printed in several filaments on the AMS (lettering, signs, name plates, two-colour gifts) returns a dict from `build(p)`, colour name → solid, and declares its colours in `COLOURS`:

```python
COLOURS = {
    "base": "#FFFFFF",                                   # filament 1, the plastic of the build
    "text": {"color": "#1E1E1E", "name": "black"},       # filament 2; "material" when it differs
}

def build(p):
    plate = Box(60, 20, 3, align=LOW)
    letters = Pos(5, 5, 2) * extrude(label("ANNA", 8), amount=1)
    return {"base": plate - letters, "text": letters}
```

Filament numbers follow the order of `COLOURS`. Each spot of the part has one colour: bodies that overlap fail the build, so cut an inlay out of the body it sits in. The build checks, exports and runs the geometry rules on the union of the bodies, as for any part; material a rule adds goes to the first colour, material it removes is gone from every colour. The 3MF holds one object with a part per colour, each with its filament number (Bambu Studio's own layout for a part painted by parts), and the print manifest lists the filaments. The report has a `Colours` line, a warning past the AMS's 4 slots and when plastics are mixed. A part in colours gets no role map. A kit or a list of copies (`cad.py names`) takes parts in colours too, all with the same `COLOURS`; a part in one colour beside them prints in filament 1. Mesh parts and parts in pieces are single colour for now.

## Lettering fonts

`cadlib.text.label(text, height_mm)` uses DejaVu Sans Bold (it comes with matplotlib, has the Ukrainian letters and gives a closed mesh on Windows and Linux alike). Any other font, a `.ttf` or `.otf` from Google Fonts and the like, is dropped into a folder and named: `label(text, height_mm, font="Comfortaa")` finds it by its file name or family name (a family's Bold first).

- `fonts/`: fonts whose licence lets anyone share them (SIL Open Font License, which most of Google Fonts use, Apache, Ubuntu Font Licence), with their licence file. Committed, so a build on the server has them.
- `fonts/local/`: every other font. Gitignored: it stays on this PC and in its backup, and a build on the server does not find it.

`uv run cad.py fonts` lists them with their licence and whether they have the Ukrainian letters, and warns (exit 1) about a font in `fonts/` whose licence is not open; a test fails on one too. Keep the font in a parameter (`FONT = "Comfortaa"`, passed to `label(..., font=FONT)`) so `--set FONT=...` or a `FONT` column in a `cad.py names` list can change it. The workshop never downloads a font itself.

## Copies of one part

A batch of the same part on one plate (caps, jars, clips) is declared, never laid out inside `build(p)`:

```python
COPIES = 10             # 2..50 on one plate; 1 or absent: one object
COPIES_GAP = 6.0        # mm between copies (optional; default the larger of 10 mm and two minimum walls)
COPIES_STAGGER = True   # rows shifted by half a pitch, for round parts (optional)
```

`build(p)` still returns one copy, and everything else is about that copy: the checks, `EXPECTED_BODIES`, `PRINT_HINTS`, `LOADS`, `HARDWARE`, the STEP and STL, the role map. `build` then writes `out/<NAME>.3mf` with one object per copy, named `<NAME> #1`, `<NAME> #2`, ..., on one plate (the kit writer, `cadlib.export.write_plates_3mf`), and the PNG and the 3D preview show the plate. Each copy being its own object is the point: Bambu Studio labels the objects of a plate in the G-code, so the printer can skip one copy that fails and finish the rest. A single object holding all copies cannot be skipped in part. `--set COPIES=4` works like any parameter, also on a model that does not declare it.

Copies go in rows from the back left, the block centred on the bed. Staggered rows space the copies by the circle round the part's footprint plus the gap, so neighbours never touch whatever the shape: 20 discs of Ø50 with a 6 mm gap fit the P2S bed staggered, 16 in plain rows. When the copies don't fit the bed, the build stops before writing anything and says how many fit. A gap under two minimum walls is refused (the nozzle would weld neighbours).

The print manifest stays `kind: "part"` with a top-level `copies: N`, its plate lists an object per copy and its weight is the plate's. The role map `<NAME>.roles.json` describes one copy (its triangle ranges, its zones in the object's own coordinates, box centred, bottom at 0), and every object of the 3MF is that copy with the same triangles in the same order; its `file_sha256` is the multi-object 3MF's. A part in colours takes `COPIES` (an object of colour parts per copy). A part in pieces refuses it: give each piece its count in `build(p)`. A kit or a list (`cad.py names`) ignores it and says so: their own counts set the copies. `order quote` and `order sheet` count one copy per piece: the order's `quantity` is the number of pieces, whatever the plate holds.

A part that returns several identical bodies without `COPIES` gets a `Copies` warning: build one and declare `COPIES`.

## Personalised items

Name tags, keychains, door signs: the same part with a different text on each copy. The model keeps the text in an UPPER_CASE parameter (and may name it in `TEXT_PARAM = "NAME"`), and

```
uv run cad.py names parts/name-tag orders/2026-12-09-class/files/names.txt --param NAME
```

builds every value as a copy with that text, checks each as a kit part (a name too long for the tag fails the model's `_validate` and is named), lays all copies out on as few plates as fit and writes one `out/<NAME>-names.3mf`, a PNG of the plates and one print manifest: one bambu-mcp job, one slice. The list is a `.txt` file (one value per line, `#` lines and blank lines skipped, commas kept), a `.csv` file whose header names the parameters (`NAME,YEAR`, a row per copy) or values separated by commas on the command line. Values always go in as text. Cyrillic stays as it is: the lettering font has Ukrainian and Russian letters, the 3MF objects are named by the values, and a character the font lacks fails before anything is built. The same value twice gives two copies (`Аня`, `Аня#2`). A model in colours gives each copy a part per filament. The letters are checked against the font the copy uses: its `FONT` column, else `--set FONT=...`, else the model's `FONT`. `--set` changes the other parameters for every copy. A copy that fails its checks leaves no manifest.

## Orders

A paid or customer order gets a folder of its own: `uv run cad.py order new hose-cap --customer "Ann"` creates `orders/<yyyy-mm-dd>-hose-cap/` with
- `brief.md`: a TOML block between `+++` lines (status, customer, contact, deadline, quantity, material, colour, `quote_uah`, `approved_on`, `approved_models`, `parts`, bambu-mcp `jobs` and `prints`), then the need, what it mates with, the measurements, photos, revisions, quote, approval, delivery and notes;
- `questions.md`: what to ask the customer, common questions and a section per part type, plus what we do not print;
- `measure-sheet.md`: the sheet for the customer (tools, how to measure, photos with a ruler, a table to fill in);
- empty `photos/` and `files/`.

The questions and the sheet are copied from `templates/order/`, so each order keeps the version it was sent. Status is one of `brief`, `measuring`, `modelling`, `approval`, `printing`, `delivered`, `cancelled`. `uv run cad.py order list` prints a table of every order; a brief whose front matter is missing or broken shows status `?` with the reason, an unknown status is marked `!`.

The price: `uv run cad.py order quote <id>` adds up, from `printer.toml` `[pricing]` (UAH): the design level the brief names in `design_level` (`file` a ready file 0, `simple` a part to measurements with one or two fits 200, `complex` several fits, a load or an assembly 500), the print's own cost with a 50 % margin, the parts' bought parts (below) times `quantity`, `hardware_uah` for anything the models do not declare, at cost, and `finishing_uah`; raises the sum to the minimum order (100), adds 30 % when `rush = true`, and rounds up to 10 UAH. The print cost is `print_cost_uah`, the slices' own cost for the whole order that bambu-mcp reports (plastic, power, amortization: `job_status` plates' `cost_total`, copied in by hand or by Claude, since the workshop never goes online); while it is 0 the quote is preliminary, from the parts' estimated grams (a part in pieces: every piece times its copies) times `quantity` times `preliminary_uah_per_g` (1.7), in the brief's `material` (any case, a key of `printer.toml` `[materials]`: another name is refused with the list, an empty one counts as the default plastic). It prints the breakdown, writes `quote_uah` and adds a dated line under `## Quote`; `--dry-run` writes nothing.

Bought parts: a model lists what one copy takes, `HARDWARE = [("screw M3x12", 4), ("nut M3", 4), ("insert M3", 2), ("magnet 6x2", 2), ("other 608 bearing", 1)]` (`cadlib/hardware.py`; the sizes are checked against `cadlib.fasteners` and `cadlib.magnets`, a standard after a screw such as `DIN912` is allowed and not priced). `HARDWARE = []` says none. The build report gets a `Hardware` line with the cost per copy (a part in pieces: once, with its first piece), a warning for an item with no price, and a warning when the fastener or magnet helpers cut holes but the model declares nothing. `cad.py kit` prints a `Hardware` line too: the parts' items times their counts plus `kit.py`'s `FASTENERS` (names like `M3x10 countersunk` or `nut M3` are priced, others are listed as unpriced). Prices are in `hardware.toml`: per item `pack_uah` and `pack_count`; `"screw M3"` prices any M3 screw, `"screw M3x30"` overrides one length. The prices there are approximate (AliExpress packs, 2026-12-09) until the owner corrects them. `order quote` refuses a declared item with no price.

Before a paid print the customer approves what will be printed. The `Parameter` column of the brief's measurements table names the model's UPPER_CASE parameter for each size (`ROD_D`, or `hose-cap.ROD_D` with several parts: there a dot means `part.PARAM`, the part's folder name, unlike `--set module.NAME`); only the first table under `## Measurements` is read. `uv run cad.py order sheet <id>` builds each part in `parts` from its model, with the fits of the brief's `material`, and writes `orders/<id>/approval-<yyyy-mm-dd>.png` (a second sheet the same day is `approval-<yyyy-mm-dd>-2.png`, then `-3`: a sheet already sent is never overwritten): an isometric render with the overall size, the customer's measurements beside the model's values (a difference over 0.01 mm is marked red and printed as `WARN`, the sheet is still written and the command exits 1), the plastic, colour, quantity, the price in UAH for the whole order and the deadline. Beside the PNG it writes a sidecar `approval-<...>.json`: `{"models": {part: SHA-256 of its model.py}, "png_sha256": ..., "mismatches": N, "quote_uah": ..., "quantity": ..., "material": ..., "colour": ..., "deadline": "yyyy-mm-dd"}`, the record of what the customer was shown. The text on the sheet is Ukrainian, there is no logo and no contacts: the owner sends it. It refuses (exit 2) with no `parts`, a missing folder or a folder with neither `model.py` nor `remix.py` (a remix is taken: a figurine from an image-to-3D service comes in that way; kits are not covered yet), a `quote_uah` or `quantity` that is not a whole number over 0 (a missing `quantity` is 1), an empty `material`, `colour` or `deadline`, a `material` that is not in `printer.toml`, or a model that fails to build. It sets the status to `approval` when it was earlier, and adds a dated line under `## Approval`. On the customer's yes, `uv run cad.py order approve <id> --words "the yes in their words"` takes the newest sheet (by date, then number, only names like `approval-2026-12-10-2.png`), sets `approved_on`, status `printing` and `approved_models` from the sheet's sidecar, and adds a dated line with the sheet's name, the first 12 characters of its PNG's SHA-256 and the words under `## Approval`. It refuses when there is no sheet, the newest sheet has no sidecar, a part's `model.py` changed since that sheet, the brief's `quote_uah`, `quantity`, `material`, `colour` or `deadline` differs from the sheet (it lists what changed: make and send a new sheet either way), or the order is `cancelled`; a sheet with mismatches is approved with a `WARN`, and so is a sheet whose sidecar predates the recorded terms (they are not checked). `order list` flags `printing` or `delivered` with no `approved_on`, and a part whose `model.py` changed after the approval. The hashes cover each part's `model.py`, or a remix's `remix.py` and every file under its `source/`: a change in a shared `cadlib` module or in `printer.toml` is not noticed.

`orders/` is local only and gitignored: customer data never reaches this repository. It is backed up by the separate workshop-backup tool.

## Layout

```
cad.py              CLI
printer.toml        printer, nozzles, plastics, tolerances, filament estimate
cadlib/             export, preview, checks, orient, estimate, info, fasteners, mesh, text, threads, finish, logo, opengrid, gridfinity, coupon, magnets, layers, locate, marks, config, style/
parts/<name>/       parts from scratch: model.py, README.md, out/
remix/<name>/       remixes: source/ (the original), remix.py, SOURCE.md, README.md, out/
calibration/        tolerance gauge; fit-test/ for fits against metal; opengrid/ test pieces for an openGrid board; coupons/ output of `cad.py coupon`
templates/          templates for new part / new remix; order/ for `order new`
orders/             customer orders (local only, gitignored)
multiclaude/        the add-in for the multiclaude Telegram bot
tests/              pytest
```

## Through Telegram (multiclaude)

Every build also writes `out/<name>.preview.bin`: the model decimated to at most 60,000 triangles in a small binary format (`cadlib/webpreview.py`), which the Print tab of bambu-mcp's Mini App turns in 3D on a phone. A kit's preview keeps each object with its plate. For models built before this, `uv run cad.py mesh-preview --all` writes them from the 3MFs.

The workshop installs as an add-in for [multiclaude](https://github.com/korsicheg/multiclaude), a Telegram bot that gives each person their own Claude Code. Then a part can be ordered from the chat, and the assistant sends back the PNG preview and a print-ready 3MF. Setup is in [multiclaude/addon/README.md](multiclaude/addon/README.md). An Ubuntu server also needs `libgl1`; the add-in's `setup` installs it. On a weak laptop a build takes 10–60 s and up to 0.7 GB of memory, a downloaded model of a million triangles up to 1.2 GB.

## Printing through bambu-mcp

The workshop only prepares files. Slicing and printing are done by [bambu-mcp](https://github.com/Hustilin-Y/bambu-mcp), a separate project (a connector for Claude). The link between the two is a print manifest, `out/<name>.print.json` (schema version 1, UTF-8, sorted keys): the print-ready 3MF with its hash, the weight estimate, the material, nozzle and tolerances, the check results and the hints below.

- It is written by `build --print-ready` (a part, a part in colours, copies or a part in pieces), `coupon --print-ready`, `kit`, `names` and `probe` (the probe's `out/<name>-probe.print.json`, and the part's own manifest, since it builds the part print-ready first). Each removes its stale manifest before it builds. A plain `build` or `coupon` writes none and removes a stale one.
- `profile.layer_mm` is the layer height the part was built for. When its geometry depends on it (a magnet pocket's depth, heights checked with `cadlib.layers.check_on_layers`, bridges one layer thick), `profile.layer_locked` lists why, the build report says so in a `Layer` line, and bambu-mcp keeps that layer height for every slice and variant instead of the one its print goal would pick, unless the owner names another.
- A build, coupon, kit, list of names or probe whose checks fail writes no manifest.
- The build refuses (exit 2, no manifest) what bambu-mcp would refuse whole: a `name`, `file` or role map name that is not 1..100 characters of `A-Z a-z 0-9 . _ - space` (no Cyrillic, `&` or `+`: give the part such a `NAME`), more than 50 plates, more than 200 objects on a plate, more than 20 layer lock reasons, and a `calibration` block with more than 20 sections or 30 samples, a sample outside 0..2 mm or a label over 20 characters.
- `roles` (optional): the file name of the part's role map, `<name>.roles.json` (see [Face roles and geometry rules](#face-roles-and-geometry-rules-the-part-compiler)). Absent without a role map: parts in pieces, kits, parts over the caps.
- `rules` (optional): the geometry rules that changed the part and how many things each changed, `{"bed_chamfer": {"edges": 4}, "teardrop": {"holes": 2}, "sacrificial_bridge": {"counterbores": 1}, "overhang_chamfer": {"fillets": 3}}`, the same counts as the report's `Rules` lines. A kit or a part in pieces adds up its objects. Absent when no rule changed anything. Both keys leave the schema at 1: the reader ignores fields it does not know.
- `copies` (optional): a part laid out N times on its plate (see [Copies of one part](#copies-of-one-part)): the plate lists an object per copy, the role map describes one copy. bambu-mcp slices the copies where they lie. Absent for one copy.
- `filaments` (optional): a part in colours (see [Parts in colours](#parts-in-colours)), `[{"index": 1, "material": "PLA", "color": "#FFFFFF", "name": "white"}, ...]` (`name` optional), and each plate lists the indexes it uses in its own `filaments`. bambu-mcp maps each filament to an AMS slot. Absent for a single-colour part.
- `calibration` (optional): what a calibration print tests (`cadlib/calibration.py`), so bambu-mcp can set or record the value of each part of the print. It holds `test`, `variable` and one value shape: `temp_tower` has `sections`, contiguous height ranges from 0 bottom-up, `[{"z_from_mm": 0, "z_to_mm": 10, "value": 230}, ...]`, whose top must be the print's height; `retraction` has one `value`; `fit` has `samples`, the label printed on each sample and its value, `[{"label": ".05", "value": 0.05}, ...]`. `variable` is bambu-mcp's setting key (`nozzle_temperature`, whole numbers only, `filament_retraction_length`) or, for a fit, the `printer.toml` key the winner goes to. A model sets it with a function `CALIBRATION(p)` that returns `cadlib.calibration.block(...)` (`calibration/temp-tower`, `calibration/retraction`); `coupon --print-ready` adds a `fit` block for the coupons that step a `printer.toml` clearance (hole, press, slide, magnet, thread, shaft). Absent for any other print.
- A part may carry slicing hints in `model.py`; all keys are optional, any other key or value fails the build with a message naming the key:

| Key | Values |
|---|---|
| `walls` | integer 1..10 |
| `infill_pct` | integer 0..100 |
| `infill_pattern` | `grid`, `gyroid`, `honeycomb`, `cubic`, `line`, `rectilinear`, `zig-zag`, `adaptivecubic`, `lightning` |
| `supports` | `none`, `auto`, `tree`, `normal` |
| `brim` | `none`, `auto`, `outer` |
| `material` | a plastic described in `[materials.*]` of `printer.toml` |
| `material_reason` | a string of at most 200 characters |
| `goal` | one of `balanced`, `speed`, `strength`, `quality`, `cheap`, `light`, `fit`, `watertight`, or a list of two different ones (primary, secondary) |
| `goal_reason` | a string of at most 200 characters: why this goal |

The build adds one hint itself: `loads` is `true` when the model declares `LOADS` (see [Tolerances and calibration](#tolerances-and-calibration)), so bambu-mcp can warn about a weak plastic. A kit plate carries it when any of its parts does, and it never counts as a hint conflict. It is not allowed in `PRINT_HINTS`.

Give either a `goal` or explicit `walls`/`infill_*` hints. When both are set, the goal's base point wins for the settings it sets (walls, infill and so on), and bambu-mcp decides. Set `goal` from what the part does and say why in `goal_reason`: load-bearing gives `strength`, heat or outdoor use gives `strength` plus a suitable `material`, threads, snaps and press fits give `fit`, liquids or seals give `watertight`, visible decor gives `quality`, test and calibration pieces give `speed` and `cheap`. The owner's words override.

```python
PRINT_HINTS = {"walls": 4, "infill_pct": 25, "infill_pattern": "gyroid"}
PRINT_HINTS = {"goal": ["fit", "strength"], "goal_reason": "load-bearing bracket with a press fit"}
```

Claude never starts a print: the owner starts every print, outside the model. Without bambu-mcp, open the 3MF in Bambu Studio as before.

## What's not here

No connection to the printer, no slicing, no downloading by link. Multi-colour parts are modelled and exported here (see [Parts in colours](#parts-in-colours)), the AMS slots are mapped by bambu-mcp. The scripts never go online; a test checks that. Printing from a build is done by a separate project, see [Printing through bambu-mcp](#printing-through-bambu-mcp).

## Licence

The code is under the [MIT licence](LICENSE). It does not cover:
- **the workshop's logo** (a shiba inu with a bow tie). It is the owner's personal mark: the logo's picture and contours are not in the repository, and the logo may not be used without permission. Without the logo data `cadlib/logo.py` builds parts without it, and the logo tests are skipped;
- **remixes of other people's models**: each model has its own licence, given in the remix's `SOURCE.md`.
- **Gridfinity**: `cadlib/gridfinity.py` is our own code; its standard sizes are taken from [kennetek/gridfinity-rebuilt-openscad](https://github.com/kennetek/gridfinity-rebuilt-openscad) (MIT License, Copyright (c) 2023 Kenneth Hodson), itself on Gridfinity by Zachary Freedman (MIT).
- **the openGrid and Multiconnect designs**: `cadlib/opengrid.py` is our own code, but its dimensions are derived from the modeling files of [openGrid - Wall/Desk mounting framework/ecosystem](https://makerworld.com/en/models/1179191-opengrid-wall-desk-mounting-framework-ecosystem) by David D, licensed [CC BY](https://creativecommons.org/licenses/by/4.0/). Their files are not in this repository. A part that uses the interface says so in its README: "openGrid/Multiconnect interface: dimensions from openGrid by David D, CC BY".
