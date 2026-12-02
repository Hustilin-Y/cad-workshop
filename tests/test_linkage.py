"""Four-bar checks (cadlib.linkage)."""

import math

import pytest

from cadlib import linkage as lk


@pytest.mark.parametrize("fb, expected", [
    (lk.FourBar(ground=60, crank=15, coupler=55, rocker=40), "crank-rocker"),
    (lk.FourBar(ground=15, crank=60, coupler=55, rocker=40), "double-crank"),
    (lk.FourBar(ground=60, crank=40, coupler=15, rocker=55), "double-rocker"),
    (lk.FourBar(ground=60, crank=20, coupler=40, rocker=40), "change-point"),
    (lk.FourBar(ground=60, crank=30, coupler=20, rocker=25), "triple-rocker"),
])
def test_grashof_classes(fb, expected):
    assert lk.kind(fb) == expected


def test_transmission_and_swing_match_a_simulated_crank():
    fb = lk.FourBar(ground=60, crank=15, coupler=55, rocker=40)
    mus, rocker_angles = [], []
    for k in range(3600):
        th = math.radians(k / 10)
        bx, by = fb.crank * math.cos(th), fb.crank * math.sin(th)          # crank pin, ground pivots at (0,0), (60,0)
        dx, dy = fb.ground - bx, -by
        diag = math.hypot(dx, dy)
        mus.append(math.degrees(math.acos((fb.coupler ** 2 + fb.rocker ** 2 - diag ** 2) / (2 * fb.coupler * fb.rocker))))
        # the rocker's angle at its pivot, between the ground line and the rocker (open assembly)
        a1 = math.atan2(-dy, -dx)
        a2 = math.acos((fb.rocker ** 2 + diag ** 2 - fb.coupler ** 2) / (2 * fb.rocker * diag))
        rocker_angles.append(a1 + a2)
    lo, hi = lk.transmission_angles(fb)
    assert min(mus) == pytest.approx(min(lo, hi), abs=0.1) and max(mus) == pytest.approx(max(lo, hi), abs=0.1)
    import numpy as np

    unwrapped = np.degrees(np.unwrap(rocker_angles))
    swing = unwrapped.max() - unwrapped.min()
    assert lk.rocker_swing(fb) == pytest.approx(swing, abs=0.2)


def test_check_crank_rocker():
    swing = lk.check_crank_rocker(lk.FourBar(ground=60, crank=15, coupler=55, rocker=40))
    assert 20 < swing < 60
    with pytest.raises(ValueError, match="double-crank"):
        lk.check_crank_rocker(lk.FourBar(ground=15, crank=60, coupler=55, rocker=40))
    with pytest.raises(ValueError, match="transmission angle falls"):
        lk.check_crank_rocker(lk.FourBar(ground=100, crank=20, coupler=40, rocker=85))
    with pytest.raises(ValueError, match="longer than zero"):
        lk.kind(lk.FourBar(0, 1, 1, 1))
