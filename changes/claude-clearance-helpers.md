### Added
- `cadlib.fasteners` sizes with the profile's clearance in: `clearance_d`, `cbore_d`, `csk_d`, `nut_flats`, `nut_corners`, `wood_clearance_d`, `wood_head_d`. `internal_thread_tube(..., p=p)` adds `thread_clearance_mm` to the nominal major diameter.

### Changed
- The fastener tools, `joints`, `mounts`, `shafts`, the cantilever and hanger archetypes and `example-bracket` take those sizes instead of adding clearances by hand. Shapes are unchanged.

### Fixed
- `board_clamp`'s width check for a nut pocket now counts the pocket's clearance, as the pocket is cut.
