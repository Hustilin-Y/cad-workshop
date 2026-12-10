"""The fit probe (order readiness C4): cadlib.probe and `cad.py probe`."""

import json
from pathlib import Path

import numpy as np
import pytest
import trimesh

from cad import main
from cadlib import probe
from cadlib.mesh import subtract


def zone(lo, hi, role="mating", fit="slide"):
    return {"bbox_mm": [list(lo), list(hi)], "role": role, "fit": fit, "touches_cosmetic": False}


def test_boxes_merge_when_they_meet_and_stay_above_the_bed():
    out = probe.boxes([zone((0, 0, -3), (4, 4, 4)), zone((3, 3, 0), (8, 8, 6)), zone((20, 0, 0), (24, 4, 4))])
    assert len(out) == 2
    assert out[0].lo.tolist() == [0, 0, 0] and out[0].hi.tolist() == [8, 8, 6]
    assert len(out[0].zones) == 2 and len(out[1].zones) == 1


def test_boxes_grow_by_the_margin_and_can_merge_then():
    apart = [zone((0, 0, 0), (4, 4, 4)), zone((6, 0, 0), (10, 4, 4))]
    assert len(probe.boxes(apart)) == 2
    grown = probe.boxes(apart, grow_mm=1.5)
    assert len(grown) == 1 and grown[0].lo.tolist() == [-1.5, -1.5, 0]
    with pytest.raises(ValueError):
        probe.boxes(apart, grow_mm=-1)


def test_boxes_label_names_role_and_fit():
    b = probe.boxes([zone((0, 0, 0), (1, 1, 1)), zone((0, 0, 0), (1, 1, 1), role="thread", fit=None)])[0]
    assert b.label() == "mating slide, thread"


def plate_with_hole():
    plate = trimesh.creation.box(extents=(60, 20, 10))
    plate.apply_translation((0, 0, 5))
    hole = trimesh.creation.cylinder(radius=3, height=30, sections=64)
    hole.apply_translation((20, 0, 0))
    return subtract(plate, hole)


def test_pieces_cut_the_part_to_the_box_and_keep_the_hole():
    part = plate_with_hole()
    out = probe.pieces(part, [zone((14, -6, 2), (26, 6, 8))])
    assert len(out) == 1
    piece = out[0]
    assert piece.mesh.bounds[0][2] == pytest.approx(0)               # dropped to the bed
    assert piece.z_from_mm == pytest.approx(2) and piece.z_to_mm == pytest.approx(8)
    assert piece.mesh.extents == pytest.approx((12, 12, 6), abs=1e-6)
    assert piece.mesh.is_watertight
    expected = 12 * 12 * 6 - np.pi * 9 * 6
    assert abs(piece.mesh.volume) == pytest.approx(expected, rel=0.01)
    assert probe.share(out, part) < 0.1


def test_pieces_height_keeps_the_lowest_part_of_the_box():
    out = probe.pieces(plate_with_hole(), [zone((14, -6, 0), (26, 6, 10))], height_mm=4)
    assert out[0].mesh.extents[2] == pytest.approx(4) and out[0].z_to_mm == pytest.approx(4)
    with pytest.raises(ValueError):
        probe.pieces(plate_with_hole(), [zone((14, -6, 0), (26, 6, 10))], height_mm=0)


def test_pieces_skip_a_box_that_misses_the_part():
    assert probe.pieces(plate_with_hole(), [zone((100, 100, 0), (110, 110, 5))]) == []


def _write_model(folder: Path, body: str) -> Path:
    folder.mkdir(parents=True)
    (folder / "model.py").write_text(body, encoding="utf-8")
    return folder


HOLE_MODEL = (
    "from build123d import Box, Pos\n"
    "from cadlib import fasteners as f\n"
    "NAME = 'plate'\n"
    "PRINT_HINTS = {'goal': 'fit', 'goal_reason': 'an M4 screw hole'}\n"
    "def build(p):\n"
    "    body = Pos(0, 0, 5) * Box(60, 20, 10)\n"
    "    return body - Pos(15, 0, 10) * f.clearance_hole('M4', 10, p)\n"
)


def test_cli_probe_writes_a_small_print_ready_probe(tmp_path, capsys):
    folder = _write_model(tmp_path / "plate", HOLE_MODEL)
    assert main(["probe", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "== plate-probe: 1 piece around 1 zone" in out
    assert "mating free" in out
    for f in ("plate-probe.3mf", "plate-probe.png", "plate-probe.print.json", "plate.print.json"):
        assert (folder / "out" / f).stat().st_size > 0
    probe_manifest = json.loads((folder / "out" / "plate-probe.print.json").read_text(encoding="utf-8"))
    part_manifest = json.loads((folder / "out" / "plate.print.json").read_text(encoding="utf-8"))
    assert probe_manifest["name"] == "plate-probe" and probe_manifest["file"] == "plate-probe.3mf"
    assert probe_manifest["hints"] == part_manifest["hints"]          # the part's slicer settings
    assert probe_manifest["estimate"]["grams"] < part_manifest["estimate"]["grams"] / 3
    (obj,) = probe_manifest["plates"][0]["objects"]
    assert max(obj["bbox_mm"][:2]) < 20


def test_cli_probe_margin_grows_the_piece(tmp_path, capsys):
    folder = _write_model(tmp_path / "plate", HOLE_MODEL)
    assert main(["probe", str(folder), "--margin", "2"]) == 0
    capsys.readouterr()
    manifest = json.loads((folder / "out" / "plate-probe.print.json").read_text(encoding="utf-8"))
    wide = manifest["plates"][0]["objects"][0]["bbox_mm"][0]
    assert main(["probe", str(folder)]) == 0
    manifest = json.loads((folder / "out" / "plate-probe.print.json").read_text(encoding="utf-8"))
    assert wide == pytest.approx(manifest["plates"][0]["objects"][0]["bbox_mm"][0] + 4, abs=0.01)


def test_cli_probe_without_fits_says_so(tmp_path, capsys):
    folder = _write_model(
        tmp_path / "block",
        "from build123d import Box, Pos\n"
        "def build(p):\n"
        "    return Pos(0, 0, 5) * Box(20, 20, 10)\n",
    )
    assert main(["probe", str(folder)]) == 2
    assert "nothing to probe" in capsys.readouterr().out
    assert not (folder / "out" / "block-probe.3mf").exists()


def test_cli_probe_failing_piece_writes_no_manifest(tmp_path, capsys, monkeypatch):
    import cadlib.checks

    folder = _write_model(tmp_path / "plate", HOLE_MODEL)
    stale = folder / "out" / "plate-probe.print.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}", encoding="utf-8")
    pieces, real_pieces, real_check = set(), probe.pieces, cadlib.checks.check_mesh

    def tracked_pieces(*a, **kw):
        cut = real_pieces(*a, **kw)
        pieces.update(id(p.mesh) for p in cut)
        return cut

    def failing_check(mesh, *a, **kw):
        report = real_check(mesh, *a, **kw)
        if id(mesh) in pieces:   # only the probe's pieces fail, the part itself passes
            report.add("Walls", "fail", "too thin for the test")
        return report

    monkeypatch.setattr(probe, "pieces", tracked_pieces)
    monkeypatch.setattr(cadlib.checks, "check_mesh", failing_check)
    assert main(["probe", str(folder)]) == 1
    assert "PROBE FAILED" in capsys.readouterr().out
    assert (folder / "out" / "plate.print.json").exists()   # the part passed
    assert not stale.exists()
