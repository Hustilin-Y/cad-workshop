"""Beam estimate from LOADS: sections, moments, stress against the plastic, layers and creep."""

import math
from types import SimpleNamespace

import pytest
from build123d import Box, Cylinder, Pos, Rot

from cadlib import loads as ld
from cadlib.checks import Report
from cadlib.config import load_profile
from cadlib.export import shape_to_mesh

P = load_profile()
G = 9.81


def _bar(length=100, b=10, h=10):
    """A bar along +X from x = 0, b wide (Y), h high (Z), standing on z = 0."""
    return shape_to_mesh(Pos(length / 2, 0, h / 2) * Box(length, b, h))


def _lines(mesh, module, material="PLA", print_down=None):
    r = Report()
    ld.check_loads(r, ld.loads_of(module), mesh, material, print_down)
    return {c.name: (c.level, c.message) for c in r.checks}


def _mod(**kw):
    return SimpleNamespace(**kw)


# --- data ---------------------------------------------------------------------------


def test_strengths_from_the_data_sheets():
    assert ld.strength("PLA") == (39, 35)
    assert ld.strength("PETG") == (51, 35)
    assert ld.strength("ABS") == (33, 28)
    assert ld.strength("ASA") == (37, 31)
    assert ld.strength("TPU") is None
    assert ld.safety_target() == 3


# --- sections -----------------------------------------------------------------------


def test_rectangle_second_moment():
    s = ld.section(_bar(b=10, h=6), (50, 0, 3), (1, 0, 0))
    assert s.area == pytest.approx(60, rel=0.01)
    iz = 10 * 6**3 / 12                      # bending about Y (a load along Z)
    assert s.stress((0, 0, -1), 1000.0 * 50) == pytest.approx(1000 * 50 * 3 / iz, rel=0.01)


def test_tube_section():
    tube = shape_to_mesh(Pos(50, 0, 0) * Rot(0, 90, 0) * (Cylinder(10, 100) - Cylinder(8, 100)))
    s = ld.section(tube, (50, 0, 0), (1, 0, 0))
    i = math.pi / 4 * (10**4 - 8**4)
    assert s.area == pytest.approx(math.pi * (100 - 64), rel=0.02)
    assert s.stress((0, 0, -1), 1e4) == pytest.approx(1e4 * 10 / i, rel=0.03)


def test_l_section_centroid_off_middle():
    # an L: 20 × 3 flange on z 0..3, 3 × 20 web on y -10..-7
    l_shape = Pos(50, 0, 1.5) * Box(100, 20, 3) + Pos(50, -8.5, 10) * Box(100, 3, 20)
    s = ld.section(shape_to_mesh(l_shape), (50, 0, 5), (1, 0, 0))
    a = 60 + 51
    zc = (60 * 1.5 + 51 * 11.5) / a
    assert s.area == pytest.approx(a, rel=0.01)
    assert s.centroid[2] == pytest.approx(zc, abs=0.05)


# --- declarations -------------------------------------------------------------------


def test_kg_and_newtons():
    (l,), sup = ld.loads_of(_mod(LOADS=[{"kg": 5, "at": (100, 0, 10), "dir": "-z"}], SUPPORT="-x"))
    assert l.force_n == pytest.approx(5 * G) and tuple(l.dir) == (0, 0, -1)
    (l,), _ = ld.loads_of(_mod(LOADS=[{"n": 20, "at": (100, 0, 10), "dir": (0, 1, 1)}], SUPPORT="-x"))
    assert l.force_n == 20 and l.dir[1] == pytest.approx(math.sqrt(0.5))


def test_nothing_declared():
    assert ld.loads_of(_mod()) is None


@pytest.mark.parametrize("decl,match", [
    ({"LOADS": [{"kg": 5, "n": 3, "at": (1, 0, 0), "dir": "-z"}], "SUPPORT": "-x"}, "kg or n"),
    ({"LOADS": [{"kg": 0, "at": (1, 0, 0), "dir": "-z"}], "SUPPORT": "-x"}, "above 0"),
    ({"LOADS": [{"kg": 5, "at": (1, 0, 0), "dir": "-q"}], "SUPPORT": "-x"}, "dir"),
    ({"LOADS": [{"kg": 5, "at": (1, 0, 0), "dir": "-z"}]}, "SUPPORT"),
    ({"LOADS": [{"kg": 5, "at": (1, 0, 0), "dir": "-z"}], "SUPPORT": ("-x", "+y")}, "opposite"),
    ({"LOADS": [{"kg": 5, "dir": "-z"}], "SUPPORT": "-x"}, "at"),
])
def test_bad_declarations(decl, match):
    with pytest.raises(ValueError, match=match):
        ld.loads_of(_mod(**decl))


# --- the check ----------------------------------------------------------------------


CANTI = dict(LOADS=[{"kg": 5, "at": (100, 0, 10), "dir": "-z"}], SUPPORT="-x")


