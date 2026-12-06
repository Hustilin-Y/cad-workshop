# example-styles

The cantilever bracket archetype of `cadlib.style` in one of five dialects: a 6 mm wall plate with two M4 keyhole slots, a 120 mm arm with an eye for an M4 at the tip, and the bracing between them. It shows how the style toolkit composes a whole part, and it is the reference for tuning the dialects.

```
uv run cad.py build parts/example-styles --set STYLE='gaudi'
```

## What and why

| Dialect | Bracing | Finish |
|---|---|---|
| gothic | a straight flying-buttress strut from the plate's foot to the arm, above it a tall pointed (two-centred) window against the plate whose point stands just under the arm, a solid spandrel, a spear finial beyond the tip eye, nervure ribs in relief round the window head, along the strut and along the arm's lower edge | sharp edges with a chamfer |
| gaudi | a catenary brace of varying width from the plate's foot to the drooping arm | large soft roundings |
| hitech | a truss fanning from the plate's foot to round nodes under the arm, a row of triangle pockets along the arm's side like a lattice girder | crisp thin members, small roundings |
| parametric | a web under a curved underside, its whole field cut into a hex lattice whose bars thicken towards the plate-arm corner, where the bending peaks | smooth roundings |
| biomech | a sci-fi biomechanical look: the web is an organic cell lattice, irregular rounded cells (Voronoi-like, from a fixed seed so every build is the same) whose bars read as tendons thickening where they meet; smallest cells and thickest bars at the plate-arm corner, larger cells towards the tip and the underside, a solid rim all round | soft roundings |

- Every motif is structural: the strut, brace, truss, web and tendons carry the load, the lattice is densest where the bending peaks.
- Mounting: keyhole slots in the plate. Set two M4 screws in the wall 65.2 mm apart (centre to centre, the same for every dialect), leave the underside of each head 2.5 mm off the wall (the plate's back layer is 2.4 mm), put the bracket's round entries over the heads and slide it down 7.6 mm. The heads ride in a channel inside the plate, so nothing in front of the plate has to be opened up for a driver.
- The relief (gothic ribs, hitech pockets) is on the +Y face, which faces up when printed. The preview's isometric camera looks at the -Y face; the top and right views show the relief.
- The `example-styles-<style>-plus-y.png` files in `out/`, if present, are one-off renders of the +Y face (no command makes them, `out/` is not in git): the standard PNG always looks from -Y.
- The elevation is drawn in 2D and extruded, so the part stays B-rep and exports STEP.
- `PRINT_DOWN = "-y"`: lying on its side every opening is a vertical through-cut and the load acts along the layers, the strong direction. The archetype can also rebuild for `"-x"` (standing on the wall plate): voids then get 45° roofs, holes 45° caps.
- The plate's back (x = -`PLATE_T`) goes against the wall. The load hook for later stages is a 20 N pull straight down at the tip hole.

## Load-driven (roadmap 7d)

`--set DRIVEN=True` lays the bracket out by its load instead of by proportions: the archetype's wall
plate (with its keyhole slots) and the tip eye are kept, the space between them is the design domain,
and `cadlib.topology.styled` optimises it and draws it in the dialect (hitech a truss, gaudi arches and
ties, parametric and biomech a graded lattice; gothic stays cosmetic). `LOAD_N` (30 N) at the tip, or
anywhere on the arm with `--set LOAD_ALONG='shelf'`. The first build is a preliminary optimisation,
`--topo` the full one; both are frozen in `topology.npz`. `--set LEGACY=True` builds the deprecated
bracket-only layouts of 7a/7b (`cantilever_for_load`) instead.

## Key sizes

| Parameter | Value | Source |
|---|---|---|
| Reach × height × depth | 120 × 90 × 20 mm | example |
| Arm at the plate | 10 mm, tapering by the dialect | `DIALECTS[...].taper` |
| Plate | 6 mm | ≥ 2 × the 1.2 mm minimum wall |
| Keyhole slot | 4.5 mm wide = 4.3 (ISO 273 fine) + 0.2 clearance | `printer.toml` |
| Keyhole entry and channel | Ø7.6 = M4 head 7.0 (ISO 4762) + 2 × 0.3 slide fit, 4.3 deep behind a 2.4 mm back layer | `printer.toml` |
| Keep-out | the keyhole's outline grown by the 1.2 mm minimum wall | lattices stay clear |

## History

- 2026-11-27: created with the style module (cantilever archetype, four dialects).
- 2026-11-27: owner review: gothic became a flying buttress, parametric's hex field fills the web with visible grading, hitech's lattice moved to the arm's side as pockets, new biomech dialect, screws through keyhole slots instead of a bay in the web.
- 2026-11-27: owner review 2: biomech became an organic cell web (new `organic` lattice kind), gothic got a pointed window under the arm and a spear finial; lying down, the keyhole lip over the slot has a 46° underside; standing up, relief ribs end in slopes instead of flat shelves.
- 2026-12-01: DRIVEN now goes through tp.styled (roadmap 7d), the 7a/7b layouts under LEGACY.
