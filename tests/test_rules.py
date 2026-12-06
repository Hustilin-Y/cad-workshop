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


def test_bed_chamfer_skipped_over_the_edge_cap(profile, monkeypatch):
    monkeypatch.setattr(rules, "BED_CHAMFER_MAX_EDGES", 3)
    out, lines = rules.apply_rules(Box(20, 20, 10), (0, 0, -1), [], profile, frozenset())
    assert out.volume == pytest.approx(4000)
    assert "bed chamfer skipped: 4 bed edges, over the limit of 3 (RULES_OFF to silence)" in lines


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


# --- sacrificial bridge -------------------------------------------------------------------------

ONLY_BRIDGE = frozenset({"bed_chamfer", "teardrop", "overhang_chamfer"})
ONLY_OVERHANG = frozenset({"bed_chamfer", "teardrop", "sacrificial_bridge"})


def _plate_with_counterbore(profile, entry_on_bed: bool, **kw):
    """A 30 x 30 x 10 plate on Z = 0 with an M3 counterbore entering from the bottom (on the bed)
    or from the top."""
    tool = fasteners.counterbore_hole("M3", 10, profile, **kw)
    plate = Pos(0, 0, 5) * Box(30, 30, 10)
    if entry_on_bed:
        return plate - Rot(180, 0, 0) * tool               # its entry at Z = 0, going up
    return plate - Pos(0, 0, 10) * tool


def test_upside_down_counterbore_gets_membrane(profile):
    part = _plate_with_counterbore(profile, entry_on_bed=True)
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, ONLY_BRIDGE, rules.drain_bridges())
    assert "sacrificial bridge on 1 counterbore (drill or push through after printing)" in lines
    d = fasteners.clearance_d("M3", profile)
    membrane = math.pi * (d / 2) ** 2 * 2 * profile.layer_mm
    assert out.volume - part.volume == pytest.approx(membrane, rel=0.05)
    step = fasteners.metric("M3").head_h + profile.layer_mm
    assert out.is_inside((0, 0, step + profile.layer_mm))       # the hole is closed above the step
    assert not out.is_inside((0, 0, step + 4 * profile.layer_mm))   # and open again further up


@pytest.mark.parametrize("bridge", ["stepped", "sacrificial"])
def test_counterbore_with_bridge_argument_left_alone(profile, bridge):
    part = _plate_with_counterbore(profile, entry_on_bed=True, bridge=bridge)
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, ONLY_BRIDGE, rules.drain_bridges())
    assert out.volume == pytest.approx(part.volume)
    assert not any(l.startswith("sacrificial bridge on") for l in lines)


def test_counterbore_facing_up_left_alone(profile):
    part = _plate_with_counterbore(profile, entry_on_bed=False)
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, ONLY_BRIDGE, rules.drain_bridges())
    assert out.volume == pytest.approx(part.volume)
    assert "sacrificial bridge: no upside-down counterbore" in lines


def test_two_counterbores_of_one_size_only_the_upside_down_one_bridged(profile):
    tool = fasteners.counterbore_hole("M3", 10, profile)
    part = (Pos(0, 0, 5) * Box(40, 20, 10) - Pos(-10, 0, 0) * Rot(180, 0, 0) * tool
            - Pos(10, 0, 10) * fasteners.counterbore_hole("M3", 10, profile))
    bridges = rules.drain_bridges()
    assert len(bridges) == 1                                   # the same tool twice registers once
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, ONLY_BRIDGE, bridges)
    assert "sacrificial bridge on 1 counterbore (drill or push through after printing)" in lines
    step = fasteners.metric("M3").head_h + profile.layer_mm
    assert out.is_inside((-10, 0, step + profile.layer_mm)) and not out.is_inside((10, 0, step + profile.layer_mm))


def test_upside_down_nut_pocket_gets_membrane(profile):
    pocket = fasteners.nut_pocket("M3", profile)
    hole = fasteners.clearance_hole("M3", 10, profile)
    part = Pos(0, 0, 5) * Box(30, 30, 10) - Rot(180, 0, 0) * pocket - Pos(0, 0, 10) * hole
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, ONLY_BRIDGE, rules.drain_bridges())
    assert "sacrificial bridge on 1 counterbore (drill or push through after printing)" in lines
    d = fasteners.clearance_d("M3", profile)
    assert out.volume - part.volume == pytest.approx(math.pi * (d / 2) ** 2 * 2 * profile.layer_mm, rel=0.05)


