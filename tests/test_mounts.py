"""Mounts: board clamp, pipe clamp, bolt patterns of bought pads, ball, openGrid plate."""

import math

import pytest
from build123d import Cylinder, Pos

from cadlib import fasteners as f
from cadlib import mounts as mt
from cadlib.config import load_profile

P = load_profile()


def _vol(shape):
    return 0.0 if shape is None else shape.volume


# --- board clamp -----------------------------------------------------------------


def test_board_gap_is_thickness_plus_slide_fit():
    c = mt.board_clamp(18, P, screw="M5")
    g = 18 + P.slide_fit_mm
    z = 10
    assert not c.is_inside((5, g / 2 - 0.05, z)) and c.is_inside((5, g / 2 + 0.05, z))
    assert not c.is_inside((5, -g / 2 + 0.05, z)) and c.is_inside((5, -g / 2 - 0.05, z))
    assert len(c.solids()) == 1


def test_press_on_tip_closes_by_the_grip():
    c = mt.board_clamp(18, P)
    tip = 18 - mt.CLIP_GRIP
    x = mt.BOARD_DEPTH - mt.LIP_L / 2
    assert not c.is_inside((x, tip / 2 - 0.05, 10)) and c.is_inside((x, tip / 2 + 0.05, 10))
    # the tip's entry is chamfered: at the very tip the gap is the full one again
    assert not c.is_inside((mt.BOARD_DEPTH - 0.02, (18 + P.slide_fit_mm) / 2 - 0.1, 10))


def test_screw_variant_has_nut_pocket_and_hole():
    c = mt.board_clamp(18, P, screw="M5")
    m = f.metric("M5")
    g = 18 + P.slide_fit_mm
    y_out = -g / 2 - c_jaw(c)
    x, z = mt.BOARD_DEPTH / 2, mt.BOARD_WIDTH / 2
    assert not c.is_inside((x, y_out + 0.3, z))                           # the hole through the jaw
    assert not c.is_inside((x + m.nut_s / 2 - 0.2, -g / 2 - 0.3, z))      # the nut pocket


def c_jaw(c):
    return -(c.bounding_box().min.Y) - (18 + P.slide_fit_mm) / 2


def test_thin_jaw_refused():
    with pytest.raises(ValueError, match="jaw"):
        mt.board_clamp(18, P, jaw=0.5)


def test_bad_thickness_refused():
    with pytest.raises(ValueError, match="thickness"):
        mt.board_clamp(0, P)


# --- pipe clamp ------------------------------------------------------------------


@pytest.mark.parametrize("d", [8, 25, 50])
def test_snap_clamp_bore_and_opening(d):
    c = mt.pipe_clamp(d, P, kind="snap")
    r = (d + P.slide_fit_mm) / 2
    z = mt.PIPE_WIDTH / 2
    assert not c.is_inside((r - 0.05, 0, z)) and c.is_inside((r + 0.05, 0, z))
    half = 0.4 * d                                  # the opening is 0.8 d across at the bore
    y = math.sqrt(r * r - half * half) + 0.2
    assert not c.is_inside((half - 0.1, y, z)) and c.is_inside((half + 0.1, y, z))
    assert len(c.solids()) == 1
    assert _vol(c & Pos(0, 0, z) * Cylinder(d / 2, mt.PIPE_WIDTH + 2)) == pytest.approx(0, abs=1e-3)


@pytest.mark.parametrize("d", [8, 25, 50])
def test_split_clamp_halves_around_the_pipe(d):
    lower, upper = mt.pipe_clamp(d, P, kind="split", screw="M4")
    pipe = Pos(0, 0, mt.PIPE_WIDTH / 2) * Cylinder(d / 2, mt.PIPE_WIDTH + 2)
    assert _vol(lower & pipe) == pytest.approx(0, abs=1e-3)
    assert _vol(upper & pipe) == pytest.approx(0, abs=1e-3)
    assert _vol(lower & upper) == pytest.approx(0, abs=1e-3)
    assert lower.bounding_box().max.Y == pytest.approx(-mt.SPLIT_GAP / 2, abs=1e-6)
    assert len(lower.solids()) == 1 and len(upper.solids()) == 1


def test_split_clamp_screw_holes_line_up():
    lower, upper = mt.pipe_clamp(25, P, kind="split", screw="M4")
    x = mt.split_hole_x(25, P, "M4")
    z = mt.PIPE_WIDTH / 2
    hole = f.metric("M4").clear_fine + P.hole_clearance_mm
    for y in (-2, 2):
        half = lower if y < 0 else upper
        assert not half.is_inside((x, y, z))                    # the hole runs through both halves
        assert half.is_inside((x + hole / 2 + 0.3, y, z))       # with plastic beside it


def test_pipe_clamp_refusals():
    with pytest.raises(ValueError, match="kind"):
        mt.pipe_clamp(25, P, kind="glue")
    with pytest.raises(ValueError, match="wall"):
        mt.pipe_clamp(25, P, wall=0.3)


# --- bolt patterns -----------------------------------------------------------------


@pytest.mark.parametrize("name,screw,half", [("vesa-75", "M4", 37.5), ("vesa-100", "M4", 50.0)])
def test_vesa_patterns(name, screw, half):
    tool = mt.bolt_pattern(name, 5, P)
    hole = f.metric(screw).clear_fine + P.hole_clearance_mm
    assert len(tool.solids()) == 4
    for sx in (-1, 1):
        for sy in (-1, 1):
            assert tool.is_inside((sx * half, sy * half, -2.5))
            assert not tool.is_inside((sx * (half + hole / 2 + 0.2), sy * half, -2.5))


