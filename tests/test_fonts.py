"""Lettering fonts (cadlib.text): fonts/ for open licences (committed), fonts/local/ for the rest."""

import shutil
from pathlib import Path

import pytest
from build123d import extrude

from cad import main
from cadlib import text

MPL = text.font_path().parent
REPO_FONTS = Path(__file__).resolve().parent.parent / "fonts"


@pytest.fixture
def fonts(tmp_path, monkeypatch):
    """Empty fonts/ and fonts/local/ in tmp_path, with the matplotlib fonts to copy in."""
    committed, local = tmp_path / "fonts", tmp_path / "fonts" / "local"
    local.mkdir(parents=True)
    monkeypatch.setattr(text, "FONTS_DIR", committed)
    monkeypatch.setattr(text, "LOCAL_DIR", local)

    def add(name, where=committed):
        shutil.copy(MPL / name, where / name)
    return add, committed, local


def test_find_by_file_or_family_prefers_bold(fonts):
    add, committed, local = fonts
    add("DejaVuSerif.ttf")
    add("DejaVuSerif-Bold.ttf")
    add("cmr10.ttf", local)
    assert text.find_font("dejavuserif").path.name == "DejaVuSerif.ttf"
    assert text.find_font("DejaVu Serif").path.name == "DejaVuSerif-Bold.ttf"
    found = text.find_font("cmr10.ttf")
    assert found.local and not found.open and not found.ukrainian
    with pytest.raises(ValueError, match="there are: DejaVu Serif, cmr10"):
        text.find_font("Comfortaa")


def test_label_takes_a_font_and_gives_a_closed_solid(fonts):
    add, *_ = fonts
    add("DejaVuSerif-Bold.ttf")
    solid = extrude(text.label("Їжак", 8, font="DejaVu Serif"), amount=1)
    plain = extrude(text.label("Їжак", 8), amount=1)
    assert solid.is_valid and solid.volume > 0
    assert abs(solid.volume - plain.volume) > 0.5          # another font, another shape


def test_fonts_command_warns_about_a_closed_font_in_the_committed_folder(fonts, capsys):
    add, committed, local = fonts
    add("DejaVuSerif.ttf")
    add("cmr10.ttf", local)
    assert main(["fonts"]) == 0
    out = capsys.readouterr().out
    assert "DejaVu Serif Book, Ukrainian: yes" in out and "fonts/local cmr10.ttf" in out
    add("cmr10.ttf")
    assert main(["fonts"]) == 1
    assert "not an open licence, move it to fonts/local/" in capsys.readouterr().out


def test_names_checks_the_glyphs_of_the_chosen_font(fonts, tmp_path, capsys):
    add, *_ = fonts
    add("cmr10.ttf")
    folder = tmp_path / "tag"
    folder.mkdir()
    (folder / "model.py").write_text(
        "from build123d import Box, Pos, extrude\nfrom cadlib.text import label\n"
        "NAME_TEXT = 'Ann'\nFONT = None\n"
        "def build(p):\n"
        "    return Box(60, 20, 3) + Pos(0, 0, 1.5) * extrude(label(NAME_TEXT, 7, font=FONT), amount=0.8)\n",
        encoding="utf-8")
    assert main(["names", str(folder), "Аня", "--param", "NAME_TEXT", "--set", "FONT=cmr10"]) == 2
    assert "the font cmr10 has no" in capsys.readouterr().out
    (tmp_path / "list.csv").write_text("NAME_TEXT,FONT\nAnn,cmr10\nАня,\n", encoding="utf-8")
    assert main(["names", str(folder), str(tmp_path / "list.csv")]) == 0
    assert "Ann: ok" in capsys.readouterr().out


def test_every_committed_font_has_an_open_licence():
    if not REPO_FONTS.is_dir():
        return
    for path in REPO_FONTS.iterdir():
        if path.suffix.lower() in text.FONT_SUFFIXES:
            assert text.read_font(path).open, f"{path.name}: not an open licence, move it to fonts/local/"


def test_a_font_at_a_cyrillic_path_is_used_not_replaced(fonts):
    add, committed, local = fonts
    shutil.copy(MPL / "DejaVuSerif-Bold.ttf", local / "Сериф.ttf")
    serif = extrude(text.label("WWW", 8, font="Сериф"), amount=1)
    add("DejaVuSerif-Bold.ttf")
    same = extrude(text.label("WWW", 8, font="DejaVuSerif-Bold"), amount=1)
    assert serif.volume == pytest.approx(same.volume, rel=1e-6)


def test_an_empty_font_cell_keeps_the_models_font(fonts, tmp_path):
    add, *_ = fonts
    add("DejaVuSerif-Bold.ttf")
    folder = tmp_path / "tag"
    folder.mkdir()
    (folder / "model.py").write_text(
        "from build123d import Box, Pos, extrude\nfrom cadlib.text import label\n"
        "NAME_TEXT = 'W'\nFONT = 'DejaVu Serif'\n"
        "def build(p):\n"
        "    return Box(60, 20, 3) + Pos(0, 0, 1.5) * extrude(label(NAME_TEXT, 7, font=FONT), amount=0.8)\n",
        encoding="utf-8")
    (tmp_path / "list.csv").write_text("NAME_TEXT,FONT\nWWW,DejaVu Serif\nWWW,\n", encoding="utf-8")
    assert main(["names", str(folder), str(tmp_path / "list.csv")]) == 0
    import json
    manifest = json.loads((folder / "out" / "tag-names.print.json").read_text(encoding="utf-8"))
    volumes = [o["volume_mm3"] for p in manifest["plates"] for o in p["objects"]]
    assert volumes[0] == pytest.approx(volumes[1], rel=1e-6)
