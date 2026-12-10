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
    assert ld.strength("PLA") == (35, 31)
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


# --- phase 7a: load classes -------------------------------------------------------------


def _load(**kw):
    (l,), _ = ld.loads_of(_mod(LOADS=[{"kg": 1, "at": (100, 0, 10), "dir": "-z", **kw}], SUPPORT="-x"))
    return l


def test_class_factors():
    assert ld.duration_factor(_load(), "PETG") == 1.0
    assert ld.duration_factor(_load(**{"class": "repeated"}), "PETG") == 1.0
    assert ld.duration_factor(_load(**{"class": "held"}), "PETG") == pytest.approx(0.3)
    assert ld.duration_factor(_load(**{"class": "cyclic", "cycles": 10**6}), "PETG") == pytest.approx(0.2)
    assert ld.duration_factor(_load(**{"class": "cyclic", "cycles": 10**6}), "PLA") == pytest.approx(0.1)


def test_basquin_between_one_and_a_million_cycles():
    k = ld.duration_factor(_load(**{"class": "cyclic", "cycles": 1000}), "PETG")
    assert k == pytest.approx(0.2 ** 0.5)               # half way on the log scale
    assert ld.duration_factor(_load(**{"class": "cyclic", "cycles": 1}), "PETG") == pytest.approx(1.0)
    assert ld.duration_factor(_load(**{"class": "cyclic", "cycles": 10**8}), "PETG") == pytest.approx(0.2)


def test_held_is_a_synonym():
    l = _load(held=True)
    assert l.cls == "held" and l.held
    assert not _load().held and _load().cls == "short" and not _load().stated


@pytest.mark.parametrize("extra,match", [
    ({"class": "forever"}, "class"),
    ({"class": "cyclic"}, "cycles"),
    ({"class": "cyclic", "cycles": 0}, "cycles"),
    ({"class": "short", "cycles": 100}, "cycles"),
    ({"class": "short", "held": True}, "held"),
])
def test_bad_classes(extra, match):
    with pytest.raises(ValueError, match=match):
        _load(**extra)


def test_a_held_load_lowers_the_allowable():
    short = _sigma_factor(_mod(LOADS=[{"kg": 0.1, "at": (100, 0, 10), "dir": "-z"}], SUPPORT="-x"))
    held = _sigma_factor(_mod(LOADS=[{"kg": 0.1, "at": (100, 0, 10), "dir": "-z", "class": "held"}], SUPPORT="-x"))
    assert held == pytest.approx(short * 0.3, rel=0.01)


def test_mixed_classes_weigh_each_load():
    # 0.1 kg short plus 0.1 kg held at the same place: demand 1 + 1/0.3 of short load
    one = _sigma_factor(_mod(LOADS=[{"kg": 0.1, "at": (100, 0, 10), "dir": "-z"}], SUPPORT="-x"))
    mixed = _sigma_factor(_mod(LOADS=[{"kg": 0.1, "at": (100, 0, 10), "dir": "-z"},
                                      {"kg": 0.1, "at": (100, 0, 10), "dir": "-z", "class": "held"}], SUPPORT="-x"))
    assert mixed == pytest.approx(one / (1 + 1 / 0.3), rel=0.01)


def test_unstated_class_says_short_assumed():
    lines = _lines(_bar(), _mod(**CANTI))
    assert lines["Load class"][0] == "info" and "short" in lines["Load class"][1]
    stated = _mod(LOADS=[{"kg": 1, "at": (100, 0, 10), "dir": "-z", "class": "repeated"}], SUPPORT="-x")
    assert "Load class" not in _lines(_bar(), stated)


def test_creep_line_stays_for_pla_held():
    mod = _mod(LOADS=[{"kg": 0.2, "at": (100, 0, 10), "dir": "-z", "class": "held"}], SUPPORT="-x")
    assert _lines(_bar(), mod, "PLA")["Creep"][0] == "warn"