def test_plain_hole_into_a_ceiling_left_alone(profile):
    """A clearance hole of a candidate's size that opens into a cavity's ceiling is no counterbore."""
    tool = fasteners.counterbore_hole("M3", 10, profile)              # registers the candidate, facing up
    part = (Pos(0, 0, 10) * Box(40, 40, 20) - Pos(0, 0, 4) * Box(30, 30, 8)   # a cavity under the top
            - Pos(0, 0, 20) * fasteners.clearance_hole("M3", 12, profile) - Pos(15, 0, 20) * tool)
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, ONLY_BRIDGE, rules.drain_bridges())
    assert out.volume == pytest.approx(part.volume)


# --- overhang chamfer ---------------------------------------------------------------------------

def _cylinders(shape) -> int:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder

    return sum(BRepAdaptor_Surface(f.wrapped).GetType() == GeomAbs_Cylinder for f in shape.faces())


def _box_with_fillet(z_side: int, radius: float = 3.0):
    from build123d import fillet

    return fillet(_long_edge(Pos(0, 0, 10) * Box(30, 20, 20), z_side), radius)


def _long_edge(box, z_side: int):
    """The edge along X at Y = -10, at the bottom (z_side -1) or the top (+1)."""
    return min(box.edges().filter_by(Axis.X), key=lambda e: (-z_side * e.center().Z, e.center().Y))


def test_bottom_fillet_becomes_chamfer(profile):
    from build123d import chamfer

    part = _box_with_fillet(-1)
    out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, ONLY_OVERHANG)
    assert _cylinders(out) == _cylinders(part) - 1
    legs = 3.0 * rules.CONVEX_CHAMFER_FACTOR                 # tangent to the arc (ruling P25)
    box = Pos(0, 0, 10) * Box(30, 20, 20)
    chamfered = chamfer(_long_edge(box, -1), legs)
    assert out.volume == pytest.approx(chamfered.volume, rel=0.002)
    assert out.volume >= part.volume                          # never less than the filleted box
    assert "overhang chamfer on 1 fillet (r 3 mm: chamfer 1.76 mm)" in lines


def test_top_fillet_stays(profile):
    part = _box_with_fillet(+1)
    out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, ONLY_OVERHANG)
    assert out.volume == pytest.approx(part.volume) and _cylinders(out) == _cylinders(part)
    assert "overhang chamfer: no fillet facing down" in lines


def test_fillet_facing_down_when_turned(profile):
    part = _box_with_fillet(+1)                       # on top in the file, printed upside down
    out, lines = rules.apply_rules(part, (0, 0, 1), [], profile, ONLY_OVERHANG)
    assert _cylinders(out) == _cylinders(part) - 1


def test_defeaturing_failure_keeps_fillet(profile, monkeypatch):
    monkeypatch.setattr(rules, "_defeature", lambda *a, **k: None)
    part = _box_with_fillet(-1)
    out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, ONLY_OVERHANG)
    assert out.volume == pytest.approx(part.volume) and _cylinders(out) == _cylinders(part)
    assert any(l.startswith("overhang chamfer skipped on 1 fillet: OCCT refused, geometry unchanged") for l in lines)


def test_horizontal_hole_near_a_bottom_fillet_keeps_its_cylinder(profile):
    """Holes and bosses are no blends: a clearance hole (mating) and a plain horizontal hole near a
    bottom fillet keep their cylinders; the fillet alone turns into a chamfer."""
    part = (_box_with_fillet(-1) - Pos(0, -4, 4) * Rot(0, 90, 0) * Cylinder(1.5, 30)
            - Pos(15, 4, 4) * Rot(0, 90, 0) * fasteners.clearance_hole("M3", 30, profile))
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, ONLY_OVERHANG)
    assert "overhang chamfer on 1 fillet (r 3 mm: chamfer 1.76 mm)" in lines
    assert _cylinders(out) == _cylinders(part) - 1
    assert not out.is_inside((0, -4, 4)) and not out.is_inside((0, 4, 4))


