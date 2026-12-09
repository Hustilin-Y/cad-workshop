"""Temperature tower: one block per nozzle temperature, hottest at the bottom.

Each block carries its temperature on the front, a 45° overhang on the left, a steeper one (30°
from horizontal) on the right and a short bridge over a slot through the tower. The print manifest
names the height range of every block (`CALIBRATION`): the slicing connector puts an `M104` at the
first layer of each one. The geometry does not depend on the temperatures except for the labels.

Our own drawing from the usual facts of temperature towers (10 mm blocks, overhangs, a bridge).

Build: uv run cad.py build calibration/temp-tower --print-ready --set START_C=250 --set STEP_C=5 --set BLOCKS=7
"""

import math

from build123d import Box, Plane, Polygon, Pos, Rot, extrude

from cadlib.calibration import block
from cadlib.text import label

# --- parameters (°C) -----------------------------------------------------------------------------
START_C = 250           # bottom block, the hottest
STEP_C = 5              # each block above is this much colder
BLOCKS = 7              # number of blocks (temperatures)

# --- parameters, mm ------------------------------------------------------------------------------
BASE_H = 1.0            # base plate under the tower
BASE_MARGIN = 1.0       # base plate beyond the tower on each side
BLOCK_H = 10.0          # one block (one temperature)
DEPTH = 15.0            # tower depth along Y: deep enough that the top blocks do not sway
CORE_W = 16.0           # the solid core carrying the label
BRIDGE_L = 18.0         # the bridge's free span and the stringing gap: long enough that the sag differs
                        # between temperatures (an 8 mm bridge held at every one)
BRIDGE_T = 1.0          # bridge thickness at the top of each block
PILLAR_W = 5.0          # the pillar the bridge lands on
OH_H = 5.0              # height of each overhang wedge, at the top of its block
W45 = OH_H / math.tan(math.radians(45))   # left wedge reach: a 45° overhang
W30 = OH_H / math.tan(math.radians(30))   # right wedge reach: 30° from horizontal
LABEL_SIZE = 5.0        # temperature digits height
LABEL_RELIEF = 0.6      # how far the digits stand out of the front face

# --- limits --------------------------------------------------------------------------------------
MIN_C, MAX_C = 150, 320           # the tower's whole range (bambu-mcp clamps to its registry too)
BLOCKS_RANGE = (2, 12)
BRIDGE_RANGE = (5.0, 25.0)        # the sag is the test, so the bridge may be longer than max_bridge_mm
STEP_RANGE = (1, 20)

NAME = "temp-tower"
EXPECTED_BODIES = 1
SECTION = ("y", 0.0)    # through the middle: the bridge slots and the overhang wedges
# No goal: bambu-mcp pins the process for a calibration run. No supports: the overhangs are the test.
PRINT_HINTS = {"supports": "none"}


def _whole(name: str, v) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v):
        raise ValueError(f"{name} must be a whole number, got {v!r}")
    return int(v)


def _in(name: str, v: int, lo: int, hi: int) -> None:
    if not lo <= v <= hi:
        raise ValueError(f"{name} = {v}: allowed {lo}..{hi}")


def label_for(i: int) -> str:
    return f"{_whole('START_C', START_C) - i * _whole('STEP_C', STEP_C)}"


