"""calibration/retraction: two pillars and the value label, one print per value."""

import json
from pathlib import Path

import numpy as np
import pytest

import cad
from cad import UserError, apply_overrides, load_model, main, run_model
from cadlib.config import load_profile
from cadlib.export import shape_to_mesh

FOLDER = Path(__file__).resolve().parent.parent / "calibration" / "retraction"


def _module(**over):
    module = load_model(FOLDER)
    apply_overrides(module, [f"{k}={v!r}" for k, v in over.items()])
    return module


def _build(**over):
    module = _module(**over)
    shape = run_model(module, load_profile())
    return module, shape


@pytest.mark.parametrize("over,text", [
    ({"VALUE": 0}, "0.0"),
    ({"VALUE": 0.8}, "0.8"),
    ({"VALUE": 1.2}, "1.2"),
    ({"VALUE": 0.25}, "0.25"),                       # finer than one decimal keeps its digits
    ({"VARIABLE": "speed", "VALUE": 30}, "30"),
])
def test_label_text(over, text):
    assert _module(**over).label_text() == text


@pytest.mark.parametrize("over,variable,value", [
    ({}, "filament_retraction_length", 0.8),
    ({"VALUE": 0}, "filament_retraction_length", 0.0),
    ({"VARIABLE": "speed", "VALUE": 30}, "filament_retraction_speed", 30),
])
def test_calibration_follows_variable(over, variable, value):
    m = _module(**over)
    assert m.CALIBRATION(load_profile()) == {"test": "retraction", "variable": variable, "value": value}


@pytest.mark.parametrize("over,match", [
    ({"VARIABLE": "flow"}, "VARIABLE"),
    ({"VALUE": -0.1}, "0..10"),
    ({"VALUE": 10.5}, "0..10"),
    ({"VARIABLE": "speed", "VALUE": 0}, "1..120"),
    ({"VARIABLE": "speed", "VALUE": 121}, "1..120"),
    ({"VARIABLE": "speed", "VALUE": 30.5}, "whole"),
    ({"VALUE": 0.125}, "0.01"),
    ({"VALUE": "a lot"}, "number"),
])
def test_refuses(over, match):
    with pytest.raises(UserError, match=match):
        _build(**over)


def test_zero_length_is_a_valid_print():
    module, shape = _build(VALUE=0)
    assert len(shape.solids()) == 1


def test_geometry():
    module, shape = _build()
    mesh = shape_to_mesh(shape)
    assert len(shape.solids()) == 1 and mesh.is_watertight
    assert mesh.extents[2] == pytest.approx(10.6, abs=0.01)
    assert mesh.extents[0] == pytest.approx(30.0, abs=0.01) and mesh.extents[1] == pytest.approx(8.0, abs=0.01)
    # two pillars Ø3, 22 mm apart, seen in a section half way up
    from cadlib.preview import section_loops

    loops = section_loops(mesh, "z", 5.0)
    assert len(loops) == 2
    xs = sorted(float(lp[:, 0].mean()) for lp in loops)
    assert xs[1] - xs[0] == pytest.approx(22.0, abs=0.05)
    assert all(float(np.ptp(lp[:, 0])) == pytest.approx(3.0, abs=0.05) for lp in loops)


def test_print_ready_manifest(repo_copy, monkeypatch, capsys):
    folder = repo_copy("calibration/retraction")
    monkeypatch.setattr(cad, "ROOT", folder.parent.parent)
    assert main(["build", str(folder), "--print-ready", "--set", "VALUE=0.6"]) == 0
    m = json.loads((folder / "out" / "retraction.print.json").read_text(encoding="utf-8"))
    assert m["calibration"] == {"test": "retraction", "variable": "filament_retraction_length", "value": 0.6}
    assert "goal" not in m["hints"]