def _sigma_factor(module, material="PETG", mesh=None, print_down=None):
    msg = _lines(mesh if mesh is not None else _bar(), module, material, print_down)["Load"][1]
    return float(msg.split("safety ×")[1].split(" ")[0])


# --- phase 7a: plastic data -------------------------------------------------------------


def test_plastic_data():
    pe = ld.plastic("PETG")
    assert (pe.xy, pe.z) == (51, 35) and pe.tds == "Bambu PETG Basic TDS V3.0"
    assert pe.k_z == pytest.approx(0.75) and pe.young_z == 2550 and pe.poisson == pytest.approx(0.35)
    pla = ld.plastic("PLA")
    assert (pla.young_xy, pla.young_z) == (2580, 2060) and pla.tds == "Bambu PLA Basic TDS V3.0"
    assert ld.plastic("TPU") is None


def test_z_allowable_uses_the_as_printed_factor():
    standing = shape_to_mesh(Pos(0, 0, 50) * Box(10, 10, 100))
    mod = _mod(LOADS=[{"kg": 0.2, "at": (0, 0, 100), "dir": "+x"}], SUPPORT="-z")
    msg = _lines(standing, mod, "PETG")["Load"][1]
    assert f"{35 * 0.75:.0f} MPa across the layers" in msg


def test_missing_as_printed_factor_is_reported(tmp_path):
    import tomllib
    from pathlib import Path
    src = Path(ld.PRINTER_TOML).read_text(encoding="utf-8")
    cut = "\n".join(l for l in src.splitlines() if not l.startswith("k_z_asprinted"))
    toml = tmp_path / "printer.toml"
    toml.write_text(cut, encoding="utf-8")
    tomllib.loads(cut)
    r = Report()
    ld.check_loads(r, ld.loads_of(_mod(**CANTI)), _bar(), "PETG", path=toml)
    lines = {c.name: (c.level, c.message) for c in r.checks}
    assert lines["Plastic data"][0] == "warn" and "k_z_asprinted" in lines["Plastic data"][1]


# --- phase 7a: buckling -----------------------------------------------------------------


def test_a_slender_strut_buckles_before_it_breaks():
    strut = _mod(LOADS=[{"kg": 2, "at": (200, 0, 2.5), "dir": "-x", "class": "short"}], SUPPORT="-x")
    lines = _lines(_bar(length=200, b=5, h=5), strut, "PETG")
    assert lines["Load"][0] == "ok"                      # 0.8 MPa of compression is nothing
    lvl, msg = lines["Buckling"]
    i = 5**4 / 12
    n_cr = math.pi**2 * 2550 * i / (2 * 200) ** 2        # cantilever: K = 2
    assert lvl == "fail"
    assert float(msg.split("N_cr ")[1].split(" N")[0]) == pytest.approx(n_cr, rel=0.05)


def test_a_stocky_strut_does_not_buckle():
    stub = _mod(LOADS=[{"kg": 2, "at": (30, 0, 5), "dir": "-x", "class": "short"}], SUPPORT="-x")
    assert "Buckling" not in _lines(_bar(length=30), stub, "PETG")


def test_a_pull_does_not_buckle():
    tie = _mod(LOADS=[{"kg": 2, "at": (200, 0, 2.5), "dir": "+x", "class": "short"}], SUPPORT="-x")
    assert "Buckling" not in _lines(_bar(length=200, b=5, h=5), tie, "PETG")


def test_a_thin_cap_past_the_load_does_not_count_for_buckling():
    # a stocky strut loaded at x = 60, with a 1 x 1 mm pin beyond the load (a rounded or chamfered tip):
    # the pin carries no force, so the weakest compressed section is the strut's own
    mesh = shape_to_mesh(Pos(30, 0, 5) * Box(60, 10, 10) + Pos(70, 0, 5) * Box(20, 1, 1))
    strut = _mod(LOADS=[{"kg": 2, "at": (60, 0, 5), "dir": "-x", "class": "short"}], SUPPORT="-x")
    lvl, msg = _lines(mesh, strut, "PETG")["Buckling"]
    assert lvl == "ok"
    assert float(msg.split("slenderness ")[1].split(":")[0]) < 80   # the 10 x 10 strut's, not the pin's (~550)


