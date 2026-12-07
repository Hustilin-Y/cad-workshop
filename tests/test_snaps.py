"""Snap-fit cantilevers (cadlib.snaps): Bayer strain, forces, geometry, the allowable per plastic."""

import math

import numpy as np
import pytest
from build123d import Vector

from cadlib import snaps as sn
from cadlib.checks import Report
from cadlib.config import load_profile

P = load_profile(material="PETG")


def _lines(r):
    return {c.name: (c.level, c.message) for c in r.checks}


def test_allowables_from_printer_toml():
    assert sn.allowable("PETG") == pytest.approx(0.015)                 # repeat is the default
    assert sn.allowable("PETG", repeat=False) == pytest.approx(0.03)
    assert sn.allowable("PLA") == pytest.approx(0.025)
    assert sn.allowable("PETG", across=True) == pytest.approx(0.0075)   # half across the layers
    assert sn.allowable("TPU") is None


def test_bayer_strain():
    arm = sn.Arm(length=20, width=6, thickness=2, undercut=1.0, taper=False)
    assert sn.strain(arm) == pytest.approx(1.0 * 2 / (0.67 * 20**2))
    tapered = sn.Arm(length=20, width=6, thickness=2, undercut=1.0)
    assert sn.strain(tapered) == pytest.approx(1.0 * 2 / (1.09 * 20**2))


def test_the_thickest_arm_hits_the_allowable():
    h = sn.thickest(undercut=1.0, length=20, strain=0.015)
    assert sn.strain(sn.Arm(length=20, width=6, thickness=h, undercut=1.0)) == pytest.approx(0.015)


def test_forces():
    arm = sn.Arm(length=20, width=6, thickness=2, undercut=1.0, lead_deg=30, retain_deg=45)
    e, eps = 2000.0, sn.strain(arm)
    p_def = 6 * 2**2 / 6 * e * eps / 20
    f = sn.forces(arm, e)
    assert f.deflection == pytest.approx(p_def)
    mu, t = sn.FRICTION, math.tan(math.radians(30))
    assert f.mating == pytest.approx(p_def * (mu + t) / (1 - mu * t))
    assert f.separation > f.mating
    assert sn.forces(sn.Arm(length=20, width=6, thickness=2, undercut=1.0), e).separation == math.inf


def test_the_check_levels_and_the_better_plastics():
    ok = Report()
    sn.check_snap(ok, sn.Arm(length=20, width=6, thickness=2, undercut=0.5), "PETG")
    assert _lines(ok)["Snap"][0] == "ok"
    bad = Report()
    sn.check_snap(bad, sn.Arm(length=20, width=6, thickness=2, undercut=4.1), "PETG")     # 1.9%
    lvl, msg = _lines(bad)["Snap"]
    assert lvl == "fail" and "PLA" in msg                                                  # PLA takes 2.5%
    assert "Snap force" in _lines(bad)


def test_a_standing_arm_is_checked_across_the_layers():
    r = Report()
    sn.check_snap(r, sn.Arm(length=20, width=6, thickness=2, undercut=0.6), "PETG", print_down="-x")
    assert "across" in _lines(r)["Snap"][1] and _lines(r)["Layers"][0] == "warn"


def test_cantilever_sizes_itself_from_the_allowable():
    part, arm = sn.cantilever(P, undercut=1.0, length=20, width=6)
    assert sn.strain(arm) == pytest.approx(sn.allowable("PETG"), rel=1e-6)
    assert part.is_valid and len(part.solids()) == 1
    bb = part.bounding_box()
    assert bb.min.Z == pytest.approx(0) and bb.max.Z == pytest.approx(6)


def test_the_hook_crest_is_the_load_point():
    # Bayer's l runs to where the catch loads the hook: the crest starts at x = length, the undercut
    # proud of the arm's side there; the hook and its lead-in run on beyond
    part, arm = sn.cantilever(P, undercut=1.0, length=20, width=6)
    h_tip = arm.tip_thickness
    assert part.is_inside(Vector(20.05, h_tip + 1.0 - 0.05, 3))
    assert not part.is_inside(Vector(19.95, h_tip + 0.5, 3))          # a square retention face just before
    assert bb_x(part) > 20 + 2 * P.min_wall_mm


