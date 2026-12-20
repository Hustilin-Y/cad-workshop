"""Parts nested by their outlines on one plate (cadlib.nesting, cadlib.plate.lay_out, cad.py kit)."""

import re
import zipfile

import numpy as np
import pytest
import trimesh

from cad import main
from cadlib import plate
from cadlib.config import load_profile
from cadlib.nesting import fill, footprint, turned

P = load_profile()
R = plate.rules(P)
BED = (256.0, 256.0)
MARGIN = 5.0


def _l_shape():
    """An L, 230 x 230 with 160 x 160 cut out of one corner: its box covers the bed."""
    a = trimesh.creation.box((230, 70, 4))
    a.apply_translation((115, 35, 2))
    b = trimesh.creation.box((70, 230, 4))
    b.apply_translation((35, 115, 2))
    return trimesh.boolean.union([a, b], engine="manifold")


def _placed(mesh, angle, centre):
    m = turned(mesh, angle).copy()
    c = m.bounds.mean(axis=0)
    m.apply_translation((centre[0] - c[0], centre[1] - c[1], -m.bounds[0][2]))
    return m


def _gap(a, b):
    """The smallest XY distance between the two meshes' outlines, from their sampled surfaces."""
    from scipy.spatial import cKDTree

    pa = trimesh.sample.sample_surface_even(a, 20000, seed=1)[0][:, :2]
    pb = trimesh.sample.sample_surface_even(b, 20000, seed=1)[0][:, :2]
    return cKDTree(pa).query(pb)[0].min()


def _lay_out(meshes, hints=None, turn=None):
    return plate.lay_out(meshes, hints or [None] * len(meshes), turn or [True] * len(meshes), P)


def test_footprint_is_the_shadow_grown_by_a_cell():
    box = trimesh.creation.box((10, 4, 3))
    mask = footprint(np.asarray(box.vertices)[:, :2], np.asarray(box.faces), 0.5)
    assert mask.shape[1] * 0.5 == pytest.approx(11.5, abs=0.6)
    assert mask.sum() * 0.25 >= 40          # never less than the real 10 x 4


def test_footprint_of_a_fine_mesh_has_no_holes():
    # triangles smaller than a cell are marked by their corners: the disc must still come out whole
    disc = trimesh.creation.cylinder(20, 2, sections=720)
    disc = disc.subdivide().subdivide()
    mask = footprint(np.asarray(disc.vertices)[:, :2], np.asarray(disc.faces), 0.5)
    assert mask.sum() * 0.25 >= np.pi * 20 ** 2
    inner = mask[10:-10, 10:-10]
    yy, xx = np.ogrid[:inner.shape[0], :inner.shape[1]]
    centre = ((inner.shape[0] - 1) / 2, (inner.shape[1] - 1) / 2)
    assert inner[(yy - centre[0]) ** 2 + (xx - centre[1]) ** 2 < 28 ** 2].all()


def test_fill_tells_a_box_from_an_l():
    assert fill(trimesh.creation.box((50, 30, 5)), 0.5) > 0.95
    assert fill(_l_shape(), 0.5) < 0.6


def test_a_box_goes_into_the_recess_of_an_l():
    big = _l_shape()
    small = trimesh.creation.box((100, 100, 10))
    layout = _lay_out([big, small])
    assert len(layout.plates) == 1 and layout.nested == 1
    a, b = (_placed(m, *layout.plates[0][i]) for i, m in enumerate((big, small)))
    for m in (a, b):
        assert m.bounds[0][0] >= MARGIN - 0.01 and m.bounds[1][0] <= BED[0] - MARGIN + 0.01
        assert m.bounds[0][1] >= MARGIN - 0.01 and m.bounds[1][1] <= BED[1] - MARGIN + 0.01
    assert _gap(a, b) >= layout.gap_mm - 0.5      # the layout's gap, less the sampling


def test_a_tighter_gap_is_used_when_only_that_nests():
    big = _l_shape()                                  # beside the 70 mm leg: 70 + 4 + 166 fits the 246 mm bed with room for the raster, 70 + 10 + 166 does not
    layout = _lay_out([big, trimesh.creation.box((166, 166, 10))])
    assert len(layout.plates) == 1 and layout.gap_mm == R.gap_min_mm
    a, b = (_placed(m, *layout.plates[0][i]) for i, m in enumerate((big, trimesh.creation.box((166, 166, 10)))))
    assert _gap(a, b) >= R.gap_min_mm - 0.5


def test_a_small_part_goes_into_a_ring():
    ring = trimesh.creation.annulus(r_min=100, r_max=120, height=4, sections=96)
    ring.apply_translation((0, 0, 2))
    plug = trimesh.creation.box((60, 60, 8))
    layout = _lay_out([ring, plug])
    assert len(layout.plates) == 1
    (_, rc), (_, pc) = layout.plates[0][0], layout.plates[0][1]
    assert np.hypot(pc[0] - rc[0], pc[1] - rc[1]) < 60    # inside the ring's hole


def test_a_part_that_may_not_turn_is_nested_as_it_lies():
    layout = _lay_out([_l_shape(), trimesh.creation.box((100, 100, 10))], turn=[False, False])
    assert len(layout.plates) == 1 and [a for a, _ in layout.plates[0].values()] == [0.0, 0.0]


def test_parts_that_do_not_fit_even_nested_stay_on_their_plates():
    layout = _lay_out([_l_shape(), trimesh.creation.box((200, 200, 4))])
    assert len(layout.plates) == 2 and layout.nested == 0


def test_nesting_is_the_same_every_time():
    meshes = [_l_shape(), trimesh.creation.box((100, 100, 10)), trimesh.creation.box((40, 40, 10))]
    assert _lay_out(meshes) == _lay_out(meshes)


def test_kit_nests_a_plate_whose_boxes_do_not_fit(tmp_path, capsys):
    folder = tmp_path / "ell"
    folder.mkdir()
    (folder / "model.py").write_text(
        "from build123d import Box, Pos\n"
        "NAME = 'ell'\n"
        "RULES_OFF = {'bed_chamfer', 'teardrop'}\n"
        "def build(p):\n"
        "    return Pos(115, 35, 2) * Box(230, 70, 4) + Pos(35, 115, 2) * Box(70, 230, 4)\n", encoding="utf-8")
    small = tmp_path / "small"
    small.mkdir()
    (small / "model.py").write_text(
        "from build123d import Box, Pos\n"
        "NAME = 'small'\n"
        "def build(p):\n"
        "    return Pos(0, 0, 5) * Box(100, 100, 10)\n", encoding="utf-8")
    (folder / "kit.py").write_text("KITS = {'demo': [[('.', 1), ('../small', 1)]]}\n", encoding="utf-8")
    assert main(["kit", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "1 plate saved by nesting parts by their outlines" in out and "1 plates, 2 parts" in out
    with zipfile.ZipFile(folder / "out" / "demo.3mf") as z:
        model = z.read("3D/3dmodel.model").decode()
    assert re.findall(r'name="([^"]+)" type="model"', model) == ["ell", "small"]
