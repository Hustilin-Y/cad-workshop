"""example-styles: the cantilever bracket archetype of cadlib.style in one of five dialects (gothic, gaudi, hitech, parametric, biomech).

A wall plate with two screws, an arm along +X with an eye at the tip and the bracing between them.
The plate's back (x = -PLATE_T) goes against the wall, the arm's top is at z = HEIGHT, the depth
runs along Y. Try the dialects with --set:

Build: uv run cad.py build parts/example-styles --set STYLE='gaudi'
Load-driven (gaudi, hitech): uv run cad.py build parts/example-styles --set STYLE='hitech' --set DRIVEN=True
(parametric, biomech: the lattice graded by FEA, needs uv sync --group fea)
A shelf load anywhere on the arm: add --set LOAD_ALONG='shelf' (a triangle lattice, a gaudi fan),
hitech's finer lattice with --set SHELF_PATTERN='isogrid'
"""

from cadlib.style.archetypes import CantileverSpec, cantilever, cantilever_for_load

# --- parameters, mm ---
STYLE = "gothic"        # gothic, gaudi, hitech, parametric or biomech
REACH = 120.0           # arm length from the plate's front face to the tip
HEIGHT = 90.0           # plate height; the arm's top is at this height
DEPTH = 20.0            # thickness of the bracket along Y (the extrusion)
ROOT_T = 10.0           # arm thickness at the plate
PLATE_T = 6.0           # wall plate thickness
DRIVEN = False          # load-driven: gaudi/hitech bracing (cadlib.structure), parametric/biomech lattice by FEA
LOAD_N = 30.0           # the tip load the load-driven layout is sized for, N
LOAD_ALONG = "tip"      # load-driven: "tip" (hung at the tip hole) or "shelf" (anywhere on the arm)
SHELF_PATTERN = "triangles"  # hitech shelf lattice: "triangles" or "isogrid"

NAME = "example-styles"
EXPECTED_BODIES = 1
PRINT_DOWN = "-y"       # lying on its side: every opening is a vertical through-cut, the load acts along the layers


def build(p):
    spec = CantileverSpec(reach=REACH, height=HEIGHT, depth=DEPTH, root_t=ROOT_T, plate_t=PLATE_T, load_n=LOAD_N,
                          load_along=LOAD_ALONG, shelf_pattern=SHELF_PATTERN)
    if DRIVEN:
        return cantilever_for_load(STYLE, spec, p, PRINT_DOWN).solid
    return cantilever(STYLE, spec, p, PRINT_DOWN).solid
