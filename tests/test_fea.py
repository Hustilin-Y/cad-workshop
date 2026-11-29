"""FEA core (cadlib.fea, the optional uv group fea): P2 elasticity against beam theory, the check, the cache."""

import json
import math
from types import SimpleNamespace

import numpy as np
import pytest
from build123d import Box, Pos

from cadlib import fea
from cadlib import loads as ld
from cadlib.checks import Report
from cadlib.export import shape_to_mesh

G = 9.81
needs_fea = pytest.mark.skipif(not fea.available(), reason="the optional uv group fea is not installed")


def _bar(length=100, b=10, h=10):
    return shape_to_mesh(Pos(length / 2, 0, h / 2) * Box(length, b, h))


def _declared(**kw):
    return ld.loads_of(SimpleNamespace(**kw))


def _lines(report):
    return {c.name: (c.level, c.message) for c in report.checks}


@needs_fea
def test_tetp2_cantilever_within_3_percent_of_timoshenko():
    from skfem import MeshTet

    L, B, H, E, NU, F = 100.0, 10.0, 10.0, 3500.0, 0.35, 10.0
    m = MeshTet.init_tensor(np.linspace(0, L, 31), np.linspace(-B / 2, B / 2, 4), np.linspace(0, H, 4))
    loads, support = _declared(LOADS=[{"n": F, "at": (L, 0, H / 2), "dir": "-z"}], SUPPORT="-x")
    field = fea.analyse(m.p.T, m.t.T, loads, support, E, NU, load_radius=2.0)
    inertia = B * H**3 / 12
    g = E / (2 * (1 + NU))
    kappa = 10 * (1 + NU) / (12 + 11 * NU)
    d_tim = F * L**3 / (3 * E * inertia) + F * L / (kappa * g * B * H)
    tip = np.isclose(field.points[:, 0], L)
    assert -field.displacement[tip, 2].mean() == pytest.approx(d_tim, rel=0.03)
    # σxx on the top fibre a quarter length in, away from the clamp
    probe = np.argmin(np.linalg.norm(field.points - [L / 4, 0, H], axis=1))
    x = field.points[probe, 0]
    assert field.stress[probe, 0, 0] == pytest.approx(F * (L - x) * (H / 2) / inertia, rel=0.05)


@needs_fea
def test_clamped_bar_percentile_near_the_beam_estimate(tmp_path):
    declared = _declared(LOADS=[{"kg": 2, "at": (100, 0, 5), "dir": "-z", "class": "short"}], SUPPORT="-x")
    beam = Report()
    ld.check_loads(beam, declared, _bar(), "PETG")
    sigma_beam = float(_lines(beam)["Load"][1].split("σ ")[1].split(" MPa")[0])
    r = Report()
    res = fea.check_fea(r, declared, _bar(), "PETG", cache=tmp_path / "bar.fea.json")
    assert res.in_plane == pytest.approx(sigma_beam, rel=0.10)
    assert res.normal < 0.2 * res.in_plane                  # a lying bar bends along the layers
    lvl, msg = _lines(r)["FEA"]
    assert lvl == "ok" and "p99.5" in msg and "meshes" in msg


@needs_fea
def test_the_cache_is_hit_the_second_time(tmp_path, monkeypatch):
    declared = _declared(LOADS=[{"kg": 1, "at": (60, 0, 5), "dir": "-z"}], SUPPORT="-x")
    cache = tmp_path / "bar.fea.json"
    first = fea.check_fea(Report(), declared, _bar(60), "PETG", cache=cache)
    assert json.loads(cache.read_text(encoding="utf-8"))["key"]

    def boom(*a, **k):
        raise AssertionError("solved again")

    monkeypatch.setattr(fea, "analyse", boom)
    r = Report()
    second = fea.check_fea(r, declared, _bar(60), "PETG", cache=cache)
    assert second == first and "cached" in _lines(r)["FEA"][1]
    # another load is another key
    other = _declared(LOADS=[{"kg": 2, "at": (60, 0, 5), "dir": "-z"}], SUPPORT="-x")
    with pytest.raises(AssertionError, match="solved again"):
        fea.check_fea(Report(), other, _bar(60), "PETG", cache=cache)


