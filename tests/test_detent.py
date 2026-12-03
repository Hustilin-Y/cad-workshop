"""Detents and end stops (cadlib.detent)."""

import pytest
from build123d import Cylinder, Pos, Rot

from cadlib import detent as dt
from cadlib.config import load_profile

P = load_profile()


def _rotor(d):
    return Pos(0, 0, d.height / 2) * Cylinder(d.r, d.height) - dt.notches(d)


def test_bump_sits_in_its_notch_and_rides_the_rim_between():
    d = dt.Detent(r=20, angles=(0, 45, 90), p=P)
    arm, info = dt.detent_arm(d, length=14, width=6)
    rotor = _rotor(d)
    assert arm.is_valid and len(arm.solids()) == 1
    assert (rotor & arm).volume == pytest.approx(0, abs=1e-3)                   # in the notch: clear
    assert (Rot(0, 0, -45) * rotor & arm).volume == pytest.approx(0, abs=1e-3)  # the next notch: clear
    between = Rot(0, 0, -22.5) * rotor & arm
    assert between.volume > 0.5                                                 # on the rim: the arm must bend
    depth = between.bounding_box().max.X - between.bounding_box().min.X
    assert depth == pytest.approx(d.depth - P.slide_fit_mm, abs=0.05)           # by the notch depth less the gap
    assert info.lead_deg == info.retain_deg == dt.FLANK_DEG                     # clicks out either way


def test_lockout_lets_the_lug_travel_its_turn_only():
    lug, block = dt.lockout(20, 26, (0, 90), P, 6)
    assert (lug & block).volume == pytest.approx(0, abs=1e-3)
    assert (Rot(0, 0, 90) * lug & block).volume == pytest.approx(0, abs=1e-3)   # the far end of the turn
    assert (Rot(0, 0, 95) * lug & block).volume > 0.1                            # past it: blocked
    assert (Rot(0, 0, -5) * lug & block).volume > 0.1                            # before 0: blocked
    with pytest.raises(ValueError, match="must run from"):
        dt.lockout(20, 26, (10, 90), P, 6)
    with pytest.raises(ValueError, match="leaves"):
        dt.lockout(20, 26, (-170, 180), P, 6)


def test_a_thick_arm_that_would_run_into_the_rim_is_refused():
    d = dt.Detent(r=20, angles=(0, 45), p=P)
    with pytest.raises(ValueError, match="into the rim"):
        dt.detent_arm(d, length=14, width=6, thickness=8.0)
    assert d.depth == pytest.approx(P.detent_depth_mm) == pytest.approx(0.75)    # the default: the detent coupon
