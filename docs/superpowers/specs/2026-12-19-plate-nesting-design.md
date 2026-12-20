# Parts sharing a plate: clearance rule and plate packing (design)

Owner's request 2026-12-19: place several parts on one plate as densely as possible without
hurting the print, and spread a set of parts over as few plates as possible. It matters for batch
printing in the print shop. Code: `cadlib/plate.py` (the rule and the box packer),
`cadlib/nesting.py` (outlines), `cad.py` `_split_to_fit` (kits and names), `cadlib/copies.py`
(`COPIES`). Values: `printer.toml` `[plate]` and `plate_gap_add_mm` per plastic.

## Where it stood

- `layout_plate` put the parts' boxes in rows, left to right, 10 mm apart (`PART_GAP_MM`).
- A kit list that overflowed one plate was tried as listed, with every part's long side along X,
  along Y, then cut into plates greedily in the order listed.
- 56 Gridfinity bins (41.5 to 209.5 mm a side) in one list came out on 16 plates; ordering the lists
  by hand for the rows gave 11.
- PR #95 (`feat/kit-nesting`, 2026-12-14, not merged) added a raster nesting of outlines for one
  plate whose boxes overflow, with a fixed 5 mm gap in code. This work is built on that branch and
  replaces it: the raster is kept as the outline stage, the gap comes from the rule below, and
  the plate split is a packing instead of a cut in list order.

## The model

### Variables

For each part `i` of a list (a part is a mesh turned as it prints, its `PRINT_DOWN` side on the bed):

- the plate `p_i` it goes on, 1..K;
- its turn in plan `a_i`: 0° or 90° for a box (see "Turning"), any angle of
  `outline_angles_deg` when it is placed by its outline;
- the place of its box centre `(x_i, y_i)` on the bed.

### Constraints

1. **Clearance.** Two parts on one plate stand at least `r_i + r_j` apart, `r` being a part's
   *halo*: `r_i = c_i / 2 + b_i`, half its own clearance plus its brim (next section). For boxes
   the distance is taken along X or along Y (the boxes grown by their halos do not overlap), for
   outlines it is the true distance in plan.
2. **Bed.** A part with its brim lies inside the usable bed: the build area minus
   `bed_margin_mm` (5 mm) on every side. The rest of its halo may hang over that edge: nothing
   prints there.
3. **Excluded regions.** No part's halo covers a rectangle of `[plate] exclude_mm`.
4. **Orientation.** A part is only moved and turned about Z. It is never flipped or tilted, so
   the face on the bed stays on the bed and every check made for its `PRINT_DOWN` holds.
5. **Objects.** Every part and every copy stays its own 3MF object, so the printer can skip one
   that fails. Nothing is merged.
6. **Lists.** Parts of different kit lists never share a plate: a list is what the owner allows
   to print together (one plastic, one set of print settings).

### Objective, in this order

1. The fewest plates K. A plate is a print start, a bed to clear and a cool-down: it costs more
   than anything gained inside a plate.
2. The widest clearance that costs no plate: 10 mm (`gap_comfort_mm`), then halfway, then each
   part's own least. A dense plate is only worth its risk when it saves a plate.
3. The parts gathered on the first plates, so the last plate is the emptiest: it is the one that
   can wait for more parts, or the short print.
4. On every plate the block of parts centred on the bed: the bed's heat is most even in the middle
   and the first layer is best levelled there.

Balanced print times per plate were considered and left out: they do not shorten the total, and
objective 3 is more useful for a shop that adds orders to a half-empty plate.

## The clearance rule

`c_i = max(gap_min_mm + plate_gap_add_mm, 2 × min_wall_mm, min(height_i / tall_aspect, gap_comfort_mm))`

`b_i = brim_mm` when the part's `PRINT_HINTS["brim"]` is `auto` or `outer`, else 0.

Two neighbours therefore stand the mean of their clearances apart, plus both brims. The mean (not
the smaller) is the price of a halo per part: it lets the packer work on grown shapes, as Bambu
Studio's own arranger does, and it errs wide.