def test_fillet_next_to_a_mating_face_stays(profile):
    part = _box_with_fillet(-1)
    side = part.faces().sort_by(Axis.Y)[0]                       # the face at Y = -10, tangent to the fillet
    roles.mark(side, "mating", "slide")
    out, lines = rules.apply_rules(part, (0, 0, -1), roles.drain(), profile, ONLY_OVERHANG)
    assert out.volume == pytest.approx(part.volume)
    assert "overhang chamfer: no fillet facing down, 1 next to mating or thread faces left round" in lines


def test_convex_chamfer_keeps_the_corner_wall(profile):
    """Ruling P25: an L whose outer rounding is concentric with its inner one (a wall of one thickness
    round the corner) keeps all of the filleted part's material, so the corner wall stays as thick."""
    from build123d import fillet

    t, ri = 5.0, 6.0
    body = Pos(20, 0, t / 2) * Box(40, 25, t) + Pos(t / 2, 0, 20) * Box(t, 25, 40)
    inner = min(body.edges().filter_by(Axis.Y), key=lambda e: abs(e.center().X - t) + abs(e.center().Z - t))
    body = fillet(inner, ri)
    outer = min(body.edges().filter_by(Axis.Y), key=lambda e: abs(e.center().X) + abs(e.center().Z))
    part = fillet(outer, ri + t)
    out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, ONLY_OVERHANG)
    assert any(l.startswith("overhang chamfer on 1 fillet (r 11 mm: chamfer 6.44 mm)") for l in lines)
    assert (part - out).volume < 1e-3                         # nothing of the filleted part is lost
    c = ri + t                                                # the roundings' common centre, on the diagonal
    probe = c - (ri + t - 0.1) / math.sqrt(2)                 # just inside the outer arc, mid corner
    assert out.is_inside((probe, 0, probe))


def test_chamfer_legs_tangent_to_the_arc():
    assert rules._chamfer_legs(3.0, math.pi / 2, convex=False) == 3.0
    assert rules._chamfer_legs(3.0, math.pi / 2, convex=True) == pytest.approx(3.0 * (2 - math.sqrt(2)))
    # an obtuse edge (a 60 deg arc): the chamfer's middle touches the arc's middle
    span, r = math.radians(60), 3.0
    legs = rules._chamfer_legs(r, span, convex=True)
    alpha = math.pi - span                                    # the angle between the two faces
    assert legs * math.cos(alpha / 2) == pytest.approx(r / math.sin(alpha / 2) - r)


def test_refused_batch_falls_back_tool_by_tool(profile, monkeypatch):
    """The roofs and the membranes go in all at once, else one by one: with the batch refused, each
    tool still goes in, and one refused alone is named."""
    real = rules._boolean
    monkeypatch.setattr(rules, "_boolean", lambda shape, tools, op: None if len(tools) > 1 else real(shape, tools, op))
    holes = Box(30, 20, 20) - Pos(0, -5, 0) * Rot(0, 90, 0) * Cylinder(2, 30) - Pos(0, 5, 0) * Rot(0, 90, 0) * Cylinder(2, 30)
    out, lines = rules.apply_rules(holes, (0, 0, -1), [], profile, frozenset({"bed_chamfer"}))
    assert "teardrop on 2 holes" in lines and out.volume < holes.volume

    tool = fasteners.counterbore_hole("M3", 10, profile)
    plate = Pos(0, 0, 5) * Box(40, 20, 10) - Pos(-10, 0, 0) * Rot(180, 0, 0) * tool - Pos(10, 0, 0) * Rot(180, 0, 0) * tool
    marks, bridges = roles.drain(), rules.drain_bridges()
    _, lines = rules.apply_rules(plate, (0, 0, -1), marks, profile, ONLY_BRIDGE, bridges)
    assert "sacrificial bridge on 2 counterbores (drill or push through after printing)" in lines

    monkeypatch.setattr(rules, "_boolean", lambda shape, tools, op: None)
    out, lines = rules.apply_rules(plate, (0, 0, -1), marks, profile, ONLY_BRIDGE, bridges)
    assert out.volume == pytest.approx(plate.volume)
    assert any(l.startswith("sacrificial bridge skipped on 2 counterbores: OCCT refused, geometry unchanged") for l in lines)


