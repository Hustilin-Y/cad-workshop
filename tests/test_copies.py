"""COPIES = N: one part laid out N times on one plate, each copy its own 3MF object (cadlib.copies)."""

import hashlib
import json
import math
import re
import zipfile

import numpy
import pytest
import trimesh

from cad import main
from cadlib import copies
from cadlib.config import load_profile

P = load_profile()
BED = (256.0, 256.0)

BOX = (
    "from build123d import Box, Pos\n"
    "NAME = 'tiny'\n"
    "WIDTH = 30.0\n"
    "{extra}"
    "def build(p):\n"
    "    return Pos(0, 0, 5) * Box(WIDTH, 20, 10)\n"
)
HOLE = (
    "from build123d import Box, Pos\n"
    "from cadlib import fasteners\n"
    "NAME = 'tiny'\n"
    "{extra}"
    "def build(p):\n"
    "    return Pos(0, 0, 5) * Box(30, 20, 10) - Pos(0, 0, 10) * fasteners.clearance_hole('M3', 10, p)\n"
)
DISC = (
    "from build123d import Cylinder, Pos\n"
    "NAME = 'disc'\n"
    "{extra}"
    "def build(p):\n"
    "    return Pos(0, 0, 2.5) * Cylinder(25, 5)\n"
)


def _part(tmp_path, text: str, extra: str = "", name: str = "tiny"):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "model.py").write_text(text.format(extra=extra), encoding="utf-8")
    return folder


def _manifest(folder, name: str = "tiny") -> dict:
    return json.loads((folder / "out" / f"{name}.print.json").read_text(encoding="utf-8"))


def _objects(path) -> tuple[list[tuple[str, str]], list[list[str]], dict]:
    """(object ids and names, object ids per plate, item moves by object id) of a 3MF."""
    with zipfile.ZipFile(path) as z:
        model = z.read("3D/3dmodel.model").decode()
        config = z.read("Metadata/model_settings.config").decode()
    names = re.findall(r'<object id="(\d+)" name="([^"]+)"', model)
    plates = [re.findall(r'key="object_id" value="(\d+)"', p) for p in re.findall(r"<plate>(.*?)</plate>", config, re.S)]
    moves = {oid: (float(x), float(y)) for oid, x, y in
             re.findall(r'<item objectid="(\d+)" transform="1 0 0 0 1 0 0 0 1 ([-\d.]+) ([-\d.]+) 0"', model)}
    return names, plates, moves


def _object_meshes(path) -> list[trimesh.Trimesh]:
    """Each mesh object of a 3MF in file order, its triangles as written (nothing merged)."""
    with zipfile.ZipFile(path) as z:
        model = z.read("3D/3dmodel.model").decode()
    out = []
    for body in re.findall(r"<mesh>(.*?)</mesh>", model, re.S):
        v = numpy.array(re.findall(r'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"/>', body), float)
        f = numpy.array(re.findall(r'<triangle v1="(\d+)" v2="(\d+)" v3="(\d+)"/>', body), int)
        out.append(trimesh.Trimesh(v, f, process=False))
    return out


# --- the declaration -------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [None, 1])
def test_no_copies_is_one(value):
    assert copies.count(value) == 1


@pytest.mark.parametrize("value", [0, 51, 2.5, True, "3", -1])
def test_copies_outside_2_to_50_are_refused(value):
    with pytest.raises(ValueError, match="COPIES"):
        copies.count(value)


def test_default_gap_is_the_part_gap_or_two_walls():
    assert copies.gap_mm(None, P) is None                # the plate rule chooses it (copies.place, test_plate.py)
    assert copies.gap_mm(6, P) == 6.0
    with pytest.raises(ValueError, match="COPIES_GAP"):
        copies.gap_mm(P.min_wall_mm, P)                  # the nozzle would weld neighbours


def test_stagger_must_be_true_or_false():
    with pytest.raises(ValueError, match="COPIES_STAGGER"):
        copies.stagger("yes")


# --- the layout ------------------------------------------------------------------------------------

def test_plain_rows_fit_16_discs_of_50_and_say_so():
    with pytest.raises(ValueError, match="16 fit"):
        copies.layout((50.0, 50.0), 25.0, 20, BED, 5, 6.0, stagger=False)
    assert len(copies.layout((50.0, 50.0), 25.0, 16, BED, 5, 6.0, stagger=False)) == 16


def test_staggered_rows_fit_20_discs_of_50_apart_by_the_gap():
    centres = copies.layout((50.0, 50.0), 25.0, 20, BED, 5, 6.0, stagger=True)
    assert len(centres) == 20
    pts = numpy.array(centres)
    gaps = [math.dist(a, b) for i, a in enumerate(pts) for b in pts[i + 1:]]
    assert min(gaps) >= 56 - 1e-6                                    # Ø50 + 6 mm between any two
    assert pts[:, 0].min() - 25 >= 5 - 1e-6 and pts[:, 0].max() + 25 <= 251 + 1e-6
    assert pts[:, 1].min() - 25 >= 5 - 1e-6 and pts[:, 1].max() + 25 <= 251 + 1e-6
    with pytest.raises(ValueError, match="20 fit"):
        copies.layout((50.0, 50.0), 25.0, 21, BED, 5, 6.0, stagger=True)


