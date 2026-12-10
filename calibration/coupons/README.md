# Coupons

`uv run cad.py coupon <feature>` builds a calibration coupon here (`out/`): a row of samples, each
one stepped by `c` on the diameter and labelled (".05", ".10" …). Print it with the nozzle and
plastic you will use, try each sample with the real thing, and report the value that fits. It goes
into the `printer.toml` key the build names at the end.

| Feature | Try with | Default range, mm | Key |
|---|---|---|---|
| `hole` | a metal rod or drill shank of `--d` (8) | 0.0 to 0.5 by 0.1 | `hole_clearance_mm` |
| `press` | the printed key (exact `--d` pin and ring) | 0.0 to 0.25 by 0.05 | `press_fit_mm` |
| `slide` | the printed key | 0.15 to 0.5 by 0.05 | `slide_fit_mm` |
| `magnet` | your magnets: one strip per `--size` (nominal DxH, default 5x4, 6x2, 10x3), or one measured `--d`/`--h` | 0.0 to 0.3 by 0.05 | `magnet_fit_mm` |
| `thread` | a real bolt of `--size`: M6, M8 (default), M10, M12 | 0.2 to 0.5 by 0.05 | `thread_clearance_mm` |
| `leak` | water, 24 hours on a paper towel (cups with walls of 2, 4, 6 perimeters, even counts only; print with the `watertight` goal) | 2 to 6 by 2 | `watertight_lines` |
| `shaft` | the real shaft of `--size` (a `cadlib.shafts` name: pot-6d, pot-6k18, nema17-5d, n20-3d, square-8), the flat lined up | 0.0 to 0.45 by 0.05 | `shaft_press_mm` (pressed on), `shaft_slide_mm` (slides in) |
| `snap` | your thumb: press each arm's tip to the post beside it, 20 times (opened often) or once and hold (assembled once) | 1 to 4% strain by 0.5 | `[materials.<plastic>]` `snap_strain_repeat` / `snap_strain_once`, as a fraction |
| `friction` | a ramp of each angle and the loose block: lay the block on a ramp and see if it slides off by itself | 10 to 35° by 2.5 | `[materials.<plastic>]` `friction_mu`, the tan of the first angle it slides at |
| `detent` | each rotor on its stator's pin, turned by hand both ways | 0.60 to 1.05 by 0.15 | `[tolerances]` `detent_depth_mm` |
| `pilot` | a real self-tapping (or machine) screw of `--size` (default M3) | 2.4 to 3.0 by 0.1 | `cadlib.fasteners` `SELF_TAP_D` |
| `bend` | a bucket of water hung from a rider at mid-span, the bar on two supports 64 mm apart (five 10 x 4 bars and two riders; `--series A` lying, `B` standing, `C` solid lying) | no range | `[materials.<plastic>]`: `k_z_asprinted` from B, the as-printed strength from A and C |

Options: `--from`, `--to`, `--step` change the range, `--nozzle`, `--material` the profile,
`--print-ready` writes the print manifest for bambu-mcp. A coupon printed in another plastic than
PLA: the value that fits goes under the same key into that plastic's own `[materials.<plastic>]`
table, where it replaces `[tolerances]` plus the plastic's `clearance_add_mm`; the build says so. Printed threads below M6 don't build yet. The `bend` coupon has no range:
its text gives the break load the current data predict and how to turn the measured loads into a
factor (the series minimum or mean − 2·s, never the mean). Examples:

```bash
uv run cad.py coupon magnet
uv run cad.py coupon magnet --size 8x2,8x3
uv run cad.py coupon thread --size M6 --from 0.25 --to 0.45
uv run cad.py coupon bend --material petg --series B
```

## Results

