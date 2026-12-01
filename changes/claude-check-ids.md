### Changed
- Every build check carries a stable `id` (from its name, e.g. `islands`, `bodies_above_the_bed`) and its numbers in `data` (e.g. `{"count": 3}`). The print manifest's check summary and the 3MF re-check match on ids and read the data, no longer the wording of the message. The manifest itself is unchanged.
- `kit` gives each part the same checks as `build`: a remix's original (its hash against SOURCE.md) and `EXPECTED_VOLUME_DELTA` are now checked in a kit too.
