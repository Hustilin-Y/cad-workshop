### Added
- `calibration/temp-tower`: a temperature tower, one 10 mm block per temperature (`START_C`, `STEP_C`, `BLOCKS`), each with its label, a 45° and a 30° overhang and a bridge within `max_bridge_mm`.
- `calibration/retraction`: a retraction test, two Ø3 pillars 22 mm apart with the tested `VALUE` on the base; `VARIABLE` `length` or `speed`.
- `cadlib.calibration.block`: the optional `calibration` block of the print manifest (`test` `temp_tower`, `retraction` or `fit`, the `variable`, and `sections`, `value` or `samples`). A model declares it with `CALIBRATION(p)`; `build_manifest(calibration=...)` writes it, a manifest without it is unchanged. Fit coupons (hole, press, slide, magnet, thread, shaft) carry their samples in it.
