"""Stage 3: fastener tools have the right sizes and follow the profile."""

import math

import numpy as np
import pytest
from build123d import Box, Pos

from cadlib import fasteners as f
from cadlib import magnets as mg
from cadlib import shafts as sh
from cadlib.config import load_profile
from cadlib.export import shape_to_mesh
from cadlib.preview import section_loops

P = load_profile()


def _hole_diameters(part, z):
    """Diameters (along X) of every contour of the body's section by the plane Z=z."""
    loops = section_loops(shape_to_mesh(part), "z", z)
    return sorted(round(float(np.ptp(loop[:, 0])), 2) for loop in loops)


def _block_minus(tool, top=10.0):
    return Pos(0, 0, top / 2) * Box(30, 30, top) - Pos(0, 0, top) * tool


@pytest.mark.parametrize("size", list(f.METRIC))
def test_clearance_hole_diameter(size):
    expected = f.METRIC[size].clear_fine + P.hole_clearance_mm
    body = _block_minus(f.clearance_hole(size, 10, P))
    assert _hole_diameters(body, 5)[0] == pytest.approx(expected, abs=0.05)


def test_counterbore_m4():
    m = f.METRIC["M4"]
    body = _block_minus(f.counterbore_hole("M4", 10, P))
    assert _hole_diameters(body, 9.5)[0] == pytest.approx(m.cbore_d + P.hole_clearance_mm, abs=0.05)
    assert _hole_diameters(body, 3)[0] == pytest.approx(m.clear_fine + P.hole_clearance_mm, abs=0.05)


def test_countersunk_is_90_degrees():
    m = f.METRIC["M3"]
    head = m.csk_d + P.hole_clearance_mm
    body = _block_minus(f.countersunk_hole("M3", 10, P))
    # At 0.5 mm deep a 90° cone is already 1 mm (2 × 0.5) narrower than the head.
    assert _hole_diameters(body, 9.5)[0] == pytest.approx(head - 1.0, abs=0.08)


def test_nut_pocket_across_flats_and_slot():
    m = f.METRIC["M3"]
    s = m.nut_s + P.slide_fit_mm
    body = _block_minus(f.nut_pocket("M3", P))
    loops = section_loops(shape_to_mesh(body), "z", 9)
    hexagon = min(loops, key=lambda loop: np.ptp(loop[:, 0]))
    assert np.ptp(hexagon[:, 1]) == pytest.approx(s, abs=0.05)                 # across flats: along Y
    assert np.ptp(hexagon[:, 0]) == pytest.approx(2 * s / math.sqrt(3), abs=0.05)  # across corners: along X

    slotted = _block_minus(f.nut_pocket("M3", P, slot=20))
    assert slotted.volume < body.volume


def test_insert_hole_depth_and_override():
    tool = f.insert_hole("M3", P, hole_d=4.2, length=5.0)
    lo = tool.bounding_box().min
    assert lo.Z == pytest.approx(-6.0, abs=0.02)          # length + 1 mm spare
    body = _block_minus(tool)
    assert _hole_diameters(body, 6)[0] == pytest.approx(4.2, abs=0.05)


def test_wood_screw_countersink():
    body = _block_minus(f.wood_screw_countersunk_hole(6.0, 10, P))
    assert _hole_diameters(body, 5)[0] == pytest.approx(6.0 + f.WOOD_SCREW_CLEARANCE + P.hole_clearance_mm, abs=0.05)
    # At 1 mm deep a 90° cone is 2 mm narrower than the Ø12 head (+ clearance).
    assert _hole_diameters(body, 9)[0] == pytest.approx(12.0 + P.hole_clearance_mm - 2.0, abs=0.08)
    with pytest.raises(ValueError, match="head_d"):
        f.wood_screw_countersunk_hole(7.0, 10, P)


def test_unknown_size():
    with pytest.raises(ValueError, match="M8"):
        f.clearance_hole("M8", 5, P)


def test_insert_without_sizes_asks_for_a_measurement():
    with pytest.raises(ValueError, match="measure"):
        f.insert_hole("M6", P)
    assert f.insert_hole("M6", P, hole_d=8.0, length=12.7).volume > 0


