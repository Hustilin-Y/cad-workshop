"""C1/C2: `cad.py order new` and `order list`, run against a temporary ROOT (no real orders/ touched)."""

import dataclasses
import hashlib
import re
from datetime import date
from pathlib import Path

import pytest

import cad
from cad import main
from cadlib import orders
from cadlib.config import load_profile

TEMPLATES = cad.TEMPLATES / "order"


@pytest.fixture
def root(tmp_path, monkeypatch):
    """cad.py looks for orders/ under ROOT: point it at a temporary folder. Templates stay the repo's."""
    monkeypatch.setattr(cad, "ROOT", tmp_path)
    return tmp_path


def _brief(folder, front: str, body: str = "\n# Order\n") -> None:
    folder.mkdir(parents=True)
    (folder / "brief.md").write_text(front + body, encoding="utf-8")


def test_new_creates_files_and_renders(root, capsys):
    assert main(["order", "new", "hose-cap", "--customer", 'Ann "A" O\\Neil']) == 0
    order_id = f"{date.today().isoformat()}-hose-cap"
    folder = root / "orders" / order_id
    for name in ("brief.md", "questions.md", "measure-sheet.md"):
        assert (folder / name).is_file()
    for name in ("photos", "files"):
        assert (folder / name).is_dir() and not any((folder / name).iterdir())
    assert (folder / "questions.md").read_bytes() == (TEMPLATES / "questions.md").read_bytes()
    assert (folder / "measure-sheet.md").read_bytes() == (TEMPLATES / "measure-sheet.md").read_bytes()
    text = (folder / "brief.md").read_text(encoding="utf-8")
    assert "{{" not in text
    meta = orders.front_matter(text)
    assert meta["id"] == order_id
    assert meta["created"] == date.today()
    assert meta["status"] == "brief"
    assert meta["customer"] == 'Ann "A" O\\Neil'
    out = capsys.readouterr().out
    assert "Created:" in out and "Next:" in out


@pytest.mark.parametrize("slug", ["Hose-Cap", "hose_cap", "hose cap", "a--b", "cap-", "кришка", "../x", ""])
def test_bad_slug_rejected(root, capsys, slug):
    assert main(["order", "new", slug]) == 2
    assert "Error: slug" in capsys.readouterr().out
    assert not (root / "orders").exists()


def test_existing_folder_refused(root, capsys):
    assert main(["order", "new", "lamp"]) == 0
    brief = root / "orders" / f"{date.today().isoformat()}-lamp" / "brief.md"
    brief.write_text("edited", encoding="utf-8")
    assert main(["order", "new", "lamp"]) == 2
    assert "already exists" in capsys.readouterr().out
    assert brief.read_text(encoding="utf-8") == "edited"