- 2026-11-28, `magnet`, PETG, 0.4 nozzle, 6x2 strip only (no 5x4 or 10x3 magnets at hand yet):
  tight at 0.05, ideal at 0.10. `magnet_fit_mm` 0.1 → 0.05 (0.10 minus PETG's `clearance_add_mm`).
- 2026-12-01, `hole --d 3`, PLA (ELEGOO ruby red), 0.4 nozzle, tried with an M3 screw (no 3 mm rod at hand):
  at .10 the screw threads in with a tight grip, at .20 it threads in more easily, at .30 it slides
  through. `hole_clearance_mm` 0.2 → 0.3. An M3 thread is a little under 3 mm, so a true 3 mm rod
  may want a touch more: recheck with a drill shank when one is at hand.
- 2026-12-02, `snap`, PLA (ELEGOO ruby red), 0.4 nozzle, arms bent in the layer plane to their posts.
  Assembled once (each arm pressed to its post and held a minute): clean up to 3.5%.
  Opened often (pressed about 30 times): white marks at the root by the 30th press at 3%, clean at 2.5%.
  `[materials.PLA]` `snap_strain_once` 0.02 → 0.035, `snap_strain_repeat` 0.01 → 0.025.
- 2026-12-02, `press` and `slide` (d 8), PLA (ELEGOO ruby red), 0.4 nozzle, tried with each coupon's key
  (an exact Ø8 ring and pin). Press: at .05 very tight, at .10 in with force and holding; holes and pins
  alike. `press_fit_mm` 0.05 → 0.10. Slide: .15, the coupon's smallest value, already slides freely.
  `slide_fit_mm` 0.3 → 0.15 (it could be a little less: the slide coupon now runs .05 to .40).
- 2026-12-02, `thread --size M8`, PLA (ELEGOO ruby red), 0.4 nozzle, a real M8 bolt: at .20, the
  coupon's smallest value, it turns by hand all the way with a tiny play. `thread_clearance_mm`
  0.35 → 0.20 (the fit-test rings with the ISO profile wanted 0.4; the coupon's printable 45° profile
  takes much less). The thread coupon now runs .10 to .40.
- 2026-12-03, `friction`, PLA (ELEGOO grey), 0.4 nozzle: at 15° the block slides only when touched, at
  17.5° it slides off by itself from rest. `[materials.PLA]` `friction_mu` = tan 17.5° = 0.32.
- 2026-12-03, `pilot --size M3`, PLA (ELEGOO grey), an M3 screw: 2.8 tight self-tapping, 2.9 freer.
  `fasteners.SELF_TAP_D["M3"]` 2.6 → 2.8.
- 2026-12-03, `detent`, PLA (ELEGOO grey), 0.4 nozzle, five rotors turned by hand: every bump needs a
  first break-in turn (it yields a little, then turns easier). .45 stiff, .60 .75 .90 click, 1.05 jams
  even after break-in. The rotors' slide-fit bore needed silicone grease to turn on the printed pin, so
  the coupon's bore now takes the print-in-place gap. New `detent_depth_mm` = 0.75, the middle.
- 2026-12-05, `slide` (d 8, .05-.40) and `thread --size M8` (.10-.40), PLA (ELEGOO grey): slide .25
  slides freely; M8 .25 starts to turn comfortably, .30 about ideal. Both looser than the ruby red
  coupons of 2026-12-02 (.15 and .20): the spool matters, not only the plastic. `slide_fit_mm`
  0.15 → 0.25, `thread_clearance_mm` 0.20 → 0.30, the looser reading (a loose fit rarely breaks a
  part, a tight one does). The seam on round pins stands proud and is the main source of spread.

- 2026-12-05/06, bayonet test plates (`cadlib.bayonet`, d 30 keyed), PLA (ELEGOO grey): v1 jammed (the
  channel roof drooped onto the lugs); v2, its 45° roof turned the right way, turned but wobbled up and
  down, had a little play round and unscrewed itself, the 0.3 mm detent bump never clicked. v3 wedges the
  lug under a ramped ceiling, the lug's top at 45° like the roof: with no clearance left at the end in
  the model, it jammed 6° into the turn at preloads 0, .1 and .2 alike, so the print is tighter than the
  model. v4 left .10, .15 and .20 at the end: .10 and .15 jam on the way, .20 closes tight with no play.
  New `bayonet_lock_gap_mm` = 0.20.

## Waiting

- `shaft` (pot-6d): printed 2026-12-02, needs a 6 mm D shaft to read. `shaft_press_mm` and
  `shaft_slide_mm` (copied from the plastic fits) stay as they are until then.
- `leak` and `bend`: not printed yet. Each needs its own print settings (the `watertight` and
  `strength` goals), so they don't share a plate with the fit coupons.

The coupon is generated by `cadlib/coupon.py`; this folder has no model of its own, so
`build --all` skips it.
