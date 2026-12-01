# example-topology-plate

A flat shelf bracket laid out by its loads in planar mode (`cadlib.topology`, roadmap 7c). The plate
(110 × 90 × 8 mm domain) is screwed flat to the side of a post with two M4 screws and carries a shelf on
its top edge: 4 kg at the tip or in the middle (two load cases, held for months). The optimiser works
on the plate's section and returns an outline extruded through the thickness: a B-rep, so a STEP too.

## Key sizes

| Parameter | Value | Source |
|---|---|---|
| Domain (reach × height × thickness) | 110 × 90 × 8 mm | example |
| Shelf rest (kept solid) | 5 mm strip along the top edge | at least two walls |
| Screws | 2 × M4 through the plate at x = 9, y = 18 and 66, a 4 mm boss round each (kept solid) | example |
| Load | 4 kg at the tip or the middle, `held` | example |

## Printing

- Plastic: PETG (`PRINT_HINTS`). Build with `--material petg`.
- Orientation: flat (the back on the bed): every load lies in the layers, no overhangs.
- Goal `strength`.

## History

- 2026-11-30: created with phase 7c (topology optimisation, planar mode). The frozen result is `topology.npz`.