def test_without_the_group_an_info(monkeypatch):
    monkeypatch.setattr(fea, "available", lambda: False)
    r = Report()
    assert fea.check_fea(r, _declared(LOADS=[{"kg": 1, "at": (60, 0, 5), "dir": "-z"}], SUPPORT="-x"),
                         _bar(60), "PETG", cache=None) is None
    lvl, msg = _lines(r)["FEA"]
    assert lvl == "info" and "--group fea" in msg


@needs_fea
def test_a_plastic_without_a_modulus_is_reported():
    r = Report()
    fea.check_fea(r, _declared(LOADS=[{"kg": 1, "at": (60, 0, 5), "dir": "-z"}], SUPPORT="-x"),
                  _bar(60), "ASA", cache=None)
    assert _lines(r)["FEA"][0] == "warn" and "young" in _lines(r)["FEA"][1]


@needs_fea
def test_build_fea_flag(tmp_path, capsys):
    from cad import main

    folder = tmp_path / "feapart"
    folder.mkdir()
    (folder / "model.py").write_text('''
from build123d import Align, Box
NAME = "feapart"
LOADS = [{"kg": 1, "at": (60, 0, 10), "dir": "-z", "class": "short"}]
SUPPORT = "-x"
PRINT_HINTS = {"material": "PETG"}

def build(p):
    return Box(60, 10, 10, align=(Align.MIN, Align.CENTER, Align.MIN))
''', encoding="utf-8")
    assert main(["build", str(folder), "--material", "petg"]) == 0
    assert "FEA" not in capsys.readouterr().out             # a plain build never runs it
    assert main(["build", str(folder), "--material", "petg", "--fea"]) == 0
    out = capsys.readouterr().out
    assert "] FEA:" in out
    assert (folder / "out" / "feapart.fea.json").exists()


@needs_fea
def test_the_printed_shell_raises_the_fea_stress(tmp_path):
    declared = _declared(LOADS=[{"kg": 1, "at": (60, 0, 5), "dir": "-z", "class": "short"}], SUPPORT="-x")
    cache = tmp_path / "bar.fea.json"
    solid = fea.check_fea(Report(), declared, _bar(60), "PETG", cache=cache)
    r = Report()
    again = fea.check_fea(r, declared, _bar(60), "PETG", cache=cache, shell_factor=1.5)
    assert again == solid                                   # cached as solved
    msg = _lines(r)["FEA"][1]
    assert f"{solid.in_plane * 1.5:.1f} MPa in the layer plane" in msg and "printed shell" in msg


@needs_fea
def test_meshing_leaves_nothing_in_the_working_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    fea.tet_mesh(_bar(60), 5.0)
    assert list(tmp_path.iterdir()) == []


@needs_fea
def test_every_dof_has_a_component():
    from skfem import MeshTet

    m = MeshTet.init_tensor(np.linspace(0, 40, 9), np.linspace(-5, 5, 3), np.linspace(0, 10, 3))
    comp = fea._components(m)
    assert set(np.unique(comp)) == {0, 1, 2} and len(comp) == 3 * (m.nvertices + m.nedges)


@needs_fea
def test_two_supports_read_like_a_simple_beam():
    declared = _declared(LOADS=[{"n": 50, "at": (50, 0, 10), "dir": "-z", "class": "short"}], SUPPORT=("-x", "+x"))
    beam = Report()
    ld.check_loads(beam, declared, _bar(), "PETG")
    sigma_beam = float(_lines(beam)["Load"][1].split("σ ")[1].split(" MPa")[0])
    res = fea.check_fea(Report(), declared, _bar(), "PETG", cache=None)
    assert res.in_plane == pytest.approx(sigma_beam, rel=0.15)


@needs_fea
def test_a_layer_change_is_another_key(tmp_path, monkeypatch):
    declared = _declared(LOADS=[{"kg": 1, "at": (60, 0, 5), "dir": "-z"}], SUPPORT="-x")
    cache = tmp_path / "bar.fea.json"
    fea.check_fea(Report(), declared, _bar(60), "PETG", cache=cache, layer=0.2)

    def boom(*a, **k):
        raise AssertionError("solved again")

    monkeypatch.setattr(fea, "analyse", boom)
    with pytest.raises(AssertionError, match="solved again"):
        fea.check_fea(Report(), declared, _bar(60), "PETG", cache=cache, layer=0.28)
