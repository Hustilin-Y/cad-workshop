# example-topology

A shelf bracket whose shape comes from its loads (`cadlib.topology`, roadmap 7c). The design domain is
a free block 90 × 30 × 80 mm in front of a wall plate. The optimiser puts material where a 10 kg shelf
load, at the tip or in the middle (two load cases, held for months), travels to two M4 wall screws,
and sizes it to the safety factor of `printer.toml`. The example for any load-driven part: change the
domain, the keep and avoid solids, `LOADS` and `SUPPORT`.

## Key sizes

| Parameter | Value | Source |
|---|---|---|
| Domain (reach × width × height) | 90 × 30 × 80 mm | example |
| Wall plate, shelf rest (kept solid) | 4 mm, 3 mm | at least two walls |
| Screws | 2 × M4 at 14 and 62 mm, `cadlib.fasteners` clearance holes | example |
| Screwdriver channel (kept empty) | Ø10 in front of each screw head | M4 head and a driver |
| Load | 10 kg (a shelf of books) at the tip or the middle, `held` | example |
| Supports | the screw bores (radial and along the screw), the plate's lower half pressed on the wall (`box`, X only) | |

## Printing

- Plastic: PETG (`PRINT_HINTS`: a load held for months, PLA creeps). Build with `--material petg`.
- Orientation: standing on the wall plate (`PRINT_DOWN = "-x"`). The overhang filter grew every
  member up from the plate at 45° or steeper: no supports.
- Goal `strength`: thin members are almost all walls.
- The result is a smooth mesh: STL and 3MF, no STEP.

## History

- 2026-11-30: created with phase 7c (topology optimisation). The frozen result is `topology.npz`.