def test_list_no_orders(root, capsys):
    assert main(["order", "list"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and "No orders" in out[0]


def test_list_two_orders_sorted(root, capsys):
    orders.create(root / "orders", TEMPLATES, "zeta", "Zed", today=date(2026, 12, 1))
    later = orders.create(root / "orders", TEMPLATES, "alpha", "Al", today=date(2026, 12, 5))
    brief = later / "brief.md"
    brief.write_text(
        brief.read_text(encoding="utf-8")
        .replace('status = "brief"', 'status = "modelling"')
        .replace('deadline = ""', "deadline = 2026-12-20")
        .replace("parts = []", 'parts = ["parts/alpha-cap", "parts/alpha-ring"]'),
        encoding="utf-8",
    )
    assert main(["order", "list"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].split() == ["id", "status", "customer", "deadline", "parts"]
    rows = [line for line in lines if line.startswith("2026-")]
    assert [r.split()[0] for r in rows] == ["2026-12-01-zeta", "2026-12-05-alpha"]
    assert rows[0].split()[1:4] == ["brief", "Zed", "-"]
    assert "modelling" in rows[1] and "2026-12-20" in rows[1] and "parts/alpha-cap, parts/alpha-ring" in rows[1]
    assert "!" not in "\n".join(lines)


@pytest.mark.parametrize("text, reason", [
    ("# no front matter\n", "no front matter"),
    ('+++\nstatus = "brief"\n', "not closed"),
    ('+++\nstatus = brief\n+++\n', "not valid TOML"),
])
def test_broken_front_matter_listed(root, capsys, text, reason):
    _brief(root / "orders" / "2026-12-02-broken", text, "")
    (root / "orders" / "2026-12-03-empty").mkdir()
    assert main(["order", "list"]) == 0
    lines = capsys.readouterr().out.splitlines()
    broken = next(line for line in lines if line.startswith("2026-12-02-broken"))
    assert broken.split()[1] == "?" and reason in broken
    empty = next(line for line in lines if line.startswith("2026-12-03-empty"))
    assert empty.split()[1] == "?" and "no brief.md" in empty


def test_unknown_status_flagged(root, capsys):
    _brief(root / "orders" / "2026-12-04-odd", '+++\nid = "2026-12-04-odd"\nstatus = "shipped"\ncustomer = "Bo"\n+++\n')
    assert main(["order", "list"]) == 0
    row = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("2026-12-04-odd"))
    assert "shipped !" in row and "unknown status" in row


def test_templates_front_matter_parses_after_rendering(tmp_path):
    folder = orders.create(tmp_path, TEMPLATES, "check", "Customer Name", today=date(2026, 12, 9))
    meta = orders.front_matter((folder / "brief.md").read_text(encoding="utf-8"))
    assert meta["status"] in orders.STATUSES
    for key in ("id", "status", "customer", "contact", "created", "deadline", "quantity", "material",
                "colour", "quote_uah", "approved_on", "parts", "jobs", "prints"):
        assert key in meta, key
    assert meta["created"] == date(2026, 12, 9)
    assert meta["parts"] == meta["jobs"] == meta["prints"] == []
    row = orders.read_row(folder)
    assert (row.status, row.customer, row.note) == ("brief", "Customer Name", "")
    # the copied templates carry no TOML, but neither may hold an unrendered placeholder
    for name in orders.COPIED:
        assert "{{" not in (TEMPLATES / name).read_text(encoding="utf-8")


def test_measurements_with_and_without_parameter():
    text = ("## Measurements\n\n| Size | Value, mm | Parameter | Tool | Who measured | Photo |\n"
            "|---|---|---|---|---|---|\n| Внутрішній Ø | 25,4 | ROD_D | caliper | customer | p1.jpg |\n"
            "| Довжина | 60 | | ruler | customer | |\n| | | | | | |\n| Not yet | | | | | |\n\n## Photos\n")
    assert orders.measurements(text) == [orders.Measure("Внутрішній Ø", 25.4, "ROD_D"),
                                         orders.Measure("Довжина", 60.0, "")]


def test_old_table_without_parameter_column():
    text = "## Measurements\n\n| Size | Value, mm | Tool | Who measured | Photo |\n|---|---|---|---|---|\n| Ø | 25 | caliper | me | |\n"
    assert orders.measurements(text) == [orders.Measure("Ø", 25.0, "")]


def test_measurement_not_a_number_names_the_row():
    with pytest.raises(ValueError, match="Ø"):
        orders.measurements("## Measurements\n\n| Size | Value, mm | Parameter |\n|---|---|---|\n| Ø | about 25 | |\n")


def test_measurements_read_only_the_first_table():
    text = ("## Measurements\n\n| Size | Value, mm | Parameter |\n|---|---|---|\n| Ø | 25 | ROD_D |\n\n"
            "Old values, kept for the record:\n\n| Size | Value, mm | Note |\n|---|---|---|\n| Ø | 24 | typo |\n"
            "\n## Photos\n")
    assert orders.measurements(text) == [orders.Measure("Ø", 25.0, "ROD_D")]


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "NaN", "1e999"])
def test_measurement_not_finite_names_the_row(raw):
    with pytest.raises(ValueError, match=r"'Ø'.*not a finite number"):
        orders.measurements(f"## Measurements\n\n| Size | Value, mm |\n|---|---|\n| Ø | {raw} |\n")


def test_measurement_value_without_size_names_the_row():
    text = "## Measurements\n\n| Size | Value, mm |\n|---|---|\n| Ø | 25 |\n|  | 40 |\n"
    with pytest.raises(ValueError, match=r"row 2: value '40' has no size"):
        orders.measurements(text)


def test_set_front_keeps_comments_and_adds_missing_keys():
    text = '+++\nstatus = "brief"   # brief, measuring\napproved_on = ""\n+++\n# Order\n'
    out = orders.set_front(orders.set_front(text, "status", "approval"), "approved_models", {"parts/a": "ab"})
    assert 'status = "approval"   # brief, measuring' in out
    assert orders.front_matter(out) == {"status": "approval", "approved_on": "", "approved_models": {"parts/a": "ab"}}
    assert out.endswith("+++\n# Order\n")


def test_set_front_value_kinds():
    text = '+++\nstatus = "brief"\n+++\n'
    out = orders.set_front(text, "quantity", 3)
    out = orders.set_front(out, "parts", ["parts/a", "parts/b"])
    out = orders.set_front(out, "approved_models", {})
    out = orders.set_front(out, "customer", 'A "B"')
    assert orders.front_matter(out) == {"status": "brief", "quantity": 3, "parts": ["parts/a", "parts/b"],
                                        "approved_models": {}, "customer": 'A "B"'}


def test_add_line_appends_to_its_section():
    out = orders.add_line("## Approval\n\nText.\n\n## Delivery\n", "Approval", "2026-12-10: sheet approval-2026-12-10.png")
    assert out == "## Approval\n\nText.\n- 2026-12-10: sheet approval-2026-12-10.png\n\n## Delivery\n"


