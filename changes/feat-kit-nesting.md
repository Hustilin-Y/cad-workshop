### Added
- `cadlib.nesting`: parts sharing a plate laid out by their outlines on the bed (a raster of each part's shadow, 0.5 mm cells, grown by a cell), largest first, turned in plan by 45° steps, at the free spot that keeps the block smallest, 5 mm apart (`NEST_GAP_MM`). A part may go into another's recess or hole.

### Changed
- `cad.py kit` and `cad.py names`: a plate whose parts' boxes don't fit the bed, even turned, is nested by outlines before it is split onto more plates; the report says "nested by their outlines". Plates that fit as boxes are laid out in rows as before.
