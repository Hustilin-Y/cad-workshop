"""Personalised items (cad.py names, cadlib.names): one model, a list of texts, one 3MF."""

import json
import re
import zipfile

import pytest

from cad import main
from cadlib import names

TAG = '''
from build123d import Align, Box, Pos, extrude

from cadlib.text import label

NAME = "tag"
TEXT_PARAM = "NAME_TEXT"
NAME_TEXT = "Аня"
YEAR = "2026"
PRINT_HINTS = {"goal": "quality", "goal_reason": "test"}
MAX_CHARS = 8


def _validate(p):
    if len(NAME_TEXT) > MAX_CHARS:
        raise ValueError(f"{NAME_TEXT!r}: at most {MAX_CHARS} letters fit the tag")


def build(p):
    _validate(p)
    low = (Align.MIN, Align.MIN, Align.MIN)
    plate = Box(60, 20, 3, align=low)
    text = Pos(30, 10, 3) * extrude(label(NAME_TEXT, 7), amount=0.8)
    return plate + text
'''

COLOUR_TAG = TAG.replace('NAME = "tag"', 'NAME = "tag"\nCOLOURS = {"base": "#FFFFFF", "text": "#1E1E1E"}').replace(
    "    return plate + text", '    return {"base": plate, "text": text}')


def _model(tmp_path, text=TAG):
    folder = tmp_path / "tag"
    folder.mkdir()
    (folder / "model.py").write_text(text, encoding="utf-8")
    return folder


def _objects(folder, list_name="tag-names"):
    with zipfile.ZipFile(folder / "out" / f"{list_name}.3mf") as z:
        model = z.read("3D/3dmodel.model").decode()
        config = z.read("Metadata/model_settings.config").decode()
    items = re.findall(r'<item objectid="(\d+)"', model)
    named = dict(re.findall(r'<object id="(\d+)" name="([^"]+)"', model))
    return [named[i] for i in items], model, config


def test_read_list_txt_skips_comments_and_keeps_commas(tmp_path):
    f = tmp_path / "names.txt"
    f.write_bytes("\ufeffАня\r\n# class 3-B\r\n\r\nБогдан, мол.\r\n".encode())
    assert names.read_list(str(f), "NAME", tmp_path) == [{"NAME": "Аня"}, {"NAME": "Богдан, мол."}]


def test_read_list_commas_and_csv(tmp_path):
    assert names.read_list("Аня, Богдан ,", "NAME", tmp_path) == [{"NAME": "Аня"}, {"NAME": "Богдан"}]
    f = tmp_path / "list.csv"
    f.write_text("NAME,YEAR\nАня,2026\nОля,2027\n", encoding="utf-8")
    assert names.read_list("list.csv", None, tmp_path) == [{"NAME": "Аня", "YEAR": "2026"},
                                                          {"NAME": "Оля", "YEAR": "2027"}]


@pytest.mark.parametrize("content, words", [("# only a comment\n\n", "no values"), ("NAME,NAME\na,b\n", "once")])
def test_read_list_refuses_empty_and_bad_header(tmp_path, content, words):
    f = tmp_path / ("x.csv" if "," in content else "x.txt")
    f.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=words):
        names.read_list(str(f), "NAME", tmp_path)


def test_read_list_needs_a_parameter_for_plain_values(tmp_path):
    with pytest.raises(ValueError, match="--param"):
        names.read_list("Аня", None, tmp_path)


def test_glyphs_and_object_names():
    assert names.missing_glyphs("Їжак Ґаля") == []
    assert names.missing_glyphs("Аня 漢") == ["漢"]
    assert names.object_names([{"N": "Аня"}, {"N": "Оля"}, {"N": "Аня"}]) == ["Аня", "Оля", "Аня#2"]


def test_names_builds_one_3mf_and_manifest(tmp_path, capsys):
    folder = _model(tmp_path)
    (tmp_path / "list.txt").write_text("Аня\nБогдан\nАня\n2026\n", encoding="utf-8")
    assert main(["names", str(folder), str(tmp_path / "list.txt")]) == 0
    out = capsys.readouterr().out
    assert "4 copies" in out and "Богдан: ok" in out
    objects, _, _ = _objects(folder)
    assert objects == ["Аня", "Богдан", "Аня#2", "2026"]
    manifest = json.loads((folder / "out" / "tag-names.print.json").read_text(encoding="utf-8"))
    assert manifest["kind"] == "kit" and manifest["name"] == "tag-names"
    assert sum(len(p["objects"]) for p in manifest["plates"]) == 4
    assert "filaments" not in manifest
    assert (folder / "out" / "tag-names.png").is_file()


