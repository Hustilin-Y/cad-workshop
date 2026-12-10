# Personalised items (`cad.py names`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** one model plus a list of texts gives one checked, laid-out 3MF and one print manifest, colours included.

**Architecture:** the kit's per-part build becomes a shared function that also takes a part in colours. A coloured part travels through layout as one mesh whose faces carry their filament number, so turning and moving it moves every colour. The plates writer splits such a mesh back into colour parts. `cad.py names` feeds that machinery with one overridden copy per value.

**Tech Stack:** Python 3.12, build123d, trimesh, fontTools (with matplotlib), pytest.

**Spec:** `docs/superpowers/specs/2026-12-09-names-batch-design.md`

## Global Constraints

- Values go in as text, never parsed as Python literals.
- Each copy gets the checks a kit part gets. Any failing copy: no manifest, exit 1.
- Output names: `out/<NAME>-names.3mf`, `.print.json`, `.png`, `.preview.bin` in the part folder.
- No network, no bambu-mcp change, English in code and output.

## Review Focus

- A value with a comma inside a `.txt` file stays one value (only the command-line list splits on commas). Test in Task 3.
- A UTF-8 file with a BOM, or CRLF line ends (Notepad on Windows): the values are clean. Test in Task 3.
- An empty list, or a list with only comments: a clear error, exit 2. Test in Task 3.
- A `.csv` whose header names a parameter the model lacks: the `--set` error naming it, exit 2. Test in Task 3.
- A coloured copy turned in plan to fit the bed: every colour part turned with it. Test in Task 2.

---

### Task 1: Shared part build, colours in kits

**Files:**
- Modify: `cad.py` (`cmd_kit`'s inner `part(rel)` moved out)
- Modify: `cadlib/colours.py`
- Test: `tests/test_kit.py`, `tests/test_colours.py`

**Interfaces:**
- Produces: `_build_kit_part(path: Path, module, profile, label: str) -> dict` with the keys `part(rel)` returns today (`name`, `folder`, `mesh`, `hints`, `report`, `locks`, `rules`, `reasons`, `distinct_by`) plus `filaments: list[Filament] | None`.
- Produces: `colours.combined(parts: list[tuple[str, trimesh.Trimesh, int]], union: trimesh.Trimesh) -> trimesh.Trimesh`: the parts concatenated, `face_attributes["filament"]` per face, `metadata["colour_keys"] = {filament: key}`, `metadata["volume_mm3"]` and `metadata["union"]` from the union.
- Produces: `colours.split(mesh) -> list[tuple[str, trimesh.Trimesh, int]] | None` (None for a mesh without colours).

- [ ] Test `test_kit_takes_a_part_in_colours`: a kit with a coloured part writes one object made of two parts with extruders 1 and 2, and `filaments` in the manifest.
- [ ] Move `part(rel)` into `_build_kit_part`, add the colour branch (parse, overlap check, union, rules, checks on the union, `split_after_rules`, `combined`).
- [ ] `tests/test_kit.py` and `tests/test_colours.py` pass.

### Task 2: Plates writer and manifest for coloured objects

**Files:**
- Modify: `cadlib/export.py` (`write_plates_3mf`), `cad.py` (`_write_plates_manifest`, `_turned` unchanged)
- Test: `tests/test_kit.py`

- [ ] Test `test_plates_3mf_writes_a_coloured_object_as_parts`: a coloured mesh on a plate becomes colour objects plus one object of components, `extruder` per part.
- [ ] Test `test_turned_coloured_object_keeps_its_colours_together`: `_turned` of a combined mesh, then `split`, gives parts whose union bounds equal the turned mesh's.
- [ ] `write_plates_3mf` writes `split(local)` as components when it is not None. `_write_plates_manifest` takes `filaments`, uses `metadata["volume_mm3"]` and the union for the estimate.

### Task 3: `cad.py names`

**Files:**
- Create: `cadlib/names.py`
- Modify: `cad.py` (`cmd_names`, argparse)
- Test: `tests/test_names.py`

**Interfaces:**
- Produces: `names.read_list(arg: str, param: str | None, cwd: Path) -> list[dict[str, str]]`: a `.txt` path, a `.csv` path or a comma list; ValueError on an empty list or a CSV without a header.
- Produces: `names.missing_glyphs(text: str) -> list[str]`.
- Produces: `names.object_names(rows, param) -> list[str]` (duplicates get `#2`, `#3`).

- [ ] Tests: txt (BOM, CRLF, comments, a comma kept), comma list, csv (two params), empty list exit 2, unknown parameter exit 2, missing glyph exit 2 naming the value, a too-long value failing `_validate` exit 1 with no manifest, duplicates, a coloured model, the manifest loading as bambu-mcp's schema (kind `kit`, plates, filaments).
- [ ] `cmd_names`: resolve the parameter (`--param`, `TEXT_PARAM`), check glyphs, build each copy with `apply_overrides([f"{k}={v!r}"])` and restore, lay out with `_split_to_fit`, write 3MF, PNG, preview, manifest.

### Task 4: Docs

- [ ] README command table and a "Personalised items" section, CLAUDE.md line, SKILL.md line, `changes/feat-names.md`, roadmap line.
- [ ] Full `uv run pytest`, `uv run cad.py build --all`, `uv run cad.py kit` on an existing kit.
