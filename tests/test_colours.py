"""A part in colours (cadlib.colours): one object with a part per filament, filaments in the manifest."""

import json
import re
import zipfile

import pytest
from build123d import Align, Box, Pos

from cad import main
from cadlib import colours
from cadlib.meshio import load_mesh

LOW = (Align.MIN, Align.MIN, Align.MIN)

TWO_COLOURS = '''
from build123d import Align, Box, Pos

NAME = "sign"
PRINT_HINTS = {"goal": "quality", "goal_reason": "test"}
COLOURS = {
    "base": "#ffffff",
    "text": {"color": "#1E1E1E", "name": "black"},
}
INLAY = True


def build(p):
    low = (Align.MIN, Align.MIN, Align.MIN)
    plate = Box(40, 20, 3, align=low)
    mark = Pos(10, 5, 2) * Box(20, 10, 1, align=low)
    if INLAY:
        return {"base": plate - mark, "text": mark}
    return {"base": plate, "text": mark}
'''


def _model(tmp_path, text=TWO_COLOURS):
    folder = tmp_path / "sign"
    folder.mkdir()
    (folder / "model.py").write_text(text, encoding="utf-8")
    return folder


def test_parse_numbers_colours_in_order_and_fills_the_material():
    f = colours.parse({"base": "#ffffff", "text": {"color": "#000000", "material": "petg", "name": "black"}},
                      ["text", "base"], "PLA")
    assert [(x.index, x.key, x.color, x.material) for x in f] == [(1, "base", "#FFFFFF", "PLA"),
                                                                  (2, "text", "#000000", "PETG")]
    assert f[1].manifest() == {"index": 2, "material": "PETG", "color": "#000000", "name": "black"}
    assert "name" not in f[0].manifest()


@pytest.mark.parametrize("colours_, keys, words", [
    (None, ["a"], "COLOURS"),
    ({"a": "#fff"}, ["a"], "#RRGGBB"),
    ({"a": "#ffffff"}, ["a", "b"], "no colour"),
    ({"a": "#ffffff", "b": "#000000"}, ["a"], "did not return"),
    ({"A": "#ffffff"}, ["A"], "lowercase"),
    ({"a": {"color": "#ffffff", "size": 2}}, ["a"], "unknown"),
    ({f"c{i}": "#ffffff" for i in range(17)}, [f"c{i}" for i in range(17)], "at most"),
])
def test_parse_refuses_bad_colours(colours_, keys, words):
    with pytest.raises(ValueError, match=words):
        colours.parse(colours_, keys, "PLA")


def test_notes_warn_on_many_colours_and_mixed_plastics():
    many = colours.parse({f"c{i}": "#ffffff" for i in range(5)}, [f"c{i}" for i in range(5)], "PLA")
    assert any("AMS" in n for n in colours.notes(many, "PLA"))
    mixed = colours.parse({"a": "#ffffff", "b": {"color": "#000000", "material": "PETG"}}, ["a", "b"], "PLA")
    assert any("mixed" in n for n in colours.notes(mixed, "PLA"))
    assert colours.notes(colours.parse({"a": "#ffffff"}, ["a"], "PLA"), "PLA") == []


def test_split_after_rules_gives_added_material_to_the_first_colour_and_drops_removed():
    base = Box(40, 20, 2, align=LOW)
    mark = Pos(0, 0, 2) * Box(10, 10, 1, align=LOW)
    union = colours.union([base, mark])
    extra = Pos(30, 0, 2) * Box(5, 5, 1, align=LOW)          # material the rules added
    first, other = colours.split_after_rules(union.fuse(extra), [base, mark])
    assert other.volume == pytest.approx(mark.volume, rel=1e-6)
    assert first.volume == pytest.approx(base.volume + extra.volume, rel=1e-6)
    notch = Pos(0, 0, 2) * Box(2, 2, 1, align=LOW)           # material the rules removed
    first, other = colours.split_after_rules(union.cut(notch), [base, mark])
    assert other.volume == pytest.approx(mark.volume - notch.volume, rel=1e-6)
    assert first.volume == pytest.approx(base.volume, rel=1e-6)


def test_overlapping_colours_are_named():
    f = colours.parse({"a": "#ffffff", "b": "#000000"}, ["a", "b"], "PLA")
    shared = colours.overlaps(f, [Box(10, 10, 2, align=LOW), Box(5, 5, 4, align=LOW)])
    assert shared and shared[0].startswith("a/b ")


def test_colour_build_writes_one_object_with_a_part_per_filament(tmp_path):
    folder = _model(tmp_path)
    assert main(["build", str(folder), "--print-ready"]) == 0
    out = folder / "out"
    with zipfile.ZipFile(out / "sign.3mf") as z:
        model = z.read("3D/3dmodel.model").decode()
        config = z.read("Metadata/model_settings.config").decode()
    assert len(re.findall(r"<component ", model)) == 2
    assert re.findall(r'key="extruder" value="(\d+)"', config).count("2") >= 1
    assert len(re.findall(r'subtype="normal_part"', config)) == 2
    manifest = json.loads((out / "sign.print.json").read_text(encoding="utf-8"))
    assert manifest["filaments"] == [{"index": 1, "material": "PLA", "color": "#FFFFFF"},
                                     {"index": 2, "material": "PLA", "color": "#1E1E1E", "name": "black"}]
    assert manifest["plates"][0]["filaments"] == [1, 2]
    whole = load_mesh(out / "sign.stl")
    assert whole.volume == pytest.approx(40 * 20 * 3, rel=1e-2)   # less the bed chamfer
    assert not (out / "sign.roles.json").exists()


def test_overlapping_colours_are_refused(tmp_path):
    folder = _model(tmp_path)
    assert main(["build", str(folder), "--set", "INLAY=False"]) == 2


def test_colours_without_COLOURS_are_refused(tmp_path):
    folder = _model(tmp_path, TWO_COLOURS.replace("COLOURS = {", "_COLOURS = {"))
    assert main(["build", str(folder)]) == 2


def test_preview_orient_and_assembly_take_a_part_in_colours(tmp_path, capsys):
    folder = _model(tmp_path)
    assert main(["preview", str(folder)]) == 0
    assert (folder / "out" / "sign.png").is_file()
    assert main(["orient", str(folder), "--no-png"]) == 0
    assert "candidate sides" in capsys.readouterr().out
    (folder / "kit.py").write_text('ASSEMBLY = {"pair": [(".", (0, 0, 0)), (".", (0, 0, 10))]}\n', encoding="utf-8")
    assert main(["assembly", str(folder)]) == 0
    assert (folder / "out" / "pair.assembly.png").is_file()