def test_add_line_keeps_crlf():
    out = orders.add_line("## Approval\r\n\r\nText.\r\n\r\n## Delivery\r\n", "Approval", "x")
    assert out == "## Approval\r\n\r\nText.\r\n- x\r\n\r\n## Delivery\r\n"
    assert orders.add_line("# Order\r\n", "Approval", "x") == "# Order\r\n\r\n## Approval\r\n\r\n- x\r\n"
    assert orders.add_line("## Approval\r\nText.", "Approval", "x") == "## Approval\r\nText.\r\n- x\r\n"


def test_newest_sheet_by_date_then_number(tmp_path):
    assert orders.newest_sheet(tmp_path) is None
    for name in ("approval-2026-12-10.png", "approval-2026-12-10-2.png", "approval-2026-12-10-10.png",
                 "approval-2026-12-09-30.png", "approval-final.png", "approval-2026-13-40.png",
                 "approval-2026-12-11.json", "approval-2026-12-10-3.png.bak"):
        (tmp_path / name).write_bytes(b"x")
    assert orders.newest_sheet(tmp_path).name == "approval-2026-12-10-10.png"
    (tmp_path / "approval-2026-12-11.png").write_bytes(b"x")
    assert orders.newest_sheet(tmp_path).name == "approval-2026-12-11.png"


def test_next_sheet_never_overwrites(tmp_path):
    day = date(2026, 12, 10)
    assert orders.next_sheet(tmp_path, day).name == "approval-2026-12-10.png"
    (tmp_path / "approval-2026-12-10.png").write_bytes(b"x")
    assert orders.next_sheet(tmp_path, day).name == "approval-2026-12-10-2.png"
    (tmp_path / "approval-2026-12-10-5.json").write_bytes(b"x")
    assert orders.next_sheet(tmp_path, day).name == "approval-2026-12-10-6.png"
    assert orders.next_sheet(tmp_path, date(2026, 12, 11)).name == "approval-2026-12-11.png"


@pytest.mark.parametrize("value,whole", [(1, 1), (2.0, 2), (350, 350), (0, None), (-1, None), (2.5, None),
                                         ("2", None), (True, None), (float("nan"), None), (float("inf"), None)])
def test_whole_over_zero(value, whole):
    assert orders.whole_over_zero(value) == whole


def test_model_hashes(root):
    (root / "parts" / "x").mkdir(parents=True)
    (root / "parts" / "x" / "model.py").write_bytes(b"abc")
    got = orders.model_hashes(root, ["parts/x", "parts/gone"])
    assert got == {"parts/x": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"}


def test_list_warns_printing_without_approval_and_changed_model(root, capsys):
    _brief(root / "orders" / "2026-12-01-a", '+++\nstatus = "printing"\napproved_on = ""\n+++\n')
    (root / "parts" / "x").mkdir(parents=True)
    model = root / "parts" / "x" / "model.py"
    model.write_text("v1", encoding="utf-8")
    good = orders.model_hashes(root, ["parts/x"])
    front = ('+++\nstatus = "printing"\napproved_on = 2026-12-02\nparts = ["parts/x"]\n'
             f'approved_models = {{ "parts/x" = "{good["parts/x"]}" }}\n+++\n')
    _brief(root / "orders" / "2026-12-02-b", front)
    assert orders.read_row(root / "orders" / "2026-12-02-b").note == ""
    model.write_text("v2", encoding="utf-8")
    assert main(["order", "list"]) == 0
    out = capsys.readouterr().out
    row_a = next(line for line in out.splitlines() if line.startswith("2026-12-01-a"))
    row_b = next(line for line in out.splitlines() if line.startswith("2026-12-02-b"))
    assert "printing without approved_on" in row_a
    assert "parts/x: model changed after approval" in row_b


# --- C3: order sheet and order approve ---------------------------------------

BOX_MODEL = '''
from build123d import Box
ROD_D = 25.0   # mm
def build(p):
    return Box(30, 20, 10)
'''
COLOUR_MODEL = '''
from build123d import Box, Pos
ROD_D = 25.0
COLOURS = ["white", "black"]
def build(p):
    return {"white": Box(30, 20, 10), "black": Pos(0, 0, 10) * Box(10, 10, 2)}
'''


def _order(root, *, value="25.0", parameter="ROD_D", model=BOX_MODEL, front_extra="", part="cap"):
    folder = root / "orders" / "2026-12-01-cap"
    front = ('+++\nstatus = "modelling"\nquantity = 2\nmaterial = "PETG"\ncolour = "black"\nquote_uah = 350\n'
             f'deadline = 2026-12-15\napproved_on = ""\nparts = ["parts/{part}"]\n{front_extra}+++\n')
    body = ("\n## Measurements\n\n| Size | Value, mm | Parameter |\n|---|---|---|\n"
            f"| Rod diameter | {value} | {parameter} |\n\n## Approval\n\n-\n")
    _brief(folder, front, body)
    (root / "parts" / part).mkdir(parents=True, exist_ok=True)
    (root / "parts" / part / "model.py").write_text(model, encoding="utf-8")
    return folder


def _sheet_day(monkeypatch, day):
    monkeypatch.setattr(cad, "_today", lambda: day)


def test_sheet_written_and_status_moves(root, monkeypatch, capsys):
    folder = _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    assert (folder / "approval-2026-12-10.png").stat().st_size > 1000
    text = (folder / "brief.md").read_text(encoding="utf-8")
    assert orders.front_matter(text)["status"] == "approval"
    assert "- 2026-12-10: sheet approval-2026-12-10.png" in text
    assert "PNG" in capsys.readouterr().out


def test_sheet_mismatch_exit_1_and_warns(root, monkeypatch, capsys):
    folder = _order(root, value="25.5")
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 1
    assert "WARN Rod diameter: customer 25.5, model 25.0" in capsys.readouterr().out
    assert (folder / "approval-2026-12-10.png").is_file()


@pytest.mark.parametrize("key,line", [("quote_uah", "quote_uah = 350"), ("material", 'material = "PETG"'),
                                      ("colour", 'colour = "black"'), ("deadline", "deadline = 2026-12-15")])
def test_sheet_refuses_missing_quote_material_colour_deadline(root, monkeypatch, capsys, key, line):
    folder = _order(root)
    brief = folder / "brief.md"
    empty = {"quote_uah": "quote_uah = 0", "deadline": 'deadline = ""'}.get(key, f'{key} = ""')
    brief.write_text(brief.read_text(encoding="utf-8").replace(line, empty), encoding="utf-8")
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    assert key in capsys.readouterr().out
    assert not list(folder.glob("approval-*.png"))


def test_sheet_refuses_kit_or_missing_part(root, monkeypatch, capsys):
    folder = _order(root)
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace("parts/cap", "parts/gone"), encoding="utf-8")
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    (root / "parts" / "gone").mkdir()
    (root / "parts" / "gone" / "kit.py").write_text("", encoding="utf-8")
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    assert not list(folder.glob("approval-*.png"))