def test_two_supports_use_k_one():
    beam = _mod(LOADS=[{"kg": 0.5, "at": (100, 0, 2.5), "dir": "-x", "class": "short"}], SUPPORT=("-x", "+x"))
    lvl, msg = _lines(_bar(length=200, b=5, h=5), beam, "PETG")["Buckling"]
    n_cr = math.pi**2 * 2550 * (5**4 / 12) / 200 ** 2
    assert float(msg.split("N_cr ")[1].split(" N")[0]) == pytest.approx(n_cr, rel=0.05)


# --- phase 7a: shell + infill -----------------------------------------------------------

from cadlib import shell as sh  # noqa: E402


def _shell(infill, wall=1.0, top=1.0, bottom=1.0):
    return sh.Shell(2, wall, top, bottom, infill, 1.0 if infill >= 1 else infill ** 2, "test")


def _factor_with(shell, mod=None, mesh=None, print_down=None):
    r = Report()
    ld.check_loads(r, ld.loads_of(mod or _mod(**CANTI)), mesh if mesh is not None else _bar(), "PETG",
                   print_down, shell=shell)
    lines = {c.name: (c.level, c.message) for c in r.checks}
    return float(lines["Load"][1].split("safety ×")[1].split(" ")[0]), lines


def test_a_solid_shell_equals_the_old_result():
    light = _mod(LOADS=[{"kg": 0.1, "at": (100, 0, 10), "dir": "-z"}], SUPPORT="-x")
    old, _ = _factor_with(None, light)
    solid, _ = _factor_with(_shell(1.0), light)
    assert solid == pytest.approx(old, rel=0.02)


def test_a_sparse_bar_is_weaker_by_its_hollow_section():
    light = _mod(LOADS=[{"kg": 0.1, "at": (100, 0, 10), "dir": "-z"}], SUPPORT="-x")
    solid, _ = _factor_with(None, light)
    sparse, lines = _factor_with(_shell(0.15), light)
    n = 0.15 ** 2
    i_tr = 10**4 / 12 - (1 - n) * 8**4 / 12            # 1 mm walls and skins round an 8 x 8 core
    assert sparse == pytest.approx(solid * i_tr / (10**4 / 12), rel=0.03)
    assert "infill" in lines["Shell"][1] and lines["Shell"][0] == "info"


def test_thin_skins_matter_more_than_thin_walls_for_a_lying_bar():
    light = _mod(LOADS=[{"kg": 0.1, "at": (100, 0, 10), "dir": "-z"}], SUPPORT="-x")
    thin_skins, _ = _factor_with(_shell(0.15, wall=2.0, top=0.6, bottom=0.6), light)
    thin_walls, _ = _factor_with(_shell(0.15, wall=0.6, top=2.0, bottom=2.0), light)
    assert thin_skins < thin_walls                      # the load bends it about Y: the skins carry it


def test_shell_from_the_goal():
    s = sh.shell_of({"goal": "strength"}, P)
    assert (s.walls, s.infill) == (3, 0.25)
    assert s.top_mm == pytest.approx(7 * P.layer_mm) and s.bottom_mm == pytest.approx(5 * P.layer_mm)
    assert sh.shell_of({"goal": ["speed", "strength"]}, P).infill == pytest.approx(0.05)   # the weakest
    assert sh.shell_of({"walls": 5, "infill_pct": 60}, P).walls == 5
    assert sh.shell_of({}, P).source.startswith("balanced")
    assert sh.side_depth(2, P) == pytest.approx(1.611 / 2, abs=0.01)   # half the sliced 4-line wall