# --- sizes with the profile's clearance, so models never add it by hand ----------------------------

def test_clearance_sizes_follow_the_profile():
    m = f.METRIC["M4"]
    assert f.clearance_d("M4", P) == pytest.approx(m.clear_fine + P.hole_clearance_mm)
    assert f.cbore_d("M4", P) == pytest.approx(m.cbore_d + P.hole_clearance_mm)
    assert f.csk_d("M4", P) == pytest.approx(m.csk_d + P.hole_clearance_mm)
    assert f.nut_flats("M4", P) == pytest.approx(m.nut_s + P.slide_fit_mm)
    assert f.nut_corners("M4", P) == pytest.approx(2 * (m.nut_s + P.slide_fit_mm) / math.sqrt(3))
    assert f.wood_clearance_d(4.0, P) == pytest.approx(4.0 + f.WOOD_SCREW_CLEARANCE + P.hole_clearance_mm)
    assert f.wood_head_d(4.0, P) == pytest.approx(f.WOOD_SCREW_HEAD[4.0] + P.hole_clearance_mm)
    assert f.wood_head_d(4.0, P, head_d=7.5) == pytest.approx(7.5 + P.hole_clearance_mm)
    with pytest.raises(ValueError, match="head_d"):
        f.wood_head_d(7.0, P)


def test_tools_are_cut_to_the_same_sizes():
    body = _block_minus(f.clearance_hole("M4", 10, P))
    assert _hole_diameters(body, 5)[0] == pytest.approx(f.clearance_d("M4", P), abs=0.05)
    body = _block_minus(f.counterbore_hole("M4", 10, P))
    assert _hole_diameters(body, 9.5)[0] == pytest.approx(f.cbore_d("M4", P), abs=0.05)
    nut = f.nut_pocket("M4", P).bounding_box()
    assert (nut.size.X, nut.size.Y) == pytest.approx((f.nut_corners("M4", P), f.nut_flats("M4", P)), abs=0.02)


# --- print-aware holes: teardrop roofs (`up`), bridges over pockets on the bed, entry chamfer --------

UP = (0.0, 1.0, 0.0)


def _steepest_ceiling(tool, up=UP) -> float:
    """The largest cos between a tool face's outward normal and `up`: 1 is a flat ceiling over the
    cavity, cos 45° (0.707) is the steepest roof that prints without support."""
    mesh = shape_to_mesh(tool)
    return float((mesh.face_normals @ np.asarray(up)).max())


ROUND_TOOLS = {
    "clearance": lambda up: f.clearance_hole("M4", 10, P, up=up),
    "counterbore": lambda up: f.counterbore_hole("M4", 12, P, up=up),
    "countersunk": lambda up: f.countersunk_hole("M4", 10, P, up=up),
    "wood": lambda up: f.wood_screw_countersunk_hole(4.0, 10, P, up=up),
    "self_tap": lambda up: f.self_tap_hole("M3", 8, up=up),
    "insert": lambda up: f.insert_hole("M3", P, up=up),
}


@pytest.mark.parametrize("name", list(ROUND_TOOLS))
def test_up_gives_every_round_tool_a_45_degree_roof(name):
    plain, roofed = ROUND_TOOLS[name](None), ROUND_TOOLS[name](UP)
    assert _steepest_ceiling(plain) > 0.99                     # today's hole: a flat top
    assert _steepest_ceiling(roofed) < 0.72                    # no face over 45° from vertical
    assert roofed.is_valid and roofed.volume > plain.volume
    # the roof grows only towards `up`: the other sides stay as they were
    a, b = plain.bounding_box(), roofed.bounding_box()
    assert (b.min.Z, b.max.Z) == pytest.approx((a.min.Z, a.max.Z), abs=0.01)
    assert b.min.Y == pytest.approx(a.min.Y, abs=0.02) and b.min.Z == pytest.approx(a.min.Z, abs=0.02)
    assert b.max.Y > a.max.Y


