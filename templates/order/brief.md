+++
# Read by `uv run cad.py order list`. Keep it valid TOML: strings in quotes, dates as 2026-12-31.
id = "{{id}}"
# brief, measuring, modelling, approval, printing, delivered, cancelled
status = "brief"
customer = "{{customer}}"
contact = ""            # phone, Telegram, e-mail: how the customer is reached
created = {{date}}
deadline = ""           # a date (2026-12-31) once agreed, "" while unknown
quantity = 1
material = ""           # PLA, PETG, ABS, ASA, TPU (printer.toml [materials])
colour = ""             # as the customer reads it: it goes on the approval sheet as written
quote_uah = 0           # the agreed price for the whole order (all copies), a whole number of UAH (`cad.py order quote` writes it)
design_level = ""       # file, simple, complex: printer.toml [pricing] levels
print_cost_uah = 0      # the slices' own cost for the whole order (bambu-mcp: plastic + power + amortization); 0 before slicing
hardware_uah = 0        # bought parts the models do not declare (glue, a cable), at cost: their HARDWARE is added by `order quote`
finishing_uah = 0       # sanding, gluing, assembly; 0 when none
rush = false
approved_on = ""        # the date of the customer's yes (written by `cad.py order approve`)
approved_models = {}    # part -> hash of what builds it, as on the approved sheet (written by `cad.py order approve`)
parts = []              # part folders, e.g. ["parts/hose-cap"]
jobs = []               # bambu-mcp job ids
prints = []             # bambu-mcp print ids
fit_print = 0           # the print id (one of prints) whose part fitted (written by `cad.py order fit`); 0 while unknown
delivered_on = ""       # the date the order was handed over (written by `cad.py order deliver`)
owner_hours = 0         # the owner's own hours on the order, entered at delivery (`order deliver --hours`)
verdict = ""            # the customer's words on the result (written by `cad.py order deliver --verdict`)
+++

# Order {{id}}

## Need

What the customer wants and why: what the part does, what it replaces or fixes, what "good" means
to them.

## Mates with / environment / load

- Mates with or holds:
- Load: weight (kg), how long (short, repeated, held for months, cyclic), how often:
- Environment: indoors / outdoors / sun / heat (°C) / water:

## Measurements

All sizes in mm. Fill from the customer's measure sheet and photos; ask again when a value looks off.
Write each Size in the customer's language: the approval sheet shows it as written.

| Size | Value, mm | Parameter | Tool | Who measured | Photo |
|---|---|---|---|---|---|
| | | | | | |

Parameter: the model's UPPER_CASE parameter for this size (`ROD_D`, or `hose-cap.ROD_D` when the order has several parts: here a dot means `part.PARAM`, the part's folder name, unlike `--set module.NAME`). `cad.py order sheet` shows its value beside the customer's. Only the first table under this heading is read.

## Photos

Files in `photos/`, one line each: file name, what it shows, ruler in shot (yes / no).

-

## Revisions

Dated list: what changed in the model and why.

- {{date}}: order opened.

## Quote

Price in UAH for the whole order. `cad.py order quote <id>` adds a dated line with the breakdown; add what
it covers (test pieces, delivery) and when it was given to the customer.

## Approval

What was shown (the approval sheet from `cad.py order sheet`, an assembly, a test print), when,
and the customer's yes in their own words with the date. `cad.py order sheet` and
`cad.py order approve --words "..."` append dated lines here. No printing for the customer before
this is filled in.

## Delivery

How and when it was handed over, paid or not.

## Notes

