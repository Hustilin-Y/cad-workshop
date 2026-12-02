### Changed
- `cadlib.config` is the one reader of `printer.toml`: `printer_data()`, `materials()`, `material_names()` and `material(name)` (any case). `manifest`, `service`, `snaps` and `loads` use them instead of their own copies. `place_logo` without `p` takes printer.toml's default profile instead of a hard-coded 0.4 nozzle and 0.2 layer. From the book proposals (Ousterhout).
