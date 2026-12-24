"""Found in the review of 2026-12-24: foreign 3MF volumes, damaged files, files of a failed build,
manifests left behind, the probe of a part with COPIES, heat for every colour, brims in rows."""

import importlib
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import trimesh

import cad
from cad import main
from cadlib import mesh as m
from cadlib import meshio
from cadlib.export import _3MF_CONTENT_TYPES, _3MF_RELS
from cadlib.meshio import load_mesh

NS = 'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"'


def _body(mesh) -> str:
    v = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in mesh.vertices)
    t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in mesh.faces)
    return f"<mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh>"


BLOCK = _body(trimesh.creation.box((10, 10, 10)))
SMALL = _body(trimesh.creation.box((4, 4, 20)))


def _3mf(path: Path, resources: str, items: str, config: str = "", files: dict | None = None) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _3MF_CONTENT_TYPES)
        z.writestr("_rels/.rels", _3MF_RELS)
        z.writestr("3D/3dmodel.model", f'<model unit="millimeter" {NS}><resources>{resources}</resources>'
                                       f"<build>{items}</build></model>")
        if config:
            z.writestr("Metadata/model_settings.config", f"<config>{config}</config>")
        for name, data in (files or {}).items():
            z.writestr(name, data)
    return path


def _with_part(path: Path, subtype: str) -> Path:
    return _3mf(path, f'<object id="1" type="model">{BLOCK}</object><object id="2" type="model">{SMALL}</object>'
                      '<object id="3" type="model"><components><component objectid="1"/>'
                      '<component objectid="2" transform="1 0 0 0 1 0 0 0 1 2 0 0"/></components></object>',
                '<item objectid="3"/>',
                f'<object id="3"><part id="1" subtype="normal_part"/><part id="2" subtype="{subtype}">'
                '<metadata key="name" value="Hole &amp; more"/></part></object>')


# --- 3MF volumes that are not the part ----------------------------------------------------------


@pytest.mark.parametrize("subtype,said", [("modifier_part", "a modifier"), ("negative_part", "a negative part"),
                                          ("support_blocker", "a support blocker"),
                                          ("support_enforcer", "a support enforcer")])
def test_a_3mf_volume_that_is_not_the_part_is_left_out(tmp_path, subtype, said):
    mesh = load_mesh(_with_part(tmp_path / "x.3mf", subtype))
    assert mesh.volume == pytest.approx(1000) and np.allclose(mesh.extents, 10)
    (note,) = mesh.metadata[meshio.SKIPPED]
    assert said in note and "Hole & more" in note
    assert note in m.load_source(tmp_path / "x.3mf").notes


def test_normal_parts_of_a_3mf_all_stay(tmp_path):
    mesh = load_mesh(_with_part(tmp_path / "x.3mf", "normal_part"))
    assert mesh.volume == pytest.approx(1000 + 320) and meshio.SKIPPED not in mesh.metadata


@pytest.mark.parametrize("kind,printable", [("support", "1"), ("solidsupport", "1"), ("other", "1"), ("model", "0")])
def test_a_3mf_object_that_does_not_print_is_left_out(tmp_path, kind, printable):
    path = _3mf(tmp_path / "x.3mf", f'<object id="1" type="model">{BLOCK}</object><object id="2" type="{kind}">{SMALL}</object>',
                f'<item objectid="1"/><item objectid="2" printable="{printable}"/>')
    mesh = load_mesh(path)
    assert mesh.volume == pytest.approx(1000) and len(mesh.metadata[meshio.SKIPPED]) == 1


def test_a_modifier_in_a_file_of_its_own_is_left_out(tmp_path):
    """The production extension, as Bambu Studio writes it: each object's meshes in 3D/Objects/."""
    p = 'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"'
    path = _3mf(tmp_path / "x.3mf",
                f'<object id="3" type="model"><components {p}><component p:path="/3D/Objects/o.model" objectid="1"/>'
                '<component p:path="/3D/Objects/o.model" objectid="2"/></components></object>', '<item objectid="3"/>',
                files={"3D/Objects/o.model": f'<model unit="millimeter" {NS}><resources><object id="1" type="model">'
                       f'{BLOCK}</object><object id="2" type="other">{SMALL}</object></resources><build/></model>'})
    mesh = load_mesh(path)
    assert np.allclose(mesh.extents, 10) and len(mesh.metadata[meshio.SKIPPED]) == 1


def test_two_parts_in_one_file_of_their_own_are_each_read_once(tmp_path):
    p = 'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"'
    path = _3mf(tmp_path / "x.3mf",
                f'<object id="3" type="model"><components {p}><component p:path="/3D/Objects/o.model" objectid="1"/>'
                '<component p:path="/3D/Objects/o.model" objectid="2" transform="1 0 0 0 1 0 0 0 1 30 0 0"/>'
                '</components></object>', '<item objectid="3" transform="1 0 0 0 1 0 0 0 1 100 0 0"></item>',
                files={"3D/Objects/o.model": f'<model unit="millimeter" {NS}><resources><object id="1" type="model">'
                       f'{BLOCK}</object><object id="2" type="model">{SMALL}</object></resources><build/></model>'})
    mesh = load_mesh(path)
    assert mesh.volume == pytest.approx(1320) and meshio.SKIPPED not in mesh.metadata
    assert np.allclose(mesh.bounds[:, 0], (95, 132))


