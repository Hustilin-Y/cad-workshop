# Design knowledge for FDM parts

Distilled rules from public sources, gathered 2026-12-01. Read this when a part has fits,
fasteners, load, cycling, or a choice of orientation/infill. Numbers come from other printers
and plastics: they set the starting point, the workshop's own coupons (`printer.toml`) win.

Source tags: [PR] peer-reviewed, [COMM] community test (CNC Kitchen etc., single printer, no
review), [GUIDE] vendor or community guide, [SEC] abstract only. Strength factors (layer
adhesion vs temperature, annealing, drying, creep, service temperature) are not repeated here:
`cadlib.loads` and `cadlib.service` hold what is applied, the owner's local strength report
(`reports/`, not in git) holds the sources when present.

## Holes, pins and fits

- **Holes and pins need separate compensation.** Pins follow the slicer's geometry closely,
  holes come out systematically small from thermal shrinkage. One clearance number for both
  is wrong by design. [PR] Sunar 2026, Scientific Reports
- **How much small:** M3-insert holes printed 0.1-0.25 mm under nominal on Prusa printers
  [COMM] CNC Kitchen. A study on 6.35 mm holes found over 1 mm undersize at 0.2/0.28 mm layers
  [PR, SEC] Panico 2026. Never assume, use the hole coupon.
- **Slicer-side hole expansion** of about 0.13 mm with 0 mm outer expansion gave ISO 286
  clearance fits on a desktop printer [PR] Grgić 2023, Processes. Our route is CAD-side
  (`hole_clearance_mm`), the effect is the same.
- **Material shrink scale** (XY, whole part): PLA ~0.35 %, PETG ~0.4 %, ABS/ASA ~0.7 %
  [COMM] CNC Kitchen "Calibration cubes are bad". Matters on long parts: 200 mm of ASA is
  ~1.4 mm short. Hole sizes do not follow this (see above), hole *positions* do.
- **Do not fix dimensions with e-steps or flow.** Flow is tuned on top-surface look, then
  dimensions via scale and hole compensation [GUIDE] Ellis' Print Tuning Guide.
- **Real wall width is less than n × line width.** Slic3r-family slicers (Bambu Studio is one)
  space adjacent lines at `w - h·(1 - π/4)`. Two 0.4 mm walls at 0.2 mm layers measure about
  0.757 mm, not 0.8 [GUIDE] Ellis, misconceptions page. Relevant when a wall is designed to be
  exactly `n` lines.
- **Shrinkage control by geometry (idea, ABS):** ribs from a hole out to the outer boundary
  pull the hole back against contraction [PR, SEC] Dilberoglu 2019.
- **Position error grows with part size,** hole diameter less so [GUIDE] Protolabs tolerances
  page (SLS/MJF data, direction holds for FDM).

## Heat-set inserts, nuts and screws

All CNC Kitchen [COMM], M3, PLA or PETG.

- **Hole for an as-printed hole:** ~0.2-0.3 mm over the maker's drilled-hole size (their best
  M3 was 4.2 mm printed vs 4.0 mm on the packet: ~90 % of max pull-out, no burr, insert
  pre-seats). Still ask the user to measure the insert: makers differ (CLAUDE.md rule).
- **Blind hole ~1 mm deeper than the insert,** straight, no taper needed. Keep a full wall
  around it.
- **Iron temperature:** 10-20 °C above print temperature (≈225 PLA, 245 PETG, 265 ABS).
- **Pull-out:** good knurled inserts 157-181 kg, cheap moulded ones 39 kg. A direct M3 screw
  into PLA held 142 kg.
- **Torque is where inserts win:** 3-4 N·m (bolt head shears first) vs ~1 N·m for a screw
  straight into plastic or a helicoil. Rule: direct screws for assemble-once, inserts for
  anything opened repeatedly or torqued.
- **Captive nuts:** a nut pocketed from below (load pushes nut into plastic) held 166 kg, a
  side-slot pocket 86 kg (PETG). Orient nut pockets so the load bears on the part, not on
  the slot.

## Orientation and layer height

- Upright (load across layers) is ~50 % of flat [PR] Gordelier 2019 review, [COMM] CNC Kitchen.
- If the load cannot be in-plane, tilting helps: PLA flat 63 MPa, 30° 44, 45° 40, 60° 36,
  upright 31 MPa (+27 % at 45° over upright) [COMM] CNC Kitchen 2025.
- Keep layer height ≤ nozzle/2 for Z-loaded parts: at 0.4 nozzle, 0.3 mm layers halved
  standing strength, 0.15 mm was best [COMM] CNC Kitchen.
