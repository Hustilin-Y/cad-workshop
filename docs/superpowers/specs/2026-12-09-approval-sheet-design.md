# Approval sheet for customers (C3)

Roadmap item C3 (order readiness, `plans/2026-11-28-feature-roadmap.md`). Owner's choices 2026-12-09:
the sheet shows the customer's own measurements next to the model's values plus the overall size
(option "В з габаритом"), made by a command `cad.py order sheet <id>` (approach 1).

## Why

Before a paid print the customer says yes to what will be printed. Wrong sizes from the customer
are the main risk of an order, and the build preview is drawn for the owner (axes, projections,
a section), not for a customer. The sheet puts the customer's numbers beside the model's, so a typo
or a misread measurement shows before plastic is spent, and the yes is recorded in the order.

## What it does

`uv run cad.py order sheet <id>`:

- Reads `orders/<id>/brief.md`: the front matter (`parts`, `material`, `colour`, `quantity`,
  `quote_uah`, `deadline`) and the `## Measurements` table.
- Builds each part folder in `parts` from its model (`load_model` + `run_model`, the model's own
  parameter values, no `--set`), so the sheet never shows a stale `out/` file.
- Writes one PNG, `orders/<id>/approval-<yyyy-mm-dd>.png` (a second sheet the same day is
  `approval-<yyyy-mm-dd>-2.png`: a sheet already sent is never overwritten), and beside it
  `approval-<…>.json` with each part's `model.py` SHA-256, the PNG's SHA-256 and the number of
  mismatches (owner's final review, 2026-12-09):

  ```
  ┌───────────────────────────────────────────────┐
  │ Замовлення 2026-12-10-hose-cap      10.12.2026│
  │  [isometric render]      Габарит 60 × 42 × 18 мм│
  ├───────────────────────────────────────────────┤
  │ Розмір               Ваш замір   У моделі     │
  │ Внутрішній Ø трубки   25.0        25.0        │
  │ Відстань отворів      40.0        40.0        │
  ├───────────────────────────────────────────────┤
  │ PETG, чорний · 2 шт · 350 грн разом · до 15.12.2026 │
  │ Перевірте розміри. Друк після вашого «так».   │
  └───────────────────────────────────────────────┘
  ```

  Several parts: one isometric render with its overall size per part, side by side.
- Sets the order's `status` to `approval` when it is earlier in the list (brief, measuring,
  modelling), and adds a dated line under `## Approval`: which sheet was made.
- Prints the sheet's path and every mismatch.

`uv run cad.py order approve <id> [--words "the customer's yes"]`:

- Approves the newest sheet (by date and number in its name): sets `approved_on` to today and
  `status` to `printing`, records under `## Approval` the sheet, the first 12 characters of its
  PNG's SHA-256 and the customer's words, and writes the sheet's model hashes as
  `approved_models`: what the customer saw, not the model at approve time.
- Refuses when there is no sheet or no sidecar, when a part's `model.py` changed since the sheet
  (make and send a new sheet), and when the order is `cancelled`. Warns when the sheet had
  mismatches.
- Only `model.py` is hashed: a shared module or `printer.toml` changing is not noticed.

`uv run cad.py order list` gains two warnings (the row's `!` note, as for licences):
- status `printing` or `delivered` with no `approved_on`;
- a part's `model.py` changed after the approval (its hash differs from `approved_models`).

## The measurements table

The template's table gets a `Parameter` column:

| Size | Value, mm | Parameter | Tool | Who measured | Photo |

- `Parameter` names the model's UPPER_CASE parameter that holds this size (`ROD_D`). With several
  parts it is `<part folder name>.<PARAM>` (`hose-cap.ROD_D`).
- A row with a parameter shows the model's value beside the customer's. A difference over 0.01 mm
  (rounded to 6 decimals, so 25.0 against 25.01 is not one) is a mismatch: the row is marked on the sheet (red, «≠») and printed as `WARN`, the sheet is
  still written and the command exits 1, so the owner sees it before sending.
- A row without a parameter shows the customer's value and "—" for the model.
- An unknown parameter, a non-number value or a parameter that is not a number in the model is a
  `UserError` (exit 2), naming the row.
- A brief made before this change (no `Parameter` column) still works: every row has no parameter.

## Refusals (exit 2, no sheet)

- `parts` not a list of strings, empty, outside the repository, two parts with the same folder
  name, a part folder missing, or a folder without `model.py` (kits and remixes are not covered).
- `quote_uah` or `quantity` not a whole number over 0 (`quantity` missing means 1), or
  `material`, `colour` or `deadline` empty: the customer approves those too. `quote_uah` is the
  total for the order.
- A measurements row that is not a finite number, or has a value but no size. Only the first table
  under `## Measurements` is read.
- A part's model fails to build.

## Constraints

- The sheet's text is Ukrainian (the customer reads it); the command's output stays English, as
  every CLI output here. No logo, no contacts: the owner sends the sheet from their own account.
- Numbers with a dot, one decimal unless the value needs two; dates as `dd.mm.yyyy`; price in UAH.
- Drawn with matplotlib and the default lettering font (DejaVu Sans has the Ukrainian letters).
- `orders/` stays gitignored. No network.

## Approaches

1. **`order sheet` / `order approve` commands, a PNG** (chosen): fits sending in a messenger, uses
   what `orders` and `preview` already have.
2. HTML or PDF: nicer on paper, but needs a browser or new packages, and a PDF in Telegram is
   worse than a picture.
3. `build --order <id>`: ties a part's build to orders, awkward when an order has several parts.

## Non-goals

- Dimension lines on the views (option Б).
- Kits and `names` lists as order parts.
- Sending the sheet anywhere: the owner sends it.
- The customer price itself (C5): the sheet shows `quote_uah` as written.

## Left to the builder

- The sheet's exact layout, sizes and colours within the sketch above.
- Where the code lives: `cadlib/orders.py` for the brief and the table, a small
  `cadlib/approval.py` for the drawing.
