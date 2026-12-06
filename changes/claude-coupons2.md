### Added
- Coupons `friction` (ramps 10-35° printed standing and a block: `friction_mu`), `detent` (stators with a `cadlib.detent` arm and labelled notched rotors: `detent_depth_mm`) and `pilot` (self-tap pilots at stepped diameters: `fasteners.SELF_TAP_D`).

### Changed
- From those coupons in PLA (2026-12-03): `[materials.PLA] friction_mu` = 0.32, `SELF_TAP_D["M3"]` 2.6 → 2.8, new `[tolerances] detent_depth_mm` = 0.75 (the default notch depth of `cadlib.detent`).
- Bayonet (test plates 2026-12-05/06, PLA): the channel's 45° roof now grows from the outer wall (it drooped), and it is fused before the mouth's chamfer (OCC dropped it otherwise). The plug turns on the print-in-place gap. The detent bump is gone: the ceiling ramps down at 10° over the last of the turn and wedges the lug, whose top is now 45° like the roof, leaving the new `[tolerances] bayonet_lock_gap_mm` = 0.20 in the model, which the print closes.
- `slide_fit_mm` 0.15 → 0.25 and `thread_clearance_mm` 0.20 → 0.30 from the slide and M8 coupons in ELEGOO grey (2026-12-05).
- `cadlib.grip.fluted_knob`: flutes with rounded lands (the sharp ones cut the hand on a round knob).
