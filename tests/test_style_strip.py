"""Lattice along a member (cadlib.style.strip): cells chained down a beam, sized to it, graded by load."""

import itertools

import pytest

from cadlib.config import load_profile
from cadlib.style import log
from cadlib.style.members import curved_beam
from cadlib.style.strip import densify, l_centre, moment_field, strip_lattice

P = load_profile()
BORDER, BAR_MIN, BAR_MAX = 3.5, 2.4, 4.0


def _l_member():
    centre = l_centre((-70, 0), (-70, 74), (12, 74), 34)
    widths = [32, 32] + [29] * (len(centre) - 4) + [26, 26]
    return densify(centre, widths)


def _cut(kind, **kw):
    centre, widths = _l_member()
    args = dict(kind=kind, border=BORDER, cell=10, bar_min=BAR_MIN, bar_max=BAR_MAX,
                field=moment_field((0, 74), (0, -1), 80), skip=(8, 18), seed=3)
    args.update(kw)
    return centre, widths, strip_lattice(centre, widths, P, **args)


@pytest.mark.parametrize("kind", ["organic", "tri", "oval", "hex", "arch"])
def test_holes_follow_the_whole_member_and_stay_inside(kind):
    centre, widths, cut = _cut(kind)
    assert cut.tool is not None
    beam = curved_beam(centre, widths, p=P)
    faces = cut.tool.faces()
    assert cut.kept == len(faces) >= {"organic": 12, "tri": 6, "oval": 3, "hex": 12, "arch": 5}[kind]
    for f in faces:
        assert (f - beam).area < 1e-3                                  # inside the outline
        assert f.distance_to(beam.outer_wire()) >= BAR_MIN / 2 - 0.05   # a solid border remains
    # the cells reach both legs: the post (x < -50, low) and the arm (high, towards the tip)
    centres = [f.center() for f in faces]
    assert any(c.X < -50 and c.Z < 30 for c in centres)
    assert any(c.Z > 60 and c.X > -40 for c in centres)


@pytest.mark.parametrize("kind", ["organic", "tri", "hex", "arch"])
def test_bars_between_holes_are_at_least_bar_min(kind):
    _, _, cut = _cut(kind)
    faces = cut.tool.faces()
    for a, b in itertools.combinations(faces, 2):
        if (a.center() - b.center()).length < 40:
            assert a.distance_to(b) >= BAR_MIN - 0.1


def test_the_same_seed_gives_the_same_lattice():
    a = _cut("organic")[2].tool
    b = _cut("organic")[2].tool
    assert [round(f.area, 6) for f in a.faces()] == [round(f.area, 6) for f in b.faces()]


def test_skip_leaves_the_ends_solid():
    centre, widths, cut = _cut("organic", skip=(30, 40))
    for f in cut.tool.faces():
        c = f.center()
        assert not (c.Z < 20 and c.X < -50)        # the first 30 mm of the post
        assert c.X < 12 - 30                        # the last 40 mm of the arm


def test_moment_field_is_zero_on_the_load_line_and_one_at_reach():
    f = moment_field((0, 74), (0, -1), 80)
    assert f(0, 0, 10) == pytest.approx(0)
    assert f(-80, 0, 0) == pytest.approx(1)
    assert f(-40, 0, 50) == pytest.approx(0.5)


def test_bars_grow_with_the_field():
    loaded = _cut("organic", field=lambda x, y, z: 1.0)[2].tool.area
    light = _cut("organic", field=lambda x, y, z: 0.0)[2].tool.area
    assert loaded < light                    # thicker bars, smaller holes


def test_bar_under_min_wall_is_refused():
    centre, widths = _l_member()
    with pytest.raises(ValueError, match="min wall"):
        strip_lattice(centre, widths, P, border=3, cell=10, bar_min=P.min_wall_mm / 2)


def test_a_narrow_member_stays_solid():
    log.drain()
    cut = strip_lattice([(0, 0), (0, 80)], [8, 8], P, border=3, cell=10, bar_min=BAR_MIN)
    assert cut.tool is None and cut.kept == 0
    assert any("left solid" in n.message for n in log.drain())


@pytest.mark.parametrize("kind", ["organic", "tri", "oval", "hex", "arch"])
def test_a_member_cut_with_its_cells_meshes_closed(kind):
    # near-duplicate outline points (from shrinking and rounding) once left gaps in the mesh
    from cadlib.export import shape_to_mesh
    from cadlib.style.archetypes.elevation import extrude_y, one

    centre, widths, cut = _cut(kind)
    body = one(extrude_y(curved_beam(centre, widths, p=P), 20))
    mesh = shape_to_mesh(one(body - extrude_y(cut.tool, 22)))
    assert mesh.is_watertight
    assert mesh.volume < body.volume - 100       # the cells are really cut