def test_cantilever_matches_the_hand_formula():
    lvl, msg = _lines(_bar(), _mod(**CANTI))["Load"]
    m = 5 * G * (100 - P.layer_mm)             # checked one layer in from the held end
    sigma = m * 5 / (10 * 10**3 / 12)
    got = float(msg.split("σ ")[1].split(" MPa")[0])
    assert got == pytest.approx(sigma, rel=0.05)


def test_levels_by_safety_factor():
    assert _lines(_bar(), _mod(LOADS=[{"kg": 0.5, "at": (100, 0, 10), "dir": "-z"}], SUPPORT="-x"))["Load"][0] == "ok"
    assert _lines(_bar(), _mod(LOADS=[{"kg": 5, "at": (100, 0, 10), "dir": "-z"}], SUPPORT="-x"))["Load"][0] == "warn"
    assert _lines(_bar(), _mod(LOADS=[{"kg": 20, "at": (100, 0, 10), "dir": "-z"}], SUPPORT="-x"))["Load"][0] == "fail"


def test_simple_beam_moment_under_a_middle_load():
    beam = _mod(LOADS=[{"kg": 10, "at": (50, 0, 10), "dir": "-z"}], SUPPORT=("-x", "+x"))
    msg = _lines(_bar(), beam)["Load"][1]
    sigma = (10 * G * 100 / 4) * 5 / (10 * 10**3 / 12)
    assert float(msg.split("σ ")[1].split(" MPa")[0]) == pytest.approx(sigma, rel=0.05)


def test_a_pull_along_the_axis_only_stretches():
    lvl, msg = _lines(_bar(), _mod(LOADS=[{"kg": 5, "at": (100, 0, 5), "dir": "+x"}], SUPPORT="-x"))["Load"]
    assert lvl == "ok"
    assert float(msg.split("σ ")[1].split(" MPa")[0]) == pytest.approx(5 * G / 100, rel=0.05)


def test_a_load_at_the_held_end_bends_nothing():
    lvl, msg = _lines(_bar(), _mod(LOADS=[{"kg": 5, "at": (0, 0, 5), "dir": "-z"}], SUPPORT="-x"))["Load"]
    assert lvl == "ok" and "no bending" in msg


def test_lying_bar_uses_xy_and_no_layer_warning():
    lines = _lines(_bar(), _mod(**CANTI))
    assert "along the layers" in lines["Load"][1] and "Layers" not in lines


def test_standing_bar_uses_z_and_names_a_lying_side():
    standing = shape_to_mesh(Pos(0, 0, 50) * Box(10, 10, 100))
    mod = _mod(LOADS=[{"kg": 2, "at": (0, 0, 100), "dir": "+x"}], SUPPORT="-z")
    lines = _lines(standing, mod)
    assert "across the layers" in lines["Load"][1]
    lvl, msg = lines["Layers"]
    assert lvl == "warn" and "PRINT_DOWN" in msg
    side = msg.split('PRINT_DOWN = "')[1].split('"')[0]
    assert side in ("-x", "+x", "-y", "+y")
    # the same part printed on its side: no warning
    assert "Layers" not in _lines(standing, mod, print_down=side)


def test_pla_held_load_warns_about_creep():
    mod = _mod(LOADS=[{"kg": 0.5, "at": (100, 0, 10), "dir": "-z", "held": True}], SUPPORT="-x")
    assert _lines(_bar(), mod, "PLA")["Creep"][0] == "warn"
    assert "Creep" not in _lines(_bar(), mod, "PETG")


def test_tpu_not_checked():
    assert _lines(_bar(), _mod(**CANTI), "TPU")["Load"][0] == "warn"


# --- in the build -----------------------------------------------------------------------

PART = '''
from build123d import Align, Box
NAME = "loadpart"
{decl}

def build(p):
    return Box(100, 10, 10, align=(Align.MIN, Align.CENTER, Align.MIN))
'''


def _part(tmp_path, decl, name="loadpart"):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "model.py").write_text(PART.replace("{decl}", decl), encoding="utf-8")
    return folder


def test_build_shows_the_load_line(tmp_path, capsys):
    from cad import main
    folder = _part(tmp_path, 'LOADS = [{"kg": 0.5, "at": (100, 0, 10), "dir": "-z"}]\nSUPPORT = "-x"')
    assert main(["build", str(folder)]) == 0
    assert "[OK  ] Load" in capsys.readouterr().out


def test_build_fails_when_it_breaks(tmp_path, capsys):
    from cad import main
    folder = _part(tmp_path, 'LOADS = [{"kg": 20, "at": (100, 0, 10), "dir": "-z"}]\nSUPPORT = "-x"')
    assert main(["build", str(folder)]) == 1
    assert "[FAIL] Load" in capsys.readouterr().out


def test_print_down_decides_the_layers(tmp_path, capsys):
    from cad import main
    decl = 'LOADS = [{"kg": 0.5, "at": (100, 0, 10), "dir": "-z"}]\nSUPPORT = "-x"\nPRINT_DOWN = "-x"'
    assert main(["build", str(_part(tmp_path, decl))]) == 0
    out = capsys.readouterr().out
    assert "across the layers" in out and "[WARN] Layers" in out


