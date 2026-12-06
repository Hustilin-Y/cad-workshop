"""Print-quality warnings: small layers and tall thin walls, and the manifest block they stay out of."""

import trimesh

from cadlib import mesh as m
from cadlib.checks import SMALL_LAYER_AREA_MM2, check_mesh
from cadlib.config import load_profile
from cadlib.manifest import checks_summary


def box(size, center):
    b = trimesh.creation.box(size)
    b.apply_translation(center)
    return b


def report(mesh):
    return check_mesh(mesh, load_profile())


def on_base(top_size, top_center):
    return m.add(box((20, 20, 1), (0, 0, 0.5)), box(top_size, top_center))


def test_small_column_warns():
    c = report(on_base((8, 8, 40), (0, 0, 21))).get("small_layers")
    assert c is not None and c.level == "warn"
    assert c.data["small"] > 0.25 * c.data["layers"]
    assert f"{SMALL_LAYER_AREA_MM2:g} mm2" in c.message


def test_big_box_no_small_layers():
    assert report(box((40, 40, 20), (0, 0, 10))).get("small_layers") is None


def test_tall_thin_fin_warns():
    c = report(on_base((0.8, 15, 30), (0, 0, 16))).get("thin_walls")
    assert c is not None and c.level == "warn"
    assert c.data["height_mm"] > 12
    assert len(c.data["z_mm"]) == 2


def test_short_thin_fin_ok():
    assert report(on_base((0.8, 15, 3), (0, 0, 2.5))).get("thin_walls") is None


def test_manifest_checks_block_unchanged():
    r = report(on_base((0.8, 15, 30), (0, 0, 16)))
    assert r.get("small_layers") and r.get("thin_walls")
    assert set(checks_summary(r)) == {
        "failed", "islands", "bodies_above_bed", "overhang_warn", "base_warn", "supports_suggested"
    }
    assert checks_summary(r)["supports_suggested"] is False  # the new warnings suggest no supports