def test_names_in_colours_give_each_copy_its_colour_parts(tmp_path):
    folder = _model(tmp_path, COLOUR_TAG)
    assert main(["names", str(folder), "Аня,Оля", "--param", "NAME_TEXT"]) == 0
    objects, model, config = _objects(folder)
    assert objects == ["Аня", "Оля"]
    assert len(re.findall(r"<components>", model)) == 2
    assert config.count('key="extruder" value="2"') == 2
    manifest = json.loads((folder / "out" / "tag-names.print.json").read_text(encoding="utf-8"))
    assert [f["index"] for f in manifest["filaments"]] == [1, 2]
    assert manifest["plates"][0]["filaments"] == [1, 2]


def test_names_csv_sets_several_parameters(tmp_path, capsys):
    folder = _model(tmp_path)
    (tmp_path / "list.csv").write_text("NAME_TEXT,YEAR\nАня,2026\nОля,2027\n", encoding="utf-8")
    assert main(["names", str(folder), str(tmp_path / "list.csv")]) == 0
    objects, _, _ = _objects(folder)
    assert objects == ["Аня 2026", "Оля 2027"]


def test_a_too_long_name_fails_and_writes_no_manifest(tmp_path, capsys):
    folder = _model(tmp_path)
    assert main(["names", str(folder), "Аня,Олександра-Марія"]) == 1
    out = capsys.readouterr().out
    assert "Олександра-Марія: FAIL" in out and "at most 8 letters" in out
    assert not (folder / "out" / "tag-names.print.json").exists()


@pytest.mark.parametrize("args, words", [
    (["Аня 漢"], "no 漢"),
    (["Аня", "--param", "COLOUR"], "no parameter 'COLOUR'"),
    (["# nothing"], "no values"),
])
def test_names_refuses_before_building(tmp_path, capsys, args, words):
    folder = _model(tmp_path)
    if args[0] == "# nothing":
        (tmp_path / "empty.txt").write_text("# nothing\n", encoding="utf-8")
        args = [str(tmp_path / "empty.txt")]
    assert main(["names", str(folder), *args]) == 2
    assert words in capsys.readouterr().out


def test_names_manifest_loads_in_bambu_mcp_schema(tmp_path):
    bambu = pytest.importorskip("bambu_mcp.manifest")
    folder = _model(tmp_path, COLOUR_TAG)
    assert main(["names", str(folder), "Аня,Оля"]) == 0
    m = bambu.load_manifest(folder / "out" / "tag-names.print.json")
    assert bambu.is_multi(m)


DERIVED = TAG.replace("MAX_CHARS = 8\n", "MAX_CHARS = 8\nPLATE_W = 10 + 8 * len(NAME_TEXT)\n").replace(
    "Box(60, 20, 3, align=low)", "Box(PLATE_W, 20, 3, align=low)").replace("Pos(30, 10, 3)", "Pos(PLATE_W / 2, 10, 3)")


def test_set_value_holds_for_every_copy_even_when_derived(tmp_path):
    folder = _model(tmp_path, DERIVED)
    assert main(["names", str(folder), "Аня,Богдана", "--set", "PLATE_W=80"]) == 0
    manifest = json.loads((folder / "out" / "tag-names.print.json").read_text(encoding="utf-8"))
    widths = sorted(round(max(o["bbox_mm"][:2])) for p in manifest["plates"] for o in p["objects"])
    assert widths == [80, 80]


def test_object_names_never_collide():
    assert names.object_names([{"N": "Аня"}, {"N": "Аня"}, {"N": "Аня#2"}]) == ["Аня", "Аня#3", "Аня#2"]


def test_excel_csv_with_semicolons_and_a_non_utf8_file(tmp_path):
    f = tmp_path / "excel.csv"
    f.write_text("NAME;YEAR\nАня;2026\n", encoding="utf-8")
    assert names.read_list(str(f), None, tmp_path) == [{"NAME": "Аня", "YEAR": "2026"}]
    f.write_bytes("NAME\nАня\n".encode("cp1251"))
    with pytest.raises(ValueError, match="UTF-8"):
        names.read_list(str(f), None, tmp_path)


def test_a_model_error_on_one_copy_fails_that_copy_only(tmp_path, capsys):
    folder = _model(tmp_path, TAG.replace("    _validate(p)\n", "    _validate(p)\n    40 / len(NAME_TEXT.strip('-'))\n"))
    assert main(["names", str(folder), "Аня,---"]) == 1
    out = capsys.readouterr().out
    assert "Аня: ok" in out and "---: FAIL" in out
