### Added
- A plastic can hold its own measured fits: a fit key (`press_fit_mm`, `slide_fit_mm`, `hole_clearance_mm`, `thread_clearance_mm`, `magnet_fit_mm` and the other clearances in `cadlib.config.FIT_KEYS`) in its `[materials.X]` table replaces `[tolerances]` plus its `clearance_add_mm`. `cad.py coupon` printed in such a plastic names that key.

### Changed
- PETG fits measured on coupon plate 3 (2026-12-08, SUNLU PETG white, 0.4): press 0.10, slide 0.20, hole 0.25, thread 0.25, magnet 0.10, snap strains 4% repeat and once (the coupon's top, the limit is higher). PETG's `clearance_add_mm` goes from the 0.05 guess to 0: PETG came out as loose as PLA or looser.

### Fixed
- gaudi cantilever: the arm's underside is an arc instead of a spline (within 0.005 mm of it). OCCT's rounding along the spline left a fold 0.004 mm thick on the face, which the thin wall check counted with the new PETG fits.