def test_sheet_unknown_order(root, capsys):
    assert main(["order", "sheet", "nope"]) == 2
    assert "no order nope" in capsys.readouterr().out


def test_sheet_colour_part(root, monkeypatch):
    _order(root, model=COLOUR_MODEL)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0


def test_approve_records_and_list_warns_after_model_edit(root, monkeypatch, capsys):
    folder = _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    _sheet_day(monkeypatch, date(2026, 12, 11))
    assert main(["order", "approve", "2026-12-01-cap", "--words", "Так, друкуйте"]) == 0
    text = (folder / "brief.md").read_text(encoding="utf-8")
    meta = orders.front_matter(text)
    assert meta["approved_on"] == date(2026, 12, 11) and meta["status"] == "printing"
    assert "parts/cap" in meta["approved_models"]
    assert re.search(r"- 2026-12-11: approved approval-2026-12-10\.png \(sha256 [0-9a-f]{12}\): «Так, друкуйте»", text)
    capsys.readouterr()
    assert main(["order", "list"]) == 0
    assert "model changed" not in capsys.readouterr().out
    (root / "parts" / "cap" / "model.py").write_text(BOX_MODEL + "\n# edit\n", encoding="utf-8")
    assert main(["order", "list"]) == 0
    assert "parts/cap: model changed after approval" in capsys.readouterr().out


def test_approve_without_sheet_refused(root, capsys):
    folder = _order(root)
    assert main(["order", "approve", "2026-12-01-cap"]) == 2
    assert "sheet" in capsys.readouterr().out
    assert orders.front_matter((folder / "brief.md").read_text(encoding="utf-8"))["status"] == "modelling"


def test_approve_twice_keeps_both_lines(root, monkeypatch):
    folder = _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    assert main(["order", "approve", "2026-12-01-cap"]) == 0
    _sheet_day(monkeypatch, date(2026, 12, 12))
    assert main(["order", "approve", "2026-12-01-cap"]) == 0
    text = (folder / "brief.md").read_text(encoding="utf-8")
    assert text.count(": approved approval-") == 2
    assert orders.front_matter(text)["approved_on"] == date(2026, 12, 12)


def test_sheet_and_approve_keep_line_endings(root, monkeypatch):
    folder = _order(root)
    brief = folder / "brief.md"
    brief.write_bytes(brief.read_bytes().replace(b"\r\n", b"\n"))
    before = brief.read_bytes().decode("utf-8").splitlines()
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    assert main(["order", "approve", "2026-12-01-cap"]) == 0
    raw = brief.read_bytes()
    assert b"\r" not in raw
    after = raw.decode("utf-8").splitlines()
    kept = [ln for ln in after if ln in before]
    assert len(kept) >= len(before) - 4  # status, approved_on, approved_models are the edited lines
    assert [ln for ln in before if ln not in after and not ln.startswith(("status", "approved_"))] == []


