"""C5: the customer price (cadlib.pricing) and `cad.py order quote`."""

import re
from datetime import date

import pytest

import cad
from cad import main
from cadlib import orders, pricing
from cadlib.config import printer_data

RULES = pricing.Pricing(levels={"file": 0, "simple": 200, "complex": 500}, margin=0.5, minimum_uah=100,
                        rush=0.3, preliminary_uah_per_g=1.7, round_to_uah=10)


def test_printer_toml_pricing_loads_with_the_owner_numbers():
    p = pricing.load_pricing(printer_data()["pricing"])
    assert p == RULES


def test_quote_adds_up_and_rounds_up():
    q = pricing.quote(RULES, "simple", 40.0, firm=True, hardware=12.0, finishing=30.0)
    # 200 + 40 + 20 + 12 + 30 = 302 -> 310
    assert q.total == 310 and q.firm
    labels = [label for label, _ in q.lines]
    assert labels[:3] == ["design (simple)", "print (from the slices)", "margin on print (50 %)"]
    assert ("hardware", 12.0) in q.lines and ("finishing", 30.0) in q.lines
    assert labels[-1] == "rounded up to 10 UAH"


def test_quote_minimum_then_rush():
    q = pricing.quote(RULES, "file", 20.0, firm=True, rush=True)
    # 0 + 20 + 10 = 30 -> minimum 100 -> rush 130
    assert q.total == 130
    assert any(label.startswith("raised to the minimum") and uah == 70 for label, uah in q.lines)
    assert ("rush (30 %)", 30.0) in q.lines


def test_quote_exact_step_not_rounded():
    q = pricing.quote(RULES, "simple", 0.0, firm=False)
    assert q.total == 200
    assert not any(label.startswith("rounded") for label, _ in q.lines)
    assert "preliminary" in q.lines[1][0]


@pytest.mark.parametrize("kwargs", [dict(level="huge"), dict(print_cost=-1), dict(hardware=float("nan")),
                                    dict(finishing="10")])
def test_quote_refuses_bad_input(kwargs):
    args = dict(level="simple", print_cost=10.0, firm=True) | kwargs
    with pytest.raises(ValueError):
        pricing.quote(RULES, **args)


@pytest.mark.parametrize("data", [
    {},
    {"levels": {}, "margin": 0.5, "minimum_uah": 100, "rush": 0.3, "preliminary_uah_per_g": 1.7, "round_to_uah": 10},
    {"levels": {"file": 0}, "margin": -1, "minimum_uah": 100, "rush": 0.3, "preliminary_uah_per_g": 1.7,
     "round_to_uah": 10},
    {"levels": {"file": 0}, "margin": 0.5, "minimum_uah": 100, "rush": 0.3, "preliminary_uah_per_g": 1.7,
     "round_to_uah": 2.5},
])
def test_load_pricing_refuses_bad_tables(data):
    with pytest.raises(ValueError):
        pricing.load_pricing(data)


# --- cad.py order quote ------------------------------------------------------

BOX_MODEL = '''
from build123d import Box
def build(p):
    return Box(30, 20, 10)
'''


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(cad, "ROOT", tmp_path)
    monkeypatch.setattr(cad, "_today", lambda: date(2026, 12, 10))
    return tmp_path


def _order(root, front_extra: str, parts: str = '["parts/cap"]', eol: str = "\n"):
    folder = root / "orders" / "2026-12-01-cap"
    folder.mkdir(parents=True)
    text = ('+++\nstatus = "brief"\nquantity = 2\nmaterial = "PLA"\nquote_uah = 0\n'
            f'parts = {parts}\n{front_extra}+++\n\n## Quote\n\nPrice in UAH.\n\n## Approval\n\n-\n')
    (folder / "brief.md").write_bytes(text.replace("\n", eol).encode())
    (root / "parts" / "cap").mkdir(parents=True)
    (root / "parts" / "cap" / "model.py").write_text(BOX_MODEL, encoding="utf-8")
    return folder


def test_order_quote_firm_writes_quote_and_line(root, capsys):
    folder = _order(root, 'design_level = "simple"\nprint_cost_uah = 37.4\nhardware_uah = 8\n')
    assert main(["order", "quote", "2026-12-01-cap"]) == 0
    out = capsys.readouterr().out
    assert "firm quote" in out and "total" in out
    text = (folder / "brief.md").read_text(encoding="utf-8")
    # 200 + 37.4 + 18.7 + 8 = 264.1 -> 270
    assert orders.front_matter(text)["quote_uah"] == 270
    assert "- 2026-12-10: 270 UAH, firm (design (simple) 200," in text
    assert text.index("- 2026-12-10: 270 UAH") < text.index("## Approval")


def test_order_quote_preliminary_from_grams(root, capsys):
    folder = _order(root, 'design_level = "file"\n')
    assert main(["order", "quote", "2026-12-01-cap"]) == 0
    out = capsys.readouterr().out
    assert "preliminary quote" in out and "g of PLA for 2 copies" in out
    meta = orders.front_matter((folder / "brief.md").read_text(encoding="utf-8"))
    assert meta["quote_uah"] >= 100 and meta["quote_uah"] % 10 == 0


