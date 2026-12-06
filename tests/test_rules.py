"""The part compiler's geometry rules (cadlib.rules): bed chamfer and teardrop holes."""

import math

import pytest
from build123d import Axis, Box, Cylinder, Pos, Rot

import cad
from cadlib import fasteners, finish, roles, rules
from cadlib.config import load_profile


@pytest.fixture
def profile():
    return load_profile()


def test_bed_chamfer_on_a_plain_box(profile):
    out, lines = rules.apply_rules(Box(20, 20, 10), (0, 0, -1), [], profile, frozenset())
    assert out.volume == pytest.approx(20 * 20 * 10 - 4 * 20 * profile.bed_chamfer_mm**2 / 2, rel=0.01)
    assert any(l.startswith("bed chamfer") for l in lines)
    assert "bed chamfer 0.4 mm on 4 edges" in lines


def test_no_bed_chamfer_next_to_a_mating_face(profile):
    part = Box(20, 20, 10)
    side = part.faces().sort_by(Axis.X)[-1]               # the face at X = +10
    roles.mark(side, "mating", "slide")
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, frozenset())
    assert any(l.startswith("bed chamfer 0.4 mm on 3 edges") for l in lines)
    s = profile.bed_chamfer_mm / 4
    assert out.is_inside((10 - s, 0, -5 + s))             # the mating face's bed edge stays sharp
    assert not out.is_inside((-10 + s, 0, -5 + s))        # the opposite one is chamfered


def test_no_bed_chamfer_at_a_mating_hole(profile):
    part = Pos(0, 0, 5) * Box(30, 20, 10) - Pos(0, 0, 10) * fasteners.clearance_hole("M3", 10, profile)
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, frozenset())
    assert "bed chamfer 0.4 mm on 4 edges, 1 edge next to mating or thread faces left sharp" in lines


def test_existing_bed_chamfer_is_not_chamfered_again(profile):
    once, _ = rules.apply_rules(Box(20, 20, 10), (0, 0, -1), [], profile, frozenset({"teardrop"}))
    _, lines = rules.apply_rules(once, (0, 0, -1), [], profile, frozenset({"teardrop"}))
    assert not any(l.startswith("bed chamfer 0.4 mm on") for l in lines)


def test_teardrop_on_a_horizontal_hole(profile):
    part = Box(20, 20, 20) - Rot(0, 90, 0) * Cylinder(3, 20)
    out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, frozenset({"bed_chamfer"}))
    assert out.volume < part.volume
    assert "teardrop on 1 hole" in lines
    roof = 3**2 * (1 - math.pi / 4) * 20                   # a 45 deg roof over a circle of radius 3
    assert part.volume - out.volume == pytest.approx(roof, rel=0.01)
    assert not out.is_inside((0, 0, 3.5))                  # the roof points up, against `down`
    assert out.is_inside((0, 0, -3.5))


def test_teardrop_points_against_down(profile):
    part = Box(20, 20, 20) - Rot(0, 90, 0) * Cylinder(3, 20)
    out, lines = rules.apply_rules(part, (0, 1, 0), [], profile, frozenset({"bed_chamfer"}))
    assert "teardrop on 1 hole" in lines
    assert not out.is_inside((0, -3.5, 0)) and out.is_inside((0, 3.5, 0))


def test_vertical_and_large_holes_left_alone(profile):
    vertical = Box(20, 20, 20) - Cylinder(3, 20)
    big = Box(40, 40, 40) - Rot(0, 90, 0) * Cylinder(profile.teardrop_max_d_mm / 2 + 1, 40)
    for part in (vertical, big):
        out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, frozenset({"bed_chamfer"}))
        assert out.volume == pytest.approx(part.volume)
        assert not any(l.startswith("teardrop on") for l in lines)