@pytest.mark.parametrize("model", ['raise RuntimeError("x")\ndef build(p):\n    pass\n',
                                   'def build(p):\n    raise RuntimeError("boom")\n'])
def test_sheet_refuses_a_model_that_raises(root, monkeypatch, capsys, model):
    folder = _order(root, model=model)
    before = (folder / "brief.md").read_bytes()
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    assert "RuntimeError" in capsys.readouterr().out
    assert not list(folder.glob("approval-*.png"))
    assert (folder / "brief.md").read_bytes() == before


@pytest.mark.parametrize("parts", ['["../outside"]', '["C:/elsewhere"]', '"parts/cap"', "[1]"])
def test_sheet_refuses_bad_parts(root, capsys, parts):
    folder = _order(root)
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace('["parts/cap"]', parts), encoding="utf-8")
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    assert "parts" in capsys.readouterr().out.lower()
    assert not list(folder.glob("approval-*.png"))


def test_sheet_refuses_same_folder_name(root, capsys):
    folder = _order(root)
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace('["parts/cap"]', '["parts/cap", "remix/cap"]'),
                     encoding="utf-8")
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    assert "same folder name" in capsys.readouterr().out


# --- C3 review fixes: unique sheets, sidecars, the approval of what the customer saw -------------

def _sidecar(png):
    import json
    return json.loads(png.with_suffix(".json").read_text(encoding="utf-8"))


def test_second_sheet_same_day_gets_a_new_file_and_a_sidecar(root, monkeypatch, capsys):
    import hashlib
    folder = _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    first = folder / "approval-2026-12-10.png"
    sent = first.read_bytes()
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    second = folder / "approval-2026-12-10-2.png"
    assert first.read_bytes() == sent and second.is_file()
    for png in (first, second):
        side = _sidecar(png)
        assert side == {"models": orders.model_hashes(root, ["parts/cap"]),
                        "png_sha256": hashlib.sha256(png.read_bytes()).hexdigest(), "mismatches": 0,
                        "quote_uah": 350, "quantity": 2, "material": "PETG", "colour": "black",
                        "deadline": "2026-12-15", "fits": orders.fits_hash(load_profile(material="PETG"))}
    text = (folder / "brief.md").read_text(encoding="utf-8")
    assert "- 2026-12-10: sheet approval-2026-12-10.png" in text
    assert "- 2026-12-10: sheet approval-2026-12-10-2.png" in text
    assert "approval-2026-12-10-2.png" in capsys.readouterr().out


def test_sidecar_counts_mismatches(root, monkeypatch):
    folder = _order(root, value="25.5")
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 1
    assert _sidecar(folder / "approval-2026-12-10.png")["mismatches"] == 1


def test_approve_takes_the_sheets_hashes_and_names_its_png(root, monkeypatch, capsys):
    folder = _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    side = _sidecar(folder / "approval-2026-12-10.png")
    assert main(["order", "approve", "2026-12-01-cap"]) == 0
    text = (folder / "brief.md").read_text(encoding="utf-8")
    assert orders.front_matter(text)["approved_models"] == side["models"]
    assert f"- 2026-12-10: approved approval-2026-12-10.png (sha256 {side['png_sha256'][:12]})" in text
    assert "WARN" not in capsys.readouterr().out


def test_approve_refuses_when_the_model_changed_after_the_sheet(root, monkeypatch, capsys):
    folder = _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    before = (folder / "brief.md").read_bytes()
    (root / "parts" / "cap" / "model.py").write_text(BOX_MODEL + "\n# edit\n", encoding="utf-8")
    capsys.readouterr()
    assert main(["order", "approve", "2026-12-01-cap"]) == 2
    out = capsys.readouterr().out
    assert ("the model changed since approval-2026-12-10.png: run `cad.py order sheet 2026-12-01-cap` again "
            "and send the new sheet") in out
    assert (folder / "brief.md").read_bytes() == before


@pytest.mark.parametrize("old,new,named", [
    ("quote_uah = 350", "quote_uah = 420", "quote_uah 350 → 420"),
    ("quantity = 2", "quantity = 3", "quantity 2 → 3"),
    ('material = "PETG"', 'material = "PLA"', "material PETG → PLA"),
    ('colour = "black"', 'colour = "white"', "colour black → white"),
    ("deadline = 2026-12-15", "deadline = 2026-12-20", "deadline 2026-12-15 → 2026-12-20"),
])
def test_approve_refuses_when_the_terms_changed_after_the_sheet(root, monkeypatch, capsys, old, new, named):
    folder = _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    before = brief.read_bytes()
    capsys.readouterr()
    assert main(["order", "approve", "2026-12-01-cap"]) == 2
    out = capsys.readouterr().out
    assert named in out and "order sheet 2026-12-01-cap" in out
    assert brief.read_bytes() == before


