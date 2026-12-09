"""example-topology: a shelf bracket whose shape comes from its loads (cadlib.topology, roadmap 7c).

The design domain is a free block in front of the wall plate. The optimiser decides where material
goes so that a shelf load at its tip or its middle (two load cases) reaches the two screws, sized to
the safety factor of printer.toml. The wall plate and the shelf rest are kept solid, the screw holes
and a driver channel in front of each screw head stay empty.

Frame: the wall is the plane x = 0, the bracket reaches along +X, the shelf rests on the top (+Z),
the width runs along Y centred on y = 0. Printed standing on its wall plate (-x on the bed): the
overhang filter grows everything up from the plate at 45° or steeper, so no supports.

Build: uv run cad.py build parts/example-topology (frozen result: seconds);
       uv run cad.py build parts/example-topology --topo after a change (the full run, minutes).
"""

from build123d import Align, Box, Cylinder, Pos, Rot

from cadlib import fasteners as f
from cadlib import topology as tp

# --- parameters, mm ---
REACH = 90.0            # from the wall to the shelf's front edge
HEIGHT = 80.0           # from the bracket's foot to the shelf rest's top
WIDTH = 30.0            # across, along Y
PLATE_T = 4.0           # wall plate thickness
REST_T = 3.0            # shelf rest thickness (the strip the board lies on)
SCREW = "M4"            # wall screws
HARDWARE = [(f"screw {SCREW}x20", 2)]   # bought parts per copy: the two mounting screws (length to suit what they go into)
SCREW_Z = (14.0, 62.0)  # screw heights
DRIVER_D = 10.0         # a clear channel for the screwdriver in front of each screw head
LOAD_KG = 10.0          # a shelf of books, at its tip or in its middle (one at a time)

NAME = "example-topology"
EXPECTED_BODIES = 1
FORMATS = ("stl", "3mf")          # a smooth optimised mesh: no STEP
PRINT_DOWN = "-x"
PRINT_HINTS = {"goal": "strength", "goal_reason": "carries a shelf for months", "material": "PETG"}

LOADS = [
    {"kg": LOAD_KG, "at": (REACH - 3, 0, HEIGHT - 1), "dir": "-z", "class": "held", "case": "tip"},
    {"kg": LOAD_KG, "at": (REACH / 2, 0, HEIGHT - 1), "dir": "-z", "class": "held", "case": "middle"},
]


def _hole_d(p) -> float:
    return f.metric(SCREW).clear_fine + p.hole_clearance_mm


SUPPORT = [
    tp.hole((0, 0, SCREW_Z[0]), "x", 4.5, length=2 * PLATE_T),
    tp.hole((0, 0, SCREW_Z[1]), "x", 4.5, length=2 * PLATE_T),
    tp.box((-1, -WIDTH / 2 - 1, -1), (1, WIDTH / 2 + 1, HEIGHT / 2), fix="x"),   # the plate's foot presses on the wall
]


def _validate(p) -> None:
    if PLATE_T < 2 * p.min_wall_mm or REST_T < 2 * p.min_wall_mm:
        raise ValueError(f"PLATE_T and REST_T must be at least {2 * p.min_wall_mm:.1f} mm (two walls)")
    if WIDTH < DRIVER_D + 2 * p.min_wall_mm:
        raise ValueError(f"WIDTH {WIDTH} leaves no wall beside the {DRIVER_D} mm driver channel")
    if not 0 < SCREW_Z[0] < SCREW_Z[1] < HEIGHT - REST_T - DRIVER_D / 2:
        raise ValueError(f"SCREW_Z {SCREW_Z}: two heights inside the plate, below the shelf rest")


def build(p):
    _validate(p)
    domain = Pos(0, -WIDTH / 2, 0) * Box(REACH, WIDTH, HEIGHT, align=(Align.MIN, Align.MIN, Align.MIN))
    plate = Pos(0, -WIDTH / 2, 0) * Box(PLATE_T, WIDTH, HEIGHT, align=(Align.MIN, Align.MIN, Align.MIN))
    rest = Pos(0, -WIDTH / 2, HEIGHT - REST_T) * Box(REACH, WIDTH, REST_T, align=(Align.MIN, Align.MIN, Align.MIN))
    holes, channels = [], []
    for z in SCREW_Z:
        holes.append(Pos(PLATE_T, 0, z) * Rot(0, 90, 0) * f.clearance_hole(SCREW, PLATE_T + 1, p))
        channels.append(Pos(PLATE_T + REACH / 2, 0, z) * Rot(0, 90, 0) * Cylinder(DRIVER_D / 2, REACH))
    return tp.optimize(domain, p, LOADS, SUPPORT, keep=[plate, rest], avoid=holes + channels,
                       print_down=PRINT_DOWN, material=PRINT_HINTS["material"], symmetry="y")
