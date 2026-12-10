"""A model whose build(p) returns several pieces: each built and checked, one 3MF with a plate per copy."""

import json
import re
import zipfile

from cad import main
from cadlib import gridfinity as gf
from cadlib.config import load_profile

TWO_PIECES = '''
from build123d import Align, Box

NAME = "twopiece"
PRINT_HINTS = {"goal": "cheap", "goal_reason": "test"}
WIDE = 20


def build(p):
    low = (Align.MIN, Align.MIN, Align.MIN)
    return [("a", Box(WIDE, 20, 5, align=low), 1), ("b", Box(30, 10, 5, align=low), 2)]
'''


def _model(tmp_path, text=TWO_PIECES):
    folder = tmp_path / "twopiece"
    folder.mkdir()
    (folder / "model.py").write_text(text, encoding="utf-8")
    return folder


def test_pieces_write_each_piece_and_a_plate_per_copy(tmp_path):
    folder = _model(tmp_path)
    assert main(["build", str(folder), "--print-ready"]) == 0
    out = folder / "out"
    assert (out / "twopiece-a.stl").is_file() and (out / "twopiece-b.stl").is_file()
    assert (out / "twopiece-a.png").is_file()
    with zipfile.ZipFile(out / "twopiece.3mf") as z:
        config = z.read("Metadata/model_settings.config").decode()
    assert len(re.findall(r"<plate>", config)) == 3
    manifest = json.loads((out / "twopiece.print.json").read_text(encoding="utf-8"))
    assert manifest["file"] == "twopiece.3mf"
    assert [len(p["objects"]) for p in manifest["plates"]] == [1, 1, 1]
    assert manifest["plates"][0]["hints"]["goal"] == "cheap"


def test_plain_build_of_pieces_writes_no_manifest(tmp_path):
    folder = _model(tmp_path)
    assert main(["build", str(folder)]) == 0
    assert (folder / "out" / "twopiece.3mf").is_file()
    assert not (folder / "out" / "twopiece.print.json").exists()


def test_piece_over_bed_fails_and_writes_no_manifest(tmp_path):
    folder = _model(tmp_path)
    assert main(["build", str(folder), "--print-ready", "--set", "WIDE=300"]) == 1
    assert not (folder / "out" / "twopiece.print.json").exists()


def test_bad_pieces_are_refused(tmp_path):
    folder = _model(tmp_path, TWO_PIECES.replace('("b", Box(30, 10, 5, align=low), 2)', '("a", 7, 0)'))
    assert main(["build", str(folder)]) == 2


def test_drawer_base_525x296():
    pieces = gf.drawer_base(525, 296, load_profile())
    assert sum(c for _, _, c in pieces) == 6
    assert sorted(n for n, _, _ in pieces) == list("abcdef")


def test_pieces_with_source_are_refused(tmp_path):
    folder = _model(tmp_path, TWO_PIECES + '\nSOURCE = "source/x.stl"\n')
    (folder / "source").mkdir()
    (folder / "source" / "x.stl").write_text("solid x\nendsolid x\n", encoding="utf-8")
    assert main(["build", str(folder)]) == 2


def test_pieces_with_volume_delta_are_refused(tmp_path):
    folder = _model(tmp_path, TWO_PIECES + "\nEXPECTED_VOLUME_DELTA = 100\n")
    assert main(["build", str(folder)]) == 2


def test_old_piece_files_are_removed(tmp_path):
    folder = _model(tmp_path)
    stale = folder / "out" / "twopiece-z.stl"
    stale.parent.mkdir()
    stale.write_text("old", encoding="utf-8")
    other = folder / "out" / "twopiece-notes.txt"       # not a build output: left alone
    other.write_text("keep", encoding="utf-8")
    assert main(["build", str(folder)]) == 0
    assert not stale.exists() and other.exists()


def test_pieces_preview_tags_each_piece_with_its_plate(tmp_path):
    # The Mini App shows a kit's plates one at a time only when the preview names them.
    from cadlib.webpreview import read_preview

    folder = _model(tmp_path)
    assert main(["build", str(folder), "--print-ready"]) == 0
    groups = read_preview(folder / "out" / "twopiece.preview.bin")["groups"]
    assert sorted({g["plate"] for g in groups}) == [1, 2, 3]


def test_a_kit_plate_that_overflows_the_bed_is_split(tmp_path):
    big = '''
from build123d import Align, Box

NAME = "{name}"


def build(p):
    return Box(180, 150, 5, align=(Align.MIN, Align.MIN, Align.MIN))
'''
    for name in ("big-a", "big-b"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "model.py").write_text(big.format(name=name), encoding="utf-8")
    (tmp_path / "big-a" / "kit.py").write_text('KITS = {"bigs": [[(".", 1), ("../big-b", 1)]]}\n', encoding="utf-8")
    assert main(["kit", str(tmp_path / "big-a")]) == 0
    manifest = json.loads((tmp_path / "big-a" / "out" / "bigs.print.json").read_text(encoding="utf-8"))
    assert [len(p["objects"]) for p in manifest["plates"]] == [1, 1]


def test_kit_parts_are_turned_in_plan_before_a_plate_is_split(tmp_path):
    part = '''
from build123d import Align, Box

NAME = "{name}"


def build(p):
    return Box({x}, {y}, 5, align=(Align.MIN, Align.MIN, Align.MIN))
'''
    for name, x, y in (("long-x", 230, 60), ("long-y", 60, 230)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "model.py").write_text(part.format(name=name, x=x, y=y), encoding="utf-8")
    (tmp_path / "long-x" / "kit.py").write_text('KITS = {"longs": [[(".", 1), ("../long-y", 1)]]}\n', encoding="utf-8")
    assert main(["kit", str(tmp_path / "long-x")]) == 0
    manifest = json.loads((tmp_path / "long-x" / "out" / "longs.print.json").read_text(encoding="utf-8"))
    assert [len(p["objects"]) for p in manifest["plates"]] == [2]      # one plate: long-y turned along X


def test_preview_orient_and_assembly_refuse_a_part_in_pieces(tmp_path, capsys):
    folder = _model(tmp_path)
    (folder / "kit.py").write_text('ASSEMBLY = {"set": [(".", (0, 0, 0))]}\n', encoding="utf-8")
    for command in (["preview", str(folder)], ["orient", str(folder), "--no-png"], ["assembly", str(folder)]):
        assert main(command) == 2
        assert "in pieces" in capsys.readouterr().out


def test_pieces_build_reports_the_hardware(tmp_path, capsys):
    folder = _model(tmp_path, TWO_PIECES + 'HARDWARE = [("screw M3x12", 2)]\n')
    assert main(["build", str(folder)]) == 0
    out = capsys.readouterr().out
    assert out.count("[INFO] Hardware: per copy:") == 1


def test_pieces_build_warns_about_undeclared_hardware(tmp_path, capsys):
    holed = TWO_PIECES.replace("from build123d import Align, Box", "from build123d import Align, Box, Pos\n"
                               "from cadlib import fasteners as f").replace(
        'return [("a", Box(WIDE, 20, 5, align=low), 1)',
        'return [("a", Box(WIDE, 20, 5, align=low) - Pos(10, 10, 5) * f.clearance_hole("M3", 5, p), 1)')
    folder = _model(tmp_path, holed)
    assert main(["build", str(folder)]) == 0
    assert "declares no HARDWARE" in capsys.readouterr().out
