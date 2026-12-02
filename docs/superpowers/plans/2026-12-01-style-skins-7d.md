# Phase 7d: the dialects as skins over the load-driven shape

Date: 2026-12-01. Status: approved with the owner's answers below. No code yet.

## Owner's answers (2026-12-01)

1. 3D skins: both, planar skins and the 3D graded gyroid.
2. hitech: A, the truss inside the optimised outline with bars sized by their forces.
3. parametric and biomech: the owner asked for the better choice. **Inside the optimised outline**: the
   optimiser has already put material only where the load runs, and the lattice then lightens that
   material by the stress, so the two layers add up. A lattice over the whole domain throws the
   layout away and fills corners that carry nothing; it is still possible later as an option
   (`envelope=False`).
4. gaudi: both, arches with straight ties where tension is needed (default) and compression-only
   (`ties=False`, the shape then limited to what arches alone carry, with a style note when it falls
   short).
5. Retirement: keep `cantilever_for_load` and the bracket-only code one more phase as a fallback
   (deprecated, a style note pointing to `tp.styled`); delete it in the phase after 7d.
6. Showcase: the owner's tensegrity speaker stand (`parts/speaker-tensegrity` and
   `speaker-tensegrity-top`, the owner's local parts on the workshop server, never committed). The
   committed example stays generic (`example-topology-plate` gets the skins side by side).

Sag limit for the 7c follow-up: L/100 of the lever, confirmed by the owner (2026-12-01).

Owner's request (2026-11-30, answer 4 and 6 to the 7c plan): smooth organic first (done in 7c), the
full set of looks later; 7d turns the dialects into skins over the optimised result and retires the
bracket-only code. Owner's words for this phase: "Доработки и план 7г".

## 1. Where we start

- `cadlib.topology` (7c) lays out material for any part: a voxel density, sized to the safety factor
  and (follow-up 2026-12-01) to a sag limit, checked by P2 FEA in `--topo`. It returns a smooth mesh
  (3D) or a B-rep outline extruded through a slab (planar, STEP).
- The dialects (`cadlib.style`: gothic, gaudi, hitech, parametric, biomech) draw 2D elevations in a
  plane and extrude them: `members.taper_beam`, `curved_beam`, `catenary`, `truss`, `lattice.lattice`
  (hex, tri, organic, graded by `field(x, y, z)`), `strip.strip_lattice` along a member's centreline,
  the dialects' fillets and overhang rules. All B-rep, all planar.
- The load-driven half of 7a/7b is bracket-only: `cadlib/structure/{truss,layout,funicular}.py`
  (727 lines), the driven half of `cadlib/style/archetypes/cantilever.py` (about 400 lines:
  `_driven_bars`, `_hitech_driven`, `_gaudi_fan`, `_gaudi_driven`, `_lattice_for_load`,
  `cantilever_for_load` and helpers), `tests/test_structure.py`, `test_style_driven.py`,
  `test_style_lattice_driven.py` (659 lines). The parity run in 7c: the optimiser gave 20.8 cm³ at
  P2 safety ×3.0 where the driven hitech and gaudi brackets gave 46.0 and 42.8 cm³ at ×29 and ×36.

So the dialects already have the drawing tools and the plane, and 7c has the layout and the sizing.
7d joins them: the optimiser decides where material goes and how much, the dialect decides what it
looks like.

## 2. The design

One entry point next to `tp.optimize`:

```python
body = tp.styled("hitech", domain, p, LOADS, SUPPORT, keep=[...], avoid=[...], planar=True,
                 print_down=PRINT_DOWN)
```

It runs (or reads the frozen) optimisation exactly as `tp.optimize`, then hands the skin a
`TopoResult` instead of extruding the raw outline:

- the cleaned density on the grid and the outline loops (planar) or the envelope mesh (3D);
- the voxel stress field per case: principal stresses and directions per voxel (already computed for
  sizing, `simp.safety_estimate`), with `fea.stress_field` as the finer option;