def test_order_quote_no_parts_yet(root, capsys):
    _order(root, 'design_level = "complex"\n', parts="[]")
    assert main(["order", "quote", "2026-12-01-cap"]) == 0
    assert "no parts yet" in capsys.readouterr().out


def test_order_quote_dry_run_writes_nothing(root, capsys):
    folder = _order(root, 'design_level = "simple"\nprint_cost_uah = 10\n')
    before = (folder / "brief.md").read_bytes()
    assert main(["order", "quote", "2026-12-01-cap", "--dry-run"]) == 0
    assert (folder / "brief.md").read_bytes() == before
    assert "not changed" in capsys.readouterr().out


def test_order_quote_keeps_crlf(root):
    folder = _order(root, 'design_level = "simple"\nprint_cost_uah = 10\n', eol="\r\n")
    assert main(["order", "quote", "2026-12-01-cap"]) == 0
    data = (folder / "brief.md").read_bytes()
    assert b"\r\n" in data and data.count(b"\n") == data.count(b"\r\n")


@pytest.mark.parametrize("extra, word", [
    ("", "design_level"),
    ('design_level = "huge"\n', "huge"),
    ('design_level = "simple"\nprint_cost_uah = -5\n', "print_cost_uah"),
    ('design_level = "simple"\nhardware_uah = "ten"\n', "hardware_uah"),
    ('design_level = "simple"\nrush = "yes"\n', "rush"),
])
def test_order_quote_refuses(root, capsys, extra, word):
    folder = _order(root, extra)
    before = (folder / "brief.md").read_bytes()
    assert main(["order", "quote", "2026-12-01-cap"]) == 2
    assert word in capsys.readouterr().out
    assert (folder / "brief.md").read_bytes() == before


PIECES_MODEL = '''
from build123d import Box
def build(p):
    return [("a", Box(30, 20, 10), 1), ("b", Box(30, 20, 10), 2)]
'''


def _grams(out: str) -> float:
    return float(re.search(r"\((\d+) g of ", out).group(1))


def test_order_quote_preliminary_counts_every_piece(root, capsys):
    _order(root, 'design_level = "file"\n')
    assert main(["order", "quote", "2026-12-01-cap", "--dry-run"]) == 0
    whole = _grams(capsys.readouterr().out)
    (root / "parts" / "cap" / "model.py").write_text(PIECES_MODEL, encoding="utf-8")
    assert main(["order", "quote", "2026-12-01-cap", "--dry-run"]) == 0
    assert _grams(capsys.readouterr().out) == pytest.approx(3 * whole, abs=2)   # a + 2 × b, each the box


def test_order_quote_refuses_an_unknown_material(root, capsys):
    folder = _order(root, 'design_level = "file"\n')
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace('material = "PLA"', 'material = "PLA+"'),
                     encoding="utf-8")
    assert main(["order", "quote", "2026-12-01-cap"]) == 2
    out = capsys.readouterr().out
    assert "PLA+" in out and "PETG" in out and "ASA" in out


def test_order_quote_takes_the_material_in_any_case(root, capsys):
    folder = _order(root, 'design_level = "file"\n')
    brief = folder / "brief.md"
    brief.write_text(brief.read_text(encoding="utf-8").replace('material = "PLA"', 'material = "petg"'),
                     encoding="utf-8")
    assert main(["order", "quote", "2026-12-01-cap", "--dry-run"]) == 0
    assert "g of PETG" in capsys.readouterr().out


def test_order_quote_after_approval_keeps_the_agreed_price(root, capsys):
    """The customer said yes to the sheet's price: a firm quote after slicing shows the difference and
    writes nothing."""
    folder = _order(root, 'design_level = "simple"\nprint_cost_uah = 37.4\nhardware_uah = 8\n'
                          'approved_on = 2026-12-05\n')
    text = (folder / "brief.md").read_text(encoding="utf-8").replace("quote_uah = 0", "quote_uah = 250")
    (folder / "brief.md").write_text(text, encoding="utf-8")
    before = (folder / "brief.md").read_bytes()
    assert main(["order", "quote", "2026-12-01-cap"]) == 0
    out = capsys.readouterr().out
    assert "approved 250 UAH on 2026-12-05" in out and "+20 UAH" in out and "not changed" in out
    assert (folder / "brief.md").read_bytes() == before


def test_order_quote_force_writes_after_approval(root):
    folder = _order(root, 'design_level = "simple"\nprint_cost_uah = 37.4\nhardware_uah = 8\n'
                          'approved_on = 2026-12-05\n')
    assert main(["order", "quote", "2026-12-01-cap", "--force"]) == 0
    assert orders.front_matter((folder / "brief.md").read_text(encoding="utf-8"))["quote_uah"] == 270
