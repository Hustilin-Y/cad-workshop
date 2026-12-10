"""Shaft bores and printed stubs (cadlib.shafts): D-shafts, knurled splines, squares."""

import math

import numpy as np

import pytest
from build123d import Box, Pos

from cadlib import shafts as sh
from cadlib.config import load_profile
from cadlib.export import shape_to_mesh

P = load_profile()


def test_the_table_and_unknown_names():
    s = sh.shaft("pot-6d")
    assert (s.kind, s.d, s.flat) == ("d", 6.0, 4.5) and s.source
    assert sh.shaft("nema17-5d").flat == 4.5 and sh.shaft("n20-3d").flat == 2.5
    assert sh.shaft("pot-6k18").teeth == 18 and sh.shaft("square-8").d == 8.0
    with pytest.raises(ValueError, match="pot-6d"):
        sh.shaft("pot-7")


def test_d_section_area_and_flat():
    s = sh.shaft("pot-6d")
    face = sh.section(s, 0.0)
    r, h = 3.0, 4.5 - 3.0                                         # the flat at y = 1.5
    segment = r * r * math.acos(h / r) - h * math.sqrt(r * r - h * h)
    assert face.area == pytest.approx(math.pi * r * r - segment, rel=1e-3)
    bb = face.bounding_box()
    assert bb.max.Y == pytest.approx(1.5) and bb.min.Y == pytest.approx(-3.0)


def test_growing_moves_every_side_out():
    s = sh.shaft("pot-6d")
    bb = sh.section(s, 0.2).bounding_box()
    assert bb.max.Y == pytest.approx(1.7) and bb.min.Y == pytest.approx(-3.2)
    sq = sh.section(sh.shaft("square-8"), -0.2).bounding_box()
    assert sq.size.X == pytest.approx(7.6)


def test_knurl_teeth():
    s = sh.shaft("pot-6k18")
    face = sh.section(s, 0.0)
    assert len(face.vertices()) == 2 * 18
    bb = face.bounding_box()
    assert bb.size.X == pytest.approx(6.0, abs=0.05)


@pytest.mark.parametrize("name", ["pot-6d", "pot-6k18", "nema17-5d", "n20-3d", "square-8"])
def test_bore_and_stub_pair(name):
    s = sh.shaft(name)
    hole = sh.bore(s, P, 8.0, fit="slide")
    stub = sh.stub(s, P, 8.0, fit="slide")
    assert hole.is_valid and stub.is_valid
    assert hole.bounding_box().max.Z == pytest.approx(0, abs=0.011) and hole.bounding_box().min.Z == pytest.approx(-8, abs=0.02)
    assert stub.bounding_box().min.Z == pytest.approx(0) and stub.bounding_box().max.Z == pytest.approx(8)
    # a slide-fit stub drops into a slide-fit bore with the gap of both fits
    gap = (Pos(0, 0, -8) * stub) & hole
    assert gap.volume == pytest.approx(stub.volume, rel=1e-3)


def test_bores_take_the_real_shaft_fits_and_stubs_the_printed_pin_fits():
    from dataclasses import replace

    s = sh.shaft("pot-6d")
    q = replace(P, shaft_press_mm=0.4, shaft_slide_mm=0.6, press_fit_mm=0.0, slide_fit_mm=0.1)
    assert sh.clearance(q, "press") == 0.4 and sh.clearance(q, "slide") == 0.6
    assert sh.stub_clearance(q, "press") == 0.0 and sh.stub_clearance(q, "slide") == 0.1
    # the bore's far side (−Y) sits at r + c/2, the stub's at r − c/2
    assert sh.bore(s, q, 8.0, fit="slide").bounding_box().min.Y == pytest.approx(-3.0 - 0.3 - sh.LEAD_IN, abs=0.01)
    assert sh.stub(s, q, 8.0, fit="slide").bounding_box().min.Y == pytest.approx(-3.0 + 0.05, abs=0.01)
    with pytest.raises(ValueError, match="fit"):
        sh.stub_clearance(q, "tight")


def test_shaft_keys_fall_back_to_the_pin_fits(tmp_path):
    from cadlib.config import PRINTER_TOML

    text = "\n".join(line for line in PRINTER_TOML.read_text(encoding="utf-8").splitlines()
                     if not line.startswith(("shaft_press_mm", "shaft_slide_mm")))
    (tmp_path / "printer.toml").write_text(text, encoding="utf-8")
    q = load_profile(material="petg", path=tmp_path / "printer.toml")
    assert q.shaft_press_mm == pytest.approx(q.press_fit_mm) and q.shaft_slide_mm == pytest.approx(q.slide_fit_mm)
    petg = load_profile(material="petg")
    assert petg.shaft_press_mm == pytest.approx(0.05)   # not measured in PETG: the shared value


def test_press_bore_is_tighter_than_slide():
    s = sh.shaft("pot-6d")
    assert sh.bore(s, P, 8.0, fit="press").volume < sh.bore(s, P, 8.0, fit="slide").volume
    with pytest.raises(ValueError, match="fit"):
        sh.bore(s, P, 8.0, fit="tight")