def test_approve_an_old_sidecar_without_terms_warns(root, monkeypatch, capsys):
    import json
    folder = _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    png = folder / "approval-2026-12-10.png"
    side = {k: v for k, v in _sidecar(png).items() if k in ("models", "png_sha256", "mismatches")}
    png.with_suffix(".json").write_text(json.dumps(side), encoding="utf-8")
    capsys.readouterr()
    assert main(["order", "approve", "2026-12-01-cap"]) == 0
    out = capsys.readouterr().out
    assert "WARN approval-2026-12-10.png records no quote_uah, quantity, material, colour, deadline" in out
    assert orders.front_matter((folder / "brief.md").read_text(encoding="utf-8"))["status"] == "printing"


def test_approve_refuses_a_sheet_without_sidecar(root, monkeypatch, capsys):
    folder = _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    (folder / "approval-2026-12-11.png").write_bytes(b"made by hand")
    (folder / "approval-final.png").write_bytes(b"ignored")
    before = (folder / "brief.md").read_bytes()
    capsys.readouterr()
    assert main(["order", "approve", "2026-12-01-cap"]) == 2
    assert "approval-2026-12-11.png" in capsys.readouterr().out
    assert (folder / "brief.md").read_bytes() == before


def test_approve_picks_the_newest_numbered_sheet(root, monkeypatch):
    folder = _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    for _ in range(2):
        assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    (folder / "approval-final.png").write_bytes(b"ignored")
    assert main(["order", "approve", "2026-12-01-cap"]) == 0
    assert ": approved approval-2026-12-10-2.png (sha256 " in (folder / "brief.md").read_text(encoding="utf-8")


def test_approve_a_sheet_with_mismatches_warns(root, monkeypatch, capsys):
    folder = _order(root, value="25.5")
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 1
    capsys.readouterr()
    assert main(["order", "approve", "2026-12-01-cap"]) == 0
    assert "WARN approval-2026-12-10.png" in capsys.readouterr().out
    assert orders.front_matter((folder / "brief.md").read_text(encoding="utf-8"))["status"] == "printing"


def test_approve_refuses_a_cancelled_order(root, monkeypatch, capsys):
    folder = _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace('status = "approval"', 'status = "cancelled"'),
                     encoding="utf-8")
    capsys.readouterr()
    assert main(["order", "approve", "2026-12-01-cap"]) == 2
    assert "cancelled" in capsys.readouterr().out
    assert orders.front_matter(brief.read_text(encoding="utf-8"))["status"] == "cancelled"


@pytest.fixture
def drawn(monkeypatch):
    """Capture the Sheet given to approval.draw instead of drawing it."""
    from cadlib import approval
    got = []

    def fake(sheet, path):
        got.append(sheet)
        path.write_bytes(b"png")
        return path

    monkeypatch.setattr(approval, "draw", fake)
    return got


@pytest.mark.parametrize("line,quantity", [("", 1), ("quantity = 2.0\n", 2), ("quantity = 3\n", 3)])
def test_sheet_quantity_missing_or_whole(root, monkeypatch, drawn, line, quantity):
    folder = _order(root)
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace("quantity = 2\n", line), encoding="utf-8")
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    assert drawn[0].quantity == quantity and isinstance(drawn[0].quantity, int)


@pytest.mark.parametrize("value", ["0", "-1", "2.5", '"2"', "true", "nan", "inf"])
def test_sheet_refuses_a_bad_quantity(root, monkeypatch, capsys, drawn, value):
    folder = _order(root)
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace("quantity = 2", f"quantity = {value}"),
                     encoding="utf-8")
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    assert "quantity must be a whole number over 0" in capsys.readouterr().out
    assert not drawn


def test_sheet_quote_as_integer_float(root, monkeypatch, drawn):
    folder = _order(root)
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace("quote_uah = 350", "quote_uah = 350.0"),
                     encoding="utf-8")
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    assert drawn[0].quote_uah == 350 and isinstance(drawn[0].quote_uah, int)


@pytest.mark.parametrize("value", ["0", "-5", "350.5", '"350"', "true"])
def test_sheet_refuses_a_bad_quote(root, capsys, drawn, value):
    folder = _order(root)
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace("quote_uah = 350", f"quote_uah = {value}"),
                     encoding="utf-8")
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    assert "quote_uah must be a whole number of UAH over 0" in capsys.readouterr().out
    assert not drawn


def test_sheet_text_parameter_is_not_a_number(root, capsys):
    folder = _order(root, model=BOX_MODEL + 'LABEL = "cap"\n', parameter="LABEL")
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    assert "parameter LABEL in cap is not a number" in capsys.readouterr().out
    assert not list(folder.glob("approval-*"))


def test_sheet_non_finite_model_value(root, capsys):
    _order(root, model=BOX_MODEL + 'ROD_D = float("nan")\n')
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    assert "parameter ROD_D in cap is not a finite number" in capsys.readouterr().out


