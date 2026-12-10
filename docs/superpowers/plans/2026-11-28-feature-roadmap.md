# CAD workshop feature roadmap

Date: 2026-11-28. Status: approved order from the owner (openGrid first, bearings last).
Updated 2026-12-07: until the first paid orders, the work goes in the order of "Order readiness"
below, and new features wait.

Sources: the bearing seats spec (`docs/superpowers/specs/2026-11-27-bearing-seats-design.md`, its
appendix is the backlog) and the ideas session's merged order of foundation steps.

## Rules for every phase

- One phase is about one working day and ends green: `uv run pytest` passes, `uv run cad.py build --all`
  has no FAIL, docs (`README.md`, `CLAUDE.md`, the `cad` skill) describe what the phase added.
- A phase is self-contained: nothing half-built is left for the next one. Where a value waits for a
  coupon, the code ships with the starting guess and the coupon, and only `printer.toml` changes later.
- Foundation, not models. The owner asked for modules, checks and coupons, not finished parts. The one
  exception is `parts/example-bearing-hub/` from the bearing spec, kept at the owner's word. Module
  tools are tested on plain blocks, as `tests/test_fasteners.py` does.
- Every fit has a calibration coupon in `calibration/`. Dimensions from outside (bearing tables,
  Gridfinity, openGrid) carry their source in a comment, and no guessed numbers go into a table.
- Each phase starts only when the owner asks. Each phase gets its own short plan
  (`docs/superpowers/plans/`) written from this roadmap and its spec before code.
- `cadlib/style/` and the branch `worktree-style-module` belong to another session. Nothing here
  touches them. Phases that need style come after that branch is merged.
- Shared files the style branch also changes: `cadlib/config.py` (adds `Profile.max_bridge_mm`),
  `cad.py` (a "Style" report line), `printer.toml`. New `Profile` fields are added after the existing
  ones and new `printer.toml` keys in their own lines, so the merge stays a trivial conflict. A new
  report line reuses the style log if that branch is merged by then, otherwise a minimal one is added
  and unified at the merge.

## Order and why

The ideas session's order of foundation steps:
1 bearings, 2 temperature and materials, 3 `vessel`, 4 coupon generator, 5 Gridfinity,
6 openGrid and Multiconnect, 7 mounts, joints and beam estimate, 8 shafts and snap-fits, 9 hose,
10 style vessel archetype.

Changes made here:
- **The owner's call (2026-11-28): openGrid and Multiconnect first, bearings at the very end of
  everything.** The bearing spec is kept unchanged and becomes the last three phases (19 to 21), after everything else in the backlog.
- **Bearings take three days, not one.** The spec estimates four days of work. It is split into
  catalogue and seat, coupon with inner-ring tools and checks, and a close-out.
- **The coupon generator goes before `vessel`.** `vessel` then gets its leak coupon from the
  generator on the same day instead of a hand-made one that is rewritten later. With bearings at
  the end, the generator is built on its own, and the bearing coupon is later made through it.
- **Mounts, joints and the beam estimate move into week 1** to fill the days the bearings left.
- **The owner's calls (2026-11-28, after phase 1): the coupon generator right after openGrid, then
  Gridfinity.** All coupons come from the generator from the start, so Gridfinity takes its magnet
  pocket value from the generator's `magnet` coupon and needs no one-off strip.

## Week 1

### Phase 1. openGrid and Multiconnect interface

- **Goal:** the back of any of our parts can carry an openGrid snap interface or a Multiconnect slot,
  so it hangs on an openGrid board.
- **Scope:** `cadlib/opengrid.py`: the interface geometry only, as tools in the `cadlib.fasteners`
  style (subtracted from or added to a flat back face). No boards and no snaps of our own: those are
  printed from the official files. Dimensions taken with `inspect` and sections of the official
  STEP or STL, each with its source in a comment. A placement helper on a body face and a check that
  the back wall is thick enough around the slot. CC BY attribution (author, title, link, licence,
  "dimensions derived") in the module docstring, `README.md` "Licence", and one line in the README of
  every part that uses it. The official files stay local in `remix/*/source/` (ignored), as the
  project rules say.
- **Files:** `cadlib/opengrid.py` (new), `tests/test_opengrid.py` (new), `README.md`, `CLAUDE.md`,
  `.claude/skills/cad/SKILL.md`.
- **Depends on:** the official files on disk.
- **Done when:** tests on the slot and snap profile against the inspected sizes, a test block with
  each interface builds with no FAIL (overhangs and islands in the print orientation), full suite and
  `build --all` green.
- **Owner:** download the official openGrid snap and Multiconnect files (STEP if offered, else STL)
  and give the paths and the pages. Print one test block (about 10 g) and check it on a board.

### Phase 2. Coupon generator

- **Goal:** `uv run cad.py coupon <feature>` makes a labelled step series of any fit.
- **Scope:** `cadlib/coupon.py`: N samples with one parameter stepped, labels through `cadlib.text`,
  the plate kept on the bed. Features at start: `hole`, `press`, `slide`, `magnet` (pocket for a disc
  magnet, for Gridfinity), `thread`. CLI command, a
  `calibration/README.md` section. The design leaves room for a `bearing` feature in the bearing
  phases.
