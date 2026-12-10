### Added
- The print manifest's hints carry `loads: true` when the part declares `LOADS` (a kit plate when any of its parts does), so bambu-mcp can warn about a weak plastic. `loads` is set by the build only: `PRINT_HINTS` may not give it.

### Fixed
- `cad.py probe` wrote a print manifest even when a probe piece failed its checks: now it writes none, removes a stale one and exits 1, like `build`.
- `cad.py new remix` pasted the original's file name raw into `remix.py`: a name with a quote or a backslash broke the model or put code into it. The name now goes in as a Python literal (the docstring escaped), and a name with a control character is refused.
- `place_logo(..., mode="deboss")` cut through a thin wall (two bodies, the relief out of the back). It now needs the pocket's depth plus `min_wall_mm` of solid material under the logo and names the thickness when it is missing.
- The FEA cache key now includes the plastic's strengths (along and across the layers as printed), which pick the worst load case: a measured `k_z_asprinted` no longer reuses the old worst case. The cache version moved to 6, so old caches are solved again.
- `order approve` checked only the models: the sheet's sidecar now records `quote_uah`, `quantity`, `material`, `colour` and `deadline`, and approve refuses when the brief changed any of them since the sheet. An older sidecar without them is approved with a `WARN`.
- `preview`, `orient` and `assembly` crashed on a part in colours or in pieces: a part in colours is now drawn and ranked as one body, a part in pieces is refused with a message.
- A preliminary `order quote` of a part in pieces failed with the sheet's error: it now counts every piece times its copies.
- A build of a part in pieces had no `Hardware` line and no warning about undeclared hardware: it now has them, once, with the first piece.
- An order `material` that is not in `printer.toml` (`PLA+`) was priced at PLA's density without a word: `order quote` and `order sheet` now refuse it and list the known plastics. `order sheet` builds the parts with the order's plastic's fits instead of PLA's.
- The build wrote manifests bambu-mcp refuses whole: a name outside `A-Z a-z 0-9 . _ - space` (Cyrillic, `&`, `+`), more than 50 plates or 200 objects on a plate, more than 20 layer lock reasons, or a calibration block past its caps (20 sections, 30 samples, values 0..2 mm, labels of 20 characters). The build now fails with the reason and writes no manifest, and `cad.py coupon` checks its range before building.
