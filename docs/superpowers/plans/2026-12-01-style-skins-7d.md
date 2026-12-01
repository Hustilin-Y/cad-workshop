# Phase 7d: the dialects as skins over the load-driven shape

Date: 2026-12-01. Status: plan for the owner's approval. No code yet.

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

## 3. Retirement

Once each skin passes its parity test (below), in the same phase:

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
   7c examples build the same body). Voxel principal stresses kept per case.
2. hitech (2.1, the chosen way), its tests (a Michell two-bar inside a square envelope gives the two
   45° bars), parity.
3. parametric and biomech planar (2.2), tests (the lattice stays inside the outline, the rim is
   whole, denser cells where the stress is higher), parity.
4. gaudi (2.3): the stress-line tracer with tests (a uniaxial field gives straight lines, a cantilever's
   compression lines curve towards the root), arches, parity.
5. 3D parametric gyroid if question 1 says so.
6. Retirement (section 3), docs, `uv run pytest`, `uv run cad.py build --all`, PNG previews of every
   skin on one example.

Effort: about 5–6 days (planar skins and retirement), plus about 2 days for the 3D gyroid.

## 5. Risks

- A skin is weaker than the raw optimised shape (lattice, bars with nodes): the re-check and the one
  volume correction handle it, at the price of another optimiser run in `--topo`.
- Stress lines in a voxel field are noisy near supports and loads: trace from a smoothed field and
  stop inside the quiet zone round them (7c's 6 mm).
- B-rep booleans with many lattice cells are slow and fragile in OCCT (7b's crumbs and fillets): reuse
  `_fill_crumbs`-style clean-up, and fall back to a mesh (no STEP) with a style note when OCCT fails.
- Retiring code other sessions or the owner's local parts still call: `grep` the repo and the owner's
  local parts before deleting; `cantilever_for_load` gets a one-release error that names `tp.styled`.

## 6. Questions for the owner (before code)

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