def test_existing_up_teardrop_left_alone(profile):
    # The tool runs down its Z; turned about Y by 90 deg it runs along X, its own -X then points up.
    tool = fasteners.clearance_hole("M3", 20, profile, up=(-1, 0, 0)).rotate(Axis.Y, 90)
    part = Box(20, 20, 20) - Pos(10, 0, 0) * tool
    _, lines = rules.apply_rules(part, (0, 0, -1), [], profile, frozenset({"bed_chamfer"}))
    assert not any(l.startswith("teardrop on") for l in lines)


def test_thread_hole_left_alone(profile):
    from cadlib import threads

    tube = threads.internal_thread_tube(16, 10, 1.5, 20, p=profile)      # along Z from 0 to 20
    part = Box(20, 30, 30) - Rot(0, 90, 0) * Cylinder(8, 20) + Rot(0, 90, 0) * Pos(0, 0, -10) * tube
    marks = roles.drain()
    _, lines = rules.apply_rules(part, (0, 0, -1), marks, profile, frozenset({"bed_chamfer"}))
    assert not any(l.startswith("teardrop on") for l in lines)


def test_roof_through_a_thin_wall_skipped(profile):
    part = Box(20, 20, 8) - Rot(0, 90, 0) * Pos(0, 0, 0) * Cylinder(3, 20)   # 1 mm of wall above the hole
    out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, frozenset({"bed_chamfer"}))
    assert out.volume == pytest.approx(part.volume)
    assert any(l.startswith("teardrop skipped on 1 hole") for l in lines)


def test_turned_part_uses_down(profile):
    _, lines = rules.apply_rules(Box(20, 10, 5), (1, 0, 0), [], profile, frozenset({"teardrop"}))
    assert "bed chamfer 0.4 mm on 4 edges" in lines


def test_refused_chamfer_keeps_geometry(profile, monkeypatch):
    monkeypatch.setattr(finish, "bevel", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("OCCT")))
    out, lines = rules.apply_rules(Box(20, 20, 10), (0, 0, -1), [], profile, frozenset())
    assert out.volume == pytest.approx(4000) and any("skipped" in l for l in lines)


def test_rules_off(profile):
    part = Box(20, 20, 10)
    out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, frozenset({"bed_chamfer", "teardrop"}))
    assert out.volume == pytest.approx(part.volume)
    assert "bed chamfer off (RULES_OFF)" in lines and "teardrop off (RULES_OFF)" in lines


def test_each_body_of_a_multi_body_part(profile):
    part = Pos(-20, 0, 5) * Box(10, 10, 10) + Pos(20, 0, 5) * Box(10, 10, 10)
    out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, frozenset({"teardrop"}))
    assert len(out.solids()) == 2
    assert "bed chamfer 0.4 mm on 8 edges" in lines


MODEL = (
    "from build123d import Box, Pos\n"
    "NAME = 'part'\n"
    "{extra}"
    "def build(p):\n"
    "    return Pos(0, 0, 5) * Box(20, 20, 10)\n"
)


def _folder(tmp_path, text: str):
    folder = tmp_path / "part"
    folder.mkdir()
    (folder / "model.py").write_text(text, encoding="utf-8")
    return folder


def test_unknown_rule_name_is_a_user_error(tmp_path, capsys):
    folder = _folder(tmp_path, MODEL.format(extra="RULES_OFF = {'bed_chamfr'}\n"))
    args = cad.argparse.Namespace(path=folder, section=None, print_ready=False, nozzle=None, material=None)
    with pytest.raises(cad.UserError, match="'bed_chamfr' is no rule"):
        cad._build(args, cad.load_model(folder))
    assert cad.main(["build", str(folder)]) == 2
    assert "Error: RULES_OFF: 'bed_chamfr' is no rule" in capsys.readouterr().out
    assert not (folder / "out" / "part.stl").exists()          # refused before the model is built


def test_build_reports_its_rules(tmp_path, capsys):
    folder = _folder(tmp_path, MODEL.format(extra=""))
    assert cad.main(["build", str(folder)]) == 0
    assert "[INFO] Rules: bed chamfer 0.4 mm on 4 edges" in capsys.readouterr().out


