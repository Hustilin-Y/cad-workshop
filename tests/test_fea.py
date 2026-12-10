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
    (field,) = fea.analyse_cases(m.p.T, m.t.T, [loads], support, E, NU, load_radius=2.0)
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

    monkeypatch.setattr(fea, "analyse_cases", boom)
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

    monkeypatch.setattr(fea, "analyse_cases", boom)
    with pytest.raises(AssertionError, match="solved again"):
        fea.check_fea(Report(), declared, _bar(60), "PETG", cache=cache, layer=0.28)


def test_a_strength_change_is_another_key():
    """The strengths pick the worst load case: a measured k_z_asprinted must not reuse the old worst case."""
    loads, support = _declared(LOADS=[{"kg": 1, "at": (60, 0, 5), "dir": "-z"}], SUPPORT="-x")
    args = (_bar(60), loads, support, 2000.0, 0.35, (0.0, 0.0, 1.0), {"percentile": 99}, [], 0.2)
    base = fea._key(*args, strengths=(50.0, 30.0))
    assert fea._key(*args, strengths=(50.0, 30.0)) == base
    assert fea._key(*args, strengths=(50.0, 20.0)) != base
    assert fea._key(*args, strengths=(45.0, 30.0)) != base


@needs_fea
def test_a_measured_strength_solves_again(tmp_path, monkeypatch):
    declared = _declared(LOADS=[{"kg": 1, "at": (60, 0, 5), "dir": "-z"}], SUPPORT="-x")
    cache = tmp_path / "bar.fea.json"
    fea.check_fea(Report(), declared, _bar(60), "PETG", cache=cache)
    real = ld.plastic

    def measured(material, path=ld.PRINTER_TOML):
        from dataclasses import replace

        return replace(real(material, path), k_z=0.5)

    def boom(*a, **k):
        raise AssertionError("solved again")

    monkeypatch.setattr(ld, "plastic", measured)
    monkeypatch.setattr(fea, "analyse_cases", boom)
    with pytest.raises(AssertionError, match="solved again"):
        fea.check_fea(Report(), declared, _bar(60), "PETG", cache=cache)


# --- phase 7b: the stress field ----------------------------------------------------------------------


@needs_fea
def test_a_clamped_bar_field_peaks_at_the_root_fibres_along_the_bar(tmp_path):
    declared = _declared(LOADS=[{"kg": 2, "at": (100, 0, 5), "dir": "-z", "class": "short"}], SUPPORT="-x")
    sf = fea.stress_field(_bar(), declared, "PETG", cache_dir=tmp_path)
    pts = np.array([[15, 0, 10], [15, 0, 0], [15, 0, 5], [85, 0, 10]], float)
    in_plane, normal, direction = sf.sample(pts)
    assert in_plane[0] > 2 * in_plane[2] and in_plane[1] > 2 * in_plane[2]     # fibres against the middle
    assert in_plane[0] > 3 * in_plane[3]                                          # root against tip
    assert in_plane[0] == pytest.approx(2 * G * 85 * 5 / (10 * 10**3 / 12), rel=0.2)
    assert abs(direction[0] @ [1, 0, 0]) > 0.95                                  # along the bar
    assert np.allclose(np.linalg.norm(direction, axis=1), 1)
    assert (normal < 0.3 * in_plane[0]).all()


@needs_fea
def test_the_field_is_cached(tmp_path, monkeypatch):
    declared = _declared(LOADS=[{"kg": 1, "at": (60, 0, 5), "dir": "-z"}], SUPPORT="-x")
    first = fea.stress_field(_bar(60), declared, "PETG", cache_dir=tmp_path)
    assert list(tmp_path.glob("*.npz"))
    monkeypatch.setattr(fea, "analyse_cases", lambda *a, **k: (_ for _ in ()).throw(AssertionError("solved again")))
    again = fea.stress_field(_bar(60), declared, "PETG", cache_dir=tmp_path)
    assert np.allclose(again.in_plane, first.in_plane)


def test_the_field_needs_the_group(monkeypatch):
    monkeypatch.setattr(fea, "available", lambda: False)
    with pytest.raises(RuntimeError, match="--group fea"):
        fea.stress_field(_bar(60), _declared(LOADS=[{"kg": 1, "at": (60, 0, 5), "dir": "-z"}], SUPPORT="-x"),
                         "PETG", cache_dir=None)


# --- phase 7b: load cases ---------------------------------------------------------------------------

CASES = [{"kg": 1, "at": (30, 0, 5), "dir": "-z", "class": "short", "case": "near"},
         {"kg": 1, "at": (100, 0, 5), "dir": "-z", "class": "short", "case": "tip"}]


@needs_fea
def test_several_cases_solve_on_one_matrix():
    from skfem import MeshTet

    m = MeshTet.init_tensor(np.linspace(0, 100, 21), np.linspace(-5, 5, 3), np.linspace(0, 10, 3))
    loads, support = _declared(LOADS=CASES, SUPPORT="-x")
    both = fea.analyse_cases(m.p.T, m.t.T, [[loads[0]], [loads[1]]], support, 3500, 0.35, load_radius=6.0)
    (alone,) = fea.analyse_cases(m.p.T, m.t.T, [[loads[1]]], support, 3500, 0.35, load_radius=6.0)
    assert np.allclose(both[1].displacement, alone.displacement, atol=1e-6)
    assert np.abs(both[1].displacement).max() > 3 * np.abs(both[0].displacement).max()


