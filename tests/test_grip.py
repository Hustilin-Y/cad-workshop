"""Grip texture (cadlib.grip)."""

import math

import pytest
from build123d import Box, Cylinder, Pos

from cadlib import grip
from cadlib.config import load_profile
from cadlib.layers import on_layers

P = load_profile()          # 0.4 nozzle, 0.2 mm layers


def test_flutes_cut_a_knob_into_a_valid_solid_with_lands_two_lines_wide():
    d, h = 30.0, 12.0
    n = grip.flute_count(d, P)
    assert n == round(math.pi * d / grip.FLUTE_PITCH)
    knob = Pos(0, 0, -h / 2) * Cylinder(d / 2, h)
    cut = knob - grip.flutes(d, h, P)
    assert cut.is_valid and len(cut.solids()) == 1
    step = math.pi * d / n
    assert step / 3 >= 2 * P.nozzle_mm                                   # the land
    assert cut.volume < knob.volume - 0.9 * n * (math.pi * (step / 3) ** 2 / 2) * h   # about half of each flute is in the knob


def test_flutes_refuse_a_knob_too_small_for_them():
    with pytest.raises(ValueError, match="land two lines"):
        grip.flutes(10.0, 5.0, P, n=20)
    assert grip.flute_count(4.0, P) == 6


def test_ribs_stand_whole_layers_across_the_pad():
    r = grip.ribs(20.0, 15.0, P)
    bb = r.bounding_box()
    assert on_layers(bb.max.Z, P) and bb.max.Z == pytest.approx(grip.RIB_LAYERS * P.layer_mm)
    assert bb.max.X - bb.min.X == pytest.approx(20.0) and bb.max.Y - bb.min.Y <= 15.0
    assert len(r.solids()) == int((15.0 - 0.8) // grip.RIB_PITCH) + 1
    with pytest.raises(ValueError, match="no gap"):
        grip.ribs(20, 15, P, pitch=1.0)


def test_finger_groove_is_a_dish_below_the_face_without_undercut():
    g = grip.finger_groove(30.0, P)
    bb = g.bounding_box()
    assert bb.max.Z <= grip.EPS + 1e-6 and bb.min.Z == pytest.approx(-grip.FINGER_DEPTH, abs=0.02)
    assert bb.max.Y - bb.min.Y == pytest.approx(grip.FINGER_W, abs=0.1)
    lid = Pos(0, 0, -2) * Box(40, 30, 4)
    assert (lid - g).is_valid
    with pytest.raises(ValueError, match="undercut"):
        grip.finger_groove(30, P, width=4, depth=2)


def test_fluted_knob_rounds_the_land_edges():
    knob = grip.fluted_knob(30.0, 12.0, P)
    assert knob.is_valid and len(knob.solids()) == 1
    sharp = Pos(0, 0, 6) * Cylinder(15, 12) - Pos(0, 0, 12) * grip.flutes(30, 12, P)
    assert knob.volume < sharp.volume                         # the edges' corners are gone
    assert knob.volume > 0.97 * sharp.volume                  # and only they
    bb = knob.bounding_box()
    assert bb.max.Z == pytest.approx(12.0) and bb.max.X <= 15.0 + 1e-3
