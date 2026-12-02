"""example-styles: the cantilever bracket archetype of cadlib.style in one of five dialects (gothic, gaudi, hitech, parametric, biomech).

A wall plate with two screws, an arm along +X with an eye at the tip and the bracing between them.
The plate's back (x = -PLATE_T) goes against the wall, the arm's top is at z = HEIGHT, the depth
runs along Y. Try the dialects with --set:

Build: uv run cad.py build parts/example-styles --set STYLE='gaudi'
Load-driven (roadmap 7d): uv run cad.py build parts/example-styles --set STYLE='hitech' --set DRIVEN=True
lays the bracket out by its load (cadlib.topology) and draws it in the dialect (tp.styled: hitech,
gaudi, parametric, biomech; gothic stays cosmetic). A shelf load anywhere on the arm: add
--set LOAD_ALONG='shelf'. The bracket-only layouts of 7a/7b (cantilever_for_load, deprecated):
--set LEGACY=True.
"""

from build123d import Align, Box, Cylinder, Pos, Rot

from cadlib import topology as tp
from cadlib.style.archetypes import CantileverSpec, cantilever, cantilever_for_load

# --- parameters, mm ---
STYLE = "gothic"        # gothic, gaudi, hitech, parametric or biomech
REACH = 120.0           # arm length from the plate's front face to the tip
HEIGHT = 90.0           # plate height; the arm's top is at this height
DEPTH = 20.0            # thickness of the bracket along Y (the extrusion)
ROOT_T = 10.0           # arm thickness at the plate
PLATE_T = 6.0           # wall plate thickness
DRIVEN = False          # load-driven: laid out by the load (tp.styled), gothic excepted
LEGACY = False          # with DRIVEN: the deprecated bracket-only layouts (cantilever_for_load) instead
LOAD_N = 30.0           # the tip load the load-driven layout is sized for, N
LOAD_ALONG = "tip"      # load-driven: "tip" (hung at the tip hole) or "shelf" (anywhere on the arm)
SHELF_PATTERN = "triangles"  # legacy hitech shelf lattice: "triangles" or "isogrid"

NAME = "example-styles"
EXPECTED_BODIES = 1
PRINT_DOWN = "-y"       # lying on its side: every opening is a vertical through-cut, the load acts along the layers


def build(p):
    spec = CantileverSpec(reach=REACH, height=HEIGHT, depth=DEPTH, root_t=ROOT_T, plate_t=PLATE_T, load_n=LOAD_N,
                          load_along=LOAD_ALONG, shelf_pattern=SHELF_PATTERN)
    if DRIVEN and LEGACY:
        return cantilever_for_load(STYLE, spec, p, PRINT_DOWN).solid
    if DRIVEN:
        return _styled(spec, p)
    return cantilever(STYLE, spec, p, PRINT_DOWN).solid


def _styled(spec, p):
    """The same bracket laid out by its load: the archetype's wall plate (keyholes and all) and tip eye
    are kept, the space between them is the design domain, the elevation lies in X-Z."""
    from cadlib import fasteners as f
    from cadlib.style.archetypes.cantilever import _declared, _frame
    from cadlib.style.dialects import get_dialect

    if STYLE == "gothic":
        raise ValueError("gothic stays cosmetic: DRIVEN takes gaudi, hitech, parametric or biomech")
    low = (Align.MIN, Align.MIN, Align.MIN)
    plain = cantilever(STYLE, spec, p, PRINT_DOWN).solid
    g = _frame(spec, p, get_dialect(STYLE), PRINT_DOWN)
    x_tip, z_tip = g.tip_at
    hole = f.metric(spec.tip_hole).clear_fine + p.hole_clearance_mm
    ring = hole / 2 + 2 * p.min_wall_mm
    plate_zone = Pos(-PLATE_T, -DEPTH / 2, 0) * Box(PLATE_T, DEPTH, HEIGHT, align=low)
    plate = plain & plate_zone                                   # the plate with its keyhole slots
    channels = plate_zone - plate                                # its slots and head channels stay open
    eye = Pos(x_tip, 0, z_tip) * Rot(90, 0, 0) * Cylinder(ring, DEPTH)
    tip_hole = Pos(x_tip, 0, z_tip) * Rot(90, 0, 0) * Cylinder(hole / 2, DEPTH + 2)
    domain = Pos(-PLATE_T, -DEPTH / 2, 0) * Box(REACH + PLATE_T, DEPTH, HEIGHT, align=low)
    loads, _ = _declared(g)
    raw = [{"n": l.force_n, "at": tuple(float(c) for c in l.at), "dir": "-z", **({"case": l.case} if l.case else {})}
           for l in loads]
    return tp.styled(STYLE, domain, p, raw, tp.face("-x"), keep=[plate, eye], avoid=[channels, tip_hole],
                     print_down=PRINT_DOWN, planar=True, plane="xz")