@pytest.mark.parametrize("model,said", [
    ("def build(p):\n    return None\n", "build() returned NoneType"),
    ('def build(p):\n    raise ValueError("wall too thin")\n', "wall too thin"),
    ("ROD_D = 1\n", "has no build(p) function"),
])
def test_sheet_model_errors_name_the_part(root, capsys, model, said):
    _order(root, model=model)
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    out = capsys.readouterr().out
    assert "Error: part parts/cap: " in out and said in out


def test_sheet_and_approve_take_a_remix(root, monkeypatch, capsys):
    folder = _order(root)
    cap = root / "parts" / "cap"
    (cap / "model.py").rename(cap / "remix.py")
    (cap / "source").mkdir()
    (cap / "source" / "figure.stl").write_bytes(b"original one")
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    assert (folder / "approval-2026-12-10.png").is_file()
    assert main(["order", "approve", "2026-12-01-cap", "--words", "так"]) == 0
    hashes = orders.front_matter((folder / "brief.md").read_text(encoding="utf-8"))["approved_models"]
    assert set(hashes) == {"parts/cap"}
    # a swapped original changes the remix as much as an edited remix.py
    (cap / "source" / "figure.stl").write_bytes(b"original two")
    assert orders.model_hashes(root, ["parts/cap"])["parts/cap"] != hashes["parts/cap"]
    capsys.readouterr()
    assert main(["order", "list"]) == 0
    assert "model changed after approval" in capsys.readouterr().out


def test_sheet_refuses_a_folder_without_a_model(root, capsys):
    folder = _order(root)
    (root / "parts" / "cap" / "model.py").unlink()
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    out = capsys.readouterr().out
    assert "part parts/cap:" in out and "no model.py/remix.py" in out
    assert not list(folder.glob("approval-*"))


def test_sheet_and_approve_keep_crlf(root, monkeypatch):
    folder = _order(root)
    brief = folder / "brief.md"
    brief.write_bytes(brief.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    before = brief.read_bytes().decode("utf-8").split("\r\n")
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    assert main(["order", "approve", "2026-12-01-cap"]) == 0
    raw = brief.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")
    after = raw.decode("utf-8").split("\r\n")
    assert [ln for ln in before if ln not in after and not ln.startswith(("status", "approved_"))] == []
    assert any(ln.startswith("- 2026-12-10: approved approval-2026-12-10.png") for ln in after)


MATERIAL_MODEL = '''
from build123d import Box
ROD_D = 0.0   # mm, set by build: the plastic the sheet was built for shows in the table
def build(p):
    global ROD_D
    ROD_D = 25.0 if p.material == "PETG" else 99.0
    return Box(30, 20, 10)
'''


def test_sheet_builds_with_the_orders_material(root, monkeypatch, capsys):
    folder = _order(root, model=MATERIAL_MODEL)   # material = "PETG"
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    assert "WARN" not in capsys.readouterr().out


def test_sheet_refuses_an_unknown_material(root, monkeypatch, capsys):
    folder = _order(root)
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace('material = "PETG"', 'material = "PLA+"'),
                     encoding="utf-8")
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 2
    out = capsys.readouterr().out
    assert "PLA+" in out and "PETG" in out
    assert not list(folder.glob("approval-*.png"))


# --- the customer's yes covers what is printed (review 2026-12-24) ---------------------------------

SHARED_MODEL = (
    "from pathlib import Path\nfrom build123d import Box\nfrom cadlib.shared import load_module\n"
    "HERE = Path(__file__).resolve().parent\n"
    "shared = load_module(HERE.parent / 'lib' / 'shared.py')\n"
    "ROD_D = 25.0\ndef build(p):\n    return Box(20, 20, shared.H)\n"
)


def _approved(root, monkeypatch, model=None):
    folder = _order(root, model=model) if model else _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    assert main(["order", "approve", "2026-12-01-cap"]) == 0
    return folder


def _meta(folder) -> dict:
    return orders.front_matter((folder / "brief.md").read_text(encoding="utf-8"))


def test_approve_refuses_when_a_shared_module_changed(root, monkeypatch, capsys):
    lib = root / "parts" / "lib"
    lib.mkdir(parents=True)
    (lib / "shared.py").write_text("H = 10\n", encoding="utf-8")
    folder = _approved(root, monkeypatch, SHARED_MODEL)
    assert _meta(folder)["approved_models"]["parts/cap"].startswith(orders.HASH_V2)
    (lib / "shared.py").write_text("H = 80\n", encoding="utf-8")
    capsys.readouterr()
    assert main(["order", "approve", "2026-12-01-cap"]) == 2
    assert "the model changed since" in capsys.readouterr().out
    assert main(["order", "list"]) == 0
    assert "parts/cap: model changed after approval" in capsys.readouterr().out