def test_bad_loads_exit_2(tmp_path):
    from cad import main
    assert main(["build", str(_part(tmp_path, 'LOADS = [{"kg": 5, "at": (1, 0, 0), "dir": "-z"}]'))]) == 2


def test_no_loads_no_line(tmp_path, capsys):
    from cad import main
    assert main(["build", str(_part(tmp_path, ""))]) == 0
    assert "Load" not in capsys.readouterr().out


def test_hint_material_is_checked(tmp_path, capsys):
    from cad import main
    decl = ('LOADS = [{"kg": 0.5, "at": (100, 0, 10), "dir": "-z", "held": True}]\nSUPPORT = "-x"\n'
            'PRINT_HINTS = {"material": "PETG"}')
    assert main(["build", str(_part(tmp_path, decl))]) == 0
    out = capsys.readouterr().out
    assert "PETG" in out and "Creep" not in out
    assert "[WARN] Plastic" in out                      # the fits were computed for PLA


def test_kit_part_is_checked(tmp_path):
    from cad import main
    _part(tmp_path, 'LOADS = [{"kg": 20, "at": (100, 0, 10), "dir": "-z"}]\nSUPPORT = "-x"')
    (tmp_path / "kit.py").write_text('KITS = {"loadkit": [[("loadpart", 1)]]}\n', encoding="utf-8")
    assert main(["kit", str(tmp_path)]) == 1


def test_pieces_with_loads_refused(tmp_path):
    from cad import main
    folder = tmp_path / "loadpieces"
    folder.mkdir()
    (folder / "model.py").write_text('''
from build123d import Align, Box
NAME = "loadpieces"
LOADS = [{"kg": 1, "at": (10, 0, 5), "dir": "-z"}]
SUPPORT = "-x"

def build(p):
    low = (Align.MIN, Align.MIN, Align.MIN)
    return [("a", Box(20, 20, 5, align=low), 1), ("b", Box(10, 10, 5, align=low), 1)]
''', encoding="utf-8")
    assert main(["build", str(folder)]) == 2


# --- review fixes -----------------------------------------------------------------------


def _sigma(mesh, module, material="PLA"):
    msg = _lines(mesh, module, material)["Load"][1]
    return float(msg.split("σ ")[1].split(" MPa")[0])


ARM_LOAD = dict(LOADS=[{"kg": 5, "at": (100, 0, 10), "dir": "-z"}], SUPPORT="-x")


def test_l_bracket_is_checked_in_the_arm_not_the_plate():
    plate = Pos(2.5, 0, 5) * Box(5, 40, 60)
    arm = Pos(52.5, 0, 5) * Box(95, 10, 10)
    bracket = shape_to_mesh(plate + arm)
    arm_alone = 5 * G * 95 * 5 / (10 * 10**3 / 12)
    assert _sigma(bracket, _mod(**ARM_LOAD)) == pytest.approx(arm_alone, rel=0.05)


def test_a_thinner_stretch_along_the_beam_is_found():
    # a 10 × 10 bar with a deep rib from x 60 on, the load at the rib's start: the bar left of it decides
    bar = Pos(50, 0, 5) * Box(100, 10, 10) + Pos(80, 0, 15) * Box(40, 10, 20)
    mod = _mod(LOADS=[{"kg": 2, "at": (60, 0, 10), "dir": "-z"}], SUPPORT="-x")
    expected = 2 * G * 60 * 5 / (10 * 10**3 / 12)
    assert _sigma(shape_to_mesh(bar), mod) == pytest.approx(expected, rel=0.08)


def test_a_chamfered_held_end_gives_no_false_alarm():
    from build123d import Axis, chamfer
    bar = Pos(50, 0, 5) * Box(100, 10, 10)
    bar = chamfer(bar.edges().filter_by_position(Axis.X, -0.01, 0.01), 1)
    expected = 5 * G * 100 * 5 / (10 * 10**3 / 12)
    assert _sigma(shape_to_mesh(bar), _mod(**ARM_LOAD)) == pytest.approx(expected, rel=0.08)


@pytest.mark.parametrize("support,at", [("-x", (-100, 0, 10)), (("-x", "+x"), (150, 0, 10))])
def test_a_load_off_the_part_is_refused(support, at):
    with pytest.raises(ValueError, match="outside"):
        _lines(_bar(), _mod(LOADS=[{"kg": 5, "at": at, "dir": "-z"}], SUPPORT=support))


def test_an_eccentric_pull_bends_and_stretches():
    # a hook: 20 kg pulling along +X at 30 mm off the bar's axis (z = 5 + 30)
    mod = _mod(LOADS=[{"kg": 20, "at": (100, 0, 35), "dir": "+x"}], SUPPORT="-x")
    f = 20 * G
    expected = f * 30 * 5 / (10 * 10**3 / 12) + f / 100
    assert _sigma(_bar(), mod) == pytest.approx(expected, rel=0.05)
