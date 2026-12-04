"""quality-wall: reference coupon for wall banding and scale ticks.

A hollow box (open top) and a cylinder on one thin base. The box's +Y face carries a strip of
horizontal tick grooves: scanned on a flatbed, they give the scale in a photo without DPI and
the wall's banding is measured next to them. The cylinder shows the same layers on a curved wall.

Build: uv run cad.py build calibration/quality-wall --print-ready
"""

from build123d import Box, Cylinder, Pos, extrude

from cadlib.text import label

# --- parameters, mm ---
BOX_W = 40.0            # X
BOX_D = 20.0            # Y
BOX_H = 60.0            # Z, above the base
WALL = 2.0              # box wall
CYL_D = 30.0            # cylinder diameter
CYL_H = 60.0            # cylinder height, above the base
GAP = 8.0               # between the box and the cylinder
BASE_T = 1.0            # shared base thickness
MARGIN = 4.0            # base margin around the shapes
LABEL_SIZE = 5.0        # label font height
LABEL_RELIEF = 0.6      # label relief on the base (3 layers of 0.2)
TICK_STRIP_W = 4.0      # width of the tick strip at the -X end of the +Y face
TICK_DEPTH = 0.4        # groove depth into the wall
TICK_H = 0.6            # groove height (3 layers of 0.2)
TICK_PITCH = 5.0        # between grooves
TICK_Z0 = 5.0           # first groove's lower edge, Z from the bed
TICK_Z1 = 55.0          # last groove's lower edge

BOX_X0 = 0.0
BOX_Y0 = 0.0
BOX_Y1 = BOX_Y0 + BOX_D                                 # the +Y face of the box
CYL_CX = BOX_X0 + BOX_W + GAP + CYL_D / 2
CYL_CY = BOX_Y0 + BOX_D / 2

NAME = "quality-wall"
EXPECTED_BODIES = 1     # box and cylinder both sit on the base
SECTION = None
PRINT_HINTS = {"goal": "balanced", "goal_reason": "reference coupon: scanned for wall banding"}


def _validate(p) -> None:
    """Printability before building: a clear ValueError instead of strange geometry."""
    if WALL < p.min_wall_mm:
        raise ValueError(f"WALL = {WALL} mm is thinner than the minimum wall {p.min_wall_mm} mm")
    if WALL - TICK_DEPTH < p.min_wall_mm:
        raise ValueError(f"the wall left behind a tick ({WALL - TICK_DEPTH} mm) is thinner than {p.min_wall_mm} mm")
    if TICK_H < p.layer_mm:
        raise ValueError(f"TICK_H = {TICK_H} mm is below one layer ({p.layer_mm} mm)")


def _ticks():
    zs = []
    z = TICK_Z0
    while z <= TICK_Z1 + 1e-9:
        zs.append(z)
        z += TICK_PITCH
    return [
        Pos(BOX_X0 + TICK_STRIP_W / 2, BOX_Y1 - TICK_DEPTH / 2, z + TICK_H / 2)
        * Box(TICK_STRIP_W, TICK_DEPTH, TICK_H)
        for z in zs
    ]


def build(p):
    _validate(p)
    x1 = BOX_X0 + BOX_W
    base_x0, base_x1 = BOX_X0 - MARGIN, CYL_CX + CYL_D / 2 + MARGIN
    base_y0, base_y1 = CYL_CY - CYL_D / 2 - MARGIN - LABEL_SIZE - 2, CYL_CY + CYL_D / 2 + MARGIN
    base = Pos((base_x0 + base_x1) / 2, (base_y0 + base_y1) / 2, BASE_T / 2) * Box(
        base_x1 - base_x0, base_y1 - base_y0, BASE_T
    )

    box = Pos((BOX_X0 + x1) / 2, (BOX_Y0 + BOX_Y1) / 2, BASE_T + BOX_H / 2) * Box(BOX_W, BOX_D, BOX_H)
    cavity = Pos((BOX_X0 + x1) / 2, (BOX_Y0 + BOX_Y1) / 2, BASE_T + BOX_H / 2 + 0.5) * Box(
        BOX_W - 2 * WALL, BOX_D - 2 * WALL, BOX_H + 1
    )
    box = box - cavity
    box = box - _ticks()

    cyl = Pos(CYL_CX, CYL_CY, BASE_T + CYL_H / 2) * Cylinder(CYL_D / 2, CYL_H)

    tag = extrude(
        Pos((BOX_X0 + x1) / 2, base_y0 + MARGIN / 2 + LABEL_SIZE / 2 + 1, BASE_T) * label("QW", LABEL_SIZE),
        amount=LABEL_RELIEF,
    )
    return base + box + cyl + tag