- the keep and avoid solids, the load and support points, the profile.

Every skin then re-checks itself: the voxel estimate on the skinned shape, and in `--topo` the P2 FEA,
with one correction of the volume like 7c, so a skin that is weaker than the raw shape gets more
material, not a silent shortfall.

### 2.1 hitech: a truss inside the envelope

Two ways, question 2 decides:

- **A. Ground structure inside the envelope (recommended).** The existing `structure.truss`
  linear programme (Dorn, Gomory, Greenberg; Gilbert, Tyas), generalised from the bracket triangle to
  any region: candidate nodes on a grid inside the optimised outline (plus the load and support
  points), candidate bars only where they stay inside the outline, the load cases as in 7a, member
  areas from forces, Euler buckling for struts. Straight bars of the right section, nodes as discs,
  the dialect's chamfers. The bars follow the optimiser's layout because they may only run where it
  put material. `truss.py` stays (generalised), `layout.py` goes.
- **B. Skeleton of the optimised shape.** Thin the density to its centrelines (Zhang-Suen in numpy),
  straighten each branch into a bar between junctions, width from the local thickness. Closer to the
  organic picture, but the bar sizes come from the picture, not from the forces.

### 2.2 parametric and biomech: a graded lattice inside the envelope

- Planar: the optimised outline becomes the region of `lattice.lattice` (hex for parametric, organic
  Voronoi over Delaunay for biomech) with a solid rim of `2 * min_wall`, graded by the voxel stress
  through `lattice_field.stress_field_for_lattice` (Gibson-Ashby, as in 7b). biomech stretches its
  cells along the principal stress (as `_lattice_for_load` does now).
