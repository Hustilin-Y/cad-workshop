# Print-quality reference coupons

Three coupons for the print-quality measurement program. The owner prints them, scans the walls on a flatbed scanner, and a later step computes a banding index from the scan. The tick grooves give the scale on a photo or scan without DPI.

| Folder | What it is | Goal hint | Use |
|---|---|---|---|
| `quality-wall` | Hollow box 40 x 20 x 60 mm (2 mm walls, open top) and a cylinder 30 x 60 mm on one 1 mm base. Label `QW`. | `balanced` | Wall banding on flat and curved walls. |
| `quality-seam` | Cylinder 30 x 40 mm and a box 30 x 30 x 40 mm with 6 mm vertical edge fillets on one 1 mm base. Label `QS`. The box's -Y face has a 1.2 x 1.2 mm full-height seam channel. | `quality` | Seam-paint spike: where the seam lands and how it looks. |
| `quality-small` | Column 8 x 8 x 40 mm on a 20 x 20 x 1 mm base. Label `QSm`. | `balanced` | Banding on a thin, tall part. |

## Tick strip

`quality-wall` and `quality-small` carry horizontal grooves on the +Y face, 0.4 mm deep and 0.6 mm tall (3 layers of 0.2), every 5.0 mm. Their lower edges are at Z = 5, 10, ... (55 on the wall, 40 on the small column), Z counted from the bed. The strip is at the -X end of the +Y face: 4 mm wide on the wall, 2 mm wide on the small column. Scan that face: the grooves are the ruler and also mark where to read the banding. The scan analysis finds the ticks at either side of the image, so the coupon may lie either way round as long as the layers run horizontally.

## Build

```
uv run cad.py build calibration/quality-wall --print-ready
uv run cad.py build calibration/quality-seam --print-ready
uv run cad.py build calibration/quality-small --print-ready
```

Files land in each folder's `out/`: `quality-<name>.3mf` and `quality-<name>.print.json`.

## Print

- Same plastic, nozzle and profile for every coupon of one comparison. Lay them as built, base on the bed, no supports.
- Change one setting at a time between prints and keep a note of it next to the scan.

## Scan

1. Lay the face with the ticks flat on the flatbed glass (the wall's +Y face, the small column's +Y face). For the seam, the face with the channel (-Y).
2. Scan at 600 dpi or more, colour, no auto-enhance. Keep the part square to the glass edge.
3. Name the file after the coupon and the setting under test.
