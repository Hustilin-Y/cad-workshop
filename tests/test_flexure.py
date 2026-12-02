"""Flexure blades (cadlib.flexure)."""

import math

import pytest

from cadlib import flexure as fx
from cadlib.config import load_profile
from cadlib.layers import on_layers
from cadlib.style.log import drain

P = load_profile()          # 0.4 nozzle, 0.2 mm layers


def test_thickness_on_the_print_grid():
    assert fx.blade_thickness(0.75, P, "flat") == pytest.approx(0.8) and on_layers(0.8, P)
    assert fx.blade_thickness(0.05, P, "flat") == pytest.approx(0.2)            # never under a layer
    assert fx.blade_thickness(0.5, P, "standing") == pytest.approx(0.8)         # never under two lines
    assert fx.blade_thickness(1.3, P, "standing") == pytest.approx(1.2)
    with pytest.raises(ValueError, match="lay"):
        fx.blade_thickness(1.0, P, "upright")


def test_blade_solid_has_root_fillets():
    part, b = fx.blade(P, 15, 10, 0.8)
    plain, _ = fx.blade(P, 15, 10, 0.8, fillets=False)
    assert part.is_valid and len(part.solids()) == 1
    r = b.thickness
    fillet_area = r * r * (1 - math.pi / 4)
    assert part.volume == pytest.approx(plain.volume + 2 * fillet_area * 10, rel=0.02)
    bb = part.bounding_box()
    assert bb.max.Z == pytest.approx(2 * r, abs=0.02) and bb.min.Z == pytest.approx(-r, abs=0.02)


def test_numbers_follow_the_book():
    b = fx.Blade(15, 10, 0.8)
    assert fx.stiffness_ratio(b) == pytest.approx(4 * (15 / 0.8) ** 2)       # ~1400, as the notes say
    e = 2680                                                                   # PLA along the layers
    assert fx.stress(b, 10, "PLA") == pytest.approx(e * 0.4 * math.radians(10) / 15)
    assert fx.allowable("PLA", 1_000_000) == pytest.approx(39 * 0.1)
    assert fx.allowable("PLA", 1) == pytest.approx(39)
    assert fx.stress(b, fx.max_angle(b, "PLA"), "PLA") == pytest.approx(fx.allowable("PLA"))
    assert fx.euler_load(b, "PLA") == pytest.approx(math.pi ** 2 * e * b.inertia / (0.5 * 15) ** 2)
    assert fx.stop_gap(b, 0, P) == pytest.approx(P.nozzle_mm)
    assert fx.stop_gap(b, 90, P) == pytest.approx(15 * 2 / math.pi + P.nozzle_mm)


def test_check_blade_refuses_overbending_standing_on_end_and_buckling():
    b = fx.Blade(15, 10, 0.8)
    drain()
    fx.check_blade(b, "PLA", 2, length_axis=(1, 0, 0))
    (n,) = drain()
    assert n.level == "info" and "stiffness ratio 1406" in n.message
    fx.check_blade(b, "PLA", 0.9 * fx.max_angle(b, "PLA"))
    assert drain()[0].level == "warn"
    with pytest.raises(ValueError, match="over"):
        fx.check_blade(b, "PLA", 30)
    with pytest.raises(ValueError, match="stands on its end"):
        fx.check_blade(b, "PLA", 2, length_axis=(1, 0, 0), print_down="-x")
    fx.check_blade(b, "PLA", 2, length_axis=(1, 0, 0), print_down="-y")         # hinge line vertical: fine
    with pytest.raises(ValueError, match="buckles"):
        fx.check_blade(b, "PLA", 2, end_load=10 * fx.euler_load(b, "PLA"))
    assert fx.max_angle(b, "PETG") > fx.max_angle(b, "PLA")                     # PETG bends further
