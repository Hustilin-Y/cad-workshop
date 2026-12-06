"""The role map sidecar (`out/<name>.roles.json`): written beside the print-ready 3MF, triangle for triangle."""

import hashlib
import json

import numpy
import pytest
from build123d import Box, Pos

import cad
from cadlib import fasteners, roles
from cadlib.config import load_profile
from cadlib.facemesh import reorder, tessellate
from cadlib.meshio import load_mesh
from cadlib.rolemap import in_role_order, write_role_map, zones

P = load_profile()
HOLE_D = fasteners.clearance_d("M3", P)
NO_RULES = "RULES_OFF = {'bed_chamfer', 'teardrop'}\n"   # the geometry rules (cadlib.rules) move the areas checked

HOLE_PART = (
    "from build123d import Box, Pos\n"
    "from cadlib import fasteners\n"
    "NAME = 'part'\n"
    "{extra}"
    "def build(p):\n"
    "    return Pos(0, 0, 5) * Box(30, 20, 10) - Pos(0, 0, 10) * fasteners.clearance_hole('M3', 10, p)\n"
)
PIECES = (
    "from build123d import Align, Box\n"
    "NAME = 'part'\n"
    "def build(p):\n"
    "    low = (Align.MIN, Align.MIN, Align.MIN)\n"
    "    return [('a', Box(20, 20, 5, align=low), 1), ('b', Box(30, 10, 5, align=low), 1)]\n"
)
MESH_PART = (
    "import trimesh\n"
    "NAME = 'part'\n"
    "def build(p):\n"
    "    mesh = trimesh.creation.box((20, 20, 10))\n"
    "    mesh.apply_translation((0, 0, 5))\n"
    "    return mesh\n"
)


def _folder(tmp_path, text: str):
    folder = tmp_path / "part"
    folder.mkdir()
    (folder / "model.py").write_text(text, encoding="utf-8")
    return folder


def _roles(folder) -> dict:
    return json.loads((folder / "out" / "part.roles.json").read_text("utf-8"))


def _ranges_cover(rmap: dict) -> None:
    covered = sorted((f["start"], f["end"]) for f in rmap["faces"])
    assert covered[0][0] == 0 and covered[-1][1] == rmap["triangles"]
    assert all(a[1] == b[0] for a, b in zip(covered, covered[1:]))


def test_print_ready_part_writes_matching_role_map(tmp_path, capsys):
    folder = _folder(tmp_path, HOLE_PART.format(extra=f"PRINT_DOWN = (0, 0, -1)\n{NO_RULES}"))
    assert cad.main(["build", str(folder), "--print-ready"]) == 0
    out = folder / "out"
    rmap = _roles(folder)
    manifest = json.loads((out / "part.print.json").read_text("utf-8"))
    assert manifest["roles"] == "part.roles.json" and manifest["schema"] == 1
    assert rmap["schema"] == 1 and rmap["file"] == "part.3mf"
    assert rmap["file_sha256"] == manifest["file_sha256"]
    assert rmap["file_sha256"] == hashlib.sha256((out / "part.3mf").read_bytes()).hexdigest()
    mesh = load_mesh(out / "part.3mf")
    assert rmap["triangles"] == len(mesh.faces)
    _ranges_cover(rmap)
    assert "mating" in rmap["areas_mm2"] and "bed" in rmap["areas_mm2"]
    assert rmap["areas_mm2"]["bed"] == pytest.approx(30 * 20 - numpy.pi * (HOLE_D / 2) ** 2, rel=0.01)
    order = [roles.ROLES.index(f["role"]) for f in sorted(rmap["faces"], key=lambda f: f["start"])]
    assert order == sorted(order)                                   # the 3MF lists its triangles role by role
    (zone,) = [z for z in rmap["zones"] if z["role"] == "mating"]
    assert zone["fit"] == "free"
    raw = (out / "part.roles.json").read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    text = capsys.readouterr().out
    assert "[INFO] Roles: bed" in text and "part.roles.json" in text