def test_build_with_rules_off_keeps_the_model(tmp_path, capsys):
    folder = _folder(tmp_path, MODEL.format(extra="RULES_OFF = {'bed_chamfer', 'teardrop'}\n"))
    assert cad.main(["build", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "[INFO] Rules: bed chamfer off (RULES_OFF)" in out


def test_mesh_part_skips_the_rules(tmp_path, capsys):
    folder = _folder(tmp_path, (
        "import trimesh\n"
        "NAME = 'part'\n"
        "def build(p):\n"
        "    mesh = trimesh.creation.box((20, 20, 10))\n"
        "    mesh.apply_translation((0, 0, 5))\n"
        "    return mesh\n"))
    assert cad.main(["build", str(folder)]) == 0
    assert "[INFO] Rules: geometry rules: mesh part, skipped" in capsys.readouterr().out


def test_each_piece_gets_the_rules(tmp_path, capsys):
    folder = _folder(tmp_path, (
        "from build123d import Align, Box\n"
        "NAME = 'part'\n"
        "def build(p):\n"
        "    low = (Align.MIN, Align.MIN, Align.MIN)\n"
        "    return [('a', Box(20, 20, 5, align=low), 1), ('b', Box(30, 10, 5, align=low), 1)]\n"))
    assert cad.main(["build", str(folder)]) == 0
    assert capsys.readouterr().out.count("[INFO] Rules: bed chamfer 0.4 mm on 4 edges") == 2


def test_expected_volume_delta_leaves_the_rules_out():
    import trimesh

    from cadlib.checks import Report, compare_to_original

    original = trimesh.creation.box((10, 10, 10))
    edited = trimesh.creation.box((10, 10, 9))                        # the edit: -100, the rules: -5 more
    edited.apply_scale((1, 1, (900 - 5) / 900))
    report = Report()
    compare_to_original(original, edited, report, expected_delta_mm3=-100, rules_delta_mm3=-5)
    (check,) = [c for c in report.checks if c.name == "7. Expected change"]
    assert check.level == "ok" and "the geometry rules' -5.0 mm³ left out" in check.message


@pytest.mark.parametrize("feature, holes", [("hole", 6), ("press", 7)])
def test_coupon_holes_stay_sharp_like_the_fits_they_calibrate(profile, feature, holes):
    from cadlib import coupon

    made = coupon.make(feature, profile)
    _, lines = rules.apply_rules(made.body, (0, 0, -1), roles.drain(), profile, frozenset({"teardrop"}))
    assert lines[0].endswith(f"{holes} edges next to mating or thread faces left sharp")


def test_press_hole_left_round_clearance_hole_roofed(profile):
    """Ruling P23: a `free` clearance hole gets its roof, a `press` (or `slide`) hole stays round."""
    insert = fasteners.insert_hole("M3", profile)                     # press, 4.0 mm, blind
    clearance = fasteners.clearance_hole("M3", 30, profile)            # free, through
    part = (Box(30, 20, 20) - Pos(15, -5, 0) * Rot(0, 90, 0) * insert
            - Pos(15, 5, 0) * Rot(0, 90, 0) * clearance)              # both along X, entering at X = +15
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, frozenset({"bed_chamfer"}))
    assert "teardrop on 1 hole, 1 press/slide hole left round" in lines
    r = fasteners.clearance_d("M3", profile) / 2
    assert part.volume - out.volume == pytest.approx(r**2 * (1 - math.pi / 4) * 30, rel=0.01)
    assert not out.is_inside((0, 5, r + 0.3))                         # the clearance hole's roof
    assert out.is_inside((13, -5, 2.0 + 0.3))                         # above the insert hole: untouched


def test_only_a_press_hole_says_so(profile):
    part = Box(30, 20, 20) - Pos(15, 0, 0) * Rot(0, 90, 0) * fasteners.insert_hole("M3", profile)
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, frozenset({"bed_chamfer"}))
    assert out.volume == pytest.approx(part.volume)
    assert "teardrop: no horizontal hole to roof, 1 press/slide hole left round" in lines
