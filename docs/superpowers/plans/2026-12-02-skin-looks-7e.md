# Roadmap 7e: the looks of the load-driven skins

Owner's review (2026-12-02) of the 60 N bracket sheet, old `cantilever_for_load` against new
`tp.styled`: "Я считаю, что оно всё уродливое в новых вариантах... старые варианты значительно
красивее и опрятнее". The bar is the old styles' tidiness, with the shape still set by the load.

## 1. What goes wrong now

The optimiser is right: for a tip load on a wall plate it finds the same two members the old styles
draw, a tie along the top and a strut on the diagonal. The skins draw that result badly:

- plain: the raw level-set outline, members at the printable minimum, small triangles in the
  corners where the density filter leaves noise; no load eye.
- hitech: the least-volume truss is laid inside the thin optimised outline on a fine node grid, so
  it zig-zags through a narrow band: 72 bars, all 2.4 mm (the minimum), many nodes.
- gaudi: the same truss with bowed struts, so the zig-zag becomes a jagged arch.
- parametric, biomech: the lattice is cut inside the members, which are too thin for cells, so the
  result is a solid frame with a few holes (×22-28 against ×3: material without purpose).
- None has a load eye; the old ones all do.

## 2. Approach: skeleton first, then draw

One pipeline for every skin, replacing "cut the optimised outline":

1. **Skeleton.** Thin the optimised outline to its centrelines (`skins/axis.py`, done), merge them
   into a graph and simplify it to key nodes: supports, loads, junctions, real bends. Short spurs
   and noise triangles go. The 60 N bracket becomes plate, tie, strut, eye.
2. **Sizing.** Solve the simplified graph as a frame (rigid joints) under LOADS; each member gets
   the width its force and buckling need at the safety factor, then rounded to a few steps and
   given a floor per dialect (Q4), so members read as deliberate, not at the print minimum.
   The volume check and `--topo` FEA correction stay as they are, on the drawn body.
3. **Draw by dialect** (same skeleton, same sizes):
   - plain: smooth members, tapered to their force, generous fillets at joints;
   - hitech: straight bars of constant width, round node discs, chamfered ends; a long member may
     carry an even Warren infill (equal bays) if the owner wants a truss look (Q3);
   - gaudi: struts as smooth arches (one bow, no zig-zag), ties straight, wide fillets;
   - parametric: the members as a frame, and the panel they enclose (between the plate, the tie and
     the strut) filled with an even hex lattice, cells graded by the stress but laid on a regular
     grid aligned with the panel, whole cells only (Q2);
   - biomech: the same panel with organic Voronoi cells (seeded on a relaxed, even pattern) and
     smoothly blended members.
4. **Load eye**: a ring round the load point, part of the frame (Q1).
5. **Compare** each style with its old counterpart on one sheet, at 60 N and at a heavier load,
   before the old code is touched.

The old `cantilever_for_load` stays until the owner has judged every style side by side.

## 3. Questions for the owner

1. **Load eye.** Add an eye at the load point by default when the load sits on the domain's
   edge (as the old styles do), with the hole Ø given in LOADS (`"eye": 6`) or a default of 5 mm?
   Recommendation: by default, Ø from LOADS, else 5 mm.
2. **Lattice for parametric and biomech.** (a) a web panel between the members filled with cells,
   like the old parametric gusset, or (b) cells inside the members (as now, opens up only for a
   heavy load)? Recommendation: (a), it is the look the owner liked.
3. **hitech.** (a) the fewest bars (two or three, like the old one), or (b) the main members with an
   even Warren infill (equal triangles along the long members)? Recommendation: (a) by default,
   (b) as an option.
4. **Member width at light loads.** The load alone gives 4-5 mm members at 60 N. (a) load-sized
   with the print floor only (light, slender), or (b) load-sized with a dialect floor in
   proportion to the part (about 6-8 mm here, like the old ones)? Recommendation: (b), it keeps
   the proportions the owner liked and still grows with the load.
