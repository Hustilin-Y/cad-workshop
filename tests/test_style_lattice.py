import math
import time

import numpy as np
import pytest
from build123d import Box, Circle, Plane, Pos, Rectangle, extrude

from cadlib.config import load_profile
from cadlib.export import shape_to_mesh
from cadlib.style import log
from cadlib.style.lattice import lattice
from cadlib.style.plane import in_plane_up
from style_checks import assert_printable

P = load_profile()


def test_uniform_hex_fills_panel():
    cut = lattice(Rectangle(80, 50), P)
    assert cut.kept > 20 and cut.tool is not None
    assert cut.tool.area < Rectangle(80, 50).area


def test_tiny_panel_stays_solid():
    log.drain()
    cut = lattice(Rectangle(5, 5), P)
    assert cut.tool is None and cut.kept == 0
    assert any("left solid" in n.message for n in log.drain())


def test_keepout_respected():
    hole = Pos(0, 0) * Circle(8)
    cut = lattice(Rectangle(80, 50), P, keepout=[hole])
    assert (cut.tool & hole).area == 0
    assert cut.dropped > 0


def test_keepout_grown_by_bar_min():
    hole = Pos(0, 0) * Circle(8)
    grown = Pos(0, 0) * Circle(8 + P.min_wall_mm - 0.01)
    cut = lattice(Rectangle(80, 50), P, keepout=[hole])
    assert (cut.tool & grown).area == 0


def test_border_margin_is_bar_min():
    cut = lattice(Rectangle(80, 50), P)
    bb = cut.tool.bounding_box()
    assert bb.max.X <= 40 - P.min_wall_mm + 1e-6 and bb.min.X >= -40 + P.min_wall_mm - 1e-6
    assert bb.max.Y <= 25 - P.min_wall_mm + 1e-6 and bb.min.Y >= -25 + P.min_wall_mm - 1e-6


def test_graded_bars_remove_less_where_field_is_high():
    left = lattice(Rectangle(80, 50), P, bar_max=3 * P.min_wall_mm, field=lambda x, y, z: 1.0)
    right = lattice(Rectangle(80, 50), P, bar_max=3 * P.min_wall_mm, field=lambda x, y, z: 0.0)
    assert left.tool.area < right.tool.area


def test_big_nozzle_rederives():
    p8 = load_profile(nozzle=0.8)
    cut = lattice(Rectangle(80, 50), p8)
    assert 0 < cut.kept < lattice(Rectangle(80, 50), P).kept


def test_cell_below_floor_rejected():
    with pytest.raises(ValueError, match="min"):
        lattice(Rectangle(80, 50), P, cell=2.0)


def test_bar_below_floor_rejected():
    with pytest.raises(ValueError, match="min_wall"):
        lattice(Rectangle(80, 50), P, bar_min=0.5)


def test_tri_fills_panel_and_respects_keepout():
    hole = Pos(10, 0) * Circle(6)
    cut = lattice(Rectangle(80, 50), P, kind="tri", keepout=[hole])
    assert cut.kept > 20
    assert (cut.tool & hole).area == 0


def test_up_flat_top_bridge_limit():
    ok = lattice(Rectangle(80, 50), P, up=(0.0, 1.0))
    assert ok.kept > 20
    with pytest.raises(ValueError, match="max_bridge"):
        lattice(Rectangle(120, 80), P, cell=40.0, up=(0.0, 1.0))
    # Pointy-top (no up) has no top edge to limit.
    assert lattice(Rectangle(120, 80), P, cell=40.0).kept > 0


def test_tri_up_bridge_limit():
    with pytest.raises(ValueError, match="max_bridge"):
        lattice(Rectangle(120, 80), P, kind="tri", cell=20.0, up=(0.0, 1.0))


def test_circle_region():
    cut = lattice(Circle(30), P)
    assert cut.kept > 20
    assert (cut.tool - Circle(30 - P.min_wall_mm + 0.02).faces()[0]).area < 0.05


@pytest.mark.parametrize("kind", ["hex", "organic"])
def test_field_gets_world_coordinates(kind):
    """field(x, y, z) is called with world points of the region, not with the plane's (u, v)."""
    region = Pos(200, 30, 0) * (Plane.XZ * Rectangle(60, 40))  # x 170..230, y = 30, z -20..20
    seen = []

    def field(x, y, z):
        seen.append((x, y, z))
        return 0.5

    cut = lattice(region, P, kind=kind, cell=7.2, bar_max=3.6, field=field)
    assert cut.kept > 0 and seen
    xyz = np.array(seen)
    assert (xyz[:, 0] > 170).all() and (xyz[:, 0] < 230).all()
    assert np.allclose(xyz[:, 1], 30.0)
    assert (abs(xyz[:, 2]) < 20).all() and xyz[:, 2].std() > 5


def test_field_grades_by_world_position():
    """A field that is 1 at world x > 200 makes thicker bars (smaller holes) on that side only."""
    region = Pos(200, 0, 0) * Rectangle(80, 50)
    cut = lattice(region, P, bar_max=3 * P.min_wall_mm, field=lambda x, y, z: 1.0 if x > 200 else 0.0)
    left = [f.area for f in cut.tool.faces() if f.center().X < 195]
    right = [f.area for f in cut.tool.faces() if f.center().X > 205]
    assert max(right) < min(left)