def test_an_unknown_goal_is_named():
    s = sh.shell_of({"goal": "mystery"}, P)
    assert s.source.startswith("balanced") and "mystery" in s.source


# --- phase 7b: load cases ---------------------------------------------------------------------------

SHELF = [{"kg": 2, "at": (33, 0, 10), "dir": "-z", "class": "short", "case": "third"},
         {"kg": 2, "at": (66, 0, 10), "dir": "-z", "class": "short", "case": "two-thirds"},
         {"kg": 2, "at": (100, 0, 10), "dir": "-z", "class": "short", "case": "tip"}]


def test_cases_are_parsed_and_grouped():
    loads, _ = ld.loads_of(_mod(LOADS=SHELF + [{"kg": 0.5, "at": (50, 0, 10), "dir": "-z", "class": "held"}],
                                SUPPORT="-x"))
    groups = dict(ld.cases_of(loads))
    assert sorted(groups) == ["third", "tip", "two-thirds"]
    assert all(len(g) == 2 for g in groups.values())                 # the shared load joins every case
    plain = ld.loads_of(_mod(**CANTI))[0]
    ((name, group),) = ld.cases_of(plain)
    assert name is None and len(group) == len(plain)


def test_the_worst_case_decides_and_is_named():
    lines = _lines(_bar(), _mod(LOADS=SHELF, SUPPORT="-x"), "PETG")
    tip_alone = _lines(_bar(), _mod(LOADS=[{k: v for k, v in SHELF[2].items() if k != "case"}], SUPPORT="-x"), "PETG")
    lvl, msg = lines["Load"]
    assert 'case "tip"' in msg and "worst of 3" in msg
    assert msg.split("σ ")[1].split(" MPa")[0] == tip_alone["Load"][1].split("σ ")[1].split(" MPa")[0]
    assert lvl == tip_alone["Load"][0]


def test_cases_do_not_add_up():
    together = _lines(_bar(), _mod(LOADS=[{k: v for k, v in l.items() if k != "case"} for l in SHELF],
                                   SUPPORT="-x"), "PETG")
    apart = _lines(_bar(), _mod(LOADS=SHELF, SUPPORT="-x"), "PETG")
    s = lambda lines: float(lines["Load"][1].split("σ ")[1].split(" MPa")[0])
    assert s(together) > 1.5 * s(apart)


@pytest.mark.parametrize("case", ["", 3, None])
def test_a_bad_case_name_is_refused(case):
    with pytest.raises(ValueError, match="case"):
        ld.loads_of(_mod(LOADS=[{"kg": 1, "at": (100, 0, 10), "dir": "-z", "case": case}], SUPPORT="-x"))


def test_a_load_outside_the_part_is_named_by_its_place_in_loads():
    mod = _mod(LOADS=[{"kg": 1, "at": (50, 0, 10), "dir": "-z", "case": "a"},
                      {"kg": 1, "at": (150, 0, 10), "dir": "-z", "case": "b"}], SUPPORT="-x")
    with pytest.raises(ValueError, match=r"LOADS\[1\]"):
        _lines(_bar(), mod)


def test_a_contact_zone_is_parsed_and_checked():
    def one(**kw):
        (load,), _ = ld.loads_of(_mod(LOADS=[{"kg": 1, "at": (100, 0, 10), "dir": "-z", **kw}], SUPPORT="-x"))
        return load

    assert one().contact is None                                   # a point, as before
    assert one(contact={"length": 80}).contact == ("pad", 80.0)    # pad is the default kind
    assert one(contact={"kind": "eye", "d": 5}).contact == ("eye", 5.0)
    assert one(contact={"kind": "face", "size": 12}).contact == ("face", 12.0)
    for bad in ({"kind": "hook", "d": 5}, {"kind": "eye", "length": 5}, {"length": 0}, {"length": True}, "pad"):
        with pytest.raises(ValueError, match="contact"):
            one(contact=bad)
