"""Vessels: a revolved body from an outer profile, wall in lines, drainage, feet, saucer, reservoir."""

import math

import pytest

from cadlib import vessel as vs
from cadlib.config import load_profile

P = load_profile()
CYL = [(30, 0), (30, 50)]          # a straight cylinder Ø60 × 50


def _vol(shape):
    """Volume of a boolean result; an empty intersection comes back as None."""
    return 0.0 if shape is None else shape.volume


# --- body ---------------------------------------------------------------------


def test_profile_key_defaults_to_four_lines():
    assert P.watertight_lines == 4


def test_slicer_line_widths_in_the_profile():
    # Bambu Studio "Standard @BBL P2S" process profiles, classic wall generator
    assert (P.outer_wall_line_mm, P.inner_wall_line_mm) == (0.42, 0.45)
    p6 = load_profile(nozzle=0.6)
    assert (p6.outer_wall_line_mm, p6.inner_wall_line_mm) == (0.62, 0.62)


@pytest.mark.parametrize("lines,mm", [(2, 0.797), (4, 1.611), (6, 2.425)])
def test_wall_matches_the_sliced_perimeters(lines, mm):
    # sliced with Bambu Studio 02.09.01.70, 0.4 nozzle, 0.2 layer: these walls came out as 2, 4 and
    # 6 perimeters exactly, while 1.20 and 2.00 got a gap fill line in the middle
    assert vs.wall_thickness(lines, P) == pytest.approx(mm, abs=0.002)


def test_odd_line_counts_refused():
    with pytest.raises(ValueError, match="even"):
        vs.wall_thickness(3, P)
    with pytest.raises(ValueError, match="even"):
        vs.vessel(CYL, P, lines=5)


def test_wall_follows_the_nozzle():
    assert vs.vessel(CYL, P).wall == pytest.approx(vs.wall_thickness(4, P))
    p6 = load_profile(nozzle=0.6)
    # 0.62 lines, 0.3 layer: spacing 0.62 - 0.3 (1 - pi/4)
    s = 0.62 - 0.3 * (1 - math.pi / 4)
    assert vs.vessel(CYL, p6).wall == pytest.approx(0.62 + 3 * s)


def test_floor_default_and_minimum():
    v = vs.vessel(CYL, P)
    assert v.floor == pytest.approx(max(P.min_wall_mm, 5 * P.layer_mm))
    assert vs.vessel(CYL, P, floor=3).floor == 3
    with pytest.raises(ValueError, match="floor"):
        vs.vessel(CYL, P, floor=0.4)


def test_cylinder_volume_matches_formula():
    v = vs.vessel(CYL, P)
    expected = math.pi * 30**2 * 50 - math.pi * (30 - v.wall) ** 2 * (50 - v.floor)
    assert v.body.volume == pytest.approx(expected, rel=0.01)
    assert len(v.body.solids()) == 1 and v.body.is_valid


def test_one_line_refused():
    with pytest.raises(ValueError, match="2 lines"):
        vs.vessel(CYL, P, lines=1)


def test_outward_flare_past_45_refused_with_height():
    with pytest.raises(ValueError, match=r"45°.*z = 20"):
        vs.vessel([(30, 0), (30, 20), (45, 30)], P)


def test_inward_past_45_refused_too():
    # a wall of constant thickness tilted in overhangs on its inside face
    with pytest.raises(ValueError, match="45°"):
        vs.vessel([(30, 0), (30, 20), (15, 30)], P)


def test_45_flare_and_taper_build():
    flare = vs.vessel([(25, 0), (25, 10), (35, 20), (35, 40), (28, 47)], P)
    assert len(flare.body.solids()) == 1
    assert flare.height == pytest.approx(47)


def test_spline_bulge_past_45_refused():
    # every chord is within 45°, but the spline through them overshoots
    with pytest.raises(ValueError, match="45°"):
        vs.vessel([(20, 0), (20, 2), (40, 22), (40, 24)], P, spline=True)


def test_spline_vase_builds():
    v = vs.vessel([(25, 0), (32, 30), (28, 60), (22, 90), (26, 110)], P, spline=True)
    assert len(v.body.solids()) == 1 and v.body.is_valid
    assert v.body.bounding_box().max.Z == pytest.approx(110, abs=0.01)


def test_rim_with_no_room_refused():
    with pytest.raises(ValueError, match="rim"):
        vs.vessel([(30, 0), (30, 20), (2, 48)], P)


