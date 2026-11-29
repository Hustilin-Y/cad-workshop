"""Inside corners of a loaded part: sharp or with a fillet under half the wall."""

from build123d import Axis, Box, Pos, fillet

from cadlib import corners as cn
from cadlib.checks import Report
from cadlib.export import shape_to_mesh


def _l_block(r=0.0):
    """A 10 mm plate standing at x 0..10 and a 10 mm arm along +X on top of its foot: one inside corner."""
    plate = Pos(5, 0, 30) * Box(10, 20, 60)
    arm = Pos(40, 0, 5) * Box(60, 20, 10)
    body = plate + arm
    if r:
        inner = body.edges().filter_by(Axis.Y).filter_by_position(Axis.X, 9.99, 10.01)
        inner = inner.filter_by_position(Axis.Z, 9.99, 10.01)
        body = fillet(inner, r)
    return shape_to_mesh(body)


def _warn(mesh):
    r = Report()
    found = cn.check_corners(r, mesh)
    lines = {c.name: (c.level, c.message) for c in r.checks}
    return lines.get("Corners"), found


def test_a_sharp_inside_corner_warns():
    line, found = _warn(_l_block())
    assert line is not None and line[0] == "warn" and "(10, " in line[1]
    assert found and all(abs(c.point[0] - 10) < 0.5 and abs(c.point[2] - 10) < 0.5 for c in found)
    assert all(c.radius == 0 for c in found)
    assert all(abs(c.wall - 10) < 0.5 for c in found)


def test_a_fillet_of_half_the_wall_does_not():
    line, found = _warn(_l_block(r=5))
    assert line is None and not found


def test_a_small_fillet_still_warns():
    line, found = _warn(_l_block(r=1))
    assert line is not None and "fillet" in line[1]
    assert found and all(0.5 < c.radius < 1.5 for c in found)


def test_outside_edges_are_not_corners():
    assert _warn(shape_to_mesh(Box(20, 20, 20)))[0] is None


def test_a_round_hole_is_not_a_corner():
    from build123d import Cylinder

    block = Pos(30, 0, 10) * Box(60, 40, 20) - Pos(30, 0, 10) * Cylinder(4, 20)
    assert _warn(shape_to_mesh(block))[0] is None


def test_shallow_lettering_is_not_a_corner():
    from build123d import extrude

    from cadlib.text import label

    block = Pos(30, 0, 5) * Box(60, 20, 10)
    block -= extrude(Pos(30, 0, 10) * label("AB", 6), amount=-0.6)
    assert _warn(shape_to_mesh(block))[0] is None
