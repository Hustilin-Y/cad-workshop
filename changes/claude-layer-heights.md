### Added
- `cadlib.layers`: heights on whole layers of the profile's `layer_mm`. `snap(z, p, "up" | "down" | "nearest")`, `count`, `on_layers`, and for `_validate` `check_on_layers(p, LID_T=1.3, ...)` (names every height the slicer would round, with the whole-layer heights around it) and `at_least(z, n, p, name)`.

- Layer lock: geometry built on the layer grid records why (`cadlib.layers.lock`, used by magnet pockets and `check_on_layers`). The print manifest gets `profile.layer_mm` and `profile.layer_locked`, the build report an INFO `Layer` line, so the slicing side can keep the layer height the part was built for.

### Changed
- `cadlib.magnets.pocket_depth` rounds with `layers.snap`. Depths are unchanged.