def test_amps_needs_a_screw_size():
    with pytest.raises(ValueError, match="screw"):
        mt.bolt_pattern("amps", 5, P)
    tool = mt.bolt_pattern("amps", 5, P, screw="M5")
    assert len(tool.solids()) == 4
    assert tool.is_inside((19, 15, -2.5)) and tool.is_inside((-19, -15, -2.5))


def test_camera_screw_hole_and_nut():
    tool = mt.bolt_pattern("camera", 8, P, nut=True)
    hole = f.thread("1/4-20").clear_fine + P.hole_clearance_mm
    assert hole == pytest.approx(6.747 + P.hole_clearance_mm)
    assert f.thread("1/4-20").nut_s == pytest.approx(7 / 16 * 25.4)
    assert tool.is_inside((hole / 2 - 0.1, 0, -4)) and not tool.is_inside((hole / 2 + 0.2, 0, -1))
    assert tool.is_inside((11.1125 / 2, 0, -8 + 1))                 # the nut pocket at the far face


def test_unknown_pattern_lists_known():
    with pytest.raises(ValueError, match="vesa-75"):
        mt.bolt_pattern("vesa-400", 5, P)


# --- ball ---------------------------------------------------------------------------


@pytest.mark.parametrize("size,d", [("1in", 25.4), ("1.5in", 38.1)])
def test_ball_size_and_45_cone(size, d):
    b = mt.ball(size, P, neck=8)
    r = d / 2
    zc = mt.ball_centre(size, neck=8)
    assert b.bounding_box().max.Z == pytest.approx(zc + r, abs=0.01)
    assert b.bounding_box().min.Z == pytest.approx(0, abs=1e-6)
    assert b.is_inside((r - 0.05, 0, zc)) and not b.is_inside((r + 0.05, 0, zc))
    # under the sphere a 45° cone: at the tangent circle and 2 mm below it, 2 mm narrower
    zt = zc - r / math.sqrt(2)
    assert b.is_inside((r / math.sqrt(2) - 0.05, 0, zt))
    assert b.is_inside((r / math.sqrt(2) - 2.1, 0, zt - 2)) and not b.is_inside((r / math.sqrt(2) - 1.9, 0, zt - 2))
    assert b.is_inside((r / 2 - 0.05, 0, 4)) and not b.is_inside((r / 2 + 0.05, 0, 4))   # neck Ø = d / 2
    assert len(b.solids()) == 1


def test_unknown_ball_refused():
    with pytest.raises(ValueError, match="1in"):
        mt.ball("2in", P)


# --- openGrid plate -------------------------------------------------------------------


def test_opengrid_plate():
    from cadlib import opengrid as og

    plate = mt.opengrid_plate(2, 1, P)
    bb = plate.bounding_box()
    assert bb.size.X == pytest.approx(2 * og.PITCH) and bb.size.Y == pytest.approx(og.PITCH)
    assert bb.min.Z == pytest.approx(-og.BACK_MM) and bb.max.Z == pytest.approx(og.SNAP_HEIGHT, abs=0.01)
    assert len(plate.solids()) == 1


def test_opengrid_plate_needs_a_cell():
    with pytest.raises(ValueError, match="cell"):
        mt.opengrid_plate(0, 1, P)


# --- review fixes -------------------------------------------------------------------


def test_board_screw_nut_bears_on_the_jaw():
    # the screw pushes the board +Y and the nut -Y: the pocket opens into the gap, so the nut
    # presses on the pocket's floor instead of out of an open mouth
    c = mt.board_clamp(18, P, screw="M5")
    g = 18 + P.slide_fit_mm
    m = f.metric("M5")
    x, z = mt.BOARD_DEPTH / 2, mt.BOARD_WIDTH / 2
    probe = (x + m.nut_s / 2 - 0.2, 0, z)
    assert not c.is_inside((probe[0], -g / 2 - 0.3, z))             # pocket at the inside face
    y_out = c.bounding_box().min.Y
    assert c.is_inside((probe[0], y_out + 0.3, z))                  # solid jaw behind the nut


def test_split_clamp_ear_keeps_a_wall_past_the_nut():
    for d in (8, 25, 50):
        lower, _ = mt.pipe_clamp(d, P, kind="split", screw="M4")
        corner = (f.metric("M4").nut_s + P.slide_fit_mm) / math.sqrt(3)   # the hex pocket's corner
        x_h = mt.split_hole_x(d, P, "M4")
        assert lower.bounding_box().max.X - (x_h + corner) >= P.min_wall_mm - 1e-6
        assert x_h - corner - (d + P.slide_fit_mm) / 2 >= P.min_wall_mm - 1e-6


def test_press_on_grip_is_a_real_interference():
    c = mt.board_clamp(18, P, grip=0.6)
    x = mt.BOARD_DEPTH - mt.LIP_L / 2
    tip = 18 - 0.6
    assert not c.is_inside((x, tip / 2 - 0.05, 10)) and c.is_inside((x, tip / 2 + 0.05, 10))
    assert mt.CLIP_GRIP > 5 * P.press_fit_mm
