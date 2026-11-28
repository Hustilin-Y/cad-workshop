"""The toothed rosette: Hirth-like radial teeth that mesh in any pitch step."""

import math

import pytest
from build123d import Pos, Rot

from cadlib import fasteners as f
from cadlib import joints as jt
from cadlib.config import load_profile

P = load_profile()


def _vol(shape):
    return 0.0 if shape is None else shape.volume


@pytest.fixture(scope="module")
def lamp():
    """The lamp-arm hinge's numbers: 36 teeth, R 22, 45° flanks."""
    return jt.rosette(36, 22, P, thickness=8, bolt="M6")


def test_pitch_and_tooth_height():
    assert jt.pitch_deg(36) == pytest.approx(10)
    # lamp-arm: crest height per mm of radius = rad(half pitch) · tan(flank) / 2
    assert jt.tooth_height(36, 22) == pytest.approx(2 * 22 * math.radians(5) * 1 / 2, rel=1e-6)


def test_single_body_on_its_back(lamp):
    assert len(lamp.solids()) == 1 and lamp.is_valid
    bb = lamp.bounding_box()
    assert bb.min.Z == pytest.approx(-8, abs=1e-6)
    assert bb.max.Z <= jt.tooth_height(36, 22) / 2 * 0.75 + 1e-3     # crests cut to 75 %


def test_meshes_in_every_step(lamp):
    for step in (0, 1, 7):
        assert _vol(jt.mated(lamp, 36, step) & lamp) == pytest.approx(0, abs=0.05)


def test_half_a_pitch_off_collides(lamp):
    off = Rot(0, 0, jt.pitch_deg(36) / 2) * jt.mated(lamp, 36)
    assert _vol(off & lamp) > 10


def test_crests_never_bottom_out(lamp):
    # meshed, there is air between a cut crest (0.75 of its height) and the other half's root
    other = jt.mated(lamp, 36)
    r = 15
    crest = jt.tooth_height(36, r) / 2
    z = crest * (0.75 + 1) / 2
    assert not lamp.is_inside((r, 0, z)) and not other.is_inside((r, 0, z))
    assert lamp.is_inside((r, 0, crest * 0.7))


def test_bolt_hole_from_fasteners(lamp):
    hole = f.metric("M6").clear_fine + P.hole_clearance_mm
    assert not lamp.is_inside((hole / 2 - 0.05, 0, -4))
    assert lamp.is_inside((hole / 2 + 0.3, 0, -4))


@pytest.mark.parametrize("teeth", [5, 36.5, True])
def test_bad_tooth_counts(teeth):
    with pytest.raises(ValueError, match="teeth"):
        jt.rosette(teeth, 22, P, thickness=8)


def test_teeth_too_fine_refused():
    with pytest.raises(ValueError, match="pitch"):
        jt.rosette(120, 15, P, thickness=8)


def test_thin_back_refused():
    with pytest.raises(ValueError, match="thickness"):
        jt.rosette(24, 20, P, thickness=0.5)


def test_rosette_without_bolt_is_a_valid_solid():
    r = jt.rosette(24, 20, P, thickness=8)
    assert r.is_valid
    other = Pos(0, 0, -0.05) * jt.mated(r, 24)
    assert _vol(other & r) > 1          # booleans on it work: pushed into it, the halves overlap
