### Added
- Parts in colours (order readiness C10): `build(p)` may return `{colour: solid}` with `COLOURS` in the model. The 3MF holds one object with a part per filament, the print manifest lists `filaments` (bambu-mcp's multi-filament contract) and each plate the indexes it uses. Overlapping colours fail the build, the report has a `Colours` line with AMS and mixed-plastic warnings.
