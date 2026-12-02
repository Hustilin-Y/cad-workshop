"""example-hanger-kit-arm-b: arm B of the hanger kit archetype, its cradle round the +X end (32 x 7.2 mm).

The parameters are in parts/example-hanger-kit/hanger_params.py. The arm's tenon slides into the
mount's socket from +Y until it snaps; the object's end lies in the cradle, open on top and on +Y.

Build: uv run cad.py build parts/example-hanger-kit-arm-b --set STYLE='gaudi'
"""

from pathlib import Path

from cadlib.shared import load_module
from cadlib.style.archetypes.hanger import hanger_piece

params = load_module(Path(__file__).resolve().parent.parent / "example-hanger-kit" / "hanger_params.py")

STYLE = params.STYLE    # gothic, gaudi, hitech, parametric or biomech
NAME = "example-hanger-kit-arm-b"
EXPECTED_BODIES = 1
PRINT_DOWN = "-y"       # lying on its side: every opening is a vertical through-cut, the tenon stands up
SEPARATE_BECAUSE = "assembly"   # the mount is screwed to the ceiling first, the arm slides in after
DISTINCT_BY = "a 7.2 mm cradle"


def build(p):
    # A span too long for the bed splits the arm into arm-b-1, arm-b-2, ...: then the piece
    # is not found, and each segment needs a folder of its own.
    return hanger_piece(STYLE, params.SPEC, p, "arm-b").solid
