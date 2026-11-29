"""Strength-matched lattice density (cadlib.lattice_field)."""

import numpy as np
import pytest

from cadlib import lattice_field as lf


def test_density_inverts_gibson_ashby():
    rho = np.array([0.1, 0.3, 0.6])
    stress = 0.3 * 51 * rho ** 1.5 / 3                      # what a cell of that density carries at SF 3
    assert lf.required_density(stress, 51, safety=3) == pytest.approx(rho)


def test_density_is_clamped():
    assert lf.required_density(np.array([0.0, 1e3]), 51, safety=3).tolist() == [0.0, 1.0]


def test_hex_bar_gives_the_density():
    for rho in (0.2, 0.5, 0.9):
        t = lf.hex_bar(rho, 6.0)
        assert 1 - (1 - t / 6.0) ** 2 == pytest.approx(rho)


def test_field_maps_stress_onto_the_bar_range():
    sample = lambda pts: np.asarray(pts)[:, 0]              # stress = x, MPa
    field = lf.stress_field_for_lattice(sample, 51, safety=3, cell=6.0, bar_min=0.8, bar_max=3.2)
    values = [field(x, 0, 0) for x in (0.0, 0.5, 2.0, 50.0)]
    assert values[0] == 0.0 and values[-1] == 1.0
    assert values == sorted(values)
    # the middle one: the bar a 2 MPa cell needs, on the 0.8..3.2 range
    t = lf.hex_bar(lf.required_density(np.array([2.0]), 51, safety=3)[0], 6.0)
    assert values[2] == pytest.approx((t - 0.8) / 2.4)


def test_stretch_dominated_density_and_triangle_bars():
    rho = np.array([0.1, 0.4])
    stress = rho * 51 / 3 / 3                                # σ = σs ρ / 3, at SF 3
    assert lf.required_density(stress, 51, safety=3, c=lf.C_STRETCH, n=lf.N_STRETCH) == pytest.approx(rho)
    for r in (0.2, 0.7):
        t = lf.tri_bar(r, 9.0)
        assert 1 - ((9.0 - np.sqrt(3) * t) / 9.0) ** 2 == pytest.approx(r)


def test_a_triangulated_field_uses_the_stretch_constants():
    sample = lambda pts: np.full(len(pts), 2.0)
    hexf = lf.stress_field_for_lattice(sample, 51, safety=3, cell=9.0, bar_min=0.8, bar_max=3.2)
    trif = lf.stress_field_for_lattice(sample, 51, safety=3, cell=9.0, bar_min=0.8, bar_max=3.2, kind="tri")
    assert trif(0, 0, 0) != hexf(0, 0, 0)
