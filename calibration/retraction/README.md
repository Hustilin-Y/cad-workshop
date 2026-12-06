# Retraction test

`retraction`: two Ø3 × 10 mm pillars 22 mm apart on a 30 × 8 × 0.6 mm base, the tested value
embossed between them. Under 1 g and a few minutes per print. One print per value: retraction
can't change in the middle of a print on a Bambu printer. Our own drawing from the usual facts of
retraction tests.

Build: `uv run cad.py build calibration/retraction --print-ready --set VALUE=0.6`

| Parameter | Default | Allowed |
|---|---|---|
| `VARIABLE` | `"length"` | `"length"` (`filament_retraction_length`, mm) or `"speed"` (`filament_retraction_speed`, mm/s) |
| `VALUE` | 0.8 | length 0..10 mm in steps of 0.01 (label "0.0", "0.8", "0.25"), speed 1..120 whole mm/s (label "30") |

## Printing

The print manifest carries a `calibration` block (`test: retraction`, the variable's slicer key and
`value`). bambu-mcp slices it with that value as a filament override on top of the spool's preset.
Z-hop is never changed by a run. Speed is a separate run, only when asked.

## Reading the result

Look between the pillars against the light: fine strings or hairs mean too little retraction;
gaps, under-extruded first lines after each travel or blobs mean too much. Pick the shortest
length that prints clean and tell me the value.

## History

- 2026-12-05: first version (filament knowledge base, stage 5).