| Term | Value | Why | Source, status |
| --- | --- | --- | --- |
| `gap_min_mm` | 4.0 | Least free distance between two low parts: room for the first layers' squish (elephant foot, 0.1 to 0.2 mm a side), for strings between the walls to stay thin enough to snap off, and for fingers or a scraper | **Unverified.** Chosen between two known points: Bambu Studio's auto-arrange puts parts brim to brim (its item inflation is the brim width when the spacing is automatic, `update_selected_items_inflation` in `src/libslic3r/Arrange.cpp`, read 2026-12-19), and the workshop printed every kit so far at 10 mm. Needs a test plate |
| `2 × min_wall_mm` | 2.4 at 0.4 | Floor that grows with the nozzle (4.8 mm at 0.8) | The floor `COPIES_GAP` already had |
| `plate_gap_add_mm` | PLA 0, PETG 1, TPU 2, ABS and ASA 0 | PETG and TPU string and ooze between neighbours | **Unverified**, from the plastics' notes in `printer.toml`; no test plate |
| `tall_aspect` | 12 | The gap between two walls is a channel; deeper than about 12 times its width, the part fan's air does not flush it and travel strings pile up across it. A 60 mm part keeps 5 mm, 120 mm and taller 10 mm | **Unverified** rule of thumb. Needs a test plate of tall neighbours |
| `gap_comfort_mm` | 10.0 | Used while it costs no plate; the height term stops here | The old `PART_GAP_MM`, printed many times |
| `brim_mm` | 5.0 | Room for a brim on each side; brims of neighbours must not merge | Bambu Studio's default brim width. **Unverified for `auto`**: Studio sizes an automatic brim itself. A part with no `brim` hint gets none here, although Studio's automatic brim may add one to a tall slender part: the height term gives such parts more room, but it is not the same thing |
| `bed_margin_mm` | 5 | Unchanged | `printer.toml` `[printer]` |
| `exclude_mm` | `[]` | Bed regions the printer cannot use | The P2S machine profile of Bambu Studio (`resources/profiles/BBL/machine/Bambu Lab P2S 0.4 nozzle.json`, master, read 2026-12-19) has an empty `bed_exclude_area`. It also has `wrapping_exclude_area` X 153..216, Y 235..256, which Studio reserves only with clumping detection by probing switched on (off by default according to the 2.2.0 release notes, written for the H2D). **Unverified** on the owner's printer: if a dense plate is refused in Studio for that region, add `[153, 235, 216, 256]` |

Considered and not modelled:

- **Elephant foot and line width** beyond the floor: both are tenths of a millimetre, far under
  the floor.
- **Skirt.** The Bambu profiles print none. A skirt would need the bed margin, not the gap.
- **Prime tower.** A plate in several colours gets a tower that Bambu Studio places itself.
  With a full plate it may land on a part: Studio then reports the conflict. Not solved here.
- **Printing object by object** (sequential). It needs the gantry and nozzle clearances (72 mm
  radius on the P2S profile) and a print order; out of scope, the layout is for layer-by-layer
  printing only.
- **Warping plastics** (ABS, ASA). Close neighbours shield each other from draughts, a lifted
  corner needs room; no data either way, so no addition.
- **Similar heights on one plate.** Would cut travel over finished low parts. Not an objective yet.

## Turning

- 90° steps are always allowed: the bed face stays down, and the P2S moves the head in X and Y alike.
  A box turned by 180° is the same box, so the box packer tries 0° and 90° only.
- One visible effect remains: the slicer's top and bottom lines run at a fixed angle to the bed, so
  on a part turned by 90° they run the other way across it. For a set of visible parts that should
  match, a model sets `PLATE_TURN = False` and is never turned.
- Free angles gain nothing for boxes. For outlines they do (a part beside an arch), so the outline
  stage tries `outline_angles_deg`, by default the eight 45° steps PR #95 used. `PLATE_TURN = False`
  holds there too.
- `LOAD_DIR`, seams and the role map are about the part's own faces and its Z axis: a turn in plan
  changes none of them. Kits and lists write no role map; `COPIES` writes one and its copies are
  not turned at all.

## Algorithm

### Stage 1: boxes, exact (`cadlib.plate.pack`)

Each part is its box grown by its halo; the bin is the usable bed grown by the part's halo beyond
its brim (clamped per part, so a tall part with a wide halo still goes right to the edge).

