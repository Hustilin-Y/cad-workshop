"""Print-in-place mechanisms (cadlib.mechanisms)."""

import pytest
from build123d import Cylinder, Pos, Rot

from cadlib.checks import check_mesh
from cadlib.config import load_profile
from cadlib.export import shape_to_mesh
from cadlib.mechanisms import hinge_gap, knuckle_hinge

P = load_profile()          # 0.4 nozzle, 0.2 mm layers


def test_gap_comes_from_the_profile_but_is_at_least_a_layer():
    assert hinge_gap(P) == pytest.approx(P.print_in_place_gap_mm) == pytest.approx(0.2)   # the hinge series
    assert hinge_gap(load_profile(nozzle=0.8)) >= 0.4                           # one 0.4 mm layer


@pytest.mark.parametrize("knuckles", [3, 5])
def test_knuckle_hinge_is_two_interlocked_bodies_that_print_without_support(knuckles):
    a, b = knuckle_hinge(P, 50, 10, knuckles)
    assert a.is_valid and b.is_valid and len(a.solids()) == 1 and len(b.solids()) == 1
    assert (a & b).volume == pytest.approx(0, abs=1e-6)
    report = check_mesh(shape_to_mesh(a + b), P, 2)
    assert not report.failed
    assert report.get("bodies").level == "ok" and report.get("support").level == "ok"
    # interlocked: A's pin reaches into the first B knuckle's span, inside its radius
    g = hinge_gap(P)
    kl = (50 - (knuckles - 1) * g) / knuckles
    inside_b = Pos(kl + g + kl / 2, 0, 5) * Rot(0, 90, 0) * Cylinder(4.9, kl)
    assert (a & inside_b).volume > 1.0


def test_knuckle_hinge_refuses_thin_walls_and_short_knuckles():
    with pytest.raises(ValueError, match="a larger d"):
        knuckle_hinge(P, 40, 4)
    with pytest.raises(ValueError, match="fewer knuckles"):
        knuckle_hinge(P, 15, 10, 7)
    with pytest.raises(ValueError, match="odd"):
        knuckle_hinge(P, 40, 10, 4)