def test_turned_part_role_map_matches_turned_3mf(tmp_path):
    folder = _folder(tmp_path, HOLE_PART.format(extra=f"PRINT_DOWN = (1, 0, 0)\n{NO_RULES}"))
    assert cad.main(["build", str(folder), "--print-ready"]) == 0
    rmap = _roles(folder)
    mesh = load_mesh(folder / "out/part.3mf")
    (bed,) = [f for f in rmap["faces"] if f["role"] == "bed"]
    assert bed["area_mm2"] == pytest.approx(20 * 10, rel=0.01)       # the +X side, 20 x 10, lies on the bed
    assert numpy.allclose(mesh.triangles[bed["start"]:bed["end"], :, 2], 0, atol=0.01)
    (zone,) = rmap["zones"]
    lo, hi = numpy.array(zone["bbox_mm"])
    assert hi[2] - lo[2] == pytest.approx(HOLE_D + 2 * P.zone_margin_mm, abs=0.05)   # the hole's axis lies along X now


def test_plain_build_removes_a_stale_role_map(tmp_path):
    folder = _folder(tmp_path, HOLE_PART.format(extra=""))
    assert cad.main(["build", str(folder), "--print-ready"]) == 0
    assert (folder / "out" / "part.roles.json").exists()
    assert cad.main(["build", str(folder)]) == 0
    assert not (folder / "out" / "part.roles.json").exists()


def test_failed_build_leaves_no_role_map(tmp_path):
    folder = _folder(tmp_path, HOLE_PART.format(extra="").replace("Box(30,", "Box(300,"))   # wider than the bed
    assert cad.main(["build", str(folder), "--print-ready"]) == 1
    assert not (folder / "out" / "part.roles.json").exists()


def test_kit_has_no_role_map(tmp_path, capsys):
    folder = _folder(tmp_path, PIECES)
    assert cad.main(["build", str(folder), "--print-ready"]) == 0
    assert not list((folder / "out").glob("*.roles.json"))
    assert "roles" not in json.loads(next((folder / "out").glob("*.print.json")).read_text("utf-8"))
    assert "no role map" in capsys.readouterr().out


def test_mesh_part_gets_a_role_map_by_regions(tmp_path):
    folder = _folder(tmp_path, MESH_PART)
    assert cad.main(["build", str(folder), "--print-ready"]) == 0
    rmap = _roles(folder)
    assert len(rmap["faces"]) == 6
    assert rmap["areas_mm2"] == pytest.approx({"bed": 400.0, "cosmetic": 400.0 + 4 * 200.0})
    _ranges_cover(rmap)