def test_points_must_rise():
    with pytest.raises(ValueError, match="rise"):
        vs.vessel([(30, 0), (30, 20), (32, 20)], P)
    with pytest.raises(ValueError, match="r > 0"):
        vs.vessel([(0, 0), (30, 20)], P)


# --- drainage, feet, saucer, double shell ---------------------------------------

from build123d import Pos  # noqa: E402

POT = [(30, 0), (30, 10), (40, 20), (40, 60)]


def test_drain_area_and_body():
    v = vs.drain(vs.vessel(CYL, P), P, holes=5, d=6)
    assert v.drain_area == pytest.approx(5 * math.pi * 9, rel=0.001)
    assert len(v.holes) == 5
    plain = vs.vessel(CYL, P).body.volume
    assert plain - v.body.volume == pytest.approx(5 * math.pi * 9 * v.floor, rel=0.02)


def test_drain_centre_hole():
    v = vs.drain(vs.vessel(CYL, P), P, holes=4, d=5, centre=True)
    assert len(v.holes) == 5 and v.drain_area == pytest.approx(5 * math.pi * 6.25, rel=0.001)


def test_drain_holes_keep_min_wall_from_the_wall():
    v = vs.drain(vs.vessel(CYL, P), P, holes=5, d=6)
    r_floor = v.inner[0][0]
    for x, y, d in v.holes:
        assert math.hypot(x, y) + d / 2 <= r_floor - P.min_wall_mm + 1e-6


def test_too_many_holes_refused():
    with pytest.raises(ValueError, match="holes"):
        vs.drain(vs.vessel(CYL, P), P, holes=30, d=6)


def test_feet_lift_the_body():
    v = vs.feet(vs.drain(vs.vessel(CYL, P), P, holes=4, d=6), P, h=3)
    bb = v.body.bounding_box()
    assert bb.min.Z == pytest.approx(0, abs=1e-6) and bb.max.Z == pytest.approx(53, abs=1e-6)
    assert v.lift == 3 and len(v.body.solids()) == 1


def test_feet_below_two_mm_refused():
    with pytest.raises(ValueError, match="2"):
        vs.feet(vs.drain(vs.vessel(CYL, P), P, holes=3, d=6), P, h=1)


def test_every_hole_drains_through_a_channel_to_the_edge():
    # pads would leave the floor as one big bridge; the feet are a base cut by channels instead
    v = vs.feet(vs.drain(vs.vessel(CYL, P), P, holes=3, d=6, centre=True), P)
    z = v.lift / 2
    for x, y, _ in v.holes:
        assert not v.body.is_inside((x, y, z))
    for x, y, _ in v.holes[:3]:
        a = math.atan2(y, x)
        assert not v.body.is_inside((29.5 * math.cos(a), 29.5 * math.sin(a), z))
    assert v.body.is_inside((-29, 0, z))       # between the channels (holes at 0°, 120°, 240°): a foot


def test_feet_need_drain_holes():
    with pytest.raises(ValueError, match="drain"):
        vs.feet(vs.vessel(CYL, P), P)


def test_channel_wider_than_a_bridge_refused():
    with pytest.raises(ValueError, match="bridge"):
        vs.feet(vs.drain(vs.vessel([(60, 0), (60, 30)], P), P, holes=3, d=12), P)


def test_saucer_clearance_on_a_straight_pot():
    pot = vs.feet(vs.drain(vs.vessel(CYL, P), P, holes=3, d=6), P)
    s = vs.saucer(pot, P, depth=15)
    assert s.inner[0][0] == pytest.approx(30 + P.slide_fit_mm, abs=0.01)


def test_saucer_clears_a_flared_pot():
    pot = vs.feet(vs.drain(vs.vessel(POT, P), P, holes=4, d=6), P)
    s = vs.saucer(pot, P, depth=25)
    seated = Pos(0, 0, s.floor) * pot.body
    assert _vol(seated & s.body) == pytest.approx(0, abs=1e-3)
    assert s.inner[0][0] >= 40 + P.slide_fit_mm - 1e-6     # the flare reaches 40 below the saucer's rim


def test_double_shell_keeps_the_gap():
    v = vs.vessel(POT, P)
    sleeve = vs.double_shell(v, 3, P)
    assert _vol(sleeve & v.body) == pytest.approx(0, abs=1e-3)
    assert sleeve.distance_to(v.body) == pytest.approx(3, abs=0.05)
    assert len(sleeve.solids()) == 1


# --- reservoir: a base held on by a thread or a bayonet -------------------------

from build123d import Rot  # noqa: E402

TALL = [(30, 0), (30, 25), (36, 60)]