- **Files:** `cadlib/coupon.py` (new), `cad.py`, tests, docs.
- **Depends on:** nothing.
- **Done when:** each feature builds with no FAIL, a CLI test, labels readable in the PNG.
- **Owner:** measure the magnets, then print the `magnet` coupon (needed for phase 3) and the
  `hole`/`press`/`slide` coupons if the tolerance gauge was never printed.

### Phase 3. Gridfinity

- **Goal:** a minimal Gridfinity of our own with our checks.
- **Scope:** `cadlib/gridfinity.py`: baseplate N×M (plain, magnet, screw), bin base, stacking lip,
  label shelf through `label()`, magnet pocket (`cadlib.magnets.pocket`: nominal magnet Ø plus `magnet_fit_mm`, the value from
  the phase 2 `magnet` coupon), test pieces in `calibration/gridfinity/` (a 1×1 bin, a 2×2 plate),
  splitting a plate into pieces
  that fit the bed (5×5 maximum). A generic "grid of cups in a given compartment" generator (MEIHO
  inserts build on it later). Dimensions from kennetek/gridfinity-rebuilt-openscad (MIT), source and
  licence in the module docstring and in `README.md` "Licence". The standard's own clearances are
  kept as the standard says, not from `printer.toml`, so bins fit other people's plates.
- **Files:** `cadlib/gridfinity.py` (new), `calibration/gridfinity/` (new), `printer.toml`,
  `cadlib/config.py`, tests, `README.md`, docs.
- **Depends on:** phase 2 (the `magnet` coupon and its result), the owner's answers (screws, bins
  they own, sizes they want).
- **Done when:** tests on pitch, lip profile and pockets, a 6×6 plate splits into pieces that pass the
  bed check, a 1×1 bin and a 2×2 plate build green in tests.
- **Owner (before the code):** the `magnet` coupon result from phase 2, the screw type if plates go
  on with screws, whether Gridfinity bins or plates from others are at home to fit against, and the
  plate and bin sizes wanted. After: print the test pieces.

### Phase 4. Materials and environment