def test_teardrop_apex_is_r_root_2():
    d = f.METRIC["M4"].clear_fine + P.hole_clearance_mm
    tool = f.clearance_hole("M4", 10, P, up=(1.0, 0.0, 0.0))
    bb = tool.bounding_box()
    assert bb.max.X == pytest.approx(d / 2 * math.sqrt(2), abs=0.02)
    assert bb.size.Y == pytest.approx(d, abs=0.02)


def test_up_must_lie_across_the_hole():
    with pytest.raises(ValueError, match="up"):
        f.clearance_hole("M4", 10, P, up=(0, 0, 1))


def test_nut_pocket_up_roofs_its_top_flat_and_refuses_a_slot():
    m = f.METRIC["M3"]
    s = m.nut_s + P.slide_fit_mm
    pocket = f.nut_pocket("M3", P, up=UP)
    bb = pocket.bounding_box()
    assert bb.min.Y == pytest.approx(-s / 2, abs=0.02)                         # a flat on the bottom
    assert bb.max.Y == pytest.approx(s / 2 + s / math.sqrt(3) / 2, abs=0.02)   # the roof's apex over the top flat
    assert bb.size.X == pytest.approx(2 * s / math.sqrt(3), abs=0.02)          # corners at the sides
    plain = f.nut_pocket("M3", P).bounding_box()
    assert (bb.min.Z, bb.max.Z) == pytest.approx((plain.min.Z, plain.max.Z), abs=0.01)   # same depth, from Z=0 down
    assert _steepest_ceiling(pocket) < 0.72
    with pytest.raises(ValueError, match="slot"):
        f.nut_pocket("M3", P, up=UP, slot=10)


def _section_size(tool, z):
    loops = section_loops(shape_to_mesh(tool), "z", z)
    assert len(loops) == 1, f"{len(loops)} contours at z={z}"
    return float(np.ptp(loops[0][:, 0])), float(np.ptp(loops[0][:, 1]))


def test_stepped_bridge_over_a_counterbore():
    m = f.METRIC["M3"]
    hole_d, cb_d = m.clear_fine + P.hole_clearance_mm, m.cbore_d + P.hole_clearance_mm
    hd, L = m.head_h + P.layer_mm, P.layer_mm
    tool = f.counterbore_hole("M3", 10, P, bridge="stepped")
    x, y = _section_size(tool, -hd - L / 2)                   # first layer: a slot across the counterbore
    assert x == pytest.approx(cb_d, abs=0.05) and y == pytest.approx(hole_d, abs=0.05)
    x, y = _section_size(tool, -hd - 1.5 * L)                 # second layer: a square
    assert x == pytest.approx(hole_d, abs=0.05) and y == pytest.approx(hole_d, abs=0.05)
    x, y = _section_size(tool, -hd - 5 * L)                   # then the round hole
    assert x == pytest.approx(hole_d, abs=0.05)
    assert tool.volume > f.counterbore_hole("M3", 10, P).volume


def test_sacrificial_bridge_leaves_a_two_layer_membrane():
    m = f.METRIC["M3"]
    hd, L = m.head_h + P.layer_mm, P.layer_mm
    tool = f.counterbore_hole("M3", 10, P, bridge="sacrificial")
    assert len(tool.solids()) == 2
    assert section_loops(shape_to_mesh(tool), "z", -hd - L) == []


def test_stepped_bridge_over_a_nut_pocket():
    m = f.METRIC["M3"]
    hole_d, s = m.clear_fine + P.hole_clearance_mm, m.nut_s + P.slide_fit_mm
    depth, L = m.nut_m + P.layer_mm, P.layer_mm
    tool = f.nut_pocket("M3", P, bridge="stepped")
    x, y = _section_size(tool, -depth - L / 2)
    assert x == pytest.approx(2 * s / math.sqrt(3), abs=0.05) and y == pytest.approx(hole_d, abs=0.05)
    x, y = _section_size(tool, -depth - 1.5 * L)
    assert x == pytest.approx(hole_d, abs=0.05) and y == pytest.approx(hole_d, abs=0.05)


