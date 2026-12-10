"""The `calibration` block of the print manifest: which value a calibration print carries.

A calibration model (or a fit coupon) tells the slicing connector the variable it tests and the
value of each part of the print, nothing about how to slice it:

- `temp_tower`: `sections`, contiguous height ranges bottom-up from 0, one value each;
- `retraction`: one `value` for the whole print;
- `fit`: `samples`, the labels printed on the coupon and their values.

`variable` is the connector's registry key (`nozzle_temperature`, `filament_retraction_length`)
or, for a fit, the `printer.toml` key the winner goes to. The connector checks the values against
its registry; this module only checks the shape, so a bad block never reaches a manifest.
"""

from __future__ import annotations

import math
from typing import Final

TESTS: Final = ("temp_tower", "retraction", "fit")
_SHAPE: Final = {"temp_tower": "sections", "retraction": "value", "fit": "samples"}
WHOLE_VARIABLES: Final = ("nozzle_temperature",)   # values sent as integers (M104 S<int>)
_EPS: Final = 1e-6
# bambu-mcp's caps (its manifest.py): a block past one gets the whole manifest refused.
MAX_SECTIONS: Final = 20
MAX_SAMPLES: Final = 30
MAX_FIT_MM: Final = 2.0
MAX_LABEL: Final = 20


def _is_number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _value(v: object, variable: str, where: str) -> int | float:
    if not _is_number(v):
        raise ValueError(f"calibration {where}: value must be a number, got {v!r}")
    if variable in WHOLE_VARIABLES:
        if v != int(v):
            raise ValueError(f"calibration {where}: {variable} must be a whole number, got {v!r}")
        return int(v)
    return v


def _sections(sections: object, variable: str) -> list[dict]:
    if not isinstance(sections, list) or not sections:
        raise ValueError("calibration: a temp_tower needs at least one section")
    if len(sections) > MAX_SECTIONS:
        raise ValueError(f"calibration: {len(sections)} sections, bambu-mcp takes at most {MAX_SECTIONS}")
    out, z = [], 0.0
    for i, s in enumerate(sections):
        where = f"section {i}"
        if not isinstance(s, dict) or not {"z_from_mm", "z_to_mm", "value"} <= s.keys():
            raise ValueError(f"calibration {where}: needs z_from_mm, z_to_mm and value, got {s!r}")
        lo, hi = s["z_from_mm"], s["z_to_mm"]
        if not (_is_number(lo) and _is_number(hi)):
            raise ValueError(f"calibration {where}: heights must be numbers, got {lo!r}, {hi!r}")
        if abs(lo - z) > _EPS:
            start = "start at 0" if i == 0 else f"be contiguous (section {i - 1} ends at {z:g})"
            raise ValueError(f"calibration {where}: sections must {start}, this one starts at {lo:g}")
        if not hi > lo + _EPS:
            raise ValueError(f"calibration {where}: z_to_mm {hi:g} must be above z_from_mm {lo:g}")
        out.append({"z_from_mm": round(float(lo), 3), "z_to_mm": round(float(hi), 3),
                    "value": _value(s["value"], variable, where)})
        z = hi
    return out


def _samples(samples: object, variable: str) -> list[dict]:
    if not isinstance(samples, list) or not samples:
        raise ValueError("calibration: a fit needs at least one sample")
    if len(samples) > MAX_SAMPLES:
        raise ValueError(f"calibration: {len(samples)} samples, bambu-mcp takes at most {MAX_SAMPLES}: "
                         "a coarser --step or a shorter range")
    out = []
    for i, s in enumerate(samples):
        where = f"sample {i}"
        if not isinstance(s, dict) or not {"label", "value"} <= s.keys():
            raise ValueError(f"calibration {where}: needs label and value, got {s!r}")
        label = s["label"]
        if not isinstance(label, str) or not label.strip() or len(label) > MAX_LABEL or not label.isprintable():
            raise ValueError(f"calibration {where}: label must be the text printed on the sample, 1..{MAX_LABEL} "
                             f"characters, got {label!r}")
        value = _value(s["value"], variable, where)
        if not 0 <= value <= MAX_FIT_MM:
            raise ValueError(f"calibration {where}: value {value:g} mm is outside 0..{MAX_FIT_MM:g} mm, "
                             "the range bambu-mcp takes")
        out.append({"label": label, "value": value})
    return out


def block(test: str, variable: str, *, sections: list[dict] | None = None, value: float | None = None,
          samples: list[dict] | None = None) -> dict:
    """The manifest's `calibration` block; ValueError when its shape breaks the contract."""
    if test not in TESTS:
        raise ValueError(f"calibration test {test!r}: one of {', '.join(TESTS)}")
    if not isinstance(variable, str) or not variable.strip():
        raise ValueError(f"calibration variable must name the setting or printer.toml key, got {variable!r}")
    given = {k for k, v in (("sections", sections), ("value", value), ("samples", samples)) if v is not None}
    want = _SHAPE[test]
    if given != {want}:
        extra = sorted(given - {want})
        tail = f", not {' or '.join(extra)}" if extra else ""
        raise ValueError(f"calibration {test}: takes only {want}{tail}")
    out: dict = {"test": test, "variable": variable}
    if test == "temp_tower":
        out["sections"] = _sections(sections, variable)
    elif test == "retraction":
        out["value"] = _value(value, variable, test)
    else:
        out["samples"] = _samples(samples, variable)
    return out
