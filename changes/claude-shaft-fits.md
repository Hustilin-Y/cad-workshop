### Added
- `shaft_press_mm` and `shaft_slide_mm` in `[tolerances]`: fits for a real metal shaft in a printed bore (`cadlib.shafts.bore`), calibrated by the `shaft` coupon. They start as copies of `press_fit_mm` / `slide_fit_mm` and fall back to them when absent.

### Changed
- `cadlib.shafts.bore` takes the new shaft keys, printed stubs keep the printed-pin fits, and the `shaft` coupon reports into `shaft_press_mm` / `shaft_slide_mm`.
