"""quality-seam: reference coupon for the seam spike.

A cylinder and a box with rounded vertical edges on one thin base. The box's -Y face has a full
height seam channel (`cadlib.seams.seam_channel`, a small square groove whose walls the role map
tags `seam`), where the slicer's seam is aimed at against the default one.

Build: uv run cad.py build calibration/quality-seam --print-ready
"""

from build123d import Box, Cylinder, Pos, extrude, fillet, Axis

from cadlib.seams import seam_channel
from cadlib.text import label

# --- parameters, mm ---
CYL_D = 30.0            # cylinder diameter
HEIGHT = 40.0           # both shapes, above the base
BOX_W = 30.0            # X
BOX_D = 30.0            # Y
FILLET_R = 6.0          # vertical edge fillets of the box
CHANNEL = 1.2           # square seam channel on the box's -Y face, full height
GAP = 10.0              # between the shapes
BASE_T = 1.0            # shared base thickness
MARGIN = 3.0            # base margin around the shapes
LABEL_SIZE = 5.0        # label font height
LABEL_RELIEF = 0.6      # label relief on the base (3 layers of 0.2)

BOX_X0 = 0.0
BOX_Y0 = 0.0
BOX_CX = BOX_X0 + BOX_W / 2
CYL_CX = BOX_X0 + BOX_W + GAP + CYL_D / 2
CYL_CY = BOX_Y0 + BOX_D / 2

NAME = "quality-seam"
EXPECTED_BODIES = 1     # both shapes sit on the base
SECTION = None
PRINT_HINTS = {"goal": "quality", "goal_reason": "reference coupon for a seam-paint spike: visible seam matters"}


def _validate(p) -> None:
    """Printability before building: a clear ValueError instead of strange geometry."""
    if FILLET_R * 2 >= min(BOX_W, BOX_D):
        raise ValueError("FILLET_R is too big for the box")


def build(p):
    _validate(p)
    base_x0, base_x1 = BOX_X0 - MARGIN, CYL_CX + CYL_D / 2 + MARGIN
    base_y0, base_y1 = BOX_Y0 - MARGIN - LABEL_SIZE - 2, BOX_Y0 + BOX_D + MARGIN
    base = Pos((base_x0 + base_x1) / 2, (base_y0 + base_y1) / 2, BASE_T / 2) * Box(
        base_x1 - base_x0, base_y1 - base_y0, BASE_T
    )

    box = Pos(BOX_CX, BOX_Y0 + BOX_D / 2, BASE_T + HEIGHT / 2) * Box(BOX_W, BOX_D, HEIGHT)
    box = fillet(box.edges().filter_by(Axis.Z), FILLET_R)
    # seam_channel refuses a groove under two nozzle widths; .at() keeps its seam mark on the walls
    box = box - seam_channel(HEIGHT, p, width=CHANNEL, depth=CHANNEL).at(Pos(BOX_CX, BOX_Y0, BASE_T))

    cyl = Pos(CYL_CX, CYL_CY, BASE_T + HEIGHT / 2) * Cylinder(CYL_D / 2, HEIGHT)

    tag = extrude(
        Pos((base_x0 + base_x1) / 2, base_y0 + MARGIN / 2 + LABEL_SIZE / 2 + 1, BASE_T) * label("QS", LABEL_SIZE),
        amount=LABEL_RELIEF,
    )
    return base + box + cyl + tag
