"""Locating features (cadlib.locate): a pin pair with one round socket and one slot, seat bumps."""

import math

import numpy as np
import pytest
from build123d import Box, Pos, Rot

from cadlib import locate as lc
from cadlib.config import load_profile
from cadlib.export import shape_to_mesh
from cadlib.preview import section_loops

P = load_profile()


def _loops(part, axis, at):
    return sorted(section_loops(shape_to_mesh(part), axis, at), key=lambda l: float(l[:, 0].min()))


def _extent(loop):
    return float(np.ptp(loop[:, 0])), float(np.ptp(loop[:, 1]))


def test_printed_pins_stand_on_the_face():
    pair = lc.PinPair(pitch=30, d=4, length=5)
    pins = lc.pins(pair, P)
    assert len(pins.solids()) == 2
    bb = pins.bounding_box()
    assert bb.min.Z == pytest.approx(0, abs=0.02) and bb.max.Z == pytest.approx(5, abs=0.02)
    a, b = _loops(pins, "z", 2.0)
    assert _extent(a)[0] == pytest.approx(4, abs=0.05) and _extent(b)[0] == pytest.approx(4, abs=0.05)
    assert float(b[:, 0].mean()) - float(a[:, 0].mean()) == pytest.approx(30, abs=0.05)
    # the tip is chamfered
    tip = _loops(pins, "z", 5 - 0.1)
    assert _extent(tip[0])[0] < 4 - 0.5


def test_sockets_one_round_one_slot_along_the_pin_line():
    pair = lc.PinPair(pitch=30, d=4, length=5)
    tool = lc.sockets(pair, P)
    w = 4 + P.slide_fit_mm
    round_, slot = _loops(tool, "z", -2.0)
    assert _extent(round_) == pytest.approx((w, w), abs=0.05)
    sx, sy = _extent(slot)
    assert sy == pytest.approx(w, abs=0.05)
    assert sx == pytest.approx(w + 2 * P.hole_clearance_mm, abs=0.05)
    assert float(slot[:, 0].mean()) == pytest.approx(30, abs=0.05)
    bb = tool.bounding_box()
    assert bb.min.Z == pytest.approx(-(5 + 2 * P.layer_mm), abs=0.02)


def test_pins_go_into_the_sockets_of_the_part_turned_over():
    pair = lc.PinPair(pitch=25, d=4, length=5, d2=5.5, offset=3)
    b = Pos(10, 0, 4) * Box(50, 20, 8)            # part B lying face up, mating face at Z = 8
    b -= Pos(0, 0, 8) * lc.sockets(pair, P)
    b_on_a = Rot(180, 0, 0) * Pos(0, 0, -8) * b   # turned over about X, mating face at Z = 0
    assert (b_on_a & lc.pins(pair, P)).volume == pytest.approx(0, abs=1e-3)


def test_bought_pins_press_in_a_and_slide_in_b():
    pair = lc.PinPair(pitch=30, d=3, length=6, kind="bought")
    with pytest.raises(ValueError, match="bought"):
        lc.pins(pair, P)
    holes = lc.press_holes(pair, P)
    a, _ = _loops(holes, "z", -2.0)
    assert _extent(a)[0] == pytest.approx(3 + P.press_fit_mm, abs=0.05)
    assert holes.bounding_box().min.Z == pytest.approx(-(6 + 2 * P.layer_mm), abs=0.02)
    round_, _ = _loops(lc.sockets(pair, P), "z", -2.0)
    assert _extent(round_)[0] == pytest.approx(3 + P.hole_clearance_mm, abs=0.05)
    with pytest.raises(ValueError, match="printed"):
        lc.press_holes(lc.PinPair(pitch=30, d=3, length=6), P)


def test_keying():
    assert not lc.PinPair(30, 4, 5).keyed
    assert lc.PinPair(30, 4, 5, d2=5).keyed
    assert lc.PinPair(30, 4, 5, offset=5).keyed
    assert not lc.PinPair(30, 4, 5, d2=4.5).keyed           # half a millimetre still goes in turned
    with pytest.raises(ValueError, match="key"):
        lc.sockets(lc.PinPair(30, 4, 5), P, require_key=True)
    assert lc.sockets(lc.PinPair(30, 4, 5, d2=5), P, require_key=True).volume > 0


def test_offset_socket_is_mirrored_for_the_turned_part():
    pair = lc.PinPair(pitch=30, d=4, length=5, offset=6)
    assert lc.pins(pair, P).bounding_box().max.Y == pytest.approx(6 + 2, abs=0.05)
    assert lc.sockets(pair, P).bounding_box().min.Y < -6


def test_refusals():
    with pytest.raises(ValueError, match="wall"):
        lc.sockets(lc.PinPair(pitch=5, d=4, length=5), P)
    with pytest.raises(ValueError, match="min_wall"):
        lc.pins(lc.PinPair(pitch=30, d=1.5, length=5), P)
    with pytest.raises(ValueError, match="length"):
        lc.pins(lc.PinPair(pitch=30, d=4, length=0.4), P)
    with pytest.raises(ValueError, match="kind"):
        lc.PinPair(30, 4, 5, kind="glued")


def test_seat_bumps_three_domes_two_layers_high():
    pts = [(0, 0), (40, 0), (20, 30)]
    bumps = lc.seat_bumps(pts, P)
    assert len(bumps.solids()) == 3
    bb = bumps.bounding_box()
    h = 2 * P.layer_mm
    assert bb.min.Z == pytest.approx(0, abs=0.02) and bb.max.Z == pytest.approx(h, abs=0.02)
    mesh = shape_to_mesh(bumps)
    top = mesh.vertices[mesh.vertices[:, 2] > h - 1e-3]
    assert len(top) >= 3 and np.ptp(top[:, 0]) > 30         # each bump peaks at its point
    assert math.isclose(lc.seat_bumps(pts, P, h=0.5).bounding_box().max.Z, 0.6, abs_tol=0.02)  # whole layers


def test_seat_bumps_need_a_triangle():
    with pytest.raises(ValueError, match="three"):
        lc.seat_bumps([(0, 0), (10, 0)], P)
    with pytest.raises(ValueError, match="line"):
        lc.seat_bumps([(0, 0), (10, 0), (20, 0.01)], P)


def test_vented_press_holes_put_the_grooves_away_from_the_other_pin():
    from cadlib import fasteners as f

    pair = lc.PinPair(pitch=30.0, d=3.0, length=6.0, kind="bought")
    plain, vented = lc.press_holes(pair, P), lc.press_holes(pair, P, vent=True)
    assert vented.volume > plain.volume
    bb, pb = vented.bounding_box(), plain.bounding_box()
    assert bb.min.X < pb.min.X - f.vent_width(P) / 2 and bb.max.X > pb.max.X + f.vent_width(P) / 2
    assert bb.min.Y == pytest.approx(pb.min.Y) and bb.max.Y == pytest.approx(pb.max.Y)