def test_mesh_over_the_cap_has_no_role_map(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(roles, "ROLE_MAX_TRIANGLES", 10)
    folder = _folder(tmp_path, MESH_PART)
    assert cad.main(["build", str(folder), "--print-ready"]) == 0
    assert not (folder / "out/part.roles.json").exists()
    assert "roles" not in json.loads((folder / "out" / "part.print.json").read_text("utf-8"))
    assert "over the cap" in capsys.readouterr().out


def test_brep_over_the_cap_has_no_role_map(tmp_path, monkeypatch):
    monkeypatch.setattr(roles, "ROLE_MAX_TRIANGLES", 10)
    folder = _folder(tmp_path, HOLE_PART.format(extra="PRINT_DOWN = (1, 0, 0)\n"))
    assert cad.main(["build", str(folder), "--print-ready"]) == 0
    assert not (folder / "out/part.roles.json").exists()
    mesh = load_mesh(folder / "out/part.3mf")
    assert mesh.extents == pytest.approx([10, 20, 30], abs=0.01)    # still turned as printed


def _plate_with_hole(x: float):
    """A 40 x 20 x 4 plate with a clearance hole at `x`, its top face marked mating (slide)."""
    plate = Pos(0, 0, 2) * Box(40, 20, 4) - Pos(x, 0, 4) * fasteners.clearance_hole("M3", 4, P)
    roles.mark(plate.faces().sort_by().last, "mating", "slide")
    fm = tessellate(plate)
    rm = roles.classify(plate, fm, roles.drain(), down=(0, 0, -1))
    return in_role_order(fm, rm), rm


def _hole_zone(x: float) -> dict:
    fm, rm = _plate_with_hole(x)
    (zone,) = [z for z in zones(fm, rm, P.zone_margin_mm) if z["fit"] == "free"]
    return zone


def test_zone_touching_a_cosmetic_face_is_flagged():
    # a hole close to an outer wall: the grown box reaches the cosmetic side face
    assert _hole_zone(20 - 3)["touches_cosmetic"] is True


def test_zone_away_from_cosmetic_faces_is_not_flagged():
    # the hole's box spans the bed and the mating top face only
    zone = _hole_zone(0)
    assert zone["touches_cosmetic"] is False
    lo, hi = numpy.array(zone["bbox_mm"])
    assert hi - lo == pytest.approx([HOLE_D + 2 * P.zone_margin_mm] * 2 + [4 + 2 * P.zone_margin_mm], abs=0.05)


def test_write_role_map_refuses_split_faces(tmp_path):
    fm, rm = _plate_with_hole(0)
    order = numpy.arange(len(fm.face))
    order[[0, -1]] = order[[-1, 0]]                                  # the first and the last face swap a triangle
    with pytest.raises(ValueError, match="contiguous"):
        write_role_map(tmp_path / "x.roles.json", reorder(fm, order), rm, "x.3mf", "0" * 64, [])


def test_mesh_over_the_region_cap_has_no_role_map(tmp_path, monkeypatch, capsys):
    """The faces (a mesh part's regions) are capped as well as the triangles: the classifier's time
    and the sidecar grow with them (ruling P35)."""
    monkeypatch.setattr(roles, "ROLE_MAX_FACES", 5)
    folder = _folder(tmp_path, MESH_PART)
    assert cad.main(["build", str(folder), "--print-ready"]) == 0
    assert not (folder / "out/part.roles.json").exists()
    assert "roles" not in json.loads((folder / "out" / "part.print.json").read_text("utf-8"))
    assert "no role map: 6 regions, over the cap of 5" in capsys.readouterr().out


def test_brep_over_the_face_cap_has_no_role_map(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(roles, "ROLE_MAX_FACES", 5)
    folder = _folder(tmp_path, HOLE_PART.format(extra=NO_RULES))
    assert cad.main(["build", str(folder), "--print-ready"]) == 0
    assert not (folder / "out/part.roles.json").exists()
    assert "no role map: 7 faces, over the cap of 5" in capsys.readouterr().out


# --- every single-part build reports its roles (ruling P36) -------------------------------------------

SEAM_MISSED = (
    "from build123d import Box, Pos\n"
    "from cadlib import fasteners, roles\n"
    "NAME = 'part'\n"
    "def build(p):\n"
    "    roles.mark(Pos(100, 0, 0) * Box(1, 1, 1), 'seam')   # nowhere near the part\n"
    "    return Pos(0, 0, 5) * Box(30, 20, 10) - Pos(0, 0, 10) * fasteners.clearance_hole('M3', 10, p)\n"
)


def test_plain_build_reports_roles_and_notes(tmp_path, capsys):
    folder = _folder(tmp_path, SEAM_MISSED)
    assert cad.main(["build", str(folder)]) == 0
    text = capsys.readouterr().out
    assert "[INFO] Roles: bed" in text and "mating" in text
    assert "[INFO] Roles: seam mark from model matched no face" in text
    assert not (folder / "out" / "part.roles.json").exists()       # the sidecar stays --print-ready only


def test_plain_build_finds_hidden_faces(tmp_path, capsys):
    folder = _folder(tmp_path, (
        "from build123d import Box, Pos\n"
        "NAME = 'part'\n"
        "EXPECTED_BODIES = 1\n"
        "def build(p):\n"
        "    return Pos(0, 0, 10) * Box(20, 20, 20) - Pos(0, 0, 10) * Box(6, 6, 6)   # a sealed pocket\n"))
    assert cad.main(["build", str(folder)]) == 0
    assert "hidden 216 mm²" in capsys.readouterr().out


def test_plain_build_of_a_mesh_part_reports_roles(tmp_path, capsys, monkeypatch):
    folder = _folder(tmp_path, MESH_PART)
    assert cad.main(["build", str(folder)]) == 0
    assert "[INFO] Roles: bed 400 mm² (25 %), cosmetic 1200 mm² (75 %)" in capsys.readouterr().out
    monkeypatch.setattr(roles, "ROLE_MAX_FACES", 5)
    assert cad.main(["build", str(folder)]) == 0
    assert "[INFO] Roles: no face roles: 6 regions, over the cap of 5" in capsys.readouterr().out


def test_step_only_part_skips_the_roles_line(tmp_path, capsys):
    folder = _folder(tmp_path, HOLE_PART.format(extra="FORMATS = ('step',)\n"))
    assert cad.main(["build", str(folder)]) == 0
    out = capsys.readouterr()
    assert "Traceback" not in out.out + out.err
    assert "[INFO] Roles: no face roles: no face mesh (FORMATS has no stl or 3mf)" in out.out


def test_pieces_get_no_roles_line(tmp_path, capsys):
    folder = _folder(tmp_path, PIECES)
    assert cad.main(["build", str(folder)]) == 0
    assert "Roles:" not in capsys.readouterr().out
