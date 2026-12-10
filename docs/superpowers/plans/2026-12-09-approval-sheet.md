# Approval Sheet (C3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `cad.py order sheet <id>` draws a Ukrainian approval PNG (part render, overall size, the customer's measurements beside the model's values, material, colour, quantity, price, deadline), and `cad.py order approve <id>` records the customer's yes.

**Architecture:** `cadlib/orders.py` gains the brief edits and the measurements table; a new `cadlib/approval.py` builds the rows and draws the sheet with matplotlib; `cad.py` wires two subcommands and reuses `load_model`, `run_model`, `shape_to_mesh`.

**Tech Stack:** Python, matplotlib, trimesh, tomllib, pytest.

**Spec:** `docs/superpowers/specs/2026-12-09-approval-sheet-design.md`

## Global Constraints

- Sheet text Ukrainian; every CLI line English.
- No logo, no contacts on the sheet.
- Numbers with a dot, one decimal unless the value needs two; dates `dd.mm.yyyy`; price `N грн`.
- Mismatch: `abs(customer - model) > 0.01` mm.
- Exit codes: 0 ok, 1 sheet written with a mismatch, 2 refusal (`UserError`), no sheet.
- `orders/` gitignored, no network, paths through `pathlib`.
- Every brief edit keeps the rest of the file byte for byte (comments in the front matter included).

## Review Focus