@needs_fea
def test_the_fea_check_names_the_worst_case():
    r = Report()
    res = fea.check_fea(r, _declared(LOADS=CASES, SUPPORT="-x"), _bar(), "PETG", cache=None)
    tip = fea.check_fea(Report(), _declared(LOADS=[{k: v for k, v in CASES[1].items() if k != "case"}],
                                            SUPPORT="-x"), _bar(), "PETG", cache=None)
    # two runs mesh alike but not identically (fTetWild): a couple of percent
    assert res.case == "tip" and res.in_plane == pytest.approx(tip.in_plane, rel=0.03)
    assert 'case "tip"' in _lines(r)["FEA"][1]


@needs_fea
def test_the_field_is_the_envelope_of_the_cases():
    from skfem import MeshTet

    m = MeshTet.init_tensor(np.linspace(0, 100, 21), np.linspace(-5, 5, 3), np.linspace(0, 10, 3))
    loads, support = _declared(LOADS=CASES, SUPPORT="-x")
    fields = fea.analyse_cases(m.p.T, m.t.T, [[loads[0]], [loads[1]]], support, 3500, 0.35, load_radius=6.0)
    up = np.array([0.0, 0.0, 1.0])
    env = fea.envelope(fields, up)
    one = [fea.envelope([f], up) for f in fields]
    assert np.allclose(env.in_plane, np.maximum(one[0].in_plane, one[1].in_plane))
    near_wins = one[0].in_plane > one[1].in_plane
    assert np.allclose(np.abs(np.einsum("nc,nc->n", env.direction[near_wins], one[0].direction[near_wins])), 1)


def _plate_with_bores(bores):
    """A 60 x 20 x 6 plate in X-Y with screw bores Ø4 along Z at the given x (y = 10)."""
    from build123d import Align, Cylinder

    body = Box(60, 20, 6, align=(Align.MIN, Align.MIN, Align.MIN))
    for x in bores:
        body -= Pos(x, 10, 3) * Cylinder(2, 10)
    return shape_to_mesh(body)


def _solve_plate(bores, extra=()):
    from cadlib import regions

    mesh = _plate_with_bores(bores)
    pts, tets = fea.tet_mesh(mesh, 2.5)
    declared = ld.loads_of(SimpleNamespace(
        LOADS=[{"n": 20, "at": (58, 10, 3), "dir": "-y"}],
        SUPPORT=[regions.hole((x, 10, 3), "z", 4.0) for x in bores] + list(extra)))
    loads, support = declared
    return fea.analyse_cases(pts, tets, [loads], support, 2000.0, 0.35, load_radius=2.0)[0]


@needs_fea
def test_one_bore_alone_is_a_pivot_and_refused():
    with pytest.raises(ValueError, match="one screw alone"):
        _solve_plate([6])


@needs_fea
def test_two_bores_hold_the_plate_as_pivots():
    """Two screws carry the moment; the far bore's wall moves (a spring, not a clamp) a little."""
    field = _solve_plate([6, 20])
    sag = -field.displacement[np.argmin(np.linalg.norm(field.points - [58, 10, 3], axis=1)), 1]
    assert sag > 0
    # one bore plus a face the plate rests on (held along X only) also solves
    from cadlib import regions

    field2 = _solve_plate([6], extra=[regions.face("-x", fix="x")])
    assert np.isfinite(field2.displacement).all()


@needs_fea
def test_bore_springs_leave_rotation_round_the_screw_free():
    """Bore springs only: the stiffness matrix has a zero mode for rotation round a lone screw."""
    from skfem import Basis, ElementTetP2, ElementVector, MeshTet

    from cadlib import regions

    mesh = _plate_with_bores([30])
    pts, tets = fea.tet_mesh(mesh, 4.0)
    m = MeshTet(np.ascontiguousarray(pts.T), np.ascontiguousarray(tets.T))
    ib = Basis(m, ElementVector(ElementTetP2()))
    s = fea.bore_springs(ib, [regions.hole((30, 10, 3), "z", 4.0)], 2000.0, 2.0)
    locs = ib.doflocs
    comp = fea._comp_of(ib)
    turn = np.zeros(ib.N)                       # rotation about z through the bore's axis: (-dy, dx, 0)
    dx, dy = locs[0] - 30, locs[1] - 10
    turn[comp == 0] = -dy[comp == 0]
    turn[comp == 1] = dx[comp == 1]
    slide = np.zeros(ib.N)
    slide[comp == 0] = 1.0
    assert abs(turn @ (s @ turn)) < 1e-6 * (slide @ (s @ slide))
    assert slide @ (s @ slide) > 0


@needs_fea
def test_a_loose_piece_is_refused_not_solved_forever():
    """A piece not connected to the support makes the stiffness singular: CG would never converge.
    The check names the loose piece instead (a lattice skin once cut a body apart and FEA hung)."""
    from cadlib.export import shape_to_mesh as to_mesh

    body = to_mesh(Pos(50, 0, 5) * Box(100, 10, 10) + Pos(150, 0, 5) * Box(20, 10, 10))
    r = Report()
    out = fea.check_fea(r, _declared(LOADS=[{"n": 10, "at": (100, 0, 5), "dir": "-z"}], SUPPORT="-x"),
                        body, "PLA", cache=None)
    assert out is None
    level, message = _lines(r)["FEA"]
    assert level == "fail" and "not connected to the support" in message and "2.00 cm³" in message