def test_a_3mf_with_nothing_that_prints_is_refused(tmp_path):
    path = _3mf(tmp_path / "x.3mf", f'<object id="1" type="model">{BLOCK}</object>', '<item objectid="1" printable="0"/>')
    with pytest.raises(ValueError, match="nothing that prints"):
        load_mesh(path)


def test_prusaslicer_volumes_are_told_about(tmp_path):
    path = _3mf(tmp_path / "x.3mf", f'<object id="1" type="model">{BLOCK}</object>', '<item objectid="1"/>',
                files={"Metadata/Slic3r_PE_model.config": '<config><metadata key="volume_type" value="NegativeVolume"/></config>'})
    assert "NegativeVolume" in load_mesh(path).metadata[meshio.SKIPPED][0]


def test_inspect_and_check_name_what_was_left_out(tmp_path, capsys):
    path = _with_part(tmp_path / "x.3mf", "negative_part")
    assert main(["inspect", str(path)]) == 0
    assert "Not the part" in capsys.readouterr().out
    assert main(["check", str(path)]) == 0
    assert "[WARN] Not the part: left out Hole & more" in capsys.readouterr().out


# --- damaged and huge files ---------------------------------------------------------------------


@pytest.mark.parametrize("name", ["bad.3mf", "bad.stl", "bad.step", "bad.obj"])
def test_a_damaged_file_is_a_message_and_leaves_no_folder(tmp_path, monkeypatch, capsys, name):
    monkeypatch.setattr(cad, "ROOT", tmp_path)
    bad = tmp_path / name
    bad.write_bytes(b"not a model")
    assert main(["check", str(bad)]) == 2
    assert "Error: could not read" in capsys.readouterr().out
    assert main(["new", "remix", "dl", str(bad)]) == 2
    assert not (tmp_path / "remix" / "dl").exists()


def test_a_3mf_that_unpacks_too_large_is_refused_before_reading(tmp_path, monkeypatch):
    path = _3mf(tmp_path / "x.3mf", f'<object id="1" type="model">{BLOCK}</object>', '<item objectid="1"/>',
                files={"junk.bin": b"\0" * 200_000})
    assert load_mesh(path).volume == pytest.approx(1000)
    monkeypatch.setattr(meshio, "MAX_UNPACKED_BYTES", 100_000)
    monkeypatch.setattr(meshio.trimesh, "load", lambda *a, **k: pytest.fail("read anyway"))
    with pytest.raises(ValueError, match="unpacks to"):
        load_mesh(path)


def test_repair_ends_on_vertices_a_hair_apart():
    """A flip between near-equal vertices made another zero-area triangle and went back and forth for ever."""
    ball = trimesh.creation.icosphere(subdivisions=1, radius=10)
    faces, verts = [list(f) for f in ball.faces], [np.array(v) for v in ball.vertices]
    rng = np.random.default_rng(1)
    for step in (1e-8, 3e-8, 1e-8, 1 - 3e-9, 1e-8, 2e-8):
        i, k = int(rng.integers(len(faces))), int(rng.integers(3))
        a, c = faces[i][k], faces[i][(k + 1) % 3]
        (o,) = [j for j, f in enumerate(faces) if j != i and a in f and c in f]
        (x,) = [v for v in faces[o] if v not in (a, c)]
        verts.append(verts[a] + (verts[c] - verts[a]) * step)
        q = len(verts) - 1
        faces[o] = [c, q, x]
        faces += [[q, a, x], [a, q, c]]
    source = trimesh.Trimesh(np.array(verts), np.array(faces), process=False)
    assert source.is_watertight
    assert m.repair(source).mesh.is_watertight


# --- builds -------------------------------------------------------------------------------------


def _model(folder: Path, body: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "model.py").write_text(body, encoding="utf-8")
    return folder


HOT = "from build123d import Box\nNAME = 'hot'\nENVIRONMENT = '{env}'\ndef build(p):\n    return Box(20, 20, 20)\n"


def test_a_failed_build_leaves_no_file_under_the_parts_name(tmp_path, capsys):
    folder = _model(tmp_path / "hot", HOT.format(env="car-dash"))
    out = folder / "out"
    assert main(["build", str(folder), "--print-ready"]) == 1
    assert {f.name for f in out.iterdir()} >= {"hot.failed.3mf", "hot.failed.stl", "hot.failed.step"}
    assert not [f for f in ("hot.3mf", "hot.stl", "hot.step", "hot.print.json") if (out / f).exists()]
    assert "not for printing" in capsys.readouterr().out
    _model(folder, HOT.format(env="room"))
    assert main(["build", str(folder), "--print-ready"]) == 0
    assert (out / "hot.3mf").exists() and (out / "hot.print.json").exists() and not list(out.glob("*.failed.*"))