def test_log_info_for_dropped():
    log.drain()
    lattice(Rectangle(80, 50), P)
    assert any(n.level == "info" and "dropped" in n.message for n in log.drain())


@pytest.mark.slow
def test_large_panel_is_fast(within_budget):
    t = time.perf_counter()
    cut = lattice(Rectangle(200, 140), P)
    within_budget(time.perf_counter() - t, 10)
    assert cut.kept > 500


# --- organic ---------------------------------------------------------------------------------------

def _corner_field(x, y, z):
    # World coordinates: the panels below lie in XY (z = 0) or XZ (y = 0), so y + z is the panel's height.
    return max(0.0, 1.0 - math.hypot(x + 50, y + z - 35) / 110)


def test_organic_is_deterministic_per_seed():
    a = lattice(Rectangle(100, 70), P, kind="organic", cell=7.2, bar_max=3.6, field=_corner_field)
    b = lattice(Rectangle(100, 70), P, kind="organic", cell=7.2, bar_max=3.6, field=_corner_field)
    c = lattice(Rectangle(100, 70), P, kind="organic", cell=7.2, bar_max=3.6, field=_corner_field, seed=1)
    assert a.kept == b.kept and abs(a.tool.area - b.tool.area) < 1e-6
    assert abs(a.tool.area - c.tool.area) > 1.0


def test_organic_cells_follow_the_field():
    dense = lattice(Rectangle(100, 70), P, kind="organic", cell=7.2, field=lambda x, y, z: 1.0)
    sparse = lattice(Rectangle(100, 70), P, kind="organic", cell=7.2, field=lambda x, y, z: 0.0)
    assert dense.kept > 2 * sparse.kept
    sizes = [f.area for f in lattice(Rectangle(100, 70), P, kind="organic", cell=7.2, field=_corner_field).tool.faces()]
    assert max(sizes) > 3 * min(sizes)  # cell sizes visibly vary


def test_organic_keepout_respected():
    hole = Pos(0, 0) * Circle(8)
    cut = lattice(Rectangle(100, 70), P, kind="organic", cell=7.2, keepout=[hole])
    assert cut.tool is not None and (cut.tool & hole).area == 0


def test_organic_floors():
    with pytest.raises(ValueError, match="below the floor"):
        lattice(Rectangle(100, 70), P, kind="organic", cell=3.0)
    with pytest.raises(ValueError, match="bar_min"):
        lattice(Rectangle(100, 70), P, kind="organic", bar_min=0.5)
    with pytest.raises(ValueError, match="leaves no hole"):
        lattice(Rectangle(100, 70), P, kind="organic", cell=6.0, bar_max=6.0)


def test_organic_upright_prints():
    region = Plane.XZ * Rectangle(100, 70)
    cut = lattice(region, P, kind="organic", cell=7.2, bar_max=3.6, field=_corner_field,
                  up=in_plane_up(Plane(region.faces()[0]), "-z"))
    body = Box(100, 20, 70) - extrude(cut.tool, amount=11, both=True)
    assert len(body.solids()) == 1
    assert_printable(shape_to_mesh(body), None, P)


# --- phase 7b: organic cells along a direction ----------------------------------------------------


def _extents(cut):
    """(extent along X, extent along Y) of every hole."""
    out = []
    for f in cut.tool.faces():
        bb = f.bounding_box()
        out.append((bb.size.X, bb.size.Y))
    return np.array(out)


def test_organic_holes_narrow_across_the_direction():
    plain = lattice(Rectangle(100, 70), P, kind="organic", cell=9.6, field=lambda x, y, z: 0.5)
    along_x = lattice(Rectangle(100, 70), P, kind="organic", cell=9.6, field=lambda x, y, z: 0.5,
                      direction=lambda x, y, z: (1.0, 0.0, 0.0), stretch=1.6)
    e0, e1 = _extents(plain), _extents(along_x)
    assert np.median(e0[:, 0] / e0[:, 1]) == pytest.approx(1.0, abs=0.25)
    assert np.median(e1[:, 0] / e1[:, 1]) > 1.4                  # long along X: bars run along X
    assert along_x.kept == plain.kept                           # the same cells, only narrowed
    assert along_x.tool.area < plain.tool.area


def test_without_a_direction_nothing_changes():
    a = lattice(Rectangle(100, 70), P, kind="organic", cell=7.2, field=_corner_field)
    b = lattice(Rectangle(100, 70), P, kind="organic", cell=7.2, field=_corner_field, direction=None, stretch=2.0)
    assert a.kept == b.kept and abs(a.tool.area - b.tool.area) < 1e-9


