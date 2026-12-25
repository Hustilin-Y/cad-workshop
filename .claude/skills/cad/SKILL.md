---
name: cad
description: Designing parts for 3D printing from scratch and reworking other people's models (STL/3MF/STEP) in this CAD workshop. Use when the user asks (in any language, often Russian) to make, design or draw a part, holder, bracket, mount, box, adapter or cap, or to change, rework, remix, scale or cut a downloaded model (MakerWorld, Printables), or to add a hole, slot or fastener to it. Also for building, checking, orienting and inspecting models with cad.py, and for tolerance calibration.
---

# CAD workshop: a part or a remix

The printer is a Bambu Lab P2S; the user prints through Bambu Studio, or through the bambu-mcp tools when they ask to print (`CLAUDE.md`, "Environment"). Our job is an accurate model that passes the checks, and the files in `out/`. Project rules are in `CLAUDE.md`, tolerances in `printer.toml`.

Every command runs from the project root as `uv run cad.py ...`.

## A new part

1. **Ask, don't invent.** Ask for everything missing in one list:
   - What it is and where it goes. What it mates with: diameters, distances between holes, thicknesses. Ask for caliper measurements.
   - Photos: read every caliper or ruler in them yourself, cropped and enlarged. List each value with what it measures and how sure you are, for the user to confirm. Where your reading and the user's number differ by more than the fit's clearance, ask which one to build to.
   - Angles and slopes of a mating surface are fit sizes too. One read off a photo is a reading, not a measurement: name the value you read ("the slope looks like 45°, is that right?") and ask for what gives it with a caliper, the slope's height and width.
   - Load, heat, outdoors → the choice of plastic (PLA / PETG / ABS / ASA).
   - Fasteners: which screws. A bare "6 mm screw" may mean the thread or the head: ask for both diameters and the length. If it needs heat-set inserts or magnets, ask for their measured sizes: they differ between makers.
   - No need to ask about cosmetics (roundings, chamfers): choose them yourself and name them in the report.

   If the geometry can't be built without a size, stop and wait for the answer. Never silently substitute a "typical" size.

   A customer or paid order: first `uv run cad.py order new <slug> --customer NAME`, ask from its `questions.md`, send its `measure-sheet.md`, and keep its `brief.md` (status, revisions, approval, job and print ids) up to date.
