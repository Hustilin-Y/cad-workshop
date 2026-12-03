### Added
- Coupons `friction` (ramps 10-35° printed standing and a block: `friction_mu`), `detent` (stators with a `cadlib.detent` arm and labelled notched rotors: `detent_depth_mm`) and `pilot` (self-tap pilots at stepped diameters: `fasteners.SELF_TAP_D`).

### Changed
- From those coupons in PLA (2026-12-03): `[materials.PLA] friction_mu` = 0.32, `SELF_TAP_D["M3"]` 2.6 → 2.8, new `[tolerances] detent_depth_mm` = 0.75 (the default notch depth of `cadlib.detent`).
