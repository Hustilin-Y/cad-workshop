# Personalised items: one model, a list of texts, one 3MF (design)

Order readiness, "a template for personalised items". Owner's choices 2026-12-09: a general
mechanism for any model with a text parameter (not a ready keychain), as its own command, with
colours.

## Why

Name tags, keychains, door signs, class sets: the same part with a different name on each copy.
Today that is one `build --set NAME=...` per name and the plates laid out by hand, then one
bambu-mcp job each. The order should be one list in, one 3MF and one job out.

## Goals

- `uv run cad.py names <part folder> <list> [--param NAME]`: every value of the list built as a copy
  of the part with that value in the parameter, each copy checked as `build` checks a part, all
  copies laid out on as few plates as fit, one `out/<NAME>-names.3mf`, one print manifest, one PNG.
- The list: a `.txt` file, one value per line (blank lines and `#` lines skipped), or values
  separated by commas on the command line. A `.csv` file with a header row sets several parameters
  per copy (`NAME,YEAR`), one row a copy.
- The parameter: `--param`, else the model's `TEXT_PARAM = "NAME"`, else an error that asks for it.
  Values always go in as text (`"2026"` stays a string). `--set` still works for the rest.
- Cyrillic names as they are: the font has Ukrainian and Russian letters, 3MF object names are the
  names themselves. A value with a character the font lacks fails before building, naming it.
- A model that returns `{colour: solid}` (C10) gives each copy a part per filament: each copy is
  one object of colour parts in the 3MF, and the manifest lists the filaments once, each plate the
  indexes it uses.
- The same value twice in the list is two copies (`Аня`, `Аня#2`).
- A copy whose checks fail (a name too long for the plate in `_validate`, over the bed) is named in
  the output and no manifest is written, as for a kit.

## Fonts (owner, 2026-12-09: any font from the internet; open ones committed, the rest local)

- `label(..., font=name)` finds a `.ttf` or `.otf` in `fonts/` (open licences: OFL, Apache,
  Ubuntu Font Licence, committed with their licence file, so the server has them) or
  `fonts/local/` (gitignored, backed up by workshop-backup), by file or family name, Bold first.
- `cad.py fonts` lists them with licence and Ukrainian letters and warns about a closed font in
  `fonts/`. A test fails on one too.
- `cad.py names` checks each copy's letters against its font: the `FONT` column, else
  `--set FONT`, else the model's `FONT`.
- The workshop never downloads a font: the owner drops the file in, or Claude downloads it after
  asking.

## Non-goals

- No ready keychain or sign model in this change (the owner asked for the mechanism).
- No bambu-mcp change: a several-plate manifest is one job and one slice already. The manifest's
  `name` is the model's own `NAME`, already ASCII, so nothing is transliterated.
- No role map (as for kits), no FEA.

## Approaches

- A. A parameter list per `kit.py` line. Works, but every order needs a hand-written `kit.py`.
- **B. A command over the kit machinery (chosen).** The list comes from the order's files, one
  command, no code per order. Inside it reuses the kit's per-part checks, plate split, 3MF and
  manifest writers.
- C. The model returns the copies as pieces. Every model would need writing for it, and pieces get
  a plate per copy.

## How (builder's calls)

- The per-part build of `cmd_kit` (`part(rel)`) is moved out into a function both commands call,
  taking the module with its overrides applied, so a copy is built exactly as a kit part is.
- `write_plates_3mf` takes, per object, either a mesh or a list of `(colour key, mesh, filament)`;
  a coloured object is written as `write_colour_3mf` writes one (components, `extruder` per part).
  The colours of every copy must match (same `COLOURS`), which they do for one model.
- Layout as `kit`: `_split_to_fit` turns long parts along X and splits onto plates.
- Report: per copy one line (value, ok or the failing checks), then the plates and the weight.
- Glyph check through the font's cmap (fontTools, already installed with matplotlib).

## Done when

Tests: a .txt, comma and .csv list, a duplicate, a missing glyph, a too-long name failing
`_validate`, a coloured model writing a part per filament per copy and `filaments` in the manifest,
the manifest loading with bambu-mcp. Docs in README, CLAUDE.md, SKILL.md, changelog fragment,
roadmap line updated.