def test_staggered_square_parts_keep_their_corners_apart():
    # A 40 mm square reaches 28.3 mm from its centre: staggered rows space by that circle, never overlap.
    centres = numpy.array(copies.layout((40.0, 40.0), 20 * math.sqrt(2), 6, BED, 5, 10.0, stagger=True))
    gaps = [math.dist(a, b) for i, a in enumerate(centres) for b in centres[i + 1:]]
    assert min(gaps) >= 40 * math.sqrt(2) + 10 - 1e-6


# --- cad.py build ----------------------------------------------------------------------------------

def test_copies_build_writes_one_object_per_copy_on_one_plate(tmp_path, capsys):
    one = _part(tmp_path, BOX, name="tiny")
    assert main(["build", str(one), "--print-ready"]) == 0
    single = _manifest(one)
    (tmp_path / "x").mkdir()
    many = _part(tmp_path / "x", BOX, "COPIES = 3\n", name="tiny")
    assert main(["build", str(many), "--print-ready"]) == 0
    out = many / "out"
    names, plates, moves = _objects(out / "tiny.3mf")
    assert [n for _, n in names] == ["tiny #1", "tiny #2", "tiny #3"]
    assert plates == [[oid for oid, _ in names]]                      # all on plate 1
    assert len(set(moves.values())) == 3                              # each in its own place on the bed
    for x, y in moves.values():
        assert 5 < x < 251 and 5 < y < 251
    meshes = _object_meshes(out / "tiny.3mf")
    assert len({len(m.faces) for m in meshes}) == 1                   # the same copy each time
    m = _manifest(many)
    assert m["kind"] == "part" and m["copies"] == 3
    (plate,) = m["plates"]
    assert [o["name"] for o in plate["objects"]] == ["tiny #1", "tiny #2", "tiny #3"]
    assert plate["objects"][0]["bbox_mm"] == single["plates"][0]["objects"][0]["bbox_mm"]
    assert m["estimate"]["grams"] == pytest.approx(3 * single["estimate"]["grams"], abs=0.15)
    assert m["file_sha256"] == hashlib.sha256((out / "tiny.3mf").read_bytes()).hexdigest()
    stl = trimesh.load(out / "tiny.stl")
    assert stl.volume == pytest.approx(single["plates"][0]["objects"][0]["volume_mm3"], rel=0.001)   # one copy
    assert "copies" not in single
    assert "3 copies" in capsys.readouterr().out


def test_set_copies_on_a_part_without_them(tmp_path):
    folder = _part(tmp_path, BOX)
    assert main(["build", str(folder), "--print-ready", "--set", "COPIES=2"]) == 0
    assert _manifest(folder)["copies"] == 2
    assert len(_objects(folder / "out" / "tiny.3mf")[0]) == 2


def test_bad_copies_value_is_an_error(tmp_path, capsys):
    folder = _part(tmp_path, BOX, "COPIES = 60\n")
    assert main(["build", str(folder)]) == 2
    assert "COPIES" in capsys.readouterr().out


def test_copies_that_do_not_fit_fail_before_writing_anything(tmp_path, capsys):
    folder = _part(tmp_path, BOX, "COPIES = 50\nWIDTH = 60.0\n")
    assert main(["build", str(folder), "--print-ready"]) == 2
    text = capsys.readouterr().out
    assert "50 copies" in text and re.search(r"\b\d+ fit\b", text)
    assert not (folder / "out").exists() or not any((folder / "out").iterdir())


def test_staggered_discs_build(tmp_path):
    folder = _part(tmp_path, DISC, "COPIES = 20\nCOPIES_GAP = 6\nCOPIES_STAGGER = True\n", name="disc")
    assert main(["build", str(folder), "--print-ready"]) == 0
    names, _, moves = _objects(folder / "out" / "disc.3mf")
    assert len(names) == 20
    pts = list(moves.values())
    assert min(math.dist(a, b) for i, a in enumerate(pts) for b in pts[i + 1:]) >= 56 - 0.01


