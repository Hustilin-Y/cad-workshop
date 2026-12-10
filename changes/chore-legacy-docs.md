### Changed
- `.gitignore` ignores archives and model files (`.zip`, `.7z`, `.rar`, `.3mf`, `.stl`, `.step`, `.stp`, `.obj`, `.shapr`, `.f3d`) anywhere under `remix/` outside the `remix/example-*/source/` stubs, so a download dropped or unpacked straight into `remix/` never reaches the public repository.
- The `detent` coupon names `[tolerances] detent_depth_mm` in `printer.toml` as where its result goes.
- `cadlib.fasteners.self_tap_hole`: comments and the unknown-size error are in English.

### Removed
- Dead code: `rules.apply_rules` (the tests call `run_rules`), `logo.render_top`, `shell.solid_shell`, `gridfinity.split_counts` (and its test), `fea.analyse` (the tests call `analyse_cases`) and the unreachable non-beam branch of `loads._check_case`.

### Fixed
- Docs: README says who writes the print manifest (`build --print-ready`, `coupon --print-ready`, `kit`, `names`, `probe`), describes the manifest's `calibration` block, no longer says there is no multi-colour printing, and gives the measured detent depth (0.75 mm, `detent_depth_mm`). The `coupon` help, the `cad.py` docstring, README, CLAUDE.md, the cad skill and `calibration/coupons/README.md` list all 12 coupons (`friction`, `detent` and `pilot` were missing); the `cad.py` docstring lists `mesh-preview`, `assembly`, `names`, `fonts` and `order quote/sheet/approve`. CLAUDE.md and the cad skill point load-driven styled parts at `tp.styled` instead of the deprecated `cantilever_for_load`, and the skill gives the current per-plastic fit rule (the fit key in `[materials.X]`). `printer.toml`: the `[estimate]` comment is back above `[estimate]`, and PLA's TDS edition (V2.0 vs V3.0) is marked as an open question for the owner.