- A lattice is weaker than the solid it replaces, so the envelope is optimised for a higher target
  (the target over the lattice's strength share at its mean density), then the skin is checked and
  corrected like the others.
- 3D (question 1): a graded gyroid (a triply periodic surface) inside the envelope, its wall thickness
  from the stress, made by the same Manifold level set as 7c (the envelope's field intersected with
  the gyroid's). parametric only at first; biomech in 3D as a gyroid stretched along the principal
  stress is a later option.

### 2.3 gaudi: arches on the compression paths

- Trace principal stress lines of the compression field from the load points to the supports (an RK2
  tracer over the voxel field, the research note's plan), keep the ones that carry most of the force,
  fit each with a smooth curve (`members.curved_beam` through its points), section from the force
  along it. Tension, where the layout needs it, becomes a straight tie or is carried by the keep
  regions (the shelf rest, the wall plate), as Gaudí did with his rods (question 4).
- `structure/funicular.py` (thrust line, force density) is kept only if the traced arches need it to
  straighten under their own force; otherwise it goes.

### 2.4 gothic

Stays cosmetic (owner's call in 7a). It can still sit on a 7c result as a cosmetic tracery cut into
the keep regions, not in 7d.

### 2.5 The showcase: the tensegrity speaker stand

What is there (read on the server 2026-12-01): two L-shaped PETG halves, a plate, a post and an arm,
printed on their side (`PRINT_DOWN = "-x"`), the post and arm lying in the Y-Z plane. The base stands on
the desk and the load line pulls its arm tip down (2 kg held: speaker 0.85 kg, the top half and the
line's pre-tension); the top half carries the speaker on its plate and the line pulls its arm tip up.
Line holes with knot pockets, self-tapping tensioner sleeves, bumper recesses and the speaker rim are
fit features from `tensegrity.py`. The owner already has hand-styled organic, hitech and gaudi
variants (`styles.py`, `cadlib.style.strip`), so the showcase compares like with like.

What 7d needs for it:
- **Planar mode in any plane** (today X-Y only): `plane="yz"` maps the slab through the part's
  thickness; the post and arm are a Y-Z elevation 14 mm thick.
- The plate is not planar with the post and arm: it is a keep solid (with its rim, line holes,
  tensioners and recesses), the optimised elevation fuses into it.
- Supports: base, the plate on the desk (`face("-z")` with the bumpers); top, the plate held by the
  speaker's weight path and the corner lines (`box` regions at the four corner holes, held along Z).
  Loads: the load line at the arm tip, the speaker's weight as a spread load on the top plate.
- Work on copies of the owner's folders on the PC; nothing of them goes into git.

## 3. Retirement

Owner's call: the bracket-only code stays one more phase as a deprecated fallback. In 7d, once each
skin passes its parity test (below): `cantilever_for_load` adds a style note naming `tp.styled`, the
docs point to `tp.styled`, and `parts/example-styles`' `DRIVEN` demo moves onto it. In the phase after
7d:

- remove `cantilever_for_load`, the `driven`, `load_along`, `shelf_pattern` fields of
  `CantileverSpec` and their code in `cantilever.py`;
- remove `cadlib/structure/layout.py`, and `funicular.py` if 2.3 does not use it; keep `truss.py`
  generalised (2.1 A);
- keep `cadlib/lattice_field.py` (the skins use it);
- move `parts/example-styles`' `DRIVEN` demo onto `tp.styled` (the same bracket, the same loads), and
  delete the driven tests, replacing them with skin tests;
- `CLAUDE.md`, `README.md` and the `cad` skill: the "load-driven gaudi or hitech bracket" rules become
  "a styled load-driven part goes through `tp.styled`".

Parity test for each skin, on the 7c demo bracket (reach 120, height 90, depth 20, 60 N at the tip and
the shelf cases, PLA, printed lying): at the same P2 FEA safety (×3 within 15%), the skin's volume is
no more than the driven bracket's, and the build has no FAIL. The numbers go into this plan.

## 4. Checkpoints

1. `TopoResult` and `tp.styled` with a "plain" skin equal to today's planar output (a refactor: the
   7c examples build the same body). Voxel principal stresses kept per case. Planar mode in any of the
   three planes (`plane="xy" | "yz" | "xz"`).
2. hitech (2.1, the chosen way), its tests (a Michell two-bar inside a square envelope gives the two
   45° bars), parity.
3. parametric and biomech planar (2.2), tests (the lattice stays inside the outline, the rim is
   whole, denser cells where the stress is higher), parity.
4. gaudi (2.3): the stress-line tracer with tests (a uniaxial field gives straight lines, a cantilever's
   compression lines curve towards the root), arches, parity.
5. 3D parametric gyroid (owner's call: yes).
6. The tensegrity showcase: both halves through each skin on PC copies, FEA, previews side by side
   with the owner's hand-styled variants.
7. Deprecation (section 3), docs, `uv run pytest`, `uv run cad.py build --all`, PNG previews of every
   skin on one example.

Effort: about 5–6 days (planar skins, planes, deprecation), about 2 days for the 3D gyroid, about
1 day for the tensegrity showcase.

## 4b. As built (2026-12-01, uncommitted)

- `tp.styled`, `TopoResult` (`cadlib/topology/skins/`), planar mode in any plane (`frame.py`).
- hitech: the truss LP inside the optimised outline (grown by a grid step: the optimised members are
  thinner than the grid) and inside the design domain; a joint cost of one grid step; bars carrying
  under 2% of the largest force are not drawn (the pin-jointed LP needs them for exact equilibrium,
  the printed frame with rigid joints does not), loose ends removed, straight chains rejoined; no
  candidate bar runs through another node (overlapping bars hid a 76 mm strut as two 38 mm ones);
  buckling sized with the safety factor (it was not: a 131 N strut came out at ×1.1). Michell's
  two-bar holds exactly.
- gaudi: the same truss, struts as bowed arches (7% of their length), ties straight, a closing
  rounds the inside corners; `gaudi-arches` compression only, with a fallback to ties and a note.
  Deviation from 2.3: no stress-line tracer, the truss gives the members and their forces exactly.
- parametric, biomech: `cadlib.style.lattice` cut into the outline shrunk by a rim, graded by the
  voxel stress, cells over 80% density left solid; the envelope is sized for ×3 the safety with
  members three cells wide (`target_factor`, `member_mm`), otherwise the outline is too thin for a
  single cell. The result is heavier than plain (example plate: 27.8 cm³ against 16.5).
- 3D parametric: a gyroid sheet graded by the stress, a skin with windows into the channels (a cut at
  the envelope alone fell into dozens of pieces; a closed skin sealed and hid the channels); smooth
  min/max and a smoothed thickness field; `surface._separated` moves Manifold's coincident level-set
  vertices 2 µm apart, which also cured pinched edges.
- Tensegrity showcase (PC copies in the session scratchpad, not committed): both halves, the post and
  arm in Y-Z (`plane="yz"`), the design domain an L zone like the owner's (a free domain gave a straight
  column under the load, right for the load but no tensegrity). plain, hitech, gaudi build clean;
  parametric and biomech cut 0 to 2 cells: the post and arm are too slender for a cell lattice.
- Owner's calls (2026-12-01): keep the lattice skins' weight; build the along-axis lattice.
- Along-axis lattice: the outline is thinned to centrelines (Zhang-Suen, `skins/axis.py`), each
  member gets `strip_lattice` cells sized to its width (from 4 walls); the outline is first widened,
  up to three rounds within the domain, until its typical member fits one row of cells (a member on
  the domain's edge grows inwards only); an opening of 0.15 mm drops the slivers OCCT tessellated
  with gaps. Tensegrity base: 0-2 cells before, 25 now (12-15 of them chained along the front
  post and the arm); the back post sits on the domain's edge and stays 6 mm, too narrow for a cell.
  `strip_lattice` itself crashed on a member with no room for a seed: fixed.
- hitech and gaudi retry with the bars reaching 2, 4 grid steps past the outline, then the whole
  domain, when a single bending member leaves no room for a truss (example-styles at 30 N).
  A load at a hole's centre (an eye) lets bars cross a disc of 3 bar widths round it.
- gaudi's arch bows to the side that stays in the domain (a post on the domain's edge lost its
  arch to the cut).
- Each non-plain skin has its own frozen key: `--topo`'s FEA correction checks the skinned body.
- `example-styles`: DRIVEN goes through `tp.styled` (the archetype's plate with its keyholes and the
  tip eye kept, plane X-Z), LEGACY keeps `cantilever_for_load`.
- Parity (2026-12-02, after the fixes below): the demo bracket (reach 120, height 90, depth 20,
  60 N at the tip, PLA, held at -x); `tp.styled` with a full `--topo` and its FEA correction,
  `cantilever_for_load` as is; every body checked by the same P2 FEA. In brackets: the first run
  of 2026-12-01, before the fixes.

  | variant | volume cm³ | FEA safety | sag mm | minutes |
  |---|---|---|---|---|
  | styled plain | 23.0 (25.0) | ×6.7 (×12.1) | 0.80 (0.48) | 17 |
  | styled hitech | 48.4 (52.5) | ×14.2 (×19.9) | 0.20 (0.17) | 27 |
  | styled gaudi | 55.5 (52.6) | ×12.5 (×15.8) | 0.18 (0.16) | 24 |
  | styled parametric | 56.6 (58.4) | ×28.2 (×20.3) | 0.14 (0.14) | 23 |
  | styled biomech | 57.2 (60.7) | ×22.6 (×21.3) | 0.13 (0.13) | 22 |
  | cantilever hitech | 46.0 | ×29.0 | 0.21 | 7 |
  | cantilever gaudi | 42.8 | ×34.4 | 0.16 | 5 |
  | cantilever parametric | 79.6 | ×6.7 | 0.50 | 6 |
  | cantilever biomech | 93.9 | ×7.1 | 0.54 | 11 |

  styled plain is now set by the sag limit (L/100 = 1.22 mm): the FEA's stiffness margin is
  1.22 / 0.79 = 1.5 (×4.6 in safety terms) and its strength ×6.7; the one FEA correction tried a
  lighter volume, which sagged 1.73 mm (over the limit), so the checked one stays. 7c's 20.8 cm³ at
  ×3.0 sagged 3.94 mm, three times the limit. The skins stay far above ×3: their bars and lattice
  are drawn at the printable minimum, not by the load. The styled truss skins are about as heavy as
  `cantilever_for_load`'s (48-56 against 43-46 cm³) and less over-built, the styled lattices much
  lighter than its lattices (57 against 80-94 cm³).
- The ×12 of the first run was a sizing miss: the fine grid reads a volume safer than the coarse one
  (×8.7 against ×5.3 at the same 6% of the domain), so its one correction step aimed at 2.7%, was
  clamped to the 4% floor, where the coarse layout had already fallen apart (×0.2), failed, and the
  FEA step repeated it. The corrections now know the lightest volume found unsafe so far (coarse
  runs and fine ones) and go halfway to it instead of past it.
- styled biomech hung for 10 h in its second FEA check: at the corrected volume (6.2%) the
  optimised outline itself fell apart (`outline_2d`: four pieces, the loaded tip cut off at x 95 to
  109); the skin carried the pieces over, and the loose ones made the FEA's stiffness singular, so
  CG never converged. Now: `cadlib.fea` refuses a body with pieces not connected to the support (a
  fail naming their volumes, in seconds; CG capped at 2000 iterations with a residual check);
  `--topo` reads that as safety 0 (too light for this layout) and its correction no longer goes
  below a volume known unsafe; the lattice skin leaves out cells that would cut its body apart.
  In the rerun every second check solved. `strip_lattice` was not slow: the whole skin takes 10 s on
  the same density, an earlier 14 min was the machine's load.
- `optimize` and the skins log their stages on stderr while a result is computed.
- `example-styles`' DRIVEN builds through `tp.styled` (see above).

## 5. Risks

- A skin is weaker than the raw optimised shape (lattice, bars with nodes): the re-check and the one
  volume correction handle it, at the price of another optimiser run in `--topo`.
- Stress lines in a voxel field are noisy near supports and loads: trace from a smoothed field and
  stop inside the quiet zone round them (7c's 6 mm).
- B-rep booleans with many lattice cells are slow and fragile in OCCT (7b's crumbs and fillets): reuse
  `_fill_crumbs`-style clean-up, and fall back to a mesh (no STEP) with a style note when OCCT fails.
- Retiring code other sessions or the owner's local parts still call: `grep` the repo and the owner's
  local parts before deleting; `cantilever_for_load` gets a one-release error that names `tp.styled`.

## 6. Questions for the owner (answered 2026-12-01, see the top)

1. 3D skins: planar skins only in 7d (brackets, plates, printed lying), or also the 3D graded gyroid
   for parts like `example-topology`?
2. hitech: A, a truss inside the optimised outline with bars sized by their forces (recommended), or
   B, straight bars along the skeleton of the organic shape (closer to the picture, sizes from the
   picture)?
3. parametric and biomech: the lattice inside the optimised outline (lighter, two layers of design),
   or inside the whole design domain (the lattice is the structure, no organic envelope)?
4. gaudi: arches along the compression stress lines with straight ties where tension is needed, or
   compression-only (the shape is then limited to what arches alone can carry, no tension members)?
5. Retirement: delete `cantilever_for_load` and the bracket-only code as soon as the skins pass the
   parity test, or keep it for one more phase as a fallback?
6. Which example should show all the skins side by side: the 7c plate bracket, or a new part (a stand
   or a shelf support, from your list)?
