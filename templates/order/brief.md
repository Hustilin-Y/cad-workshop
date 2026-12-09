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
colour = ""
quote_uah = 0           # the agreed price, always in UAH
approved_on = ""        # the date of the customer's yes
parts = []              # part folders, e.g. ["parts/hose-cap"]
jobs = []               # bambu-mcp job ids
prints = []             # bambu-mcp print ids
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

| Size | Value, mm | Tool | Who measured | Photo |
|---|---|---|---|---|
| | | | | |

## Photos

Files in `photos/`, one line each: file name, what it shows, ruler in shot (yes / no).

-

## Revisions

Dated list: what changed in the model and why.

- {{date}}: order opened.

## Quote

Price in UAH, what it covers (model, prints, test pieces, delivery), the date it was given.

## Approval

What was shown (preview PNG, assembly, a test print), when, and the customer's yes in their own
words with the date. No printing for the customer before this is filled in.

## Delivery

How and when it was handed over, paid or not.

## Notes