def _validate(p) -> None:
    start, step, blocks = _whole("START_C", START_C), _whole("STEP_C", STEP_C), _whole("BLOCKS", BLOCKS)
    _in("BLOCKS", blocks, *BLOCKS_RANGE)
    _in("STEP_C", step, *STEP_RANGE)
    if start > MAX_C:
        raise ValueError(f"START_C = {start}: the hottest block may be at most {MAX_C} °C")
    top = start - (blocks - 1) * step
    if top < MIN_C:
        raise ValueError(f"the top block would be {top} °C (START_C {start} - (BLOCKS-1) x STEP_C {step}): "
                         f"at least {MIN_C} °C, lower BLOCKS or STEP_C")
    if not BRIDGE_RANGE[0] <= BRIDGE_L <= BRIDGE_RANGE[1]:
        raise ValueError(f"BRIDGE_L = {BRIDGE_L:g} mm: allowed {BRIDGE_RANGE[0]:g}..{BRIDGE_RANGE[1]:g}")
    if min(PILLAR_W, BRIDGE_T * 2, DEPTH) < p.min_wall_mm:
        raise ValueError(f"PILLAR_W, BRIDGE_T or DEPTH under min_wall ({p.min_wall_mm:g} mm)")
    if BRIDGE_T + OH_H >= BLOCK_H:
        raise ValueError("BRIDGE_T + OH_H must leave room in BLOCK_H for the slot under the bridge")
    widest = max(label(label_for(i), LABEL_SIZE).bounding_box().size.X for i in range(blocks))
    if widest > CORE_W - 2:
        raise ValueError(f"the labels are {widest:.1f} mm wide: CORE_W ({CORE_W:g}) needs at least {widest + 2:.1f}")
    if LABEL_SIZE > BLOCK_H - 2:
        raise ValueError(f"LABEL_SIZE {LABEL_SIZE:g} doesn't fit in BLOCK_H {BLOCK_H:g} with 1 mm above and below")


def _x() -> dict[str, float]:
    """X of each feature's edges, the tower centred on X = 0."""
    total = W45 + CORE_W + BRIDGE_L + PILLAR_W + W30
    x0 = -total / 2
    core = x0 + W45
    pillar = core + CORE_W + BRIDGE_L
    return {"left": x0, "core": core, "gap": core + CORE_W, "pillar": pillar,
            "right_wedge": pillar + PILLAR_W, "right": x0 + total}


def _profile_xz(i: int, x: dict[str, float]):
    """Block i's side outline (X, Z), extruded later through the depth."""
    z0 = BASE_H + i * BLOCK_H
    z1 = z0 + BLOCK_H
    zw = z1 - OH_H

    def rect(xa, xb, za, zb):
        return Polygon((xa, za), (xb, za), (xb, zb), (xa, zb), align=None)

    return [
        rect(x["core"], x["gap"], z0, z1),                                         # core
        rect(x["gap"], x["pillar"], z1 - BRIDGE_T, z1),                            # bridge
        rect(x["pillar"], x["right_wedge"], z0, z1),                               # pillar
        Polygon((x["core"], zw), (x["core"], z1), (x["core"] - W45, z1), align=None),             # 45°
        Polygon((x["right_wedge"], zw), (x["right_wedge"] + W30, z1), (x["right_wedge"], z1), align=None),  # 30°
    ]


def build(p):
    _validate(p)
    x = _x()
    faces = [f for i in range(BLOCKS) for f in _profile_xz(i, x)]
    side = faces[0]
    for f in faces[1:]:
        side = side + f
    # Plane.XZ extrudes towards -Y: the tower spans Y from -DEPTH/2 (front) to +DEPTH/2.
    tower = Pos(0, DEPTH / 2, 0) * extrude(Plane.XZ * side, amount=DEPTH)
    base_w = x["right"] - x["left"] + 2 * BASE_MARGIN
    body = tower + Pos((x["left"] + x["right"]) / 2, 0, BASE_H / 2) * Box(base_w, DEPTH + 2 * BASE_MARGIN, BASE_H)
    cx = (x["core"] + x["gap"]) / 2
    for i in range(BLOCKS):
        zc = BASE_H + (i + 0.5) * BLOCK_H
        digits = extrude(label(label_for(i), LABEL_SIZE), amount=LABEL_RELIEF)
        # Rot(90, 0, 0): the text's up goes to +Z, its relief to -Y, out of the front face.
        body += Pos(cx, -DEPTH / 2, zc) * Rot(90, 0, 0) * digits
    return body


def CALIBRATION(p) -> dict:
    """Section i is block i: from the bed (section 0 takes the base plate) to the block's top."""
    sections = [
        {"z_from_mm": 0.0 if i == 0 else BASE_H + i * BLOCK_H,
         "z_to_mm": BASE_H + (i + 1) * BLOCK_H,
         "value": START_C - i * STEP_C}
        for i in range(BLOCKS)
    ]
    return block("temp_tower", "nozzle_temperature", sections=sections)