2. **Create the folder:** `uv run cad.py new part <name>`. Latin letters with hyphens: `phone-stand`, `hose-clip`.
3. **Write `model.py`.**
   - Every size is a parameter at the top, commented in mm with where the value came from ("measured", "tolerance").
   - Clearances only from the profile: `p.hole_clearance_mm`, `p.slide_fit_mm`, `p.press_fit_mm`, `p.thread_clearance_mm` (printed nuts), `p.shaft_press_mm` / `p.shaft_slide_mm` (a real metal shaft in a printed bore, through `cadlib.shafts`), and walls no thinner than `p.min_wall_mm`.
   - A fit angle nobody confirmed: build the seat to the value you read, with the profile's clearance, keep the angle a parameter, mark the seat's planar faces and its snap lips with `roles.mark(faces, "mating", ...)` (the probe cuts off what is not marked) and make `uv run cad.py probe parts/<name>` the first print. A seat widened to take any angle comes out as play.
   - Fasteners only through `cadlib.fasteners`.
   - Add `_validate(p)` with clear errors, as in `parts/example-bracket/model.py`. Fit-critical heights (a lid, a floor under a magnet, a snap's undercut) go through `cadlib.layers.check_on_layers(p, LID_T=LID_T, ...)`: the slicer rounds anything between layers. Minimum skins: `layers.at_least(FLOOR, 6, p, "FLOOR")`.
   - `build(p)` returns a build123d solid.
   - If it prints on a side other than its bottom in the file, set `PRINT_DOWN`.
4. **Build:** `uv run cad.py build parts/<name>`. Fix any FAIL. For a WARN, work out the cause and explain it to the user.
5. **Look at the preview yourself.** Open `out/<name>.png` with the Read tool and check the geometry by eye: holes in place, walls not cut through, the section (`SECTION`) shows what you meant. If something is off, fix it and rebuild.
   Parts that go together: `uv run cad.py assembly <folder>` (`ASSEMBLY` in `kit.py`, README) draws them as in use. It does not look for clashes: intersect the placed bodies yourself, also along the way each part and the bought object goes in.
6. **Show the user** the PNG and the check report. In the desktop app send the file with SendUserFile, otherwise give the path. Add:
   - the 3MF to print (for a set, the one `kit` writes) and the key sizes;
   - the gap at each mating face in mm a side, slopes included, measured on the model; for a gap over the profile's clearance, the reason and what the owner will feel (play, rattle);
   - a suggested orientation on the bed and why (layer strength, overhangs, supports); `orient` helps when it isn't obvious;
   - the plastic, the weight line from the report (with the cost when the plastic has a price) and what sets the weight (the load, stiffness, a size the owner gave). When the `Load` line's safety factor is more than twice the `safety_factor` in `printer.toml`, slim the loaded members and rebuild, or say what keeps them that heavy and how many grams a slimmer variant would take;
   - a reminder to open the 3MF in Bambu Studio and check for mesh warnings.
7. **The part's README:** a table of key sizes with their sources, a "Printing" section, a line in "History".

## A styled part

When the part is visible in use (brackets, hangers, arms, lamp parts) and the user wants it to look designed, use `cadlib.style` instead of bare boxes:
- Ask which dialect: `gothic`, `gaudi`, `hitech`, `parametric` or `biomech` (a generic sci-fi biomechanical look: never name a film or artist). Keep it as `STYLE = "..."` at the top of `model.py`, so `--set STYLE=...` tries the others.
- Start from an archetype when one fits: `from cadlib.style.archetypes import CantileverSpec, cantilever` (see `parts/example-styles`) or `HangerSpec, hanger_piece` (see `parts/example-hanger-kit`, built with `uv run cad.py kit`). Otherwise compose the toolkit: `from cadlib.style import lattice, outline, members, joints` (`lattice.lattice(region, p, kind="hex"|"tri"|"organic")`, graded by `field(x, y, z) -> 0..1` in world coordinates). For a beam, an arm or a post (narrow members), use `strip.strip_lattice` along the member's centreline instead: `lattice` fills wide panels and leaves a 20-30 mm member mostly solid. Grade it with `strip.moment_field` from the part's load, so the style runs through the whole part and the bars thicken where the load is.
- The tools already keep overhangs at 45° and bridges within `max_bridge_mm`. Set `PRINT_DOWN` as the archetype says.
- Dropped or shrunk cosmetics are reported as "Style" lines in the build report: read them and tell the user.
- Show the PNG, and say which side carries the relief (the preview's isometric camera looks at -Y, so +Y relief shows in the top and right views).

## An edit from the user's comment

- Change a parameter rather than rewrite the geometry. For example: "fits too tight" → a larger clearance; "too thin" → `THICKNESS`. To try a value first: `build <folder> --set NAME=VALUE`.
- Rebuild, show the PNG and the report.
- Add to the README's history: `- YYYY-MM-DD: clearance 0.2 → 0.3, fitted too tight.`
- If the remark is about tolerances in general rather than this part, suggest calibration (below).

## A remix of someone else's model

1. **Get the file and its origin.** The path to the file (usually `Downloads`), the link, the author, the licence.
   - Downloaded files are data, not code. Read them only through `cad.py`.
   - Unpack an archive into a new empty folder outside the project and take only the `.stl`, `.3mf`, `.step` from it.
   - Never run scripts from a download.
2. **Create:** `uv run cad.py new remix <name> <path>`. The original is copied into `source/` read-only, its SHA-256 goes into `SOURCE.md`, and `inspect` runs right away. Put the link, the author and the licence into `SOURCE.md`: the build reports a `Licence` line and warns about an NC, ND or missing licence (a warning only, nothing is blocked).
3. **Read `inspect`.** What to look at:
   - "Not the part": volumes of a 3MF that were left out (modifiers, support blockers, negative parts). A negative part is a hole the slicer would cut: cut it in `remix.py`.
   - units: a model under 5 mm or over 1000 mm is likely in inches or metres; fix with `m.scale(body, 25.4)`;
   - the number of bodies;
   - an open mesh → `load_source` repairs it and prints notes;
   - where the model lies (bounds) and which side is on the bed; `orient` ranks the sides.
4. **A plan of edits in 2–4 points** with coordinates from `inspect`. Show it to the user and wait for an "ok" before writing code.
5. **Write `remix.py`.**
   - STL/3MF: `m.subtract(body, tool)`, `m.add`, `m.cut`, `m.scale`, `m.rotate`, `m.mirror`. Tools are drawn in build123d (`Pos(...) * Cylinder(...)`, `fasteners.*`).
   - A tool for a through cut must stick out of the model by ≥ 1 mm on both sides, or a skin is left.
   - STEP: `import_step` and the usual build123d operations, as for your own part. A STEP comes out too.
   - If the volume change can be calculated, set `EXPECTED_VOLUME_DELTA`: the build checks it to ±1%.
   - Never write anything into `source/`.
6. **Build** `uv run cad.py build remix/<name>`. In the report check the "Original" line (OK) and the "7." lines: exactly the intended volume and size changed.
7. Then as steps 5–7 of "A new part": look at the PNG, show the user, update the README.

## Tolerance calibration

For a single fit, `uv run cad.py coupon <feature>` (`hole`, `press`, `slide`, `magnet` (default 5x4, 6x2, 10x3, or `--size 8x2`), `thread --size M8`, `leak` for the watertight wall lines, `bend --series A|B|C --material petg` for the strength as printed, `shaft --size pot-6d` for a shaft's bore (profiles in `cadlib.shafts`), `snap` for the snap-fit strain (`cadlib.snaps`), `friction` for the plastic's `friction_mu`, `detent` for a swivel's notch depth (`detent_depth_mm`, `cadlib.detent`), `pilot --size M3` for a self-tapping screw's pilot hole (`cadlib.fasteners` `SELF_TAP_D`), range with `--from --to --step`) builds a labelled step series into `calibration/coupons/out/` and ends by naming the `printer.toml` key; read `calibration/coupons/README.md`. If fits don't work out, the user prints `calibration/` (`uv run cad.py build calibration`) for plastic-in-plastic fits and `calibration/fit-test` for screws, shafts and threads against metal. How to read the result is in `calibration/README.md`. The user names the values that fit, and we write them into `[tolerances]` in `printer.toml` when printed in the default plastic. A fit measured in another plastic goes into that plastic's own `[materials.X]` table under the same key (`press_fit_mm`, `slide_fit_mm`, ...: the fit keys of `cadlib.config.FIT_KEYS`); it replaces `[tolerances]` plus that plastic's `clearance_add_mm`, which stays only as the guess for the fits not measured in it. Models don't change.

Before printing a part that fits onto something you cannot try it on (the customer's object, a bought part), print a fit probe: `uv run cad.py probe <folder>` cuts the print-ready part to the zones of its mating and thread faces (`--margin` grows them) and writes `out/<name>-probe.3mf` with its own manifest and the part's slicer hints. A few grams and minutes show whether the fit is right.

## Design knowledge

Before designing fits, insert holes, captive nuts, snaps or hinges, anything that cycles, or when choosing orientation or infill for a loaded part, read `references/design-knowledge.md` (sourced rules with numbers). Profile values in `printer.toml` always win over the numbers there.
For snaps, locating features, kits, mechanisms, parts people handle, or changes to `cadlib`/`cad.py`, also open the matching book file listed in `references/books/README.md` if that folder exists (local only, ignored by git: notes from the owner's paid books, never commit or quote them anywhere public).

## Cheat sheet

```python
from build123d import Box, Cylinder, Pos, Rot, fillet, chamfer, Axis, extrude, SlotCenterToCenter
from cadlib import fasteners as f   # clearance_hole, counterbore_hole, countersunk_hole, wood_screw_countersunk_hole, nut_pocket, insert_hole, chamfer_ring
                                    # checks: f.check_engagement(size, depth) (≥ 2 × d into plastic); f.check_screw_access(body, mouth, into, size) (16 mm for a screwdriver, see example-bracket)
                                    # sizes with the clearance in (never add it by hand): clearance_d, cbore_d, csk_d, nut_flats, nut_corners, wood_clearance_d, wood_head_d
                                    # a hole along the bed: up=(0, 1, 0) in the tool's axes before Rot (45° roof); a pocket opening onto the bed: bridge="stepped"
                                    # a blind hole a pin, magnet or shaft is pressed into: vent=True (insert_hole, lc.press_holes, pocket, bore)
from cadlib import mesh as m        # load_source, repair, subtract, add, intersect, cut, split_by_plane, scale, scale_to, rotate, mirror, translate, drop_to_bed
from cadlib.text import label       # lettering: extrude(Pos(x, y, z) * label("M3", 4), amount=0.6); a bare Text breaks the mesh on Linux
# another font: label("M3", 4, font=FONT), FONT = "Comfortaa" a parameter; files in fonts/ (open licence, committed) or fonts/local/ (gitignored); `cad.py fonts` lists them
# A text per copy (name tags): TEXT_PARAM = "NAME", _validate refuses a too-long NAME, then
# `cad.py names <folder> names.txt` builds every copy into one 3MF and one manifest (colours too)
# A part in colours: build(p) returns {"base": plate - letters, "text": letters} and the model sets
# COLOURS = {"base": "#FFFFFF", "text": {"color": "#1E1E1E", "name": "black"}} (filaments 1, 2, ...; no overlaps)
from cadlib import marks as mk      # how a part goes: body += Pos(x, y, top) * mk.relief(mk.turn_arrow(10, p), p); arrow, lock(open=), index, tag("L" | "1" | "M4", size, p); relief(..., "deboss") sinks it; too small for 2 nozzle lines is refused
from cadlib import grip            # how a part is handled, only where the hand acts: knob -= Pos(0, 0, top) * grip.flutes(d, h, p) (turn); pad += grip.ribs(w, l, p) (press/slide); lid -= grip.finger_groove(l, p) (slide, no undercut)
from cadlib.shared import load_module  # a sibling part's shared code: load_module(Path(__file__).parent.parent / "lamp-hanger" / "hanger.py")
from cadlib.logo import place_logo  # the workshop logo on a flat face: raised or sunk
from cadlib.threads import internal_thread_tube   # threads for printing; down=-1/+1: the side facing the bed gets a 45° flank; p=p adds thread_clearance_mm to the nominal major Ø
                                    # hand="left" needs marked=True and threads.left_mark(size) (an "L") on a visible face; starts=N: N turns side by side, lead N × pitch (quick lids); both parts of a pair alike
                                    # under M8 or pitch < 1 mm: a report warning; print `cad.py coupon thread --size M6` first, then tested=True
from cadlib.finish import soften, bevel           # roundings and chamfers that respect the print orientation; a skipped edge is noted with where it is; strict=True for an edge that does a job (a lead-in on a fit) stops the build instead
from cadlib import detent as dt     # swivel clicks and stops: d = dt.Detent(r, angles, p); rotor -= dt.notches(d); stator += dt.detent_arm(d, L, w)[0]; lug, block = dt.lockout(r_in, r_out, (a0, a1), p, h)
from cadlib import linkage as lk    # four-bar in _validate: swing = lk.check_crank_rocker(lk.FourBar(ground, crank, coupler, rocker)); lk.kind(fb) for the Grashof class
from cadlib import flexure as fx    # a hinge blade: part, b = fx.blade(p, L, w, t); fx.check_blade(b, material, angle, length_axis=, print_down=PRINT_DOWN); a limit stop at fx.stop_gap(b, angle, p); never a blade standing on its end
from cadlib import ratchet as rt    # one-way: g = rt.layout(12, 20, 3, p); rt.ratchet_wheel(g, t); rt.pawl(g, p, arm, w, t); rt.check_ratchet(g); big teeth, several pawls for fine steps
from cadlib import bayonet as by    # quarter-turn lids: b = by.Bayonet(d, p, keyed=?); plug += by.lugs(b); socket -= by.slots(b); keyed only when orientation matters; index marks on both halves
from cadlib.mechanisms import knuckle_hinge   # print-in-place hinge: a, b = knuckle_hinge(p, length, d); fuse leaves to a's -Y bar and b's +Y bar; EXPECTED_BODIES = 2
from cadlib.magnets import magnet, pocket   # disc magnet pocket: body -= Pos(x, y, z_top) * pocket(magnet("6x2"), p)
from cadlib.seams import seam_channel   # a groove that hides the seam: body -= seam_channel(h, p).at(Pos(x, y, z) * Rot(0, 0, a)); cuts into a face at Y = 0 facing -Y, into +Y; always .at, never Pos * tool
from cadlib import roles           # face roles: roles.mark(faces, "mating", "slide") on faces a helper cannot tag by itself (a D-shaft flat, a square or knurled bore, a nut pocket); roles.mark(faces, "cosmetic") on the visible face to keep off the bed; roles are bed, mating, thread, cosmetic, hidden, seam; fits press, slide, free
from cadlib import locate as lc     # pin pair: pair = lc.PinPair(30, 4, 6, d2=5); a += lc.pins(pair, p); b -= lc.sockets(pair, p) (B turned over about X); bought: lc.press_holes; lc.seat_bumps([(x1, y1), (x2, y2), (x3, y3)], p)
from cadlib import mounts as mt       # board_clamp(t, p, screw=) | pipe_clamp(d, p, kind="snap"|"split") | bolt_pattern("vesa-75"|"vesa-100"|"amps"|"camera", depth, p) | ball("1in"|"1.5in", p) | opengrid_plate(cx, cy, p)
from cadlib import joints as jt       # rosette(teeth, r, p, thickness=, bolt="M6"), mated(part, teeth, step)
from cadlib import vessel as vs       # vessel(outer_rz, p, spline=) → drain(v, p, holes=, d=) → feet(v, p) | saucer(v, p, depth=) | reservoir(v, p, depth=, joint="thread"|"bayonet") | double_shell(v, gap, p)
from cadlib import gridfinity as gf   # drawer_base(x, y, p) → pieces for build(p) to return; bin_body(cx, cy, units, p, divisions=, shelf=, label=, solid=, pockets=[gf.Pocket(...)])
from cadlib import opengrid as og   # multiconnect_slot, snap, grid_positions, require_cells, require_back: hang a part on an openGrid board
```

- openGrid back: the back face is Z = 0, the part below, the wall above, +Y up on the wall. `body -= Pos(x, y, z_back) * og.multiconnect_slot(26, detent=True)`: the part is lowered onto the connector and hangs on the slot's closed end, so the slot opens downward at Y = −26 (put that at the part's lower edge, the connector centre at least 10.15 below the top edge). Or `body += Pos(x, y, z_back) * og.snap()` (`lite=True` for a Lite board), one per cell from `og.grid_positions(width, height)`. A back face at the bottom (printed back down): `Rot(0, 180, 0)` first, not `Rot(180, 0, 0)`, which would also turn the slot upside down. Sizes are the standard, not the profile. Call `og.require_back(thickness, p)` and `og.require_cells(width, height)` in `_validate`. A part with it gets the openGrid attribution line in its README (see README "Licence"). Test pieces: `calibration/opengrid`.

- Logo: `return place_logo(body, origin=(x, y, z), normal=(0, 0, 1), up=(0, 1, 0), height=18, mode="emboss", p=p)`, where `p` is the profile from `build(p)`: rim widths and the margin follow the nozzle. It checks there is a flat solid face under the logo and raises an error if there's an edge, a rounding or a hole. `mode="deboss"` also needs the wall under it at least the pocket's depth plus `min_wall_mm` thick (2.8 mm at a 0.2 layer, 0.4 nozzle): on a thinner wall it raises, use `emboss` or a thicker wall.
- Axes: Z up, the bed at Z = 0, units in mm.
- STL remix: lay it on its side, `m.drop_to_bed(m.rotate(mesh, (90, 0, 0)))`; a left part from a right one, `m.mirror(mesh, "x")`.
- `fasteners` tools stand with their top at Z = 0 and go down into −Z, the screw's entry side. On a top face: `Pos(x, y, z_top) * tool`. On a face with the exit toward −X: `Pos(...) * Rot(0, 90, 0) * tool`.
- Module attributes `build` reads: `NAME`, `FORMATS`, `EXPECTED_BODIES`, `SECTION` (`"y"` or `("y", 12.5)`), `PRINT_DOWN` (the side on the bed when printed, `"-y"`; set it if the model prints on a side other than its bottom in the file, or the support and overhang checks judge the wrong orientation), and for a remix `SOURCE` and `EXPECTED_VOLUME_DELTA` (the model's own edit: the build's geometry rules are left out of it). `RULES_OFF = {"bed_chamfer", "teardrop"}` turns the part compiler's geometry rules (`cadlib.rules`) off for the model; by default every B-rep part gets a `[rules] bed_chamfer_mm` chamfer on its bed edges (not next to mating or thread faces, and none at all over 300 bed edges, a lattice or biomech skin, or when OCCT refuses more than 24 of a body's edges at once, where the report says it was skipped), a 45° roof on horizontal holes up to `teardrop_max_d_mm`, a two-layer membrane closing the screw hole of a counterbore or nut pocket (cut without `bridge=`) whose step faces down on the bed (`sacrificial_bridge`: drill or push it through after printing), and a 45° chamfer in place of a fillet facing down more than 45° (a convex one tangent to its arc, so no material is lost) (`overhang_chamfer`, never at mating or thread faces); the report's "Rules" lines say what was done.
- Face roles (the part compiler's role map): every face of a part gets a role, `bed`, `mating`, `thread`, `cosmetic` (the default), `hidden` or `seam`; a `mating` face carries a fit, `press`, `slide` or `free`. Helpers (`cadlib.fasteners`, `magnets`, `shafts`, `threads`, `locate`, the coupons) tag their cylinders, cones and threads by signature. Planar faces are never matched, so a planar mating face a helper makes (a D-shaft flat, square or knurled bores and stubs, nut pockets) is not tagged: mark it yourself with `roles.mark(faces, "mating", "slide")`, and note that the geometry rules cannot recognise it either. Fits stay in the helpers (clearance from `printer.toml`): the compiler never offsets a mating face. `teardrop` roofs every horizontal hole up to `teardrop_max_d_mm` that is not a fit: a free clearance hole and an unmarked hole alike (a hand-drawn bore, a `mounts` or `mechanisms` hole). It leaves press and slide holes (insert holes, magnet pockets, press-pin holes), threads (and the strips between their turns, which the role map tags `thread` too) and holes drawn with `up=` round. Call the helpers inside `build(p)`: marks made when the model is imported are cleared before the build. The role map `out/<name>.roles.json` is written only by `build --print-ready`, only for a single part (not pieces or a kit) and not over 300 000 triangles or 4 000 faces (a mesh part's regions); the 3MF's triangles then come in role order, each face with a triangle range, and mating and thread faces carry a reinforce zone flagged `touches_cosmetic` when it reaches a cosmetic face (a reinforce modifier that cuts through a cosmetic face adds seam-like lines). Every build of a single part, print-ready or not, reports a "Roles" line with the area per role and the classifier's notes (a `roles.mark` or a seam channel that matched no face, two fits on one signature): read them while iterating, not only at print time. The manifest's optional `"roles"` key names the file, and its optional `"rules"` key lists the geometry rules that changed the part with their counts.
- Seam: `body -= seam_channel(h, p).at(loc)` cuts a vertical groove whose walls get the `seam` role (the slicer's seam goes there); width and depth default to 3 nozzle widths, under 2 is refused. Always `.at(loc)`, never `Pos(...) * tool`.
- `orient` counts only explicit intent: a face marked `cosmetic` with `roles.mark` (kept off the bed), a seam channel (its seam and hidden faces preferably reach up the whole height) and `LOAD_DIR = (x, y, z)`, the direction of the load, set by hand in the model (layers prefer to lie along it). `LOAD_DIR` is never derived from `LOADS` (the `Layers` warning already suggests a `PRINT_DOWN`). A part without these scores exactly as before. The build also warns `small_layers` (over a quarter of the layers under 200 mm2: the slicer slows them) and `thin_walls` (thin regions stacked tall).
- Nozzle or plastic for one build: `--nozzle 0.6 --material petg`.
- A variant without editing the model: `--set WIDTH=45` (repeatable; `--set hanger.ROUND_R=2` for a shared module). Parameters computed from it at the top of the model are recomputed (the build lists them as `recomputed ...`).
- Orientation: `uv run cad.py orient <folder or file>` ranks the sides and writes a PNG for each; `build --print-ready` exports STL/3MF already turned with `PRINT_DOWN` on the bed.
- A part that carries something gets `LOADS = [{"kg": 5, "at": (x, y, z), "dir": "-z"}]` and `SUPPORT = "-x"` (or `("-x", "+x")`); the build adds a `Load` line with the safety factor (WARN under 3, FAIL under 1) and a `Layers` warning naming a better `PRINT_DOWN` when the bending pulls the layers apart. Each load gets `"class"`: `short`, `repeated`, `held` (months, PLA creeps) or `cyclic` with `"cycles"`; ask how long and how often, the default `short` is said in an INFO line. The estimate uses the print goal's shell (walls, skins, infill) and adds `Buckling` and `Corners` lines. Ask the owner for the weight. `build --fea` adds an FEA check (needs `uv sync --group fea`, takes minutes, cached in `out/`). A loaded styled bracket or shelf support goes through `tp.styled(style, ...)` (next point); `cantilever_for_load(style, spec, p)` is deprecated, kept only for parts that already use it. Ask whether the load hangs at the tip or may stand anywhere on the arm (a shelf): give it a `"contact"` zone and, for a shelf, several `"case"` loads. Loads that act one at a time get a `"case"` name each in `LOADS`.
- Load-driven shape for any part: `from cadlib import topology as tp`, `return tp.optimize(domain, p, LOADS, SUPPORT, keep=[...], avoid=[...], print_down=PRINT_DOWN, material=PRINT_HINTS["material"], symmetry="y")` (see `parts/example-topology`); `planar=True` for a flat part printed lying gives a B-rep with STEP (`parts/example-topology-plate`). `SUPPORT` as regions: `tp.hole(centre, axis, d)` per screw (a pivot each: two are needed for a moment), `tp.face("-x", fix="x")` for a side pressed on a wall, `tp.box(lo, hi)`. `keep` = seats, rests, mating faces; `avoid` = holes from `cadlib.fasteners`, screwdriver channels, clearances. The overhang filter grows everything from the bed: pick `PRINT_DOWN` as the side the part's base or plate sits on, or members hanging in mid-air sprout struts to the bed. The first build is a preliminary result ("Topology" lines say so), `build --topo` the full one (minutes, run it in the background); both freeze in `topology.npz`. Then `build --fea` for the verdict. In a dialect: `tp.styled("hitech" | "hitech-warren" | "gaudi" | "gaudi-arches" | "parametric" | "biomech" | "plain", domain, p, LOADS, SUPPORT, ...)`, same keywords; the truss skins (hitech, gaudi) and the lattice skins (planar) need `planar=True`, an elevation in Y-Z or X-Z takes `plane="yz"`/`"xz"`, and in 3D `parametric` is a graded gyroid. Flat skins draw two or three load-sized members (7e), at least the style's floor wide. The lattice skins fill the panel between them with even cells. A post or arm with no panel cuts few cells: say so. Give a load its contact zone in LOADS:
  - `"contact": {"kind": "pad", "length": L}` for a board or an object resting on the part (a shelf's board along its top);
  - `{"kind": "face", "size": s}` for a push on a face or a screw seat;
  - `{"kind": "eye", "d": pin Ø}` only when the owner wants an eye to hang something.

  Ask how the load meets the part. Tell the owner the voxel safety only sizes the volume. The sag at the loads is limited too (`[topology] sag_share`, L/100 by default; `max_sag=` mm for a part that must stay stiff, `max_sag=False` for strength only): ask when stiffness matters (a shelf that must not droop, a mount that holds an aim).
- A part for heat or sun gets `ENVIRONMENT = "car-dash"` (room, outdoor-sun, boat-sun, car-cabin, car-dash) or `SERVICE_TEMP_C = 65`; on an `Environment` FAIL pick a plastic it names, put it in `PRINT_HINTS["material"]` and build with `--material`. Refuse oarlocks and oar pins, motor mounts, lifting points, pressure parts and lead moulds (CLAUDE.md).
- After changes to `cadlib/`: `uv run cad.py build --all`.
- Copies of one part on a plate: `build(p)` returns ONE copy and the model sets `COPIES = N` (2..50), optionally `COPIES_GAP` (mm; without it 10 mm while the copies fit, less when they don't, by the `[plate]` rule) and `COPIES_STAGGER = True` (offset rows, for round parts). Never lay copies out in `build(p)` with `Pos(...)` or a `Compound`: the 3MF must hold an object per copy so the printer can skip one, and a single object of N bodies cannot be skipped in part (the build warns about identical bodies). Checks, `EXPECTED_BODIES`, hints, `LOADS`, `HARDWARE` and the role map are per copy; the manifest gets `copies: N` and the plate's weight. Too many copies for the bed stop the build, which says how many fit. Not with pieces; kits and `cad.py names` ignore it (their counts rule).
- A set of several parts: a `kit.py` in the main part's folder, `KITS = {"name": [[("../other-part", 1)], [("../knob", 2)], ...]}` (a plate per list, folders relative to kit.py; copies of one part may share a plate), then `uv run cad.py kit <folder>` writes `out/<name>.3mf` and `out/<name>.print.json` (the print manifest; copies are named `part#1`, `part#2`): each part a separate object, turned with its `PRINT_DOWN` on the bed, on its own plate of a 256 mm bed grid as Bambu Studio lays it out. A list that doesn't fit one plate is packed onto as few plates as fit (`cadlib.plate`: boxes turned by 90°, gaps from `printer.toml` `[plate]`, 10 mm while that costs no plate and down to 4 mm for low PLA parts; then hollow parts such as an L, an arch or a ring nested by their outlines, `cadlib.nesting`): for a batch, put all the parts that may print together into ONE list and let the kit split it, don't order plates by hand. Parts in one list should share plastic and print settings (a plate with different hints gets `hint_conflicts`). `PLATE_TURN = False` in a model keeps that part from being turned in plan (matching top-layer lines on visible parts). The clearances are unverified starting values: say so when a dense plate is the first of its kind. If a part fails its checks, the kit exits with code 1 and prints `KIT FAILED`, and no manifest is written. Hand the user this file. Design the set to go together like a pyramid: a base part that sits stably on a flat face (the bed face often is one), then each part dropped onto it from one side, along one axis, nothing turned over or held in mid-air, the cover last and every screw reachable from that side. List the base part first in `kit.py`, and give the kit's README an `## Assembly` section: numbered steps, each saying which part goes where and from which direction, and why when a step leaves the one axis. The kit also prints DFA lines: give every part but the base (first in `kit.py`) a `SEPARATE_BECAUSE` (`moves`, `material`, `assembly` or `print`) in its model, and merge a part that has none into its neighbour; list bought screws and nuts in `FASTENERS = {kit: {fastener: count}}`; a look-alike warning (mirror pairs above all) means mark the parts with `cadlib.marks` and say how in `DISTINCT_BY`, or make them one part; a handling warning (a part under 6 mm long or 2 mm thick) means join it to a larger part or make it bigger.
- Someone else's file without edits: `uv run cad.py check <file>` (`--down -y` if it prints on another side), `uv run cad.py inspect <file>`, `uv run cad.py preview <file> --section z`.

## What not to do

- Never connect to the printer, slice or start a print from here, and no automating GUIs (Bambu Studio and the like). When the owner asks to print, follow the bambu-mcp steps and the `PRINT_HINTS` rules in `CLAUDE.md`, "Environment".
- Don't add network calls: `test_no_network` catches them.
- Don't invent fit sizes and don't hard-code clearances.
- Don't pick the orientation for good: only suggest it, with the reasons.