def test_a_kit_with_a_failed_part_leaves_no_file_under_its_name(tmp_path):
    _model(tmp_path / "hot", HOT.format(env="car-dash"))
    (tmp_path / "kit").mkdir()
    (tmp_path / "kit" / "kit.py").write_text("KITS = {'set': [[('../hot', 1)]]}\n", encoding="utf-8")
    assert main(["kit", str(tmp_path / "kit")]) == 1
    assert {f.name for f in (tmp_path / "kit" / "out").glob("*.3mf")} == {"set.failed.3mf"}


def test_a_model_that_no_longer_loads_leaves_no_manifest(tmp_path, capsys):
    folder = _model(tmp_path / "hot", HOT.format(env="room"))
    manifest = folder / "out" / "hot.print.json"
    assert main(["build", str(folder), "--print-ready"]) == 0 and manifest.exists()
    assert main(["build", str(folder), "--print-ready", "--set", "NOPE=1"]) == 2 and not manifest.exists()
    assert main(["build", str(folder), "--print-ready"]) == 0 and manifest.exists()
    _model(folder, "NAME = 'hot'\ndef build(p:\n")
    capsys.readouterr()
    assert main(["build", str(folder), "--print-ready"]) == 2
    assert "model.py, line 2" in capsys.readouterr().out
    assert not manifest.exists()


@pytest.mark.parametrize("n", [2, 9])
def test_probe_of_a_part_with_copies_cuts_one_copy(tmp_path, n):
    folder = _model(tmp_path / "plate", (
        "from build123d import Box, Pos\nfrom cadlib import fasteners as f\nNAME = 'plate'\n"
        f"COPIES = {n}\ndef build(p):\n"
        "    return Pos(0, 0, 5) * Box(60, 20, 10) - Pos(15, 0, 10) * f.clearance_hole('M4', 10, p)\n"))
    assert main(["probe", str(folder)]) == 0
    probe = json.loads((folder / "out" / "plate-probe.print.json").read_text(encoding="utf-8"))
    (obj,) = probe["plates"][0]["objects"]
    assert max(obj["bbox_mm"][:2]) < 20 and obj["volume_mm3"] < 60 * 20 * 10 / 3
    assert json.loads((folder / "out" / "plate.print.json").read_text(encoding="utf-8"))["copies"] == n


def test_heat_is_checked_for_every_colours_plastic(tmp_path, capsys):
    folder = _model(tmp_path / "sign", (
        "from build123d import Box, Pos\nENVIRONMENT = 'car-dash'\nCOLOURS = {'base': '#FFFFFF', "
        "'text': {'color': '#000000', 'material': 'PLA'}}\ndef build(p):\n"
        "    return {'base': Pos(0, 0, 2) * Box(40, 40, 4), 'text': Pos(0, 0, 5) * Box(20, 20, 2)}\n"))
    assert main(["build", str(folder), "--print-ready", "--material", "ASA"]) == 1
    out = capsys.readouterr().out
    assert "[OK  ] Environment: car-dash (90 °C): ASA" in out and "[FAIL] Environment: car-dash (90 °C): PLA" in out
    assert not (folder / "out" / "sign.print.json").exists()


def test_parts_with_brims_keep_them_apart_on_a_plate_of_rows(tmp_path):
    _model(tmp_path / "bar", "from build123d import Box\nPRINT_HINTS = {'brim': 'outer'}\n"
                             "def build(p):\n    return Box(200, 40, 10)\n")
    (tmp_path / "kit").mkdir()
    (tmp_path / "kit" / "kit.py").write_text("KITS = {'set': [[('../bar', 3)]]}\n", encoding="utf-8")
    assert main(["kit", str(tmp_path / "kit")]) == 0
    boxes = [g.bounds for g in trimesh.load(tmp_path / "kit" / "out" / "set.3mf").dump()]
    gaps = [max(max(a[0][i] - b[1][i], b[0][i] - a[1][i]) for i in (0, 1))
            for k, a in enumerate(boxes) for b in boxes[:k]]
    assert min(gaps) >= 14 - 0.01


def test_cantilever_for_load_reads_the_given_printer_toml(tmp_path, monkeypatch):
    from cadlib.config import PRINTER_TOML, load_profile

    c = importlib.import_module("cadlib.style.archetypes.cantilever")

    other = tmp_path / "printer.toml"
    other.write_text(PRINTER_TOML.read_text(encoding="utf-8"), encoding="utf-8")
    seen = set()
    for name in ("safety_target", "plastic"):
        import cadlib.loads as loads
        real = getattr(loads, name)
        spy = (lambda *a, real=real, at=(0 if name == "safety_target" else 1): (
            seen.add(a[at] if len(a) > at else PRINTER_TOML), real(*a))[1])
        monkeypatch.setattr(loads, name, spy)
        if hasattr(c, name):
            monkeypatch.setattr(c, name, spy)
    c.cantilever_for_load("hitech", c.CantileverSpec(reach=100, height=80, depth=20, root_t=10, plate_t=5, load_n=30), load_profile(), printer=other)
    assert seen == {other}