def test_the_lead_in_widens_the_mouth():
    s = sh.shaft("pot-6d")
    hole = shape_to_mesh(sh.bore(s, P, 8.0, fit="press"))
    top = hole.section(plane_normal=(0, 0, 1), plane_origin=(0, 0, -0.05)).bounds
    deep = hole.section(plane_normal=(0, 0, 1), plane_origin=(0, 0, -4)).bounds
    assert (top[1] - top[0])[0] > (deep[1] - deep[0])[0] + 0.5


def test_a_set_screw_hits_the_flat_with_a_nut_pocket():
    s = sh.shaft("nema17-5d")
    hub_r = 9.0
    hole = sh.bore(s, P, 10.0, fit="slide", set_screw="M3", hub_r=hub_r)
    hub = Pos(0, 0, -5) * Box(2 * hub_r, 2 * hub_r, 10) - hole
    assert hub.is_valid
    # the screw runs along +Y from the flat through the wall at mid-depth
    mesh = shape_to_mesh(hole)
    cut = mesh.section(plane_normal=(0, 1, 0), plane_origin=(0, hub_r - 0.5, 0))
    assert cut is not None
    zs = cut.vertices[:, 2]
    assert zs.min() < -5 < zs.max()


def test_a_set_screw_needs_a_flat_and_a_hub():
    with pytest.raises(ValueError, match="flat"):
        sh.bore(sh.shaft("square-8"), P, 10.0, set_screw="M3", hub_r=12)
    with pytest.raises(ValueError, match="hub_r"):
        sh.bore(sh.shaft("pot-6d"), P, 10.0, set_screw="M3")
    with pytest.raises(ValueError, match="wall"):
        sh.bore(sh.shaft("pot-6d"), P, 10.0, set_screw="M3", hub_r=4.0)


def test_the_stub_tip_is_chamfered_at_45_degrees():
    s = sh.shaft("pot-6d")
    mesh = shape_to_mesh(sh.stub(s, P, 8.0))
    tip = mesh.section(plane_normal=(0, 0, 1), plane_origin=(0, 0, 8 - 0.25)).bounds
    body = mesh.section(plane_normal=(0, 0, 1), plane_origin=(0, 0, 4)).bounds
    shrink = ((body[1] - body[0])[0] - (tip[1] - tip[0])[0]) / 2
    assert shrink == pytest.approx(0.25, abs=0.03)


# --- review fixes -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["pot-6d", "nema17-5d"])
def test_the_hub_keeps_a_wall_round_the_nut_corners(name):
    s = sh.shaft(name)
    with pytest.raises(ValueError, match="wall"):
        sh.bore(s, P, 14.0, fit="slide", set_screw="M2", hub_r=sh.min_hub_r(s, P, "M2", "slide") - 0.1)
    hole = sh.bore(s, P, 14.0, fit="slide", set_screw="M2", hub_r=sh.min_hub_r(s, P, "M2", "slide"))
    hub_r = sh.min_hub_r(s, P, "M2", "slide")
    from build123d import Cylinder

    hub = Pos(0, 0, -7) * Cylinder(hub_r, 14) - hole
    assert hub.is_valid and len(hub.solids()) == 1
    # the pocket's outer corners are where min_hub_r counts them, a wall inside the hub
    from build123d import Vector

    nut_w, _, _, y_far = sh._nut(s, P, "M2", sh.clearance(P, "slide"))   # the bore takes shaft_slide_mm
    assert hole.is_inside(Vector(nut_w / 2 - 0.05, y_far - 0.05, -7))
    assert not hole.is_inside(Vector(nut_w / 2 + 0.05, y_far + 0.05, -7))
    assert math.hypot(nut_w / 2, y_far) == pytest.approx(hub_r - P.min_wall_mm)


def test_a_bore_too_short_for_the_nut_is_refused():
    with pytest.raises(ValueError, match="deep"):
        sh.bore(sh.shaft("pot-6d"), P, 4.0, fit="slide", set_screw="M3", hub_r=12)


def test_a_screw_wider_than_the_flat_is_refused():
    with pytest.raises(ValueError, match="flat"):
        sh.bore(sh.shaft("n20-3d"), P, 14.0, fit="slide", set_screw="M3", hub_r=12)


def test_the_lead_in_follows_the_profile():
    s = sh.shaft("square-8")
    mesh = shape_to_mesh(sh.bore(s, P, 8.0, fit="press"))
    mouth = mesh.section(plane_normal=(0, 0, 1), plane_origin=(0, 0, -0.02)).bounds
    side = (mouth[1] - mouth[0])[0]
    assert side == pytest.approx(8 + sh.clearance(P, "press") + 2 * sh.LEAD_IN, abs=0.08)   # shaft_press_mm; square corners widened too
    d = shape_to_mesh(sh.bore(sh.shaft("pot-6d"), P, 8.0, fit="press"))
    top = d.section(plane_normal=(0, 0, 1), plane_origin=(0, 0, -0.25)).bounds
    assert top[1][1] < 3.0 - 0.1                         # the flat is there right below the mouth


def test_a_too_short_stub_is_refused():
    with pytest.raises(ValueError, match="length"):
        sh.stub(sh.shaft("pot-6d"), P, 0.3)
