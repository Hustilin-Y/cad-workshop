# Temperature tower

`temp-tower`: one 10 mm block per nozzle temperature on a 1 mm base, hottest at the bottom, about
55 × 17 × 71 mm for the default 7 blocks. Each block has its temperature on the front, a
45° overhang on the left, a 30° overhang (from horizontal) on the right and an 18 mm bridge over a
slot through the tower. Our own drawing from the usual facts of temperature towers.

Build: `uv run cad.py build calibration/temp-tower --print-ready --set START_C=250 --set STEP_C=5 --set BLOCKS=7`

| Parameter | Default | Allowed |
|---|---|---|
| `START_C` | 250 | bottom block, at most 320 °C |
| `STEP_C` | 5 | 1..20 °C colder per block |
| `BLOCKS` | 7 | 2..12, the top block at least 150 °C |

## Printing

The print manifest carries a `calibration` block (`test: temp_tower`, `variable:
nozzle_temperature`) with the height range of every block: section 0 runs from the bed to the top
of the first block (the base plate prints at the first temperature), section i from
`1 + 10·i` to `1 + 10·(i+1)` mm. bambu-mcp prints the first layers at the bottom value and puts an
`M104` at the first layer of each section; CAD Workshop itself knows nothing about the slicer. The
model asks for no supports: the overhangs and the bridge are the test.

## Reading the result

Look at each block, from the bottom up:

- strings between the core and the right pillar, and blobs on the front;
- gloss and layer lines: too hot looks glossy and soft at the edges, too cold dull and rough;
- the overhangs: the 30° side curls first when the plastic is too hot;
- the bridge: how far it sags under the slot;
- layer strength: snap a block off with pliers; too cold breaks clean along a layer.

Pick the middle of the range of good blocks, not its edge, and tell me the value.

## History

- 2026-12-05: first version (filament knowledge base, stage 5).
- 2026-12-09: bridge 8 → 18 mm, depth 10 → 15 mm (owner: the result should read more clearly). An 8 mm
  bridge held at every temperature and its gap hid thin strings; the 10 mm deep tower swayed at the top.
  The bridge is no longer held to `max_bridge_mm`: its sag is what the test shows.
