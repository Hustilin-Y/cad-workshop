# Customer price (C5)

Roadmap item C5 (order readiness, `plans/2026-11-28-feature-roadmap.md`), extends phase 25.
Owner's choices 2026-12-09: design work is priced by fixed levels, the formula and the numbers
below accepted as proposed ("Годится, делай").

## Why

No order can be quoted today: bambu-mcp gives the print's own cost (plastic, power,
amortization), nothing adds the design work, the margin, hardware, finishing, a minimum or rush.
The price must be known before modelling (from the brief) and firm after slicing, and it ends up
as `quote_uah` on the approval sheet (C3).

## The formula

```
design level                         (fixed sum per level)
+ print cost × (1 + margin)          (print cost: the whole order, all copies)
+ hardware                           (at cost)
+ finishing                          (a sum, when there is any)
= subtotal, raised to the minimum order
× (1 + rush), when rush
rounded up to a whole 10 UAH
```

Numbers in `printer.toml`, `[pricing]` (UAH):

| Key | Value |
|---|---|
| `levels` | `{ file = 0, simple = 200, complex = 500 }` |
| `margin` | `0.5` |
| `minimum_uah` | `100` |
| `rush` | `0.3` |
| `preliminary_uah_per_g` | `1.7` (print cost per gram of plastic before slicing: the temperature tower, 18.56 UAH for 11 g) |
| `round_to_uah` | `10` |

Levels: `file`: a ready file, only checked and sliced; `simple`: a part to measurements with one
or two fits; `complex`: several fits, a load, or an assembly of parts.

## What it does

The brief's front matter gains:

```toml
design_level = ""       # file, simple, complex (printer.toml [pricing] levels)
print_cost_uah = 0      # the slices' own cost for the whole order (bambu-mcp: plastic + power + amortization), 0 before slicing
hardware_uah = 0        # screws, inserts, magnets at cost
finishing_uah = 0       # sanding, gluing, assembly, 0 when none
rush = false
```

`uv run cad.py order quote <id>`:

- Reads the brief and `[pricing]`.
- Print cost: `print_cost_uah` when over 0 (firm). Otherwise preliminary: each part built as for
  the sheet, its estimated grams (`cadlib.estimate`) × `quantity` × `preliminary_uah_per_g`.
  A brief with no parts yet: preliminary print cost 0, said so.
- Prints the breakdown (English), one line each: level, print (firm or preliminary, with the
  grams), margin, hardware, finishing, minimum applied or not, rush, total.
- Writes `quote_uah` and adds a dated line under `## Quote`: the total, firm or preliminary, and
  the breakdown in one line. `--dry-run` prints without writing.
- Refusals (exit 2, nothing written): `design_level` empty or unknown, a negative or non-numeric
  cost, `[pricing]` missing a key.

Claude fills `print_cost_uah` from bambu-mcp `job_status` (`plates[].cost_total`, summed over the
plates, times how many times the job prints for the order) after slicing: cad-workshop itself
never goes online.

## Constraints

- Every brief edit keeps the rest of the file byte for byte (the C3 helpers `set_front`,
  `add_line`).
- CLI output English, money in whole UAH.
- No network.

## Approaches

1. **Fixed design levels** (chosen): a price before modelling, sums the owner sets.
2. Hourly rate × hours: honest but the hours are unpredictable when Claude models.
3. Print only with a margin, design free: simplest, but numbers unlike real orders.

## Non-goals

- Fetching the slice cost from bambu-mcp (cad-workshop never goes online).
- A bought parts list with prices (C7): `hardware_uah` is typed in by hand.
- Discounts (the pilot's discount is given by changing `quote_uah` by hand or a lower level).

## Left to the builder

- Where the formula lives: a small `cadlib/pricing.py` (pure, tested), the command in `cad.py`.
- The `## Quote` line wording.
