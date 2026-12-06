"""The `calibration` block of the print manifest: which value each section, print or sample carries."""

import hashlib

import pytest

from cadlib.calibration import TESTS, block
from cadlib.checks import Report
from cadlib.config import load_profile
from cadlib.manifest import build_manifest, checks_summary


def test_tests_are_the_contract():
    assert TESTS == ("temp_tower", "retraction", "fit")


def test_block_tower_sections_contiguous():
    b = block("temp_tower", "nozzle_temperature",
              sections=[{"z_from_mm": 0, "z_to_mm": 11, "value": 250},
                        {"z_from_mm": 11, "z_to_mm": 21, "value": 245}])
    assert b == {"test": "temp_tower", "variable": "nozzle_temperature",
                 "sections": [{"z_from_mm": 0.0, "z_to_mm": 11.0, "value": 250},
                              {"z_from_mm": 11.0, "z_to_mm": 21.0, "value": 245}]}
    assert isinstance(b["sections"][0]["z_from_mm"], float)


def test_block_refuses_gap_and_wrong_shape():
    with pytest.raises(ValueError, match="contiguous"):
        block("temp_tower", "nozzle_temperature", sections=[{"z_from_mm": 0, "z_to_mm": 10, "value": 250},
                                                            {"z_from_mm": 11, "z_to_mm": 21, "value": 245}])
    with pytest.raises(ValueError, match="value"):     # retraction needs value, not sections
        block("retraction", "filament_retraction_length", sections=[])
    with pytest.raises(ValueError, match="test"):
        block("flow", "x", value=1)


@pytest.mark.parametrize("kw,match", [
    ({"test": "temp_tower", "variable": "nozzle_temperature", "sections": []}, "at least one"),
    ({"test": "temp_tower", "variable": "nozzle_temperature",
      "sections": [{"z_from_mm": 1, "z_to_mm": 11, "value": 250}]}, "0"),
    ({"test": "temp_tower", "variable": "nozzle_temperature",
      "sections": [{"z_from_mm": 0, "z_to_mm": 0, "value": 250}]}, "above"),
    ({"test": "temp_tower", "variable": "nozzle_temperature",
      "sections": [{"z_from_mm": 0, "z_to_mm": 11, "value": 250.5}]}, "whole"),
    ({"test": "temp_tower", "variable": "nozzle_temperature",
      "sections": [{"z_from_mm": 0, "z_to_mm": 11}]}, "value"),
    ({"test": "retraction", "variable": "", "value": 0.8}, "variable"),
    ({"test": "retraction", "variable": "filament_retraction_length", "value": True}, "number"),
    ({"test": "retraction", "variable": "filament_retraction_length", "value": float("nan")}, "number"),
    ({"test": "retraction", "variable": "filament_retraction_length", "value": 0.8, "samples": []}, "only"),
    ({"test": "fit", "variable": "press_fit_mm", "samples": []}, "at least one"),
    ({"test": "fit", "variable": "press_fit_mm", "samples": [{"label": "", "value": 0.1}]}, "label"),
])
def test_block_refuses(kw, match):
    test, variable = kw.pop("test"), kw.pop("variable")
    with pytest.raises(ValueError, match=match):
        block(test, variable, **kw)


def test_block_retraction_and_fit():
    assert block("retraction", "filament_retraction_length", value=0) == {
        "test": "retraction", "variable": "filament_retraction_length", "value": 0}
    assert block("fit", "press_fit_mm", samples=[{"label": ".00", "value": 0.0}]) == {
        "test": "fit", "variable": "press_fit_mm", "samples": [{"label": ".00", "value": 0.0}]}


def _manifest(tmp_path, **over):
    f = tmp_path / "p.3mf"
    f.write_bytes(b"3mf-bytes")
    m = tmp_path / "model.py"
    m.write_bytes(b"print('model')\n")
    kw = dict(
        kind="part", name="p", file=f, print_ready=True, model_path=m,
        overrides={}, profile=load_profile(),
        plates=[{"index": 1, "objects": []}], checks=checks_summary(Report()),
        estimate_g=1.0, hints={}, original_sha256=None,
    )
    kw.update(over)
    return build_manifest(**kw)


def test_build_manifest_without_calibration_has_no_key(tmp_path):
    man = _manifest(tmp_path)
    assert "calibration" not in man
    assert man["file_sha256"] == hashlib.sha256(b"3mf-bytes").hexdigest()


def test_build_manifest_with_calibration(tmp_path):
    cal = block("retraction", "filament_retraction_length", value=0.6)
    man = _manifest(tmp_path, calibration=cal)
    assert man["calibration"] == cal
    assert man["schema"] == 1
