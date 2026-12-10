"""A remix's licence (cadlib.licence, C8): read from SOURCE.md, a warning only, never a refusal."""

import pytest
from build123d import Box, Pos

import cad
from cad import main
from cadlib import licence
from cadlib import mesh as m


@pytest.mark.parametrize("text, kind", [
    ("CC BY-NC-SA 4.0", "non-commercial"),
    ("Creative Commons Attribution-NonCommercial", "non-commercial"),
    ("Standard Digital File License", "non-commercial"),
    ("All rights reserved", "non-commercial"),
    ("CC BY-ND 4.0", "no-derivatives"),
    ("CC BY 4.0", "open"),
    ("CC BY-SA 4.0", "open"),
    ("CC0, free", "open"),
    ("MIT", "open"),
    ("GNU GPL v3", "open"),
    ("Some shop's terms", "unknown"),
    ("", "missing"),
    (None, "missing"),
])
def test_assess_kinds(text, kind):
    verdict = licence.assess(text)
    assert verdict.kind == kind
    assert verdict.warns == (kind != "open")


def test_read_takes_the_licence_line(tmp_path):
    md = tmp_path / "SOURCE.md"
    md.write_text("# Source: x.stl\n\n- Link: https://example.org\n- Licence: CC BY-NC 4.0\n", encoding="utf-8")
    assert licence.read(md) == "CC BY-NC 4.0"
    md.write_text("# Source\n\n- Licence: \n- Downloaded: 2026-12-09\n", encoding="utf-8")
    assert licence.read(md) == ""
    assert licence.read(tmp_path / "missing.md") is None
    assert licence.for_folder(tmp_path / "nowhere") is None


@pytest.fixture
def remix(tmp_path, monkeypatch):
    monkeypatch.setattr(cad, "ROOT", tmp_path)
    original = tmp_path / "holder.stl"
    m.to_mesh(Pos(0, 0, 10) * Box(50, 30, 20)).export(original)
    assert main(["new", "remix", "holder-fix", str(original)]) == 0
    return tmp_path, tmp_path / "remix" / "holder-fix"


def _set_licence(folder, text):
    md = folder / "SOURCE.md"
    md.write_text(md.read_text(encoding="utf-8").replace("- Licence: ", f"- Licence: {text}", 1), encoding="utf-8")


def test_build_warns_on_a_non_commercial_remix_and_still_builds(remix, capsys):
    root, folder = remix
    capsys.readouterr()
    assert main(["build", str(folder), "--print-ready"]) == 0
    assert "[WARN] Licence: no licence in SOURCE.md" in capsys.readouterr().out
    _set_licence(folder, "CC BY-NC-SA 4.0")
    assert main(["build", str(folder), "--print-ready"]) == 0
    assert "[WARN] Licence: CC BY-NC-SA 4.0: the author allows no commercial use" in capsys.readouterr().out
    assert (folder / "out" / "holder-fix.print.json").is_file()


def test_build_notes_an_open_licence(remix, capsys):
    root, folder = remix
    _set_licence(folder, "CC BY 4.0")
    capsys.readouterr()
    assert main(["build", str(folder)]) == 0
    assert "[INFO] Licence: CC BY 4.0: commercial use and changes allowed" in capsys.readouterr().out


def test_order_list_flags_a_remix_part_without_blocking(remix, capsys):
    root, folder = remix
    _set_licence(folder, "CC BY-NC 4.0")
    order = root / "orders" / "2026-12-09-holder"
    order.mkdir(parents=True)
    (order / "brief.md").write_text('+++\nid = "2026-12-09-holder"\nstatus = "modelling"\n'
                                    'parts = ["remix/holder-fix", "parts/own"]\n+++\n', encoding="utf-8")
    capsys.readouterr()
    assert main(["order", "list"]) == 0
    row = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("2026-12-09-holder"))
    assert "modelling !" in row and "remix/holder-fix: licence non-commercial" in row
    md = folder / "SOURCE.md"
    md.write_text(md.read_text(encoding="utf-8").replace("CC BY-NC 4.0", "CC BY 4.0"), encoding="utf-8")
    assert main(["order", "list"]) == 0
    row = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("2026-12-09-holder"))
    assert "!" not in row
