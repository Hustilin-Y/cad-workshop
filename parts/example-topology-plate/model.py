"""example-topology-plate: a flat shelf bracket laid out by its loads in planar mode (cadlib.topology).

A plate screwed flat to the side of a post (two M4 screws through it along Z) carries a shelf on
its top edge. The optimiser works on the plate's X-Y section: where the material goes so a shelf
load at the tip or in the middle (two load cases) reaches the screws, sized to the safety factor.
The result is a B-rep outline extruded through the thickness, so a STEP comes out too.

Frame: the post's side is the plate's back (z = 0), the post's edge runs along Y at x = 0, the
shelf rests on the top edge (+Y), the loads push along -Y. Printed flat (-z on the bed): every
load lies in the layers.

Build: uv run cad.py build parts/example-topology-plate (frozen result: seconds);
       --topo after a change (the full run, a minute or two).
"""

from build123d import Align, Box, Cylinder, Pos

from cadlib import fasteners as f
from cadlib import topology as tp

# --- parameters, mm ---
REACH = 110.0           # from the post's edge to the shelf's front edge
HEIGHT = 90.0           # from the plate's foot to the shelf rest's top
THICK = 8.0             # plate thickness
REST_W = 5.0            # the shelf rest strip along the top edge
SCREW = "M4"
HARDWARE = [(f"screw {SCREW}x20", 2)]   # bought parts per copy: the two mounting screws (length to suit what they go into)
SCREW_X = 9.0           # screw axis from the post's edge
SCREW_Y = (18.0, 66.0)  # screw heights
BOSS = 4.0              # solid ring round each screw hole, wall thickness
LOAD_KG = 4.0           # on the shelf, at its tip or in its middle (one at a time)

NAME = "example-topology-plate"
EXPECTED_BODIES = 1
PRINT_HINTS = {"goal": "strength", "goal_reason": "carries a shelf for months", "material": "PETG"}

LOADS = [
    {"kg": LOAD_KG, "at": (REACH - 3, HEIGHT - 1, THICK / 2), "dir": "-y", "class": "held", "case": "tip"},
    {"kg": LOAD_KG, "at": (REACH / 2, HEIGHT - 1, THICK / 2), "dir": "-y", "class": "held", "case": "middle"},
]
SUPPORT = [tp.hole((SCREW_X, y, THICK / 2), "z", 4.5) for y in SCREW_Y]


def _validate(p) -> None:
    if THICK < 2 * p.min_wall_mm or REST_W < 2 * p.min_wall_mm or BOSS < 2 * p.min_wall_mm:
        raise ValueError(f"THICK, REST_W and BOSS must be at least {2 * p.min_wall_mm:.1f} mm (two walls)")
    hole = f.metric(SCREW).clear_fine + p.hole_clearance_mm
    if SCREW_X < hole / 2 + BOSS:
        raise ValueError(f"SCREW_X {SCREW_X}: the boss round the {hole:.1f} mm hole sticks out past x = 0")


def build(p):
    _validate(p)
    hole_d = f.metric(SCREW).clear_fine + p.hole_clearance_mm
    domain = Box(REACH, HEIGHT, THICK, align=(Align.MIN, Align.MIN, Align.MIN))
    rest = Pos(0, HEIGHT - REST_W, 0) * Box(REACH, REST_W, THICK, align=(Align.MIN, Align.MIN, Align.MIN))
    bosses = [Pos(SCREW_X, y, THICK / 2) * Cylinder(hole_d / 2 + BOSS, THICK) for y in SCREW_Y]
    holes = [Pos(SCREW_X, y, THICK) * f.clearance_hole(SCREW, THICK + 1, p) for y in SCREW_Y]
    return tp.optimize(domain, p, LOADS, SUPPORT, keep=[rest, *bosses], avoid=holes, print_down="-z",
                       material=PRINT_HINTS["material"], planar=True)
