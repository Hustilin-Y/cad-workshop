### Added
- `cadlib.fasteners`: `up=` on every hole tool and `nut_pocket` gives a hole lying along the bed a 45° roof (a teardrop, or a roofed hexagon), and `bridge="stepped"` / `"sacrificial"` on `counterbore_hole` and `nut_pocket` makes the layers over a pocket that opens onto the bed bridge between solid edges. Both are opt-in, existing shapes do not change.

### Changed
- `chamfer_ring` default width is `max(0.6, 0.1·d)` instead of a flat 0.6 mm.
