# Mounts and Joints Implementation Plan (roadmap phase 6)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan
> task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** common ways to attach a part to something, as tools: a clamp on a board, a clamp on a
pipe, a bolt pattern for a bought pad, a ball for ball-and-socket arms, and the toothed rosette.

**Architecture:** `cadlib/mounts.py` (clamps, pad pattern, ball) and `cadlib/joints.py` (the rosette).
Plain functions returning build123d parts with the attaching face at a known place, so a model unions
them onto its own body. Every hole through `cadlib.fasteners`, every fit from the profile. An optional
openGrid back through `cadlib.opengrid`. Tested on plain blocks.

**Tech Stack:** Python, build123d, pytest, uv.

**Spec:** the roadmap's phase 6 section (`plans/2026-11-28-feature-roadmap.md`), the decisions below
and the owner's answers at the end. `cadlib/style/joints.py` (dovetail) belongs to the style module and
is not touched; the new `cadlib/joints.py` sits beside it with its own name.

## Design

- **Rosette** (`joints.rosette(teeth, r, p, *, thickness, bolt=None, flank_deg=45, trunc=0.75)`), taken
  from the owner's `parts/lamp-arm/arm.py` (`_teeth_pieces`, `_toothed_disc`), which stays as it is:
  Hirth-like radial teeth whose every flank is a plane through the axis point, so two discs mesh over
  the whole face in any `360 / teeth` step. One shape is both halves: the teeth face +Z, and
  `mated(part, teeth, step)` turns a copy over and half a pitch round onto it (a triangle wave
  shifted half a period is its own negative). Crests cut to `trunc` of their height so flanks touch and crests
  never bottom out. 45° flanks print on a vertical disc without support. A centre hole for the bolt
  through `cadlib.fasteners`.
- **Board clamp** (`mounts.board_clamp(thickness, p, *, depth, width, screw=None)`): a C-shaped jaw
  for a board `thickness` thick (a shelf, a table top), gap = thickness + `slide_fit_mm`. Without a
  screw it is a press-on clip (the jaw closes by `press_fit_mm` at its tip); with `screw="M5"` a nut
  pocket and a clearance hole for a tightening screw through the lower jaw.
- **Pipe clamp** (`mounts.pipe_clamp(d, p, *, width, kind="snap" | "split", screw="M4")`): a ring for
  a pipe or rod of Ø `d`. Snap: an open ring that grips past the middle (opening `d * 0.8`), bore
  `d + slide_fit_mm`. Split: two halves with ears, clearance holes and nut pockets, bore
  `d + slide_fit_mm`.
- **Bolt pattern** (`mounts.bolt_pattern(name, depth, p, *, screw=None, nut=False)`): the hole set
  of a bought mounting pad as a cutting tool, from a table with each source in a comment: `vesa-75`
  and `vesa-100` (VESA MIS-D, M4), `amps` (38 × 30, the screw size is not in any source found, so
  `screw=` is required), `camera` (one 1/4"-20 hole, with a 7/16" nut pocket if `nut=True`; the
  inch sizes go into `cadlib.fasteners`). No brand names in names or text.
- **Ball** (`mounts.ball(size, p, *, neck)`): a ball for the common 1" (25.4 mm, "B size") and 1.5"
  (38.1 mm, "C size") ball-and-socket arms, on a neck to its base, printed upright. Below 45°
  latitude the sphere would overhang, so a 45° cone tangent there carries it down to the neck
  (neck Ø half the ball's). Drawn at nominal size.
- **openGrid back:** `mounts.opengrid_plate(cells_x, cells_y, p)`: a back plate `BACK_MM` thick with
  an openGrid snap per cell (`cadlib.opengrid`), back face at Z = 0 as that module wants; a model
  unions any mount onto its front.

## Global Constraints

- No numbers in model code: fits from the profile, fastener sizes through `cadlib.fasteners`.
- `parts/lamp-arm/` is the owner's local part: read, never edited or committed.
- Every mount prints without supports in its stated orientation (45° rule, bridges up to
  `p.max_bridge_mm`) and passes `_validate`-style checks with a clear error.
- English in code and docs. Commit only on the owner's word.

## Review Focus

- Rosette with a tooth count that does not divide 360 evenly, or teeth so small at the rim that a
  crest is narrower than a line.
- Board thickness close to the jaw depth, or a jaw too thin for `min_wall_mm`.
- A snap pipe clamp for a small pipe (Ø 8) and a large one (Ø 50): grip and wall.
- Ball neck thinner than the wall rule; ball on the 0.6 nozzle.
- Bolt pattern holes overlapping the openGrid back.

---

### Task 1: Rosette in `cadlib/joints.py`

- [ ] Tests: tooth count and pitch; sides a and b mesh with no overlap at 0 and every pitch step, and
  overlap at half a pitch; crests truncated (a gap at the crests when meshed); 360 % teeth != 0
  refused; crest narrower than `line width` refused; bolt hole Ø from `cadlib.fasteners`.
- [ ] Implement, from lamp-arm's geometry, as parameters.

### Task 2: Board clamp and pipe clamp

- [ ] Tests: board gap = thickness + slide_fit; press-on tip closes by press_fit; screw variant has
  the nut pocket; jaw thinner than min_wall refused. Pipe bore = d + slide_fit; snap opening
  `0.8 d`; split halves fit around a Ø d cylinder without overlap; small and large d build.

### Task 3: Bolt pattern and ball

- [ ] Tests: each pattern's hole spacing and count match the table; unknown pattern lists the known
  ones. Ball Ø = nominal − press_fit, flat top one layer, neck ≥ min_wall; unknown size refused.

### Task 4: openGrid back, docs, verification, review

- [ ] `back="opengrid"` on the clamps and the pad plate; README, CLAUDE.md, cad skill, roadmap status.
- [ ] `uv run pytest`, `uv run cad.py build --all`: green. Fresh reviewer, fixes with tests.
- [ ] Report to the owner with a PNG of the tools on plain blocks; commit on their word.

## Owner's answers (2026-11-29)

1. No ball arms yet, make both sizes.
2. Bolt patterns: the most used ones.
3. Clamps: both, a screw with a nut and press-on / snap.

## Rulings during the build

- One rosette shape is both halves (`mated` flips and turns a copy half a pitch); no `side` argument.
- Any whole tooth count from 6 works (the teeth divide the circle evenly); the limit is a rim pitch
  of at least two walls.
- The ball has no flattened top and is drawn at nominal size: it prints upright and its top is a
  top surface; a 45° cone under it replaces the overhang below 45° latitude.
- 1/4"-20 sizes went into `cadlib.fasteners.INCH` (ASME B18.2.8 close fit, ASME B18.2.2 nut), and
  `clearance_hole` / `nut_pocket` take either table through `fasteners.thread()`.
- The AMPS screw size is required (`screw=`), no source found gives it.
- openGrid on mounts is a separate back plate (`opengrid_plate`) a model unions a mount onto, not a
  `back=` option on every mount.
- Review fixes: a rosette without a bolt keeps a 1 mm relief hole on the axis (all flanks meet in a
  point there and OCCT left an invalid solid); it prints toothed face up, not on its rim; the
  screwed board clamp's nut pocket opens into the gap so the nut bears on the pocket's floor; the
  split clamp's ears are sized to the nut pocket's corner, not its flats (the wall was 0.49 mm);
  the press-on clip grips by `grip` (0.6 mm, a starting guess) instead of `press_fit_mm` (0.05).