def bb_x(part):
    return part.bounding_box().max.X


def test_the_lead_in_angle_is_the_given_one():
    part, arm = sn.cantilever(P, undercut=1.0, length=20, width=6, lead_deg=30)
    run = 1.0 / math.tan(math.radians(30))
    tip_x = 20 + 2 * P.min_wall_mm + run
    assert bb_x(part) == pytest.approx(tip_x, abs=1e-6)
    mid = 20 + 2 * P.min_wall_mm + run / 2
    assert part.is_inside(Vector(mid - 0.05, arm.tip_thickness + 0.5 - 0.05, 3))
    assert not part.is_inside(Vector(mid + 0.05, arm.tip_thickness + 0.5 + 0.05, 3))


def test_a_thin_arm_below_min_wall_is_refused():
    with pytest.raises(ValueError, match="min_wall"):
        sn.cantilever(P, undercut=3.0, length=8, width=6)


def test_the_root_fillets_meet_the_sides():
    part, arm = sn.cantilever(P, undercut=1.0, length=20, width=6)
    h = arm.thickness
    # no slit between the fillet and the sloped side: every section across the root stays one piece
    from cadlib.export import shape_to_mesh

    mesh = shape_to_mesh(part)
    for x in np.linspace(0.05, h, 8):
        cut = mesh.section(plane_normal=(1, 0, 0), plane_origin=(x, 0, 0))
        assert len(cut.discrete) == 1, x
    assert part.is_inside(Vector(0.05, h + 0.05, 3)) and part.is_inside(Vector(0.05, -0.05, 3))


def test_the_catch_bites_by_the_undercut_less_the_fit():
    for u, length in ((1.0, 20), (0.7, 15), (0.8, 25)):
        part, arm = sn.cantilever(P, undercut=u, length=length, width=6)
        catch = sn.catch(arm, P)
        assert (part & catch).volume == pytest.approx(0, abs=1e-6)
        crest = arm.tip_thickness + u
        lowest = catch.bounding_box().min.Y
        cb = catch.bounding_box()
        assert cb.max.X <= length + 1e-6
        # where the catch meets the retention face, its underside is a fit above the arm's side
        from cadlib.export import shape_to_mesh

        m = shape_to_mesh(catch)
        near = m.vertices[np.isclose(m.vertices[:, 0], cb.max.X)]
        # the bite: the undercut less the fit, less the arm's own taper over the fit's gap
        taper = (arm.thickness - arm.tip_thickness) * P.slide_fit_mm / arm.length
        assert crest - near[:, 1].min() >= u - P.slide_fit_mm - taper - 1e-6
        del lowest


def test_an_undercut_under_the_fit_is_refused():
    with pytest.raises(ValueError, match="undercut"):
        sn.cantilever(P, undercut=P.slide_fit_mm, length=20, width=6)


def test_forces_use_the_modulus_along_the_layers():
    from cadlib.loads import plastic

    r = Report()
    arm = sn.Arm(length=20, width=6, thickness=2, undercut=1.0)
    sn.check_snap(r, arm, "PLA")
    f = sn.forces(arm, plastic("PLA").young_xy, sn.friction("PLA"))
    assert f"{f.mating:.0f} N to snap in" in _lines(r)["Snap force"][1]


def test_friction_comes_from_printer_toml_with_a_fallback(tmp_path):
    from cadlib import snaps
    from cadlib.config import PRINTER_TOML

    assert snaps.friction("PLA") == pytest.approx(0.32)                    # the friction coupon
    assert snaps.friction("PETG") == snaps.FRICTION                        # not measured: the fallback
    toml = tmp_path / "printer.toml"
    toml.write_text(PRINTER_TOML.read_text(encoding="utf-8").replace(
        "friction_mu = 0.32", "friction_mu = 0.45", 1), encoding="utf-8")
    assert snaps.friction("pla", toml) == 0.45
