"""{{name}}: <what it is and where it goes>.

Build: uv run cad.py build parts/{{name}}
"""

from build123d import Box, Pos

from cadlib import fasteners as f  # noqa: F401  holes for screws, nuts, inserts

# --- parameters, mm ---
WIDTH = 40.0        # X
DEPTH = 20.0        # Y
HEIGHT = 10.0       # Z

NAME = "{{name}}"
EXPECTED_BODIES = 1
SECTION = None      # "x" / "y" / "z" or ("y", 12.5): a section in the preview
PRINT_DOWN = None   # the side on the bed when printed, if not the model's bottom: "-y", "+z"… (support and overhang checks)
# HARDWARE = [("screw M3x12", 4), ("insert M3", 4)]   # bought parts per copy (screw, nut, washer, insert, magnet, other ...); [] for none. Priced from hardware.toml
# LOADS = [{"kg": 5, "at": (120, 0, 10), "dir": "-z", "class": "held"}]   # what it carries ("n": 50 for newtons; class: short, repeated, held, cyclic + "cycles")
# SUPPORT = "-x"            # where it is held: one side (a cantilever) or ("-x", "+x") (a beam on two supports)
# ENVIRONMENT = "car-dash"   # where it lives (printer.toml [environments]): the build checks the plastic's heat limit; or SERVICE_TEMP_C = 65
# RULES_OFF = {"bed_chamfer", "teardrop", "sacrificial_bridge", "overhang_chamfer"}   # turn the compiler's geometry rules off (all four are on by default)
# LOAD_DIR = (0, 0, -1)     # direction of the load, set by hand: orient prefers layers along it (never derived from LOADS)
# COPIES = 10               # this many copies on one plate, each its own object (the printer can skip one); build() returns ONE copy
# COPIES_GAP = 6.0          # mm between copies (default: 10 mm or two minimum walls); COPIES_STAGGER = True: offset rows for round parts

# Hints for the slicing step (written into out/<name>.print.json by `build --print-ready`); all optional.
# Keys: walls (1..10), infill_pct (0..100), infill_pattern (grid, gyroid, honeycomb, cubic, line, rectilinear,
# zig-zag, adaptivecubic, lightning), supports (none, auto, tree, normal), brim (none, auto, outer),
# material (a plastic from printer.toml), material_reason (up to 200 characters), goal (balanced, speed, strength,
# quality, cheap, light, fit, watertight, or a list of two) and goal_reason (up to 200 characters).
# Give a goal OR explicit walls/infill hints: when both are set, the goal's base point wins for the settings it sets (walls, infill and so on).
# PRINT_HINTS = {"walls": 4, "infill_pct": 25, "infill_pattern": "gyroid"}
# PRINT_HINTS = {"goal": ["fit", "strength"], "goal_reason": "load-bearing bracket with a press fit"}


def _validate(p) -> None:
    """Printability before building: a clear ValueError instead of strange geometry."""
    for name, size in (("WIDTH", WIDTH), ("DEPTH", DEPTH), ("HEIGHT", HEIGHT)):
        if size < p.min_wall_mm:
            raise ValueError(f"{name} = {size} mm is thinner than the minimum wall {p.min_wall_mm} mm")
    # next: the wall around each hole ≥ p.min_wall_mm, the screw is long enough, and so on


def build(p):
    """p — the printer profile: p.hole_clearance_mm, p.slide_fit_mm, p.press_fit_mm, p.thread_clearance_mm, p.min_wall_mm, p.layer_mm."""
    _validate(p)
    body = Pos(0, 0, HEIGHT / 2) * Box(WIDTH, DEPTH, HEIGHT)
    return body