def test_part_files_follow_shared_modules_and_leave_out_built_files(root):
    part, lib = root / "parts" / "a", root / "parts" / "lib"
    for d in (part / "out", part / "__pycache__", lib):
        d.mkdir(parents=True)
    (part / "model.py").write_text("from pathlib import Path\nX = Path(__file__).parents[1] / 'lib' / 'one.py'\n", encoding="utf-8")
    (lib / "one.py").write_text("from pathlib import Path\nY = Path(__file__).parent / 'two.py'\n", encoding="utf-8")
    (lib / "two.py").write_text("H = 1\n", encoding="utf-8")
    for name in ("topology.npz", "README.md", "out/a.stl", "__pycache__/m.cpython-312.pyc"):
        (part / name).write_bytes(b"x")
    got = [f.relative_to(root.resolve()).as_posix() for f in orders.part_files(root, part / "model.py")]
    assert got == ["parts/a/topology.npz", "parts/lib/one.py", "parts/lib/two.py"]


def test_the_repos_kit_arms_name_their_shared_module():
    repo = Path(cad.__file__).resolve().parent
    for part, module in (("example-hanger-kit-arm-a", None), ("lamp-hanger-arm-left", "parts/lamp-hanger/hanger.py"),
                         ("rod-cap-thread-test", "parts/rod-cap/model.py")):
        files = [f.relative_to(repo).as_posix() for f in orders.part_files(repo, repo / "parts" / part / "model.py")]
        assert files and (module is None or module in files), part


def test_a_record_from_before_shared_files_counted_still_holds(root):
    part = root / "parts" / "a"
    part.mkdir(parents=True)
    (part / "model.py").write_bytes(b"x = 1\n")
    (part / "topology.npz").write_bytes(b"frozen")
    old = {"parts/a": hashlib.sha256(b"x = 1\n").hexdigest()}
    assert orders.changed_models(root, old) == []
    (part / "model.py").write_bytes(b"x = 2\n")
    assert orders.changed_models(root, old) == ["parts/a"]


def test_approve_refuses_when_a_clearance_changed(root, monkeypatch, capsys):
    import cadlib.config

    _order(root)
    _sheet_day(monkeypatch, date(2026, 12, 10))
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    real = cadlib.config.load_profile
    monkeypatch.setattr(cadlib.config, "load_profile",
                        lambda **kw: dataclasses.replace(real(**kw), slide_fit_mm=0.9))
    capsys.readouterr()
    assert main(["order", "approve", "2026-12-01-cap"]) == 2
    assert "printer profile" in capsys.readouterr().out


def test_fits_hash_leaves_prices_out():
    p = load_profile()
    assert orders.fits_hash(p) == orders.fits_hash(dataclasses.replace(p, price_per_kg=999.0))
    assert orders.fits_hash(p) != orders.fits_hash(dataclasses.replace(p, press_fit_mm=0.77))


def test_a_new_sheet_withdraws_the_approval(root, monkeypatch, capsys):
    folder = _approved(root, monkeypatch)
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0
    meta = _meta(folder)
    assert meta["status"] == "approval" and not meta["approved_on"] and meta["approved_models"] == {}
    assert "no longer holds" in capsys.readouterr().out
    assert main(["order", "deliver", "2026-12-01-cap", "--verdict", "ok"]) == 2
    assert main(["order", "approve", "2026-12-01-cap"]) == 0
    assert main(["order", "deliver", "2026-12-01-cap", "--verdict", "ok"]) == 0


def test_a_forced_new_price_withdraws_the_approval(root, monkeypatch):
    folder = _approved(root, monkeypatch)
    brief = folder / "brief.md"
    text = orders.set_front(brief.read_text(encoding="utf-8"), "design_level", "complex")
    brief.write_text(orders.set_front(text, "print_cost_uah", 700), encoding="utf-8")
    assert main(["order", "quote", "2026-12-01-cap", "--force"]) == 0
    meta = _meta(folder)
    assert meta["quote_uah"] != 350 and meta["status"] == "approval" and not meta["approved_on"]
    price = meta["quote_uah"]
    assert main(["order", "sheet", "2026-12-01-cap"]) == 0 and main(["order", "approve", "2026-12-01-cap"]) == 0
    assert main(["order", "quote", "2026-12-01-cap", "--force"]) == 0      # the same price: the yes stays
    assert _meta(folder)["quote_uah"] == price and _meta(folder)["status"] == "printing"


def test_list_names_a_manifest_built_for_another_plastic(root, monkeypatch, capsys):
    _approved(root, monkeypatch)
    out = root / "parts" / "cap" / "out"
    out.mkdir(exist_ok=True)
    (out / "cap.print.json").write_text('{"profile": {"material": "PLA"}}', encoding="utf-8")
    capsys.readouterr()
    assert main(["order", "list"]) == 0
    assert "parts/cap: print manifest built for PLA, the order is PETG" in capsys.readouterr().out
    (out / "cap.print.json").write_text('{"profile": {"material": "PETG"}}', encoding="utf-8")
    assert main(["order", "list"]) == 0
    assert "print manifest" not in capsys.readouterr().out