@pytest.fixture(scope="module", params=["thread", "bayonet"])
def res(request):
    pot = vs.drain(vs.vessel(TALL, P), P, holes=4, d=5)
    return vs.reservoir(pot, P, depth=30, joint=request.param, vents=6)


def _assembled(r, turn=0.0):
    return Pos(0, 0, r.seat_z) * Rot(0, 0, turn) * r.pot.body


def test_reservoir_parts_are_single_bodies(res):
    assert len(res.pot.body.solids()) == 1 and len(res.base.solids()) == 1
    assert res.pot.body.bounding_box().min.Z == pytest.approx(0, abs=1e-6)
    assert res.base.bounding_box().min.Z == pytest.approx(0, abs=1e-6)


def test_assembled_parts_do_not_intersect(res):
    turns = [0.0] if res.joint == "thread" else [0.0, res.twist_deg]   # entry and locked
    for turn in turns:
        assert _vol(_assembled(res, turn) & res.base) == pytest.approx(0, abs=0.01)


def test_pot_bottom_hangs_above_the_base_floor(res):
    assert res.seat_z - res.base_floor >= vs.MIN_FOOT_H


def test_vents_above_the_water_line_and_below_the_pot(res):
    assert len(res.vents) == 6
    for z0, z1 in res.vents:
        assert z0 > res.base_floor and z1 < res.seat_z


def test_thread_clearance_from_profile():
    pot = vs.drain(vs.vessel(TALL, P), P, holes=4, d=5)
    r = vs.reservoir(pot, P, depth=30, joint="thread")
    assert r.fit == pytest.approx(P.thread_clearance_mm)
    r = vs.reservoir(pot, P, depth=30, joint="bayonet")
    assert r.fit == pytest.approx(P.slide_fit_mm)


def test_bayonet_locks_lifting_the_pot_lifts_the_base():
    pot = vs.drain(vs.vessel(TALL, P), P, holes=4, d=5)
    r = vs.reservoir(pot, P, depth=30, joint="bayonet")
    up = 2 * r.fit + 0.5          # past the clearance: a lug must meet the groove's roof when locked
    assert _vol(Pos(0, 0, up) * _assembled(r, r.twist_deg) & r.base) > 0
    assert _vol(Pos(0, 0, up) * _assembled(r, 0.0) & r.base) == pytest.approx(0, abs=0.01)


def test_reservoir_refusals():
    pot = vs.drain(vs.vessel(TALL, P), P, holes=4, d=5)
    with pytest.raises(ValueError, match="joint"):
        vs.reservoir(pot, P, depth=30, joint="glue")
    with pytest.raises(ValueError, match="straight"):
        vs.reservoir(vs.vessel([(30, 0), (34, 8), (34, 40)], P), P, depth=30)
    with pytest.raises(ValueError, match="feet"):
        vs.reservoir(vs.feet(pot, P), P, depth=30)
    with pytest.raises(ValueError, match="deep"):
        vs.reservoir(pot, P, depth=12)


# --- review fixes -----------------------------------------------------------------


def test_thread_pot_stops_at_its_seat():
    pot = vs.drain(vs.vessel(TALL, P), P, holes=4, d=5)
    r = vs.reservoir(pot, P, depth=30, joint="thread")
    one_turn_deeper = Pos(0, 0, -vs.RES_PITCH) * _assembled(r)
    assert _vol(one_turn_deeper & r.base) > 1
    for x, y, d in r.pot.holes:                         # the stop leaves the drain holes open
        assert not r.base.is_inside((x, y, r.seat_z - 0.5))


def test_feet_keep_the_centre_on_the_base():
    v = vs.feet(vs.drain(vs.vessel([(50, 0), (50, 30)], P), P, holes=8, d=8), P)
    assert v.body.is_inside((0, 0, v.lift / 2))         # no wide bridge where channels would meet


def test_feet_centre_hole_drains_fully():
    v = vs.feet(vs.drain(vs.vessel(CYL, P), P, holes=0, d=6, centre=True), P)
    for x, y in ((0, 0), (-2.9, 0), (2.9, 0), (0, 2.9), (0, -2.9)):
        assert not v.body.is_inside((x, y, v.lift / 2))


def test_drain_on_a_flare_stays_inside_the_bottom_edge():
    v = vs.drain(vs.vessel([(30, 0), (40, 10), (40, 40)], P, floor=5), P, holes=6, d=6)
    for x, y, d in v.holes:
        assert math.hypot(x, y) + d / 2 <= 30 - P.min_wall_mm + 1e-6