def test_copies_role_map_describes_one_copy_of_the_multi_object_3mf(tmp_path):
    folder = _part(tmp_path, HOLE, "COPIES = 2\nPRINT_DOWN = (0, 0, -1)\nRULES_OFF = {'bed_chamfer', 'teardrop'}\n")
    assert main(["build", str(folder), "--print-ready"]) == 0
    out = folder / "out"
    rmap = json.loads((out / "tiny.roles.json").read_text("utf-8"))
    m = _manifest(folder)
    assert m["roles"] == "tiny.roles.json"
    assert rmap["file"] == "tiny.3mf" and rmap["file_sha256"] == m["file_sha256"]
    assert rmap["file_sha256"] == hashlib.sha256((out / "tiny.3mf").read_bytes()).hexdigest()
    meshes = _object_meshes(out / "tiny.3mf")
    assert len(meshes) == 2
    for mesh in meshes:
        assert len(mesh.faces) == rmap["triangles"]                    # each copy: the role map's triangle runs
        (bed,) = [f for f in rmap["faces"] if f["role"] == "bed"]
        assert numpy.allclose(mesh.triangles[bed["start"]:bed["end"], :, 2], 0, atol=0.01)
        (zone,) = [z for z in rmap["zones"] if z["role"] == "mating"]
        lo, hi = numpy.array(zone["bbox_mm"])
        centre = (lo + hi) / 2
        mlo, mhi = mesh.bounds
        assert numpy.all(centre >= mlo) and numpy.all(centre <= mhi)   # in the object's own coordinates
        assert centre[:2] == pytest.approx((mlo[:2] + mhi[:2]) / 2, abs=0.01)   # the hole is in the middle


def test_pieces_with_copies_are_refused(tmp_path, capsys):
    folder = _part(tmp_path, (
        "from build123d import Align, Box\n"
        "NAME = 'tiny'\n"
        "COPIES = 2\n"
        "{extra}"
        "def build(p):\n"
        "    return [('a', Box(20, 20, 5, align=(Align.MIN, Align.MIN, Align.MIN)), 1)]\n"))
    assert main(["build", str(folder)]) == 2
    assert "COPIES" in capsys.readouterr().out


COLOUR_PART = '''
from build123d import Align, Box, Pos
NAME = "tag"
COPIES = 2
COLOURS = {"base": "#FFFFFF", "text": "#000000"}
def build(p):
    low = (Align.MIN, Align.MIN, Align.MIN)
    plate = Box(40, 20, 3, align=low)
    mark = Pos(10, 5, 2) * Box(20, 10, 1, align=low)
    return {"base": plate - mark, "text": mark}
'''


def test_colours_with_copies_give_an_object_of_colour_parts_per_copy(tmp_path):
    folder = tmp_path / "tag"
    folder.mkdir()
    (folder / "model.py").write_text(COLOUR_PART, encoding="utf-8")
    assert main(["build", str(folder), "--print-ready"]) == 0
    with zipfile.ZipFile(folder / "out" / "tag.3mf") as z:
        model = z.read("3D/3dmodel.model").decode()
        config = z.read("Metadata/model_settings.config").decode()
    assert len(re.findall(r"<components>", model)) == 2
    assert config.count('key="extruder" value="2"') == 2
    m = _manifest(folder, "tag")
    assert m["copies"] == 2 and [o["name"] for o in m["plates"][0]["objects"]] == ["tag #1", "tag #2"]
    assert m["plates"][0]["filaments"] == [1, 2]


def test_kit_ignores_copies_of_its_parts(tmp_path, capsys):
    folder = _part(tmp_path, BOX, "COPIES = 3\n")
    (folder / "kit.py").write_text("KITS = {'demo': [[('.', 2)]]}\n", encoding="utf-8")
    assert main(["kit", str(folder)]) == 0
    assert "COPIES" in capsys.readouterr().out
    assert len(_objects(folder / "out" / "demo.3mf")[0]) == 2          # the kit's count, not COPIES


# --- a part that lays its copies out itself ----------------------------------------------------------

TWO_BOXES = (
    "from build123d import Box, Compound, Pos\n"
    "NAME = 'tiny'\n"
    "EXPECTED_BODIES = 2\n"
    "SECOND = 30.0\n"
    "{extra}"
    "def build(p):\n"
    "    return Compound([Pos(-30, 0, 5) * Box(30, 20, 10), Pos(30, 0, 5) * Box(SECOND, 20, 10)])\n"
)


def test_identical_bodies_without_copies_warn(tmp_path, capsys):
    folder = _part(tmp_path, TWO_BOXES)
    assert main(["build", str(folder)]) == 0
    assert re.search(r"\[WARN\] .*2 identical bodies.*COPIES", capsys.readouterr().out)


def test_different_bodies_do_not_warn(tmp_path, capsys):
    folder = _part(tmp_path, TWO_BOXES)
    assert main(["build", str(folder), "--set", "SECOND=25.0"]) == 0
    assert "identical bodies" not in capsys.readouterr().out


# --- orders ------------------------------------------------------------------------------------------

def test_order_part_is_one_copy(tmp_path, monkeypatch):
    import cad

    folder = _part(tmp_path, BOX, "COPIES = 4\nHARDWARE = []\n")
    monkeypatch.setattr(cad, "ROOT", tmp_path)
    _, mesh = cad._order_part("tiny", P)
    assert mesh.volume == pytest.approx(30 * 20 * 10, rel=0.01)       # the quote's quantity counts pieces
