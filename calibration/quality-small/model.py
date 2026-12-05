"""quality-small: reference coupon for a thin tall column with scale ticks.

An 8 x 8 mm column on a small base. Its +Y face has the same tick strip as quality-wall,
on 2 mm of width.

Build: uv run cad.py build calibration/quality-small --print-ready
"""

from build123d import Box, Pos, extrude

from cadlib.text import label

# --- parameters, mm ---
COL_W = 8.0             # X
COL_D = 8.0             # Y
COL_H = 40.0            # Z, above the base
BASE_W = 20.0           # base X
BASE_D = 20.0           # base Y
BASE_T = 1.0            # base thickness
LABEL_SIZE = 3.5        # label font height
LABEL_RELIEF = 0.6      # label relief on the base (3 layers of 0.2)
TICK_STRIP_W = 2.0      # width of the tick strip at the -X end of the +Y face
TICK_INSET = 1.0        # from the column's -X face to the strip
TICK_DEPTH = 0.4        # groove depth into the column
TICK_H = 0.6            # groove height (3 layers of 0.2)
TICK_PITCH = 5.0        # between grooves
TICK_Z0 = 5.0           # first groove's lower edge, Z from the bed
TICK_Z1 = 40.0          # last groove's lower edge (the strip stops 0.4 mm under the top at Z = 41)

COL_Y1 = COL_D / 2                  # the +Y face of the column
TICK_X0 = -COL_W / 2 + TICK_INSET   # the strip's -X edge

NAME = "quality-small"
EXPECTED_BODIES = 1     # the column sits on the base
SECTION = None
PRINT_HINTS = {"goal": "balanced", "goal_reason": "reference coupon: scanned for banding on a small part"}


def _validate(p) -> None:
    """Printability before building: a clear ValueError instead of strange geometry."""
    if COL_W - TICK_DEPTH < p.min_wall_mm or COL_D - TICK_DEPTH < p.min_wall_mm:
        raise ValueError("the column is too thin for the tick grooves")
    if TICK_STRIP_W > COL_W - 2 * TICK_INSET:
        raise ValueError("the tick strip does not fit on the column's face")


def build(p):
    _validate(p)
    base = Pos(0, 0, BASE_T / 2) * Box(BASE_W, BASE_D, BASE_T)
    col = Pos(0, 0, BASE_T + COL_H / 2) * Box(COL_W, COL_D, COL_H)
    zs = []
    z = TICK_Z0
    while z <= TICK_Z1 + 1e-9:
        zs.append(z)
        z += TICK_PITCH
    col = col - [
        Pos(TICK_X0 + TICK_STRIP_W / 2, COL_Y1 - TICK_DEPTH / 2, z + TICK_H / 2) * Box(TICK_STRIP_W, TICK_DEPTH, TICK_H)
        for z in zs
    ]
    tag = extrude(Pos(0, -(COL_D / 2 + (BASE_D / 2 - COL_D / 2) / 2), BASE_T) * label("QSm", LABEL_SIZE), amount=LABEL_RELIEF)
    return base + col + tag
