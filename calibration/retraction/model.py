"""Retraction test: two thin pillars on a base, printed once per retraction value.

The nozzle jumps between the pillars on every layer: too little retraction leaves strings across
the gap, too much leaves gaps or blobs. The value is embossed on the base, so the prints of one run
never get mixed up. The print manifest names the variable and the value (`CALIBRATION`); the
slicing connector sets it as a filament override for this print only.

Our own drawing from the usual facts of retraction tests (two pillars about 20 mm apart).

Build: uv run cad.py build calibration/retraction --print-ready --set VALUE=0.6
       uv run cad.py build calibration/retraction --print-ready --set VARIABLE='speed' --set VALUE=30
"""

from build123d import Box, Cylinder, Pos, extrude

from cadlib.calibration import block
from cadlib.text import label

# --- the value under test --------------------------------------------------------------------------
VARIABLE = "length"     # "length" (mm, filament_retraction_length) or "speed" (mm/s, filament_retraction_speed)
VALUE = 0.8             # the retraction length in mm, or the speed in mm/s (P2S default: 0.8 mm, 30 mm/s)

# --- parameters, mm --------------------------------------------------------------------------------
BASE_L = 30.0           # base along X
BASE_W = 8.0            # base along Y
BASE_T = 0.6            # base thickness (3 layers of 0.2)
PILLAR_D = 3.0          # pillar diameter
PILLAR_H = 10.0         # pillar height above the base
PILLAR_GAP = 22.0       # between the pillars' centres: the travel that strings
LABEL_SIZE = 4.0        # value digits height, on the base between the pillars

VARIABLES = {           # VARIABLE -> (registry key, allowed range); the ranges of bambu-mcp's registry
    "length": ("filament_retraction_length", (0.0, 10.0)),
    "speed": ("filament_retraction_speed", (1.0, 120.0)),
}

NAME = "retraction"
EXPECTED_BODIES = 1
SECTION = ("y", 0.0)    # through both pillars


def _value() -> float:
    if VARIABLE not in VARIABLES:
        raise ValueError(f"VARIABLE = {VARIABLE!r}: one of {', '.join(VARIABLES)}")
    if isinstance(VALUE, bool) or not isinstance(VALUE, (int, float)):
        raise ValueError(f"VALUE must be a number, got {VALUE!r}")
    lo, hi = VARIABLES[VARIABLE][1]
    if not lo <= VALUE <= hi:
        raise ValueError(f"VALUE = {VALUE:g}: the retraction {VARIABLE} is allowed {lo:g}..{hi:g}")
    if VARIABLE == "speed" and VALUE != int(VALUE):
        raise ValueError(f"VALUE = {VALUE:g}: a retraction speed is a whole number of mm/s")
    if VARIABLE == "length" and round(VALUE, 2) != VALUE:
        raise ValueError(f"VALUE = {VALUE:g}: a retraction length in steps of 0.01 mm at most")
    return VALUE


def label_text() -> str:
    """Length with one decimal ("0.0", "0.8"), two when the value has them ("0.25"); speed whole ("30")."""
    v = _value()
    if VARIABLE == "speed":
        return f"{int(v)}"
    return f"{v:.1f}" if round(v, 1) == v else f"{v:.2f}"


def _validate(p) -> None:
    _value()
    if PILLAR_D < p.min_wall_mm or BASE_T < 2 * p.layer_mm:
        raise ValueError(f"PILLAR_D or BASE_T too thin for this nozzle and layer (min_wall {p.min_wall_mm:g} mm)")
    room = PILLAR_GAP - PILLAR_D - 2.0
    width = label(label_text(), LABEL_SIZE).bounding_box().size.X
    if width > room:
        raise ValueError(f"the label {label_text()!r} is {width:.1f} mm wide, the pillars leave {room:.1f} mm")
    if PILLAR_GAP + PILLAR_D > BASE_L or LABEL_SIZE > BASE_W - 1:
        raise ValueError("the pillars or the label don't fit on the base: widen BASE_L or BASE_W")


def build(p):
    _validate(p)
    body = Pos(0, 0, BASE_T / 2) * Box(BASE_L, BASE_W, BASE_T)
    body += [Pos(x, 0, BASE_T + PILLAR_H / 2) * Cylinder(PILLAR_D / 2, PILLAR_H)
             for x in (-PILLAR_GAP / 2, PILLAR_GAP / 2)]
    relief = 3 * p.layer_mm
    body += extrude(Pos(0, 0, BASE_T) * label(label_text(), LABEL_SIZE), amount=relief)
    return body


def CALIBRATION(p) -> dict:
    v = _value()
    return block("retraction", VARIABLES[VARIABLE][0], value=int(v) if VARIABLE == "speed" else float(v))