5. **plain.** Smooth organic members (the optimiser's look, cleaned), or straight like hitech
   without nodes? Recommendation: smooth.
6. **Showcase.** The 60 N bracket and a heavier one (say 300 N) on the sheet, and then the tensegrity
   stand? Recommendation: yes, the tensegrity last.

## 3b. Owner's answers (2026-12-02)

- hitech: the fewest bars, 2-3 like the old style; the even Warren infill is an option, off by default.
- Width: sized by the load with a style floor in proportion to the part (6-8 mm on the 60 N bracket).
- plain: smooth organic members, no ragged edges.
- Load eye: not by default ("Зачем вообще это ушко?"); opt-in through LOADS `"eye": d` for parts
  that hang something.
- Lattice: in the web panel between the members ("Да, в панели").
- Contact zones (added by the owner): a load acts exactly where it is placed, through a zone with a kind:
  - `pad`, the default: a resting surface such as a board on a shelf bracket, flat along the top over the given length;
  - `eye`: a hanging point, hole Ø d, opt-in only;
  - `face`: a push on an end face or a screw seat.

  The zone is non-design: kept solid at a printable thickness, with the force spread over it in FEA. The showcase shelves carry a board from above: a top pad along the board's length, no eye.
- Showcase: the 60 N and 300 N brackets on the sheet, the tensegrity stand last.

## 4. Steps

1. Skeleton graph and its simplification, tests on the 60 N bracket and a two-load shelf.
2. Frame sizing of the skeleton (rigid-joint beam elements, safety and buckling, dialect floors).
3. Draw plain and hitech, sheet against the old ones.
4. gaudi, sheet.
5. The panel lattice for parametric and biomech, sheet.
6. Load eye; the tensegrity showcase; docs, README, the cad skill, `example-styles`.

Effort: 2-3 days. Long runs (`--topo`, FEA) run detached.

## 5. As built (2026-12-02)

- Skeleton (`skins/skeleton.py`):
  - `key_points` thins the outline to its centrelines, keeps the real bends (Ramer-Douglas-Peucker at 0.6 × merge) and merges points closer than two floors.
  - Held edges add their points: half a member in from each end of the edge, merged.
- Frame:
  - `hitech.solve` runs the ground-structure LP on the key points.
  - A joint costs as much as 15 floors of bar, so the LP keeps 2-3 bars.
  - Widths are rounded up to 0.5 mm, never under the style floor (`style_floor`: 4.5% of the domain section's diagonal, 7 mm on the 60 N bracket).
  - The grid layout of 7d is the fallback when no frame can be drawn on the key points.
- The rigid-joint frame solve of step 2 was not needed: the pin-jointed LP with the floor gives the same two members. The FEA below checks the drawn bodies.
- Dialects:
  - `plain` is `Smooth`: the strips with a closing;
  - `hitech` is straight bars with node discs, `hitech-warren` adds an even Warren web (a web width of 0.5 floor, bays of 3 floors);
  - `gaudi` is an arch with a tie.
- Panels (`LatticeSkin._panels`):
  - The panels are the holes of the frame united with the keep sections.
  - The cell is 1.2 floors, and every bar is the print minimum stepped to 0.5 mm: the members are sized for the whole load.
  - `lattice(even=True)`: hex grids shifted to keep the most whole cells, organic seeds of one spacing with 12 Lloyd steps.
  - `_members` (7d) remains the fallback for a frame with no panel.
- Contact zones (`topology._contacts`, `Load.contact`, `Load.zone`):
  - pad, face and eye are kept solid, 2.5 min walls deep.
  - The force is spread over points 2 mm apart: in the grid (`domain.build_design`) and in FEA (`fea._to_load`).
  - A pad's load goes into the truss at its two ends, half each: the same moment at the support as the spread load. An end on the support, or on a kept solid that is held (the wall plate), goes straight into it.
  - The bars along a pad (within 2 floors and 20°) are widened for the spread load's bending between their ends (`pad_chords`, M = qL²/8): 10.5 mm at 300 N.
  - Three points along the pad gave a fan of 8-14 bars, which the owner would not call tidy: dropped.
- Minor bars: a key-frame bar under 15% of the largest force (drawn at the full floor all the same) loses its key point, and the truss is solved again (`MINOR_SHARE`).
- Node discs only where three bars or more meet; elsewhere a round end of the bar's own width.
- The lattice skins size their frame for the plain target: their raised `target_factor` (an envelope for the 7d member lattice) made the frame members 18.5 mm at 300 N and left the panel nearly solid.
  - An eye adds a hole of d plus `hole_clearance_mm`, and the pin bears on the ring's loaded half.
  - The zone's axis across is the domain's thinnest axis square to the load.
- 60 N bracket (cm³), old → new:

  | Style | Old, cm³ | New, cm³ |
  |---|---|---|
  | plain | n/a | 47.3 |
  | hitech | 46.0 | 46.3 |
  | gaudi | 42.8 | 45.9 |
  | parametric | 79.6 | 83.1 |
  | biomech | 93.9 | 70.3 |
- 300 N: the strut grows to 10.5 mm and the tie stays at the 7 mm floor. Volumes: plain 58.0, hitech 54.9, gaudi 55.2, parametric 87.4, biomech 77.3.
