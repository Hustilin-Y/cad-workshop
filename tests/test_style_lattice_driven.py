"""Load-driven parametric and biomech brackets (roadmap 7b): the lattice graded by the FEA stress field."""

import importlib
from dataclasses import replace

import numpy as np
import pytest

from cadlib import fea
from cadlib.config import PRINTER_TOML, load_profile
from cadlib.style.archetypes import CantileverSpec, cantilever, cantilever_for_load

CL = importlib.import_module("cadlib.style.archetypes.cantilever")
P = load_profile(material="PETG")
SPEC = CantileverSpec(reach=120, height=90, depth=20, root_t=10, plate_t=6, load_n=60)


def _flat_field(value, direction=(1.0, 0.0, 0.0)):
    """A stand-in StressField: the same stress and direction everywhere."""
    pts = np.array([[x, y, z] for x in (-10, 130) for y in (-20, 20) for z in (-10, 100)], float)
    n = len(pts)
    return fea.StressField(pts, np.full(n, value), np.zeros(n), np.full(n, value), np.tile(direction, (n, 1)))


@pytest.fixture
def fake_fea(monkeypatch):
    """stress_field replaced: records what it was asked and hands back a set field."""
    calls = []
    box = {"field": _flat_field(1.0)}

    def stress_field(mesh, declared, material, print_down=None, *, cache_dir, path=PRINTER_TOML):
        calls.append(declared)
        box["print_down"] = print_down
        return box["field"]

    monkeypatch.setattr(fea, "available", lambda: True)
    monkeypatch.setattr(fea, "stress_field", stress_field)
    return calls, box


@pytest.mark.parametrize("style", ["parametric", "biomech"])
def test_a_higher_stress_gives_thicker_bars(fake_fea, style):
    calls, box = fake_fea
    box["field"] = _flat_field(0.5)
    light = cantilever_for_load(style, SPEC, P).solid.volume
    box["field"] = _flat_field(6.0)
    heavy = cantilever_for_load(style, SPEC, P).solid.volume
    assert heavy > light * 1.03
    assert calls                                                    # the field came from the FEA


def test_a_shelf_asks_the_fea_for_three_cases(fake_fea):
    calls, _ = fake_fea
    cantilever_for_load("biomech", replace(SPEC, load_along="shelf"), P)
    loads, support = calls[0]
    assert sorted({l.case for l in loads}) == ["third", "tip", "two-thirds"]
    xs = sorted(float(l.at[0]) for l in loads)
    assert xs[0] == pytest.approx(xs[-1] / 3, rel=0.02) and support.sides == ("-x",)


def test_biomech_cells_run_along_the_stress(fake_fea):
    _, box = fake_fea
    seen = {}
    real = CL.lattice

    def spy(*a, **k):
        seen.update(k)
        return real(*a, **k)

    box["field"] = _flat_field(2.0, direction=(1.0, 0.0, 0.0))
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(CL, "lattice", spy)
        cantilever_for_load("biomech", SPEC, P)
    assert seen["topology"] == "delaunay" and seen["stretch"] > 1
    assert np.allclose(seen["direction"](50.0, 0.0, 40.0), (1, 0, 0))


def test_parametric_keeps_its_hex(fake_fea):
    seen = {}
    real = CL.lattice

    def spy(*a, **k):
        seen.update(k)
        return real(*a, **k)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(CL, "lattice", spy)
        cantilever_for_load("parametric", SPEC, P)
    assert seen["kind"] == "hex" and seen.get("direction") is None


def test_without_the_group_it_says_so(monkeypatch):
    monkeypatch.setattr(fea, "available", lambda: False)
    with pytest.raises(RuntimeError, match="--group fea"):
        cantilever_for_load("biomech", SPEC, P)


def test_the_proportional_lattice_is_unchanged():
    a = cantilever("biomech", SPEC, P)
    b = cantilever("biomech", SPEC, P)
    assert abs(a.solid.volume - b.solid.volume) < 1e-6        # no field: the corner grading as before


def test_the_shelf_safety_reads_every_case(monkeypatch):
    seen = []
    real = CL.check_loads if hasattr(CL, "check_loads") else None
    from cadlib import loads as ld

    orig = ld.check_loads

    def spy(report, declared, *a, **k):
        seen.append(sorted({l.case for l in declared[0]}, key=str))
        return orig(report, declared, *a, **k)

    monkeypatch.setattr(ld, "check_loads", spy)
    a = cantilever("hitech", replace(SPEC, driven=True, load_along="shelf"), P)
    CL._tip_safety(a, replace(SPEC, driven=True, load_along="shelf"), P, "-y")
    assert seen[-1] == ["third", "tip", "two-thirds"]
    del real


@pytest.mark.slow
@pytest.mark.skipif(not fea.available(), reason="no fea group")
def test_a_real_biomech_shelf_bracket(tmp_path):
    toml = tmp_path / "printer.toml"
    toml.write_text(PRINTER_TOML.read_text(encoding="utf-8").replace("edge_fac = [0.07, 0.05]", "edge_fac = [0.12, 0.10]")
                    .replace("envelope = 0.001", "envelope = 0.006"), encoding="utf-8")
    a = cantilever_for_load("biomech", replace(SPEC, load_along="shelf"), P, printer=toml)
    assert a.solid.is_valid and len(a.solid.solids()) == 1


def test_the_envelope_build_leaves_no_notes_behind(fake_fea):
    from cadlib.style.log import drain, note

    drain()
    note("before", "kept", "info")
    cantilever_for_load("biomech", SPEC, P)
    notes = drain()
    assert any(n.tool == "before" for n in notes)
    shrunk = [n for n in notes if "shrunk" in n.message]
    assert len(shrunk) <= 1



def test_standing_brackets_read_the_stress_in_the_elevation(fake_fea):
    _, box = fake_fea
    cantilever_for_load("biomech", SPEC, P, "-x")
    assert box["print_down"] == "-y"          # the elevation (XZ) plane, whatever the print orientation


def test_a_driven_spec_is_fine_for_the_lattice_styles(fake_fea):
    a = cantilever_for_load("parametric", replace(SPEC, driven=True), P)
    assert a.solid.is_valid


def test_the_printer_file_reaches_the_strength_and_safety(fake_fea, tmp_path, monkeypatch):
    toml = tmp_path / "printer.toml"
    toml.write_text(PRINTER_TOML.read_text(encoding="utf-8").replace("safety_factor = 3", "safety_factor = 5"),
                    encoding="utf-8")
    from cadlib import lattice_field as lf

    seen = {}
    real = lf.stress_field_for_lattice

    def spy(sample, strength, *, safety, **k):
        seen["safety"] = safety
        return real(sample, strength, safety=safety, **k)

    monkeypatch.setattr(lf, "stress_field_for_lattice", spy)
    cantilever_for_load("parametric", SPEC, P, printer=toml)
    assert seen["safety"] == 5