- **MaxRects** (Jylänki, "A Thousand Ways to Pack the Bin", 2010): the free room of a plate is kept
  as its maximal free rectangles; a part goes to the corner of the rectangle that scores best.
  Five scores: best short side, best area, contact point, best long side, bottom left.
- **Two ways to fill plates**: first fit (each part into the first plate with room) and plate by
  plate (of all parts left, the best fitting one next).
- **Five orders**: by area, long side, short side, perimeter, and as listed.
- After each run the emptiest plate's parts are tried in the others' free room.
- The **rows of before** (as listed, long sides along X, along Y, cut greedily) run as three more
  candidates with the same halos.
- That is 53 candidate layouts per clearance level, three levels. The best by the objective
  wins; ties go to the earlier candidate. Nothing is random and nothing is timed, so the same
  input gives the same layout on any machine.

Rectangles are exact here, which the Gridfinity case needs: five 41.5 mm bins and four gaps fill
a row to the millimetre, and a raster would round that away.

**Never worse than before.** `_split_to_fit` first tries the old rows on one plate and keeps
them when they fit (an existing kit comes out unchanged). Otherwise the old greedy rows are among
the candidates at the 10 mm level with the same gaps, so the result has at most as many plates.
Two exceptions, both because the old layout broke the rule: parts with a brim hint now keep their
brims apart, and bed regions in `exclude_mm` are avoided (rows are skipped then).

Cost: a run is O(n · F) score evaluations and O(F²) pruning per part, F the free rectangles (tens).
Measured on this server (4 cores, 3 GB): 57 boxes, all three levels, 0.4 s per level; memory is
a few lists of tuples.

Limits: MaxRects is a heuristic. `lower_bound` (area and large parts) says how far a result can be
from the optimum; for the Gridfinity case the grid gives a sharper bound that is reached.

### Stage 2: outlines, raster (`cadlib.nesting.gather`)

Only when a part's shadow fills less than `outline_fill_max` (0.8) of its box and stage 1 left
more than one plate.

- Each part's shadow on the bed is drawn on a 0.5 mm raster (`outline_cell_mm`), grown by one cell
  so it never under-reports; copies share one drawing. This handles holes and recesses, which
  convex hulls cannot, and needs no robust polygon clipping, which no-fit polygons do.
- The emptiest plate is the victim. Its parts, largest first, are tried in every other plate:
  the placed parts' shadows are grown by their halo (plus one cell for the rounding of their
  place), the candidate's by its own, and one FFT correlation per angle gives every free
  position at once. The position that grows the plate's block least wins.
- A target plate's block is tried pushed into each corner of the bed, so a part beside it has all
  the slack on one side.
- All parts of the victim placed: the plate is gone, the next victim is tried. Otherwise the
  plates stay as stage 1 left them.
- When the chosen clearance level saved nothing, the tightest level is tried the same way.

Cost: (parts on the victim) × (other plates) × (corners, up to 4) × (angles, up to 8) correlations
of a 500 × 500 raster, about 10 ms each. Memory: a few float32 rasters, about 10 MB.

Limits: the raster is conservative by about 1.5 mm per pair of parts, so a part that fits with
less slack than that is not nested. Parts already placed do not move, only the block as a whole.
Only whole plates are emptied; stage 2 does not shuffle parts between full plates.

## Where it is used

- **`cad.py kit`, `cad.py names`**: `_split_to_fit` per list. The 3MF keeps the listed order of
  objects within each plate. The build prints the gap used and the plates saved by outlines.
- **`COPIES`**: stays one plate in a grid (its role map describes one unturned copy). Without
  `COPIES_GAP` the gap is the rule's: the widest level at which all copies fit.
- **`layout_plate`** (pieces of a split part, probes, and kit lists that fit in rows) is unchanged.

## What a test print must confirm

1. `gap_min_mm = 4`: a plate of low PLA parts 4 mm apart (strings, first layer, removal).
2. `tall_aspect = 12`: two 60 mm and two 120 mm walls at 5 and 10 mm (surface between them).
3. `plate_gap_add_mm` for PETG (1) and TPU (2).
4. `brim_mm = 5` with `brim: auto`: whether Studio's automatic brim stays within 5 mm.
5. A full plate on the P2S: that Studio accepts parts at the 5 mm margin in every corner and in
   the region 153..216 × 235..256.