def test_bridge_values_and_bridge_with_up_are_refused():
    with pytest.raises(ValueError, match="stepped"):
        f.counterbore_hole("M3", 10, P, bridge="drill")
    with pytest.raises(ValueError, match="bridge"):
        f.counterbore_hole("M3", 10, P, up=UP, bridge="stepped")


def test_chamfer_ring_default_grows_with_the_hole():
    assert f.chamfer_ring(3.0).bounding_box().size.X == pytest.approx(3.0 + 2 * 0.6, abs=0.05)
    assert f.chamfer_ring(10.0).bounding_box().size.X == pytest.approx(10.0 + 2 * 1.0, abs=0.05)
    assert f.chamfer_ring(10.0, 0.4).bounding_box().size.X == pytest.approx(10.0 + 2 * 0.4, abs=0.05)


# --- vent grooves ------------------------------------------------------------------


def _cut(tool, size=30.0, h=20.0):
    return Pos(0, 0, -h / 2) * Box(size, size, h) - tool


@pytest.mark.parametrize("make", [
    lambda vent: f.insert_hole("M3", P, vent=vent),
    lambda vent: mg.pocket(mg.magnet("6x2"), P, vent=vent),
    lambda vent: sh.bore(sh.shaft("pot-6d"), P, 8.0, vent=vent),
], ids=["insert", "magnet", "shaft"])
def test_vent_groove_runs_from_the_mouth_to_the_bottom(make):
    plain, vented = make(False), make(True)
    w = f.vent_width(P)
    assert vented.volume > plain.volume + 0.5 * w * w * 1.0
    lo, hi = vented.bounding_box().min, vented.bounding_box().max
    assert lo.Z == pytest.approx(plain.bounding_box().min.Z, abs=0.02) and hi.Z >= -0.001  # mouth to bottom
    assert _cut(vented).is_valid


def test_vent_width_is_two_lines_at_least_a_millimetre():
    assert f.vent_width(P) == pytest.approx(1.0)
    assert f.vent_width(load_profile(nozzle=0.8)) == pytest.approx(1.6)
# --- checks for _validate --------------------------------------------------------------


def test_check_engagement_wants_two_diameters():
    f.check_engagement("M3", 6.0)
    with pytest.raises(ValueError, match="engages 5 mm: at least 6"):
        f.check_engagement("M3", 5.0)


def test_unknown_self_tap_size_is_refused_in_english():
    with pytest.raises(ValueError, match=r"self-tapping pilot for M7 isn't described, there are: M2, "):
        f.self_tap_hole("M7", 10.0)


def test_short_self_tap_pilot_is_noted():
    from cadlib.style.log import drain

    drain()
    f.self_tap_hole("M3", 6.0)
    assert drain() == []
    f.self_tap_hole("M3", 4.0)
    (n,) = drain()
    assert n.level == "warn" and "under 2 × d = 6 mm" in n.message


def test_screw_access_finds_the_nearest_wall_on_the_drivers_way():
    # a plate with a wall 10 mm tall standing 9 mm from the screw's axis, screw going down (-Z) at the origin
    plate = Pos(0, 0, -2.5) * Box(60, 60, 5)
    wall = Pos(9 + 1.5, 0, 5) * Box(3, 60, 10)
    body = plate + wall
    free = f.screw_clearance(body, (0, 0, 0), (0, 0, -1))
    assert free == pytest.approx(9.0, abs=0.3)
    with pytest.raises(ValueError, match="a wall 9.0 mm from its axis"):
        f.check_screw_access(body, (0, 0, 0), (0, 0, -1), "M3")
    f.check_screw_access(plate, (0, 0, 0), (0, 0, -1), "M3")          # open plate: fine
    f.check_screw_access(Pos(20, 0, 0) * body, (0, 0, 0), (0, 0, -1), "M3")   # wall 29 mm away: fine


def test_a_counterbore_below_the_mouth_is_not_in_the_way():
    plate = Pos(0, 0, -5) * Box(60, 60, 10)
    body = plate - f.counterbore_hole("M3", 10, P)
    f.check_screw_access(body, (0, 0, 0), (0, 0, -1), "M3")
