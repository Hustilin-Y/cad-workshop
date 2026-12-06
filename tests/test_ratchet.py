"""Ratchet wheel and pawl (cadlib.ratchet)."""

import math

import pytest
from build123d import Cylinder, Pos

from cadlib import ratchet as rt
from cadlib.checks import check_mesh
from cadlib.config import load_profile
from cadlib.export import shape_to_mesh
from cadlib.snaps import friction

P = load_profile()          # 0.4 nozzle


def test_default_undercut_pulls_the_pawl_in():
    g = rt.layout(12, 20, 3, P)
    assert math.tan(math.radians(g.undercut)) == pytest.approx(rt.UNDERCUT_MARGIN * friction(P.material))
    rt.check_ratchet(g)
    with pytest.raises(ValueError, match="does not pull the pawl in"):
        rt.check_ratchet(rt.layout(12, 20, 3, P, undercut=10))


def test_layout_refuses_bad_teeth():
    with pytest.raises(ValueError, match="at least 6"):
        rt.layout(4, 20, 3, P)
    with pytest.raises(ValueError, match="fewer teeth"):
        rt.layout(60, 20, 3, P)
    with pytest.raises(ValueError, match="too small a tooth"):
        rt.layout(12, 20, 1, P)


def test_locking_face_leans_over_the_gap_by_the_undercut():
    g = rt.layout(12, 20, 3, P)
    tip, root = rt._pt(g.r, 0), rt._root_point(g, 0)
    assert math.hypot(*root) == pytest.approx(g.root_r)
    assert math.degrees(math.atan2(root[1], root[0])) < 0                      # the root is clockwise of the tip
    face = (tip[0] - root[0], tip[1] - root[1])
    lean = math.degrees(math.atan2(abs(face[1]), face[0]))                     # off the radial (X) at the tip
    assert lean == pytest.approx(g.undercut, abs=0.5)


def test_wheel_and_pawl_print_as_two_bodies_and_only_the_nose_enters_the_teeth():
    g = rt.layout(12, 20, 3, P, contact_angle=90)
    wheel, pawl = rt.ratchet_wheel(g, 6, bore=5), rt.pawl(g, P, 18, 6, 6)
    assert wheel.is_valid and pawl.is_valid and len(pawl.solids()) == 1
    assert (wheel & pawl).volume == pytest.approx(0, abs=1e-6)
    report = check_mesh(shape_to_mesh(wheel + pawl), P, 2)
    assert not report.failed and report.get("bodies").level == "ok"
    cx, cy = rt.contact(g)
    inside = Pos(0, 0, 3) * Cylinder(g.r + P.slide_fit_mm - 0.02, 6)
    away = pawl - Pos(cx, cy, 3) * Cylinder(g.depth + 0.02, 6)
    assert (away & inside).volume == pytest.approx(0, abs=1e-3)                # the arm clears the tips
    assert (pawl & inside).volume > 1.0                                        # the nose is in the gap
    with pytest.raises(ValueError, match="a longer arm"):
        rt.pawl(g, P, 3, 6, 6)
