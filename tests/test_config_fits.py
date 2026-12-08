"""Per-plastic fit keys: a fit measured in a plastic replaces [tolerances] plus its addition."""

import pytest

from cadlib.config import load_profile


def test_petg_takes_its_own_measured_fits():
    p = load_profile(material="PETG")
    assert p.press_fit_mm == pytest.approx(0.10)
    assert p.slide_fit_mm == pytest.approx(0.20)
    assert p.hole_clearance_mm == pytest.approx(0.25)
    assert p.thread_clearance_mm == pytest.approx(0.25)
    assert p.magnet_fit_mm == pytest.approx(0.10)


def test_pla_keeps_the_shared_tolerances():
    p = load_profile(material="PLA")
    assert p.slide_fit_mm == pytest.approx(0.25)
    assert p.thread_clearance_mm == pytest.approx(0.30)


def test_an_unmeasured_fit_is_the_shared_value_plus_the_addition():
    from cadlib.config import PRINTER_TOML

    text = PRINTER_TOML.read_text(encoding="utf-8")
    pla = load_profile(material="PLA")
    abs_ = load_profile(material="ABS")
    assert abs_.clearance_add_mm == pytest.approx(0.1)
    assert abs_.slide_fit_mm == pytest.approx(pla.slide_fit_mm + 0.1)
    assert "slide_fit_mm" not in text.split("[materials.ABS]")[1].split("[materials.")[0]
