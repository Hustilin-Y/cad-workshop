"""C1/C2: `cad.py order new` and `order list`, run against a temporary ROOT (no real orders/ touched)."""

from datetime import date

import pytest

import cad
from cad import main
from cadlib import orders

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