- **Goal:** a part declares where it lives, and the build fails when the plastic cannot take it.
- **Scope:** `hdt_c` per plastic in `[materials.*]` (from a maker's datasheet, source in a comment).
  TPU as a new plastic (no fit values until calibrated, a note that rigid-plastic fits do not apply).
  `ENVIRONMENT` or `SERVICE_TEMP_C` in a model with presets `room`, `car-dash`, `car-cabin`,
  `outdoor-sun`, `boat-sun` in `printer.toml`. A FAIL when the plastic's `hdt_c` minus a margin is
  below, naming the plastics that would pass. A UV note for the outdoor presets. "What not to print"
  rules (oarlocks and oar pins, motor mounts, lifting points, pressure parts, lead moulds) in
  `CLAUDE.md` and the skill.
- **Files:** `printer.toml`, `cadlib/config.py`, `cadlib/service.py` (new), `cad.py` (report line),
  tests, docs.
- **Depends on:** nothing.
- **Done when:** tests for each preset pass and fail at the edge, `build --all` green (no existing
  part declares an environment, so none changes).
- **Owner:** nothing.

### Phase 5. Vessel

- **Goal:** pots, cups and containers from a profile, with drainage and a saucer, built correctly.
- **Scope:** `cadlib/vessel.py`: a body of revolution from points or a spline, wall and floor from
  `p.min_wall_mm`, drain holes or slots, feet or ribs under the floor, a saucer with `slide_fit`
  clearance, a double shell (solid inner, outer for decor later). `PRINT_HINTS` guidance for
  `goal: "watertight"`. A `leak` coupon feature (2 to 3 wall counts).
- **Files:** `cadlib/vessel.py` (new), `cadlib/coupon.py`, tests, docs.
- **Depends on:** phases 4 (outdoor presets for pots) and 2.
- **Done when:** tests on wall, floor, drain area and saucer clearance, the leak coupon builds green.
- **Owner:** print the leak coupon, fill it with water for 24 hours, report which one stayed dry.

### Phase 6. Mounts and joints

- **Goal:** common ways to attach a part to something, as tools.
- **Scope:** `cadlib/mounts.py`: clamp for a board thickness, pipe clamp for a diameter, bolt pattern
  for a bought pad, a compatible 1"/1.5" ball (no brand names). `cadlib/joints.py`: the toothed
  rosette extracted from lamp-arm (lamp-arm itself is the owner's local part and is not edited). An
  optional openGrid back from phase 1 on mounts.
- **Files:** `cadlib/mounts.py`, `cadlib/joints.py` (new), tests, docs.
- **Depends on:** phase 1 for the openGrid option, else nothing.
- **Done when:** tests on clamp gap, rosette tooth count and engagement, ball Ø, all on plain blocks.
- **Owner:** nothing (measure a board or a pipe when a real part is made later).

### Phase 7. Beam estimate from `LOADS`

- **Goal:** a part declares its loads and the build estimates the safety margin, before any FEA.
- **Scope:** `LOADS` in a model (force, point, direction), a cantilever and simple-beam estimate from
  the root section, plastic strength per material in `printer.toml` (source in a comment, a reduced
  value across layers), a WARN when bending puts layers in tension in the chosen `PRINT_DOWN`, with
  the better side named in the message.
- **Files:** `cadlib/loads.py` (new), `printer.toml`, `cadlib/config.py`, `cad.py`, tests, docs.
- **Depends on:** phase 4 (material data).
- **Done when:** a known cantilever matches the hand formula within 5%, the layer WARN fires for a
  bar printed standing and not for one lying, `build --all` green.
- **Owner:** nothing.

## Later backlog (after week 1, in this order)

| # | Phase | Size | Depends on |
|---|---|---|---|
| 7a | **Load-driven structure, part 1: strength inputs, FEA core, gaudi, hitech** (owner's request 2026-11-28). See below. | L (about 5 days) | phase 7, `cadlib.style` merged (PR Hustilin-Y/cad-workshop#3), scikit-fem |
| 7b | **Load-driven structure, part 2: parametric, biomech.** See below. | M to L (about 3 days) | 7a |
| 7c | **Load-driven shape for any part: 3D topology optimisation** (owner's request 2026-11-30, before phase 10). SIMP on voxels with a multigrid solver, keep/avoid regions, region supports, a 45° overhang filter, sizing to the safety factor, a smooth mesh verified by P2 FEA. Plan `plans/2026-11-30-topology-7c.md`. | L (about 4 to 5 days) | 7a, 7b |
| 7d | **The dialects as skins over the load-driven shape**, then retire the bracket-only code (owner's call 2026-11-30). hitech a truss inside the optimised outline, parametric and biomech a stress-graded lattice inside it, gaudi arches on the compression paths. Plan `plans/2026-12-01-style-skins-7d.md`, approved 2026-12-01 (showcase: the owner's tensegrity speaker stand). | L (about 5 to 6 days) | 7c |
| 7e | **Looks of the load-driven skins** (owner's review 2026-12-02 of the 60 N bracket comparison: "всё уродливое в новых вариантах", the old cantilever styles are much neater). The new `tp.styled` shapes are right in strength but not in look: plain is a ragged outline, hitech a busy tangle of nodes, gaudi a jagged arch, and parametric and biomech come out as near-solid struts with a few holes instead of a visible graded lattice. Aim for the old styles' tidiness: clean straight or smoothly curved members, symmetric even cell patterns, a proper load eye, fewer and larger features, members sized by load rather than at minimum print width, so the lattice opens up. Judge each style against its old cantilever counterpart side by side before removing the old code. | M (2 to 3 days) | 7c, 7d (PR #50) |
| 8 | `cadlib.shafts` (D-shaft, knurled spline, square) with a coupon | 1 day | phase 2 |
| 9 | Snap-fit cantilever generator with a strain check per plastic | 1 day | phases 2, 4 |
| 10 | `cadlib.hose`: hose barb, O-ring groove, seal coupon | 1 day | phases 2, 5 |
| 11 | G (BSPP) pipe thread profile in `threads.py`, teardrop and bent channels | 1 day | 10 |
| 11a | Printed internal threads below M6: `threads.internal_thread_tube` cannot fuse the turns at M3–M5 pitches (found by the phase 2 review); fix it, then open M3–M5 in the thread coupon | 0.5 day | none |
| 12 | `cadlib.assembly`: placements, interference and minimum clearance, motion steps | 1 day | none |
| 13 | `MEASURED` table template and broken-original checklist, SVG import to an outline | 1 day | none |
| 14 | Part families from a variants table, a generated catalogue of committed parts | 1 day | none |
| 15 | `PRINT_HINTS` keys `seam` and `xy_hole_compensation` | 0.5 day here | bambu-mcp schema change first |
| 16 | Vessel archetype in `cadlib.style` (lattice wrapped on a revolved surface) | 2 to 3 days | `worktree-style-module` merged, phase 5 |
| 17 | Styled brackets on top of mounts and the beam estimate | 1 to 2 days | style merged, phases 6, 7 |
| 18 | **Site and terrain models seen from above (mandatory, owner's request 2026-11-28).** See below. | L (3 to 4 days in 2 phases) | phase 4 for material notes, text labels exist; split-and-join from `worktree-style-module` if merged |
| 19 | Bearings A: catalogue, profile keys, `seat` (spec steps 1, 2, tests 1 to 8, 11) | 1 day | none |
| 20 | Bearings B: coupon through the generator, `pin`, `spacer`, `ring_relief`, `pair`, `lid_tool`, `require_*` (spec steps 3, 4). The owner prints the coupon with real bearings. | 1 day | 19, phase 2 |
| 21 | Bearings C: report line, creep WARN (uses phase 4 material data), `parts/example-bearing-hub/`, coupon values into `printer.toml`, docs (spec step 5) | 1 day | 20 |
| 22 | **Calibration campaign.** The owner prints the waiting coupons (`bend` A, B, C in PETG, `leak` 24 hours in water, `snap`, `shaft` once a real shaft is at hand) and the values go into `printer.toml`, dropping UNVERIFIED. Code: `cad.py calibration` lists every UNVERIFIED value with the coupon that settles it. | 0.5 day here, print time for the owner | coupons exist |
| 23 | **Test runs by need, and doc sync.** Partly done: CI runs `-m "not slow"` with `build --all` and the slow tests as two parallel jobs (2026-12-02). Left (owner's request 2026-12-02, after a day of 40-50 minute local runs and CI cancelled at its 40-minute limit): a tier per need, each a named command: everyday (`not slow`, under 3 minutes), the touched module's own tests (a map from `cadlib/<module>.py` to its test files), before a PR (`not slow` plus `build --all`), the full suite in CI only; `pytest-xdist` for the local full run and more CI shards when one job nears its limit; a profiler pass (`--durations`) to mark the slowest as slow or make them cheaper (subprocess style builds, FEA, full kits); a note that two full runs on one PC at once double each other's time. Plus the doc sync: the README timing, stale roadmap statuses and the CLAUDE.md rule on own parts against what `parts/` holds. | 1 day | none |
| 24 | **Made-to-measure intake.** A measurement sheet per part family (what to measure, with what tool, sane ranges, photos to ask for) and a per-order `orders/<id>/measure.toml` that builds the part from it. `orders/` is gitignored: customers' data never reaches the repository. | 1 day | 13 |
| 25 | **Quote per part.** Grams, print time and cost from the slice (bambu-mcp `evaluate_job`, spool price, power tariff, amortization) plus a margin, one line in the build report and in the order folder. | 0.5 to 1 day | 24, bambu-mcp |
| 26 | **TPU profile.** Calibrated fits and wall rules for TPU (hole and press coupons printed in TPU, the Shore hardness noted), checks for flexible parts where HDT and strength data are missing. | 1 day | phase 2 |
| 27 | **TPU dog muzzle family** (owner's request 2026-11-29, worked out in the session "TPU dog muzzle (basket type)"): a basket muzzle from the dog's measurements, room to pant and drink, straps, a size table. | 2 to 3 days | 24, 26 |
| 28 | **Gridfinity to order:** a drawer base and a bin set from a drawer's inside size, packaged as a family with its measurement sheet and a layout PNG of the plates. | 0.5 day | phase 3, 14, 24 |
| 29 | **Public showcase:** a gallery in the README from the catalogue (14), two or three write-ups (the coupon calibration loop, load-driven and topology design), a static gallery page. Own parts only. | 1 to 2 days | 14 |
| 30 | **MakerWorld releases:** fixed variants of own families with print profiles and a licence. Never others' models. | 0.5 day a family | 14, 22 |
| 31 | `cadlib` as a separate package for build123d users. Only if there is outside interest: it brings other printers and other people's questions. | L | 23, 29 |

#### Growth direction (owner's discussion 2026-11-30)

A neutral review (`reports/`, not committed) and the owner agreed the strength of the workshop is the
chain measurement → parametric model → printability checks → profile calibrated by coupons → print.
So it grows towards made-to-measure parts printed to order (muzzles, drawer organisers, site models
for companies, phase 18), with the public repository as a portfolio. Not a text-to-part service
for others: that niche is taken and needs an LLM operator per user. Suggested order after 7c and
phase 10 (its plan and the owner's answers are ready): 22 and 23, then 24 to 27, then 18, then 14,
28 to 30. Pipe threads and bearings (11, 19 to 21) are taken when an order needs them.

#### Order readiness (owner's plan 2026-12-07)

The owner's goal: take paid made-to-measure orders by hand first (the owner and the agent model
each one), and start without patching the system mid-order. A product review of cad-workshop and
bambu-mcp (2026-12-06) found the modelling side ahead of everything around it: of 60 prints from
2026-11-27 to 2026-12-06, 34 were tests and coupons, 7 failed with no reason recorded, and a fit
answer exists for 3. The plan below has three blocks, done in order, then a pilot. Items marked
bambu-mcp live in that repository; they are listed here so the whole plan is in one place.

**A. Close the development tails** (2 to 3 evenings)

| # | What | Where |
|---|---|---|
| A1 | Done 2026-12-07: PR 83 merged; `spike/roles-3mf` kept as a local branch only (the part compiler, PRs 81 and 82, did the work). Merge or close the open PR (duplicate start message) and decide on the local `spike/roles-3mf` branch | bambu-mcp |
| A2 | Done 2026-12-07: the server runs dev with stage 5B and `set_bed_temp`. Deploy KB stage 5B (calibration runs, merged into dev) by `docs/filament-kb-stage5-check.md`: without it a temperature tower's winner is not recorded | bambu-mcp |
| A3 | Done 2026-12-07: cad-workshop #69 and bambu-mcp #89, changelog sections `2026-12-07`. Release `dev` → `main` in both repositories | both |
| A4 | Done 2026-12-07, with `coupon-plate-1`, `coupon-snap-x2`, `test-knuckle-hinge`, `test-print-aware-holes`, `drawer-base`, the `opengrid-counterparts` remix and the uncommitted phase 10 plan (`plans/2026-11-30-hose.md`) found in other worktrees. The `optimizer-ideas` worktree stays: its `cad.py` change (parameter sets per kit entry, needed by `infill-beams` and `shelf-test`) is not in dev yet. Move the printed calibration models out of the session worktrees into the local `calibration/` before any cleanup: `creep`, `infill-beams`, `shelf-test` (worktree `optimizer-ideas-8c0e66`, with its uncommitted `cad.py` edits and the optimiser proposal spec), `test-plate-3` (`plate3`), `test-plate-4` and `coupon-plate-2` (`coupons2`). They stay local, as every model does | here |
| A5 | Done 2026-12-07: on `dev`, the owner's part edits kept, a local backup of the edits taken first; the fit-test reading guide moved into `calibration/fit-test/README.md` (local). Bring the owner's local checkout from `main` (212 commits behind) to `dev` without losing the owner's edits; remove the stray `.patch` file | here |
| A6 | Done 2026-12-07: 43 cad-workshop and 12 bambu-mcp worktrees removed with their merged branches; the `wt-*` folders left belong to multiclaude. Remove finished worktrees: about 40 under `.claude/worktrees/`, about 18 `wt-*` folders beside the repositories | both |
| A7 | Done 2026-12-07, nothing to fix: no kernel OOM kill in 14 days. A 24 h sampler showed the process's own memory flat at about 87 MB; the 200M peaks are page cache, reclaimed at the limit. The SIGKILL at 2026-12-07 10:50 was the `set_bed_temp` deploy | bambu-mcp |
| A8 | Done 2026-12-07 (bambu-mcp #90): the lists used every day accepted, the calibration ones go with block B, prices and the part compiler wait until after the first orders, the plate check is not accepted and its fixes (light on before the frame, a scratched plate) wait until the end of this plan, the fit question comes back for parts with fits (block C). One pass over the open owner checks: what is used every day counts as accepted, what orders do not need moves to deferred | bambu-mcp |

**B. Calibration** (replaces phase 22 as the working order)

Already in `printer.toml` for PLA on the 0.4 nozzle: hole, press, slide, thread, print-in-place,
detent, bayonet, friction, snap strains. Magnet fit from PETG.

1. Record what is printed: the temperature tower (print 62, spool 10; recorded 2026-12-10 from the
   owner's photos: 215 °C for the ELEGOO PLA+ line, calibration #1),
   creep springs (print 61, `[loads.duration]`), test plates 3 and 4 (prints 52, 54, 58 to 60,
   bayonet recorded), the `quality-wall` "before" scan (print 53). The infill beams (prints 40 to
   51) belong to the optimiser and wait with it, and so do the creep springs (a week-long test,
   weights not hung yet, owner 2026-12-07).
2. Spools: link spool 10 (the grey PLA all coupons ran on) to its KB line, retire the nearly empty
   3 and 9, dry PETG spools 1 and 2. 2026-12-10: every active spool is linked (a local
   `333print-petg` line from the label, empty spool 150 g, for spools 3 and 11); the owner keeps 3
   and 9 active for now. Temperature and retraction runs for the other lines wait for the owner.
3. Print quality stage 0 (bambu-mcp `docs/print-quality-stage0-check.md`): slab, vibration
   calibration, `quality-wall` "after".
4. **PETG set, the main gap for orders:** every fit is measured in PLA, PETG has only
   `clearance_add_mm = 0.05` as a guess. Print the tolerance gauge (hole, press, slide in one
   print), the thread and the snap coupons in PETG. Done 2026-12-08 on one plate (SUNLU PETG white): press .10,
   slide .20, free .25, thread .25, snaps clean at 4%, written as PETG's own fit keys.
5. Later, when an order or a new spool needs it: `shaft` coupon, `bend` series B
   (`k_z_asprinted`), `leak` (`watertight_lines`), ASA, ABS, TPU (phase 26), the 0.6 and 0.8
   nozzles, K on the printer (bambu-mcp KB stage 3).

Done means: PLA and PETG on the 0.4 nozzle with every fit key measured, and nozzle temperature and
retraction stored for every active KB line. After that, coupons print only on an event (a new
spool, nozzle or plastic).

**C. What orders need and the workshop lacks**

| # | What | Why | Weight |
|---|---|---|---|
| C1 | Built 2026-12-09: `cad.py order new` and `order list`, `orders/` gitignored (spec `specs/2026-12-09-backup-and-orders-design.md`). **An order as a record:** `orders/<id>/` (gitignored, as phase 24 says) with a `brief.md` template: customer, need, photos, sizes, revisions, quote, approval, status, links to bambu-mcp jobs and prints | Now there are jobs and prints, nothing says for whom and what was promised | critical |
| C2 | Built 2026-12-09: `templates/order/questions.md` and `measure-sheet.md`, copied into each order. **Brief and measurement sheet** (extends phase 24): questions per part type (what it mates with, load, outdoors or heat, count, colour, deadline) and a sheet for the customer (which sizes, which tool, a photo with a ruler) | Wrong sizes from the customer are the main risk of an order | critical |
| C3 | Built 2026-12-09: `cad.py order sheet <id>` and `order approve <id>` (spec `specs/2026-12-09-approval-sheet-design.md`), `cadlib/approval.py`, a `Parameter` column in the brief's measurements, model hashes checked by `order list`. **Approval before printing:** an image with the key dimensions, the plastic, the price and the date, sent to the customer for a yes | The preview is made for the owner, not for a customer | critical |
| C4 | Built 2026-12-09: `cad.py probe` (`cadlib/probe.py`) from the print-ready build's role map zones. **Fit probe:** `cad.py probe` prints only a thin slice around the mating features (10 to 15 minutes) when a part fits onto the customer's object | Raises first-time fit directly | high |
| C5 | Built 2026-12-09: `cad.py order quote` with `printer.toml` `[pricing]` (design levels, margin, minimum, rush; spec `specs/2026-12-09-customer-price-design.md`). **Customer price** (extends phase 25): design time, finishing and hardware work, margin, minimum order, rush, on top of plastic, power and amortization | No price can be quoted without it | high |
| C6 | Built 2026-12-09 in the separate repository `workshop-backup` (this one never goes online): PC, server, Google Drive and a private GitHub repository for the models, nothing deleted automatically; live once the owner deploys it and authorizes Drive. **Backup and versions of models and orders:** a private repository or a nightly backup of `parts/`, `orders/` and `bambu.db`, never the public repository | Models live in one place only, a power cut has already zeroed a ref | critical, cheap |
| C7 | Built 2026-12-09: `HARDWARE` in models (`cadlib/hardware.py`), approximate prices in `hardware.toml`, a `Hardware` line in build and kit reports, added to `order quote` (spec `specs/2026-12-09-bought-parts-design.md`). **Bought parts list:** screws, inserts and magnets from `cadlib.fasteners` and `cadlib.magnets` with counts and prices, per part and per kit | The models already know their hardware | medium |
| C8 | Built 2026-12-09 as a warning only (owner: the workshop sells a printing service, the owner decides about each model): `cadlib/licence.py` reads `SOURCE.md`, a remix build reports a `Licence` line, `order list` flags an order with an NC, ND or unknown remix; nothing is refused. **Remix licences:** a licence field in `SOURCE.md` and a refusal to quote a commercial order on a non-commercial licence | Legal risk | medium |
| C9 | Decided 2026-12-09: taken, the mesh from an image-to-3D service brought in as a remix (CLAUDE.md, `questions.md` "Figurine or portrait"); a service of our own may follow. `order sheet` and `order quote` take remix parts (2026-12-09), the sheet's hash covers `remix.py` and `source/`. **Organic shapes: the owner decides.** Figurines and portraits are not cadlib work: leave them out of the offer, or take a mesh from an image-to-3D service and run it through our checks | "Anything to order" includes them | decision |
| C10 | Built 2026-12-09: `build(p)` returns `{colour: solid}` with `COLOURS` (`cadlib/colours.py`), one 3MF object with a part per filament, `filaments` in the manifest; kits and `cad.py names` lists too (2026-12-09), mesh parts and pieces stay single colour. **Multi-colour export:** a model names a colour (filament) per body, the 3MF carries a filament per object and the print manifest lists them, so bambu-mcp slices one job on several AMS slots (its `slots` mapping already takes ready 3MFs). Today every own part leaves the workshop single colour | Lettering, signs, name plates and two-colour gifts are common orders and now need a ready 3MF made by hand in Studio | high |

Improvements to what exists (bambu-mcp): a failure reason button after a failed print, the fit
question only for parts whose manifest has fits, a template for personalised items (a list of names
to one kit, no manual transliteration, no repeated slicing; built 2026-12-09 in cad-workshop as
`cad.py names`, spec `specs/2026-12-09-names-batch-design.md`, kits take parts in colours too).
Added 2026-12-10:
- Copies of one part as separate objects (`COPIES = N`, README "Copies of one part"; cad-workshop
  #85, bambu-mcp #97): the printer can skip a failed copy. Before, copies laid out inside `build(p)`
  were one object and could not be skipped.
- bambu-mcp resumes a pause that is neither the owner's nor an emergency (#96, `auto_resume_stages`,
  empty until the P2S power-loss pause code is seen in the log), and asks «Допечаталась или
  прервана?» about a print whose end it did not see (#99).
- The 2026-12-09 review: important and smaller findings fixed (cad-workshop #84, bambu-mcp #93, #94),
  legacy and doc drift (#86, #98), PLA strengths from TDS V3.0 (#87).
- The review's test gaps closed (cad-workshop #89, bambu-mcp #100). The frozen topology key no longer
  depends on how a solid is meshed: CAD solids are keyed by their B-rep, so a `topology.npz` frozen on
  the PC matches on Linux, and CI builds every model with `CAD_TOPOLOGY=frozen`. A test fails on a
  frozen result no build reads (#91).
- bambu-mcp: a re-slice refused because the job's earlier sliced file is still being downloaded says
  so (#101). A print from the printer screen reprinted while the service was down or the link was
  lost is told apart from the ended one by its progress and its estimated start (#102).
- Deployed 2026-12-10 (server and PC slice-agent at bambu-mcp dev `3e3e6aa`).

Waiting until the pilot, not removed: the optimiser proposal and the infill beam analysis, more
work on 7e, and in bambu-mcp the daily prices, toolpaths for prints started elsewhere, printer
controls in the tab, label scan, a vision model for the plate check. The other backlog phases keep
their order after the pilot.

**Pilot:** after A, B steps 1 to 4, and C1 to C6: three to five orders from people the owner knows,
at a discount. Measured per order: time, tokens, prints until the part fits, the customer's
verdict. These numbers decide what of C7 to C9 is needed. Built 2026-12-10 (#90, spec `specs/2026-12-10-pilot-metrics-design.md`):
`cad.py order fit <id> <print>`, `order deliver <id> --verdict "..." [--hours H]` and `order pilot`
report per delivered order the days, the owner's hours, Claude Code tokens from the session logs,
the prints until the part fitted and the verdict. Left before the pilot: B step 3 (print quality
stage 0, the owner's bench work).


### 7a and 7b. Load-driven structure layer for the styles

- **What:** a style's structure is laid out by the part's loads, not only drawn: the calculation
  decides where material goes, the dialect decides what it looks like. For gaudi, hitech,
  parametric and biomech. Gothic is excluded (owner's call). Not started.
- **Shared mechanism (7a):**
  1. FEA on the solid envelope of the part (scikit-fem, tetrahedral mesh) with supports and load
     vectors from the archetypes' `Support`, `Load` and `Tunable` (and `LOADS` from phase 7):
     per-point stress magnitude and principal stress directions.
  2. FEA field → a per-dialect translator that lays out the dialect's own elements.
  3. Re-run FEA on the styled part, report a safety factor.
  4. Tune the archetype's `Tunable`s and re-check, once or twice.
  5. Print orientation from the load vector (tension along the layers, not across).
- **Per dialect, in this order** (the calculation gives the first two their form most directly):
  - **gaudi (7a):** the strut or arch as a funicular (thrust) line found from the load, by the
    hanging-chain method. The cross-section follows the force along the line.
  - **hitech (7a):** a truss layout and member sections from member forces (ground-structure truss
    optimisation: start from a dense set of candidate members, keep the ones that carry load).
  - **parametric (7b):** hex grading driven by the real stress field through the lattice's
    world-coordinate `field(x, y, z)` hook: denser cells and thicker bars where stress is high.
  - **biomech (7b):** organic cells graded by stress magnitude and stretched along the principal
    stress directions, so the tendon-like bars follow the load path.
- **Keeps:** each dialect's silhouette, the 45° overhang rules, B-rep and STEP output.
- **Notes:** printed plastic is anisotropic (interlayer strength 30 to 70% lower as printed), so
  absolute safety factors need coefficients from home break tests: three-point bending coupons
  with a bucket of water (a `bend` feature in the coupon generator, series A to E, part of 7a),
  not a `tensile` coupon. FEA runs on the PC only, not on the workshop server, in an optional uv
  group `fea` (scikit-fem, pyamg, pytetwild), with P2 tets only, on request (`build --fea`) and
  cached. Free topology optimisation stays a separate, later option.
- **Strength inputs (7a, before the dialects):**
  - a load class per `LOADS` entry (`short`, `repeated`, `held`, `cyclic`) with `k_duration`;
  - `k_z_asprinted` per plastic and the data sheet edition in `printer.toml`;
  - no node peaks at sharp edges, plus a concave-edge fillet check;
  - the shell + infill model from the print goal;
  - `k_T`/`k_E` against the service temperature;
  - Euler buckling for compression members.

  The process requirements in `PRINT_HINTS`, the joint checks and the deflection and UV rules are
  follow-ups. Details, sources and the calibration series are in
  `docs/superpowers/specs/2026-11-29-load-driven-structure-research.md`.
- **Effort:** about 8 days in total, split in two: 7a (strength inputs, FEA core, translator
  interface, gaudi, hitech, bending coupons) about 5 days, 7b (parametric, biomech) about 3 days.
  7a ends green on its own: two dialects load-driven, the other two unchanged.
- **Depends on:** phase 7 (loads), `cadlib.style` merged (PR Hustilin-Y/cad-workshop#3), scikit-fem,
  pyamg and pytetwild added with `uv add --group fea` (network only for that). For the
  calibration to stay valid, the `strength` goal in bambu-mcp becomes a fixed, versioned profile.

### 18. Site and terrain models seen from above

- **What:** gift models of a company's plant (several sites), a small neighbourhood or district:
  building footprints extruded to heights, optional terrain, on a base with an engraved name or logo.
  Foundation first: a `cadlib.site` module and an import tool, models of real sites only on request.
- **Data sources:**
  - OpenStreetMap buildings and footprints (`building=*`), heights from `height` or
    `building:levels` × a default storey height (for example 3 m), a default for untagged buildings.
  - Terrain from a DEM: Copernicus GLO-30 or SRTM. Flat sites can skip it.
  - Alternative: the owner's own site plan or a DXF from the company (often better for a plant:
    OSM may lack inner buildings, and the company's plan is what they will recognise).
- **Licences:**
  - OSM is ODbL. A print or picture made from it is a "produced work": attribution
    "© OpenStreetMap contributors" is required, on the base or a card with the gift, and in the README
    of any committed example. Data extracts themselves (the derived database) are not committed to the
    public repo: if they were, they would have to be offered under ODbL. Our code stays MIT.
  - Copernicus DEM: free with attribution ("produced using Copernicus WorldDEM-30 ... ESA"), SRTM is
    public domain (NASA). Attribution goes into the part's README and, for Copernicus, on the card.
  - The owner's or the company's own plans: their property, kept local, never committed.
- **Offline rule:** `cad.py` and models never go online. Data is fetched once, by the owner or by a
  separate import tool outside the build (an Overpass export saved as `.osm`/GeoJSON, a DEM tile as
  GeoTIFF), and stored as a file in the part's folder (ignored by git). The build reads only that file.
  `tests/test_no_network.py` keeps covering the module.
- **Scale and minimum features (0.4 nozzle):** a 200 m site on a 200 mm base is 1:1000. Walls and
  gaps below about 0.8 mm (2 lines) disappear: buildings narrower than that are widened or dropped
  with a report line, streets narrower than 0.8 mm closed. Heights below 2 layers (0.4 mm) are raised
  to that. The build report lists what was merged, widened or dropped.
- **Large sites and several sites:** split into tiles that fit the P2S bed (246 × 246 after margins),
  joined by pins or a jigsaw edge, or several sites as separate pieces of a kit (`kit.py`), each on
  its own base, with an index label. The hanger's split-and-join on `worktree-style-module` is reused
  if merged by then.
- **Colour:** buildings, roads, water and green areas as separate bodies, so AMS can colour them
  (bambu-mcp would need multi-material support), or as separate parts glued later. Single colour by
  default.
- **Base:** a plinth with the name or logo through `cadlib.text.label`, the north arrow, the scale and
  the OSM attribution engraved on the side.
- **Privacy and security:** industrial sites can be sensitive. Use only what is public in OSM or what
  the company itself hands over, do not add details from other sources (aerial imagery, staff
  photos), do not model security fences, gates or critical infrastructure in detail, and keep real
  sites local (never committed). A committed example uses a generic or invented site.
- **Phases:** (a) import tool + footprints and heights + base and labels + scale rules, 2 days.
  (b) terrain from a DEM, tiling and jigsaw, colour bodies, 1 to 2 days.
- **Not started.** Questions for the owner when it starts: a first real site, the gift size, colour
  or single plastic.

The bearing spec's open questions (which bearings, PETG or PLA, slicer hints) are asked when
phase 19 starts.

Not planned (from the ideas review): printed bearings, statistical tolerance stacks, printed pipe
threads for pressure, engine-bay hoses, photogrammetry, finished fishing or pot models (they are
built later from these modules on request).

## Status

- Phase 7c (topology optimisation for any part) is built and verified in code
  (`plans/2026-11-30-topology-7c.md`, "As built"). Owner's calls (2026-11-30): brackets, stands and shelves first, the domain from a block
  or the model, a preliminary run then the full one, smooth organic first, a planar mode with STEP,
  the dialect skins and the retirement of the bracket-only code in a later 7d. Phase 10 (hose) waits
  behind it on branch `claude/phase-10-hose`.
- Phases 7a and 7b (load-driven structure) are merged (PRs Hustilin-Y/cad-workshop#12, #13, #15):
  load classes, the printed shell, FEA on request with load cases, the bend coupon, truss and
  funicular layouts for hitech and gaudi (tip and shelf), stress-graded parametric and biomech
  lattices. Waiting: the bend coupon prints (PETG first).
- Phase 8 (shafts) is merged (PR Hustilin-Y/cad-workshop#17, `plans/2026-11-29-shafts.md`): standard
  shafts from data sheets (owner's call 2026-11-29: none in use yet), bores, printed stubs, the
  `shaft` coupon. Waiting: the shaft coupon prints once the owner has a real shaft.
- Phase 9 (snap-fits) is committed on branch `claude/phase-9-snaps` (`plans/2026-11-30-snap-fits.md`). Owner's calls
  (2026-11-30): snaps opened and closed often by default, the plastic that takes the strain best
  (PETG), the starting strains as planned. Waiting: the snap coupon prints.
- Phase 1 (openGrid and Multiconnect) is committed and checked in print (2026-11-28, PETG, 0.4
  nozzle): the slot piece and the snap tile fit the official board, snap and connector, no change.
- Phase 2 (coupon generator) is committed. Thread coupons cover M6 to M12 (see 11a). After it:
  `cadlib.magnets` (nominal disc sizes, pocket tool) and a multi-size `magnet` coupon.
- Phase 4 (materials and environment) is merged (PR Hustilin-Y/cad-workshop#6). HDT from Bambu data
  sheets, presets and the 10 °C margin approved by the owner (2026-11-28).
- Phase 7 (beam estimate from LOADS) is built and verified in code on branch `claude/phase-7-loads`,
  uncommitted until the owner asks. Plan `plans/2026-11-29-loads.md`. Owner's calls (2026-11-29):
  safety factor 3, loads in kg, a creep warning for PLA under held loads.
- Phase 6 (mounts and joints) is merged (PR Hustilin-Y/cad-workshop#9). Plan `plans/2026-11-29-mounts-joints.md`. Owner's calls
  (2026-11-29): both ball sizes, the most used pad patterns, clamps both screwed and press-on/snap.
- Phase 5 (vessel) is merged (PR Hustilin-Y/cad-workshop#8). Plan `plans/2026-11-28-vessel.md`. Owner's calls (2026-11-28): pots and
  vases only, a loose saucer and a reservoir base on a thread or bayonet with vents, the leak coupon
  at 3, 4 and 5 lines on the 0.4 nozzle. Fix after slicing (2026-11-29, branch
  `claude/leak-line-width`): walls are sized to the slicer's perimeters, which come in pairs, so
  the coupon is 2, 4 and 6 perimeters (0.80, 1.61, 2.43 mm) and `watertight_lines` starts at 4.
  Waiting: the leak coupon in water for 24 hours.
- Phase 3 (Gridfinity) is committed. Owner's
  calls (2026-11-28): no Gridfinity parts from others, the base fits their drawers (first one inside
  525 × 296 mm: 12 × 7 cells, 6 pieces), bins are not held down, so no magnets or screws, and no
  printed test pieces. Screw plates are left out. Spec
  `docs/superpowers/specs/2026-11-28-gridfinity-design.md`, plan `plans/2026-11-28-gridfinity.md`.

## Open questions before phase 2 (coupon generator)

1. Phase 1 test pieces: answered, they fit (see Status).
2. Magnets: answered. Neodymium discs, nominal sizes from sellers up to 10 × 3 (`cadlib.magnets`),
   no measuring. The `magnet` coupon prints 5x4, 6x2 and 10x3 strips.

## Open questions before phase 3 (Gridfinity)

1. The `magnet` coupon result: answered for 6x2 (PETG ideal at 0.10, `magnet_fit_mm` = 0.05). 5x4 and
   10x3 not tried yet.
2. Screws: answered, not needed (bins are not held down).
3. Gridfinity from others: answered, none.
4. Sizes: the first drawer is 525 × 296 inside. Bin sizes come with the first bins task.