def test_a_direction_follows_the_panel_plane():
    # a panel in XZ: a world direction along Z narrows the holes across Z
    panel = Plane.XZ * Rectangle(100, 70)
    cut = lattice(panel, P, kind="organic", cell=9.6, field=lambda x, y, z: 0.5,
                  direction=lambda x, y, z: (0.0, 0.0, 1.0), stretch=1.6)
    sizes = []
    for f in cut.tool.faces():
        bb = f.bounding_box()
        sizes.append(bb.size.Z / bb.size.X)
    assert np.median(sizes) > 1.4


def test_stretch_below_one_is_refused():
    with pytest.raises(ValueError, match="stretch"):
        lattice(Rectangle(100, 70), P, kind="organic", direction=lambda x, y, z: (1, 0, 0), stretch=0.8)


# --- phase 7b: organic cells over a triangulated base ----------------------------------------------


def test_delaunay_holes_are_rounded_triangles():
    cut = lattice(Rectangle(100, 70), P, kind="organic", topology="delaunay", cell=9.6, field=_corner_field)
    voronoi = lattice(Rectangle(100, 70), P, kind="organic", cell=9.6, field=_corner_field)
    assert cut.kept >= voronoi.kept                             # about two triangles per seed, less the rim
    from scipy.spatial import ConvexHull

    for f in cut.tool.faces():
        pts = np.array([(v.X, v.Y) for v in f.vertices()])
        hull = pts[ConvexHull(pts).vertices]
        # three long sides: the rounding only takes the corners off
        sides = np.linalg.norm(np.roll(hull, -1, axis=0) - hull, axis=1)
        assert (sides > 0.25 * sides.max()).sum() == 3


def test_delaunay_bars_stay_above_bar_min():
    cut = lattice(Rectangle(100, 70), P, kind="organic", topology="delaunay", cell=9.6, field=_corner_field)
    faces = cut.tool.faces()
    pts = [np.array([(v.X, v.Y) for v in f.vertices()]) for f in faces]
    from scipy.spatial import cKDTree

    for i, a in enumerate(pts):
        tree = cKDTree(np.vstack([b for j, b in enumerate(pts) if j != i]))
        assert tree.query(a)[0].min() >= P.min_wall_mm - 0.05


def test_the_default_topology_is_voronoi_and_unchanged():
    a = lattice(Rectangle(100, 70), P, kind="organic", cell=7.2, field=_corner_field)
    b = lattice(Rectangle(100, 70), P, kind="organic", cell=7.2, field=_corner_field, topology="voronoi")
    assert a.kept == b.kept and abs(a.tool.area - b.tool.area) < 1e-9
    with pytest.raises(ValueError, match="topology"):
        lattice(Rectangle(100, 70), P, kind="organic", topology="hex")


def test_delaunay_holes_narrow_along_a_direction_too():
    cut = lattice(Rectangle(100, 70), P, kind="organic", topology="delaunay", cell=9.6, field=lambda x, y, z: 0.5,
                  direction=lambda x, y, z: (1.0, 0.0, 0.0), stretch=1.6)
    e = _extents(cut)
    assert np.median(e[:, 0] / e[:, 1]) > 1.3


def test_a_narrowed_hole_stays_inside_the_hole():
    from matplotlib.path import Path as MPath

    from cadlib.style import lattice as lt

    tri = lt._ccw(np.array([(0.0, 0.0), (20.0, 0.0), (17.0, 6.0)]))
    hole = lt._pebble(lt._ccw(lt._shrink(lt._shrink(tri, 0.6), 1.0)), 1.0)
    outline = MPath(hole)
    ra, rb = hole, np.roll(hole, -1, axis=0)
    for ang in np.radians(np.arange(0, 180, 10)):
        d = np.array([np.cos(ang), np.sin(ang)])
        narrowed = lt._narrowed(hole, d, 2.0)
        on_edge = lt._point_seg_dist(narrowed, ra, rb).min(axis=1) < 1e-6
        assert (outline.contains_points(narrowed) | on_edge).all(), np.degrees(ang)


def test_direction_or_topology_on_a_grid_lattice_is_refused():
    with pytest.raises(ValueError, match="organic"):
        lattice(Rectangle(80, 50), P, kind="hex", direction=lambda x, y, z: (1, 0, 0), stretch=1.5)
    with pytest.raises(ValueError, match="organic"):
        lattice(Rectangle(80, 50), P, kind="tri", topology="delaunay")


def test_an_even_hex_grid_keeps_at_least_as_many_whole_cells():
    tri = Plane.XY * __import__("build123d").Polygon((0, 0), (70, 0), (0, 50), align=None)
    plain, even = lattice(tri, P, cell=7.0), lattice(tri, P, cell=7.0, even=True)
    assert even.kept >= plain.kept and even.kept > 10


def test_even_organic_cells_are_of_one_size():
    region = Rectangle(80, 50)
    field = lambda x, y, z: 1.0 if x > 0 else 0.0     # graded seeds would spread 2.5x wider on the left
    areas = lambda cut: np.array([f.area for f in cut.tool.faces()])
    graded = areas(lattice(region, P, kind="organic", cell=8.0, field=field))
    even = areas(lattice(region, P, kind="organic", cell=8.0, field=field, even=True))
    assert even.std() / even.mean() < 0.5 * graded.std() / graded.mean()
