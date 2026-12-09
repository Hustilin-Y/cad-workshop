"""C7: bought parts a part takes (cadlib.hardware), its build report line, kits and the order quote."""

from datetime import date

import pytest

import cad
from cad import main
from cadlib import hardware, orders


def test_parse_items():
    assert hardware.parse("screw M3x12 DIN912").key == "screw M3x12"
    assert hardware.parse("M3x10 countersunk").key == "screw M3x10"     # a kit's FASTENERS name
    assert hardware.parse("M3 nut").key == "nut M3"
    assert hardware.parse("insert m4").key == "insert M4"
    assert hardware.parse("magnet 6x2").key == "magnet 6x2"
    assert hardware.parse("other 608 bearing").key == "other 608 bearing"


@pytest.mark.parametrize("text", ["", "bolt M3", "screw M3", "screw M7x10", "nut", "insert M6", "magnet 6",
                                  "other", 3])
def test_parse_refuses(text):
    with pytest.raises(ValueError):
        hardware.parse(text)


def test_declared():
    assert hardware.declared(None) is None
    assert hardware.declared([]) == []
    items = hardware.declared([("screw M3x12", 4), ("magnet 6x2", 2)])
    assert [(i.key, n) for i, n in items] == [("screw M3x12", 4), ("magnet 6x2", 2)]


@pytest.mark.parametrize("value", ["screw M3x12", [("screw M3x12",)], [("screw M3x12", 0)],
                                   [("screw M3x12", 1.5)], [("screw M3x12", True)], [("bolt", 1)]])
def test_declared_refuses(value):
    with pytest.raises(ValueError, match="HARDWARE|hardware item"):
        hardware.declared(value, "model.py: ")


def test_price_list_covers_the_tables():
    prices = hardware.load_prices()
    from cadlib.fasteners import METRIC
    from cadlib.magnets import CATALOGUE

    for size, m in METRIC.items():
        for kind in ("screw", "nut", "washer") + (("insert",) if m.insert_d else ()):
            assert f"{kind} {size}".lower() in prices, f"{kind} {size}"
    for size in CATALOGUE:
        assert f"magnet {size}" in prices
    assert all(0 < v < 50 for v in prices.values())


def test_cost_merges_and_falls_back_to_any_length(tmp_path):
    path = tmp_path / "hardware.toml"
    path.write_text('["screw M3"]\npack_uah = 100\npack_count = 100\n'
                    '["screw M3x30"]\npack_uah = 60\npack_count = 20\n', encoding="utf-8")
    prices = hardware.load_prices(path)
    items = hardware.declared([("screw M3x12", 2), ("screw M3x12 DIN912", 2), ("screw M3x30", 1), ("nut M3", 4)])
    c = hardware.cost(items, prices, times=3)
    assert c.lines[0] == ("screw M3x12", 12, 12.0)
    assert c.lines[1] == ("screw M3x30", 3, 9.0)
    assert c.missing == ["nut M3"] and c.total == 21.0
    assert "no price" in hardware.summary(c)


@pytest.mark.parametrize("body", ['["screw M3"]\npack_uah = 100\n', '["screw M3"]\npack_uah = -1\npack_count = 10\n',
                                  '["screw M3"]\npack_uah = 10\npack_count = 0\n', 'x = 1\n'])
def test_load_prices_refuses(tmp_path, body):
    path = tmp_path / "hardware.toml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match="hardware.toml"):
        hardware.load_prices(path)


# --- build report -------------------------------------------------------------

HOLE_MODEL = '''
from build123d import Box, Pos
from cadlib.fasteners import clearance_hole
{extra}
def build(p):
    return Box(30, 20, 10) - Pos(0, 0, 5) * clearance_hole("M3", 10, p)
'''


def _part(tmp_path, extra=""):
    folder = tmp_path / "plate"
    folder.mkdir()
    (folder / "model.py").write_text(HOLE_MODEL.format(extra=extra), encoding="utf-8")
    return folder


def test_build_warns_when_holes_but_no_hardware(tmp_path, capsys):
    main(["build", str(_part(tmp_path))])
    out = capsys.readouterr().out
    assert "declares no HARDWARE" in out


def test_build_reports_declared_hardware(tmp_path, capsys):
    main(["build", str(_part(tmp_path, 'HARDWARE = [("screw M3x16", 1), ("nut M3", 1)]'))])
    out = capsys.readouterr().out
    assert "declares no HARDWARE" not in out
    assert "1 × screw M3x16" in out and "1 × nut M3" in out


def test_build_none_declared_is_quiet(tmp_path, capsys):
    main(["build", str(_part(tmp_path, "HARDWARE = []"))])
    out = capsys.readouterr().out
    assert "declares no HARDWARE" not in out and "Hardware" in out


def test_build_refuses_bad_hardware(tmp_path, capsys):
    assert main(["build", str(_part(tmp_path, 'HARDWARE = [("bolt M3", 1)]'))]) == 2
    assert "bolt M3" in capsys.readouterr().out


def test_kit_sums_parts_and_fasteners(tmp_path, capsys):
    for name, extra in (("one", 'HARDWARE = [("magnet 6x2", 2)]\n'), ("two", "")):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "model.py").write_text(
            "from build123d import Box, Pos\n" + extra + "def build(p):\n    return Pos(0, 0, 5) * Box(20, 10, 10)\n",
            encoding="utf-8")
    (tmp_path / "one" / "kit.py").write_text(
        "KITS = {'demo': [[('.', 3), ('../two', 1)]]}\nFASTENERS = {'demo': {'M3x10 countersunk': 2, 'glue': 1}}\n",
        encoding="utf-8")
    assert main(["kit", str(tmp_path / "one")]) == 0
    out = capsys.readouterr().out
    assert "6 × magnet 6x2" in out and "2 × screw M3x10" in out
    assert "no price for glue" in out


# --- order quote --------------------------------------------------------------


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(cad, "ROOT", tmp_path)
    monkeypatch.setattr(cad, "_today", lambda: date(2026, 12, 10))
    return tmp_path


def _order(root, hardware_line):
    folder = root / "orders" / "2026-12-01-cap"
    folder.mkdir(parents=True)
    (folder / "brief.md").write_text(
        '+++\nquantity = 2\nquote_uah = 0\ndesign_level = "simple"\nprint_cost_uah = 20\nhardware_uah = 5\n'
        'parts = ["parts/cap"]\n+++\n\n## Quote\n\n-\n', encoding="utf-8")
    (root / "parts" / "cap").mkdir(parents=True)
    (root / "parts" / "cap" / "model.py").write_text(
        f"from build123d import Box\n{hardware_line}\ndef build(p):\n    return Box(10, 10, 10)\n", encoding="utf-8")
    return folder


def test_quote_adds_model_hardware(root, capsys):
    folder = _order(root, 'HARDWARE = [("magnet 6x2", 5)]')
    assert main(["order", "quote", "2026-12-01-cap"]) == 0
    out = capsys.readouterr().out
    # 10 magnets at 1.6 UAH = 16; 200 + 20 + 10 + 16 + 5 = 251 -> 260
    assert "hardware from the models" in out and "16.00" in out
    assert orders.front_matter((folder / "brief.md").read_text(encoding="utf-8"))["quote_uah"] == 260


def test_quote_refuses_unpriced_hardware(root, capsys):
    folder = _order(root, 'HARDWARE = [("other 608 bearing", 1)]')
    before = (folder / "brief.md").read_bytes()
    assert main(["order", "quote", "2026-12-01-cap"]) == 2
    assert "other 608 bearing" in capsys.readouterr().out
    assert (folder / "brief.md").read_bytes() == before
