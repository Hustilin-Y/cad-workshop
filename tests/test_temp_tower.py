"""calibration/temp-tower: one block per temperature, sections in the print manifest."""

import json
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

import cad
from cad import UserError, apply_overrides, load_model, main, run_model
from cadlib.config import Profile, load_profile
from cadlib.export import shape_to_mesh
from cadlib.preview import section_loops

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "calibration" / "temp-tower"


@dataclass
class Built:
    module: ModuleType
    profile: Profile
    mesh: object
    bodies: int


def build_with(**over) -> Built:
    """A fresh module each call, the overrides kept on it, so CALIBRATION sees them too."""
    module = load_model(FOLDER)
    apply_overrides(module, [f"{k}={v!r}" for k, v in over.items()])
    p = load_profile()
    shape = run_model(module, p)
    return Built(module, p, shape_to_mesh(shape), len(shape.solids()))


@pytest.fixture(scope="module")
def default():
    return build_with()


def test_tower_sections_and_height():
    m = build_with(START_C=240, STEP_C=5, BLOCKS=3)
    cal = m.module.CALIBRATION(m.profile)
    assert [s["value"] for s in cal["sections"]] == [240, 235, 230]
    assert cal["sections"][-1]["z_to_mm"] == pytest.approx(m.mesh.extents[2])
    assert m.bodies == 1


def test_default_tower(default):
    cal = default.module.CALIBRATION(default.profile)
    assert cal["test"] == "temp_tower" and cal["variable"] == "nozzle_temperature"
    assert [s["value"] for s in cal["sections"]] == [250, 245, 240, 235, 230, 225, 220]
    assert [(s["z_from_mm"], s["z_to_mm"]) for s in cal["sections"]][:2] == [(0.0, 11.0), (11.0, 21.0)]
    assert default.mesh.extents[2] == pytest.approx(71.0, abs=0.01)
    assert default.bodies == 1 and default.mesh.is_watertight
    x, y, _ = default.mesh.extents
    assert 50 <= x <= 60 and 16 <= y <= 18                    # footprint about 55 x 17


@pytest.mark.parametrize("bad,match", [
    ({"START_C": 160, "STEP_C": 5, "BLOCKS": 4}, "150"),       # 145 at the top
    ({"BLOCKS": 1}, "BLOCKS"),
    ({"BLOCKS": 13}, "BLOCKS"),
    ({"STEP_C": 0}, "STEP_C"),
    ({"STEP_C": 21}, "STEP_C"),
    ({"START_C": 330}, "320"),
    ({"START_C": 250.5}, "whole"),
    ({"BLOCKS": True}, "whole"),
])
def test_tower_refuses_too_cold_and_degenerate(bad, match):
    with pytest.raises(UserError, match=match):
        build_with(**bad)


def test_bridge_spans_the_gap(default):
    m = default.module
    for i in range(m.BLOCKS):
        z = m.BASE_H + i * m.BLOCK_H + 2.0                     # under the bridge, below the wedges
        loops = section_loops(default.mesh, "z", z)
        spans = sorted((float(lp[:, 0].min()), float(lp[:, 0].max())) for lp in loops)
        assert len(spans) == 2                                 # core and pillar, the bridge's gap between
        gap = spans[1][0] - spans[0][1]
        assert gap == pytest.approx(m.BRIDGE_L, abs=0.01)
        assert gap > default.profile.max_bridge_mm   # longer than a part may rely on: the sag shows


@pytest.mark.parametrize("length", [4.0, 26.0])
def test_bridge_out_of_range_is_refused(length):
    with pytest.raises(UserError, match="BRIDGE_L"):
        build_with(BRIDGE_L=length)


def test_each_label_lies_inside_its_section(default):
    """Review focus: section i's boundaries match the geometry, the label of block i is in section i."""
    m, mesh = default.module, default.mesh
    front = -m.DEPTH / 2                                       # the blocks' front face; labels stand out of it
    v = mesh.vertices
    v = v[(v[:, 1] < front - 1e-3) & (v[:, 2] > m.BASE_H + 1e-3)]   # above the base plate, which reaches further
    assert len(v)
    sections = m.CALIBRATION(default.profile)["sections"]
    for s in sections:
        inside = v[(v[:, 2] >= s["z_from_mm"]) & (v[:, 2] <= s["z_to_mm"])]
        assert len(inside), f"no label in section {s}"
        lo, hi = inside[:, 2].min(), inside[:, 2].max()
        assert s["z_from_mm"] + 0.5 < lo and hi < s["z_to_mm"] - 0.5      # clear of both boundaries
    total = sum(((v[:, 2] >= s["z_from_mm"]) & (v[:, 2] <= s["z_to_mm"])).sum() for s in sections)
    assert total == len(v)                                     # no label vertex outside every section


def test_label_texts():
    m = load_model(FOLDER)
    assert [m.label_for(i) for i in range(3)] == ["250", "245", "240"]


@pytest.fixture
def tower_copy(repo_copy, monkeypatch):
    folder = repo_copy("calibration/temp-tower")
    monkeypatch.setattr(cad, "ROOT", folder.parent.parent)
    return folder


def test_print_ready_manifest(tower_copy, capsys):
    assert main(["build", str(tower_copy), "--print-ready", "--set", "START_C=240", "--set", "BLOCKS=3"]) == 0
    m = json.loads((tower_copy / "out" / "temp-tower.print.json").read_text(encoding="utf-8"))
    assert m["calibration"] == {
        "test": "temp_tower", "variable": "nozzle_temperature",
        "sections": [{"z_from_mm": 0.0, "z_to_mm": 11.0, "value": 240},
                     {"z_from_mm": 11.0, "z_to_mm": 21.0, "value": 235},
                     {"z_from_mm": 21.0, "z_to_mm": 31.0, "value": 230}]}
    assert "goal" not in m["hints"]
    assert m["source"]["overrides"] == {"START_C": "240", "BLOCKS": "3"}
    assert (tower_copy / "out" / "temp-tower.3mf").exists()


@pytest.mark.parametrize("bad", ["BLOCKS=1", "STEP_C=0"])
def test_bad_parameters_write_no_manifest(tower_copy, capsys, bad):
    """Review focus: a degenerate tower fails with a clear message and leaves no manifest."""
    out_json = tower_copy / "out" / "temp-tower.print.json"
    out_json.parent.mkdir(exist_ok=True)
    out_json.write_text("{}", encoding="utf-8")                # a stale one from an earlier build
    assert main(["build", str(tower_copy), "--print-ready", "--set", bad]) == 2
    assert bad.split("=")[0] in capsys.readouterr().out
    assert not out_json.exists()


def test_label_widths_are_checked():
    m = load_model(FOLDER)
    with pytest.raises(ValueError, match="CORE_W"):
        restore = apply_overrides(m, ["CORE_W=6.0"])
        try:
            m._validate(load_profile())
        finally:
            restore()
    assert np.isfinite(m.W45) and np.isfinite(m.W30)