# --- the bed chamfer's one-by-one fallback is bounded (ruling P34) -----------------------------------

ONLY_BED = frozenset(set(rules.RULE_NAMES) - {"bed_chamfer"})


def _peg_plate(n: int) -> Box:
    """A 2 mm plate on 2n pegs of 2 x 2 x 1 mm standing on the bed, the first one 0.3 mm wide: too thin
    for the bed chamfer, so OCCT refuses the pegs' bottom edges at once. 8n bed edges."""
    body = Pos(0, 0, 2) * Box(4 * n + 4, 12, 2)
    pegs = [Pos(-2 * n + 4 * k + 2, y, 0.5) * Box(2, 2, 1) for k in range(n) for y in (-3, 3)]
    pegs[0] = Pos(-2 * n + 2, -3, 0.5) * Box(0.3, 2, 1)
    for peg in pegs:
        body = body + peg
    return body


def test_refused_bed_chamfer_over_the_one_by_one_limit_skips(profile, within_budget):
    """120 bed edges, one peg too thin: one by one took 8 s and left half the pegs partly chamfered.
    Over BED_CHAMFER_ONE_BY_ONE_MAX the part stays as it is and the line says why."""
    import time

    part = _peg_plate(15)
    t = time.perf_counter()
    out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, ONLY_BED)
    within_budget(time.perf_counter() - t, 4.0)
    assert out is part
    assert (f"bed chamfer skipped: OCCT refused 120 bed edges at once, over the one-by-one limit of "
            f"{rules.BED_CHAMFER_ONE_BY_ONE_MAX} (RULES_OFF to silence), geometry unchanged") in lines
    assert rules.run_rules(part, (0, 0, -1), [], profile, ONLY_BED).applied == {}


def test_refused_bed_chamfer_under_the_limit_goes_edge_by_edge(profile):
    part = _peg_plate(2)                                              # 16 bed edges
    out, lines = rules.apply_rules(part, (0, 0, -1), [], profile, ONLY_BED)
    assert lines[0].startswith("bed chamfer 0.4 mm on ") and " of 16 edges (OCCT: " in lines[0]
    assert out.volume < part.volume


# --- what the rules changed, for the manifest's "rules" key (ruling P37) ------------------------------

def test_run_rules_counts_what_it_changed(profile):
    part = Pos(0, 0, 10) * Box(30, 20, 20) - Pos(0, 0, 10) * Rot(0, 90, 0) * Cylinder(2, 30)
    result = rules.run_rules(part, (0, 0, -1), [], profile, frozenset())
    assert result.applied == {"bed_chamfer": {"edges": 4}, "teardrop": {"holes": 1}}
    assert "bed chamfer 0.4 mm on 4 edges" in result.lines and "teardrop on 1 hole" in result.lines
    assert list(result.applied) == [n for n in rules.RULE_NAMES if n in result.applied]


def test_run_rules_counts_nothing_without_a_change(profile):
    part = Box(20, 20, 10)
    assert rules.run_rules(part, (0, 0, -1), [], profile, frozenset(rules.RULE_NAMES)).applied == {}
    chamfered = rules.run_rules(part, (0, 0, -1), [], profile, frozenset({"teardrop"})).shape
    again = rules.run_rules(chamfered, (0, 0, -1), [], profile, frozenset({"teardrop"}))
    assert again.shape is chamfered and again.applied == {}


def test_merge_applied_adds_up_per_rule():
    merged = rules.merge_applied([{"bed_chamfer": {"edges": 4}}, {},
                                  {"teardrop": {"holes": 2}, "bed_chamfer": {"edges": 3}}])
    assert merged == {"bed_chamfer": {"edges": 7}, "teardrop": {"holes": 2}}
    assert rules.merge_applied([]) == {}