- A brief made before this change (table without `Parameter`): the sheet works, model column "—".
- A part whose `build(p)` returns `{colour: solid}`: the render and overall size use all colours.
- Two parts with the same parameter name: `hose-cap.ROD_D` picks the right one; a bare `ROD_D` with two parts is refused naming the form to use.
- `order approve` twice (a new approval after a revision): `approved_on` and the hashes are overwritten, a second dated line is appended, the first stays.
- The measurements table with blank rows (the template's `| | | |` row) and a value with a comma (`25,4`): blank rows skipped, `25,4` read as 25.4.

---

### Task 1: Brief: the table, the edits, the list warnings

**Files:**
- Modify: `cadlib/orders.py`, `templates/order/brief.md`, `cad.py` (`cmd_order_list` unchanged, `read_row` gains warnings)
- Test: `tests/test_orders.py`

**Interfaces:**
- Produces:
  - `@dataclass Measure(size: str, value_mm: float, parameter: str)` (`parameter` "" when none)
  - `measurements(text: str) -> list[Measure]`: rows of the table under `## Measurements`; `ValueError` naming the row for a value that is not a number.
  - `set_front(text: str, key: str, value) -> str`: replace the `key = ...` line of the front matter (keeping a trailing `# comment`), or add the line before the closing `+++`; strings and lists of strings written as TOML.
  - `add_line(text: str, heading: str, line: str) -> str`: append `- line` at the end of the section `## heading`.
  - `model_hashes(root: Path, parts: list[str]) -> dict[str, str]`: `{part: sha256 of <part>/model.py}`.
  - `read_row` notes: `"printing without approved_on"` (status `printing` or `delivered`, `approved_on` empty) and `"<part>: model changed after approval"` (hash differs from `approved_models`).

- [ ] **Step 1: Write the failing tests**

```python
def test_measurements_with_and_without_parameter():
    text = ("## Measurements\n\n| Size | Value, mm | Parameter | Tool | Who measured | Photo |\n"
            "|---|---|---|---|---|---|\n| Внутрішній Ø | 25,4 | ROD_D | caliper | customer | p1.jpg |\n"
            "| Довжина | 60 | | ruler | customer | |\n| | | | | | |\n\n## Photos\n")
    assert orders.measurements(text) == [orders.Measure("Внутрішній Ø", 25.4, "ROD_D"),
                                         orders.Measure("Довжина", 60.0, "")]

def test_old_table_without_parameter_column():
    text = "## Measurements\n\n| Size | Value, mm | Tool | Who measured | Photo |\n|---|---|---|---|---|\n| Ø | 25 | caliper | me | |\n"
    assert orders.measurements(text) == [orders.Measure("Ø", 25.0, "")]

def test_measurement_not_a_number_names_the_row():
    with pytest.raises(ValueError, match="Ø"):
        orders.measurements("## Measurements\n\n| Size | Value, mm | Parameter |\n|---|---|---|\n| Ø | about 25 | |\n")

def test_set_front_keeps_comments_and_adds_missing_keys():
    text = '+++\nstatus = "brief"   # brief, measuring\napproved_on = ""\n+++\n# Order\n'
    out = orders.set_front(orders.set_front(text, "status", "approval"), "approved_models", {"parts/a": "ab"})
    assert 'status = "approval"   # brief, measuring' in out
    assert orders.front_matter(out) == {"status": "approval", "approved_on": "", "approved_models": {"parts/a": "ab"}}
    assert out.endswith("+++
# Order
")

def test_add_line_appends_to_its_section():
    out = orders.add_line("## Approval\n\nText.\n\n## Delivery\n", "Approval", "2026-12-10: sheet approval-2026-12-10.png")
    assert out == "## Approval\n\nText.\n- 2026-12-10: sheet approval-2026-12-10.png\n\n## Delivery\n"

def test_list_warns_printing_without_approval_and_changed_model(root, capsys): ...
    # an order with status "printing" and approved_on "" -> its row note; an approved order whose
    # parts/x/model.py was edited after approval -> "parts/x: model changed after approval"
```

`set_front` also takes a `dict[str, str]` (written as an inline table `{ "parts/a" = "ab" }`) for `approved_models`.

- [ ] **Step 2: Run** `uv run pytest tests/test_orders.py -q`: the new tests FAIL (no `measurements`).
- [ ] **Step 3: Implement** the interfaces above in `cadlib/orders.py`; add the `Parameter` column to `templates/order/brief.md` after `Value, mm`, with one line under the table: "Parameter: the model's UPPER_CASE parameter for this size (`ROD_D`, or `hose-cap.ROD_D` when the order has several parts): `cad.py order sheet` shows its value beside the customer's." Add `approved_models = {}` to the template's front matter.
- [ ] **Step 4: Run** `uv run pytest tests/test_orders.py -q`: all PASS (the existing template test included).
- [ ] **Step 5: Commit** `feat(orders): measurements table, brief edits, approval warnings`.

### Task 2: The sheet

**Files:**
- Create: `cadlib/approval.py`
- Test: `tests/test_approval.py`

**Interfaces:**
- Consumes: `Measure` from Task 1.
- Produces:
  - `@dataclass Row(size: str, customer_mm: float, model_mm: float | None, mismatch: bool)`
  - `rows(measures: list[Measure], values: dict[str, dict[str, object]]) -> list[Row]`: `values` is `{part folder name: {PARAM: value}}`. A bare `PARAM` resolves in the only part; with several parts it must be `part.PARAM`. `ValueError` naming the row for an unknown part or parameter, a bare parameter with several parts, or a non-number model value (bool counts as non-number).
  - `fmt_mm(v: float) -> str`: `25.0`, `25.4`, `25.35` (one decimal unless two are needed, then two).
  - `@dataclass Sheet(order_id: str, day: date, meshes: list[tuple[str, trimesh.Trimesh]], rows: list[Row], material: str, colour: str, quantity: int, quote_uah: int, deadline: date)`
  - `draw(sheet: Sheet, path: Path) -> Path`: the PNG of the spec's sketch. Text, exactly: title `Замовлення {id}` with the date right; per part `Габарит {x} × {y} × {z} мм`; table head `Розмір`, `Ваш замір`, `У моделі`; a mismatch row in red with `≠` before the model value; model "—" when none; footer `{material}, {colour} · {quantity} шт · {quote_uah} грн · до {dd.mm.yyyy}` and `Перевірте розміри. Друк після вашого «так».` An isometric render per part from `cadlib.preview` (reuse `_iso_basis`/`_draw_view` with the axes hidden), parts side by side.

- [ ] **Step 1: Write the failing tests**

```python
def test_rows_compare_and_flag():
    r = approval.rows([Measure("Ø", 25.0, "ROD_D"), Measure("L", 60.0, ""), Measure("H", 10.0, "H")],
                      {"cap": {"ROD_D": 25.0, "H": 10.2}})
    assert r == [Row("Ø", 25.0, 25.0, False), Row("L", 60.0, None, False), Row("H", 10.0, 10.2, True)]

def test_rows_qualified_names_with_two_parts(): ...      # "cap.ROD_D" and "base.ROD_D" pick their own values
def test_rows_bare_name_with_two_parts_refused(): ...    # ValueError mentions "cap.ROD_D"
@pytest.mark.parametrize("param", ["NOPE", "cap.NOPE", "other.ROD_D", "FLAG"])  # FLAG = True in values
def test_rows_bad_parameter_names_the_row(param): ...
def test_fmt_mm(): assert [approval.fmt_mm(v) for v in (25, 25.4, 25.35, 0.05)] == ["25.0", "25.4", "25.35", "0.05"]
def test_draw_writes_a_png_with_two_parts(tmp_path): ...  # two trimesh boxes, a mismatch row; file exists, PIL size > 800 px wide
```

- [ ] **Step 2: Run** `uv run pytest tests/test_approval.py -q`: FAIL (no module).
- [ ] **Step 3: Implement** `cadlib/approval.py`.
- [ ] **Step 4: Run** the same: PASS. Open the PNG from the draw test once and look at it (Cyrillic renders, nothing overlaps).
- [ ] **Step 5: Commit** `feat(approval): approval sheet rows and drawing`.

### Task 3: The commands

**Files:**
- Modify: `cad.py` (parser: `order sheet <id>`, `order approve <id> [--words TEXT]`; `cmd_order_sheet`, `cmd_order_approve`)
- Test: `tests/test_orders.py`
- Docs: README (orders section: the sheet and approve), CLAUDE.md (the order line: make the sheet before printing for a customer, approve on the yes), `changes/feat-approval-sheet.md`, roadmap C3 "Built 2026-12-…".

**Interfaces:**
- Consumes: Task 1 (`front_matter`, `measurements`, `set_front`, `add_line`, `model_hashes`), Task 2 (`rows`, `Sheet`, `draw`).
- `cmd_order_sheet`: refusals of the spec (exit 2, message names what is missing: `quote_uah`, `material`, `colour`, `deadline`, `parts`, a missing folder or `model.py`, a build error); builds each part with `load_model` + `run_model(module, load_profile())` + `shape_to_mesh` (a dict result: concatenate its solids' meshes); `values[part_name] = {k: getattr(module, k) for UPPER_CASE attributes}`; writes `orders/<id>/approval-<today>.png`; status to `approval` when it is `brief`, `measuring` or `modelling`; `add_line(..., "Approval", "<today>: sheet approval-<today>.png")`; prints `  PNG <path>`, a `WARN <size>: customer <a>, model <b>` per mismatch; exit 1 when any.
- `cmd_order_approve`: refuses without any `approval-*.png`; sets `approved_on` (today), `status` `printing`, `approved_models` (`model_hashes`); `add_line(..., "Approval", "<today>: approved <newest sheet name>" + (f": «{words}»" if words))`.
- An unknown order id: exit 2 "no order <id> (cad.py order list)".

- [ ] **Step 1: Write the failing tests** (fixture `root` as in the file; a tiny part `parts/cap/model.py` with `ROD_D = 25.0` and a box build, and a colour part with `COLOURS`):
  - `test_sheet_written_and_status_moves` (exit 0, PNG exists, status `approval`, the Approval line)
  - `test_sheet_mismatch_exit_1_and_warns` (brief 25.0, model 25.5: exit 1, `WARN` in output, PNG exists)
  - `test_sheet_refuses_missing_quote_material_colour_deadline` (parametrized, exit 2, the key named, no PNG)
  - `test_sheet_refuses_kit_or_missing_part` (exit 2)
  - `test_sheet_colour_part` (exit 0)
  - `test_approve_records_and_list_warns_after_model_edit` (approve: `approved_on` today, status `printing`, words in the Approval section; then edit `model.py` and `order list` shows the note)
  - `test_approve_without_sheet_refused` (exit 2)
  - `test_approve_twice_keeps_both_lines` (two `approved` lines under Approval, `approved_on` the second day)
- [ ] **Step 2: Run** `uv run pytest tests/test_orders.py -q`: the new ones FAIL.
- [ ] **Step 3: Implement** the two commands and the docs.
- [ ] **Step 4: Run** `uv run pytest tests/test_orders.py tests/test_approval.py -q` and `uv run pytest -q -m "not slow"`: PASS.
- [ ] **Step 5: Commit** `feat(orders): order sheet and order approve`.