- **Orientation as an optimisation:** build height and overhang area should be weighed
  together, up to 27 % print-time saving over overhang-only [PR] Crispo 2024, SMO. Multi-
  objective scoring with an anisotropic strength term reported up to 3× tensile gain from
  orientation alone [PR] Shen 2020. `cad.py orient` today ranks islands, base and overhangs.

## Face roles and the compiler's rules

- Each face of a part has a role (bed, mating, thread, cosmetic, hidden, seam). Helpers tag cylinders, cones and threads by signature; planar mating faces (a D-shaft flat, square or knurled bores, nut pockets) are never matched, so the model marks them with `roles.mark(faces, "mating", fit)`. The geometry rules cannot recognise such faces either.
- Fits live in the helpers, where the clearance comes from `printer.toml` and from the coupons. The compiler never offsets a mating face, so a rule that shaped it would silently change a tested fit. For the same reason `teardrop` leaves press and slide holes round, and `overhang_chamfer` chamfers a convex fillet tangent to its arc, so the part keeps the fillet's material.
- Cosmetic-zone caveat (print-quality spike, Bambu 3MF modifiers): a modifier that cuts a cosmetic outer face splits the outer wall there and adds seam-like lines on the visible face. Reinforce zones should end inside hidden or seam faces, which is why the role map flags a zone `touches_cosmetic`.

## Infill and walls

- Walls carry bending. Infill matters less than expected for mass: dropping PLA infill from
  100 % to 50 % saved at most ~17 % mass in 3-point-bend bars [PR] Gocyk 2026, Polymers.
  For small functional parts high infill is nearly free.
- PLA 9 mm bars in bending: 100 % infill 91 MPa vs 30 % + 3 walls 61 MPa at ~2/3 the density
  [COMM] CNC Kitchen.
- Honeycomb gave the highest absolute flexural strength among honeycomb/gyroid/Archimedean in
  PLA [PR] Gocyk 2026. Gyroid stays near-isotropic when the load direction is unknown, grid-
  type patterns lose up to 68 % across their axis [PR, SEC] Lambiase 2026 (PA6-CF, direction
  only). Rule: known load direction → aligned rectilinear/grid/honeycomb, unknown → gyroid.
- Infill percentage then layer height are the most influential parameters on strength across
  PLA/ABS/PETG [PR] Algarni 2021 (ANOVA over literature).

## Fatigue (snaps, clips, anything that cycles)

- **PLA design curve:** endurance limit at 2·10⁶ cycles ≈ **10 % of UTS**, S-N slope k = 5.5,
  assess with the maximum stress of the cycle (covers mean stress), 90 % survival; build
  direction effect small for flat-printed parts [PR] Ezeh et al. 2019, Int. J. Fatigue.
- Fatigue limits as fraction of static strength: ASA 25 %, PA12 17 %, PC-ABS 15 %, PC 7 %
  [PR] Rodrigues 2026, Polymers.
- Holes are worse fatigue raisers than edge notches in printed PLA [PR] Seifollahi 2025.
- For fatigue: lines parallel to tensile load, cross-over infill and higher density help,
  print speed matters little [PR] Bakhtiari 2023 review.
- Consequence: a snap that is opened daily must be designed to a fatigue strain, not the
  one-time Bayer strain limit.

## Living hinges

- Length for a bend angle θ around radius R: `L = θ/180 · π · R`. Split one wide hinge into
  several narrow ones with gaps: less force, survives one failing [GUIDE] Protolabs (SLS/MJF).
- FDM specifics (PETG/PP/TPU, print flat with lines running across the hinge) are UNVERIFIED
  here: make a coupon first.

## Code architecture (for cadlib and cad.py)

From "Architecture Patterns with Python" (cosmicpython.com, free):

- Functional core, imperative shell: `build(p)` and the checks are pure (shapes and numbers
  in, shapes and findings out). Export, PNG rendering, manifests and printing stay in the
  shell (`cad.py`, export adapters).
- Dependency direction: `cadlib` never imports `cad.py`, the renderer or printer code.
- Return effects as data (an export plan, a findings list) so `--dry-run` is trivial.
- Keep abstractions narrow and easy to fake; prefer fakes that record over `mock.patch`.
- Test pyramid: many fast tests on pure math (fits, walls, rules), few real builds, one CLI
  end-to-end per command. Test through public entry points with plain numbers.
- Values (dimensions, tolerances) as frozen dataclasses. Migrate incrementally, no rewrite.
