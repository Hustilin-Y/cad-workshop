### Added
- `fasteners.check_engagement(size, depth)`: a screw into plastic at least 2 × its diameter deep; `self_tap_hole` puts a warning in the report when its pilot is shorter.
- `fasteners.check_screw_access(body, mouth, into, size)` and `screw_clearance(...)`: 16 mm from a screw's axis to any wall on the screwdriver's way in, the way flaring at 45° from the hole's mouth (a low fillet beside the mouth is no obstacle, a tall wall is). `parts/example-bracket` checks both of its screws. From the book proposals (DFMA, Smyth).
