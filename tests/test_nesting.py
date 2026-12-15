"""Parts nested by their outlines on one plate (cadlib.nesting, cad.py kit)."""

import re
import zipfile

import numpy as np
import pytest
import trimesh

from cad import main
from cadlib.nesting import footprint, nest, turned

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


def test_footprint_is_the_shadow_grown_by_a_cell():
    box = trimesh.creation.box((10, 4, 3))
    mask = footprint(np.asarray(box.vertices)[:, :2], np.asarray(box.faces), 0.5)
    assert mask.shape[1] * 0.5 == pytest.approx(11.5, abs=0.6)
    assert mask.sum() * 0.25 >= 40          # never less than the real 10 x 4


def test_a_box_goes_into_the_recess_of_an_l():
    big = _l_shape()
    small = trimesh.creation.box((100, 100, 10))
    places = nest([big, small], BED, MARGIN)
    a, b = (_placed(m, ang, c) for m, (ang, c) in zip((big, small), places))
    for m in (a, b):
        assert m.bounds[0][0] >= MARGIN - 0.01 and m.bounds[1][0] <= BED[0] - MARGIN + 0.01
        assert m.bounds[0][1] >= MARGIN - 0.01 and m.bounds[1][1] <= BED[1] - MARGIN + 0.01
    assert _gap(a, b) >= 4.5                 # NEST_GAP_MM, less the sampling


def test_a_small_part_goes_into_a_ring():
    ring = trimesh.creation.annulus(r_min=100, r_max=120, height=4, sections=96)
    ring.apply_translation((0, 0, 2))
    plug = trimesh.creation.box((60, 60, 8))
    places = nest([ring, plug], BED, MARGIN)
    (_, rc), (_, pc) = places
    assert np.hypot(pc[0] - rc[0], pc[1] - rc[1]) < 60    # inside the ring's hole


def test_parts_that_do_not_fit_even_nested_are_refused():
    with pytest.raises(ValueError, match="no room"):
        nest([trimesh.creation.box((200, 200, 4)), trimesh.creation.box((100, 100, 4))], BED, MARGIN)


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
    assert "nested by their outlines" in out and "1 plates, 2 parts" in out
    with zipfile.ZipFile(folder / "out" / "demo.3mf") as z:
        model = z.read("3D/3dmodel.model").decode()
    assert re.findall(r'name="([^"]+)" type="model"', model) == ["ell", "small"]
