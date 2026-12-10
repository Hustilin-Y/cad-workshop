# Bought parts list (C7)

Roadmap item C7 (order readiness, `plans/2026-11-28-feature-roadmap.md`). Owner 2026-12-09:
approximate prices for now, hardware is ordered from AliExpress; the owner corrects the prices.

## Why

A customer price (C5) needs the hardware a part takes: today `hardware_uah` is typed in by hand.
The models already cut the holes through `cadlib.fasteners` and `cadlib.magnets`, but a hole does
not know the screw's length, and a clearance hole plus a nut pocket is one screw and one nut, not
two purchases. So the part says what it takes, and the build checks that it said it.

## Approaches

1. **The part declares its hardware** (chosen, Claude's pick, not objected to): `HARDWARE` in the
   model, sizes checked against cadlib's tables, a warning when the model cuts fastener or magnet
   holes but declares nothing. Exact; written by Claude while modelling.
2. Counted from the role marks the helpers leave: nothing to declare, but no screw lengths and the
   screw-plus-nut pairs are a guess. Wrong prices in a quote.

## What it does

**In the model**, next to the parameters:

```python
HARDWARE = [("screw M3x12", 4), ("insert M3", 4), ("magnet 6x2", 2)]
```

Item names, checked by `cadlib.hardware.parse` (ValueError naming the item):

| Item | Size checked against |
|---|---|
| `screw M<d>x<length>` (an optional standard after it, e.g. `screw M3x12 DIN912`) | `fasteners.METRIC` |
| `nut M<d>`, `washer M<d>`, `insert M<d>` | `fasteners.METRIC` |
| `magnet <d>x<h>` | `magnets.CATALOGUE` |
| `other <free text>` (a bearing, a spring) | nothing |

Counts are whole numbers over 0, per copy of the part.

**Prices**: `hardware.toml` at the root (committed: approximate AliExpress prices, no personal
data), one table per item: `pack_uah`, `pack_count`, optional `note`. The price of one piece is
`pack_uah / pack_count`. A screw is priced by its exact length (`"screw M3x12"`) when the file has
it, otherwise by its size for any length (`"screw M3"`, builder's call: AliExpress sells assorted
sets); the optional standard is not part of the price key. A kit's existing `FASTENERS` names are
priced when they parse (`M3x10 countersunk`, `nut M3`, `M3 nut`) and listed as unpriced otherwise. The file says the prices are approximate and when they were
set.

**Build report**: a `Hardware` line (info) listing the items and their cost in UAH; a missing
price is a warning naming the item. A model that uses `fasteners.*` or `magnets.pocket` (their role
marks) but has no `HARDWARE` gets a warning. `HARDWARE = []` says "none" and silences it. A kit's
report sums its parts by their counts.

**Order quote** (`cad.py order quote`): the hardware sum is each part's `HARDWARE` priced from
`hardware.toml` times `quantity`, plus `hardware_uah` from the brief for anything the models do not
declare (glue, a bought cable). Both show in the breakdown. A declared item with no price refuses
the quote (exit 2), naming the item: a price must not silently miss it. At cost, no margin.

## Constraints

- No network. Prices are typed in, never fetched.
- Sizes come from cadlib's tables, no new size table.
- English CLI output, UAH.

## Non-goals

- Counting hardware from the holes (approach 2).
- Fetching AliExpress prices, tracking price history.
- A shopping list across several orders (later, when orders exist).
- Remix parts: they may declare `HARDWARE` the same way; nothing checks their holes.

## Left to the builder

- The first `hardware.toml` entries: the M2 to M5 screws in common lengths, nuts, washers, inserts
  M2 to M5 and the magnet catalogue, at approximate prices.
- How the report line is worded.
