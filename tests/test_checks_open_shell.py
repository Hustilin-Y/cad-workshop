"""Open shell advisory (cadlib.checks.open_shell, Blanding 7.10)."""

import pytest
from build123d import Box, Cylinder, Pos

from cadlib.checks import check_mesh, open_shell
from cadlib.config import load_profile
from cadlib.export import shape_to_mesh

P = load_profile()
TRAY = Pos(0, 0, 15) * Box(80, 50, 30) - Pos(0, 0, 17) * Box(76, 46, 30)


@pytest.mark.parametrize("shape, side", [
    (TRAY, "top"),
    (Pos(0, 0, 15) * Box(80, 50, 30) - Pos(0, 0, 13) * Box(76, 46, 30), "bottom"),
    (Pos(0, 0, 20) * Cylinder(30, 40) - Pos(0, 0, 22) * Cylinder(28, 40), None),     # a round cup is stiff in twist
    (Pos(0, 0, 10) * Box(40, 40, 20), None),                                          # solid
    (Pos(0, 0, 2) * Box(80, 50, 4), None),                                            # a plate
    (Pos(0, 0, 15) * Box(80, 50, 30) - Pos(0, 0, 15) * Box(76, 46, 26), None),        # closed box
])
def test_open_shell_finds_box_like_trays(shape, side):
    assert open_shell(shape_to_mesh(shape)) == side


def test_open_shell_is_an_info_line_in_the_report():
    r = check_mesh(shape_to_mesh(TRAY), P)
    c = r.get("open_shell")
    assert c.level == "info" and c.data == {"side": "top"} and "lid" in c.message
    assert not r.failed
