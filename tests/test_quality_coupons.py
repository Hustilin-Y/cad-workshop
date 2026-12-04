"""Reference coupons for the print-quality measurement program (calibration/quality-*)."""

import json

import numpy as np
import pytest

from cad import load_model, main
from cadlib.config import load_profile

from conftest import ROOT


def _module(name):
    return load_model(ROOT / "calibration" / name)


def _mesh(name):
    import trimesh
    import tempfile
    from pathlib import Path

    from build123d import export_stl

    mod = _module(name)
    solid = mod.build(load_profile())
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "m.stl"
        export_stl(solid, str(path))
        return mod, trimesh.load(path)


def _empty_z_intervals(mesh, x, y, z0, z1, step=0.05):
    zs = np.arange(z0, z1, step)
    pts = np.array([[x, y, z] for z in zs])
    inside = mesh.contains(pts)
    runs, start = [], None
    for z, ins in zip(zs, inside):
        if not ins and start is None:
            start = z
        if ins and start is not None:
            runs.append((start, z))
            start = None
    if start is not None:
        runs.append((start, zs[-1]))
    return runs


def _tick_probes(mesh, x0, strip_w, y1, depth_z, solid_at_minus_x=True):
    """Depth and strip extent at one groove: [(point, expected_inside), ...] checked with mesh.contains."""
    xm = x0 + strip_w / 2
    cases = [
        ((xm, y1 - 0.3, depth_z), False),                 # shallower than the groove depth: empty
        ((xm, y1 - 0.5, depth_z), True),                  # deeper than 0.4 mm: solid
        ((x0 + 0.1, y1 - 0.3, depth_z), False),           # just inside the strip ends
        ((x0 + strip_w - 0.1, y1 - 0.3, depth_z), False),
        ((x0 - 0.2, y1 - 0.3, depth_z), solid_at_minus_x),  # just outside the strip: solid (air past the box's edge)
        ((x0 + strip_w + 0.2, y1 - 0.3, depth_z), True),
    ]
    assert list(mesh.contains(np.array([c[0] for c in cases]))) == [c[1] for c in cases]


def test_quality_wall_builds():
    mod, mesh = _mesh("quality-wall")
    assert mod.EXPECTED_BODIES == 1
    assert len(mesh.split(only_watertight=False)) == 1
    assert mesh.bounds[1][2] - mesh.bounds[0][2] == pytest.approx(61.0, abs=0.05)
    # section 0.2 mm inside the +Y face of the box, in the tick strip: empty where a groove is
    y = mod.BOX_Y1 - 0.2
    x = mod.BOX_X0 + mod.TICK_STRIP_W / 2
    grooves = _empty_z_intervals(mesh, x, y, mod.BASE_T + 1.0, 60.0)
    assert len(grooves) == 11
    for (a, b), z in zip(grooves, range(5, 60, 5)):
        assert a == pytest.approx(z, abs=0.1)
        assert b - a == pytest.approx(0.6, abs=0.1)
    for z in (5, 30, 55):
        _tick_probes(mesh, mod.BOX_X0, mod.TICK_STRIP_W, mod.BOX_Y1, z + 0.3, solid_at_minus_x=False)
    # outside the strip the wall is solid at the same depth
    assert not _empty_z_intervals(mesh, mod.BOX_X0 + 10.0, y, mod.BASE_T + 1.0, 60.0)


def test_quality_seam_has_channel():
    mod, mesh = _mesh("quality-seam")
    assert mod.EXPECTED_BODIES == 1
    assert len(mesh.split(only_watertight=False)) == 1
    z = mod.BASE_T + mod.HEIGHT / 2
    cx, y0 = mod.BOX_CX, mod.BOX_Y0
    inside = mesh.contains(
        np.array(
            [
                [cx, y0 + 0.6, z],         # inside the channel: empty
                [cx, y0 + 1.8, z],         # behind the channel: wall
                [cx + 0.9, y0 + 0.6, z],   # beside the channel: wall
                [cx - 0.9, y0 + 0.6, z],
            ]
        )
    )
    assert list(inside) == [False, True, True, True]
    # the channel runs the full height: empty just above the base and just under the top
    ends = mesh.contains(
        np.array(
            [
                [cx, y0 + 0.6, mod.BASE_T + 0.1],
                [cx, y0 + 0.6, mod.BASE_T + mod.HEIGHT - 0.1],
            ]
        )
    )
    assert list(ends) == [False, False]


def test_quality_small_builds():
    mod, mesh = _mesh("quality-small")
    assert mod.EXPECTED_BODIES == 1
    assert len(mesh.split(only_watertight=False)) == 1
    assert mesh.bounds[1] - mesh.bounds[0] == pytest.approx([20.0, 20.0, 41.0], abs=0.05)
    y = mod.COL_Y1 - 0.2
    x = mod.TICK_X0 + mod.TICK_STRIP_W / 2
    assert len(_empty_z_intervals(mesh, x, y, mod.BASE_T + 1.0, 41.0)) == 8
    for z in (5, 20, 40):
        _tick_probes(mesh, mod.TICK_X0, mod.TICK_STRIP_W, mod.COL_Y1, z + 0.3)


@pytest.mark.parametrize(
    "name,goal", [("quality-wall", "balanced"), ("quality-seam", "quality"), ("quality-small", "balanced")]
)
def test_coupon_manifests_have_goals(repo_copy, name, goal):
    folder = repo_copy(f"calibration/{name}")
    assert main(["build", str(folder), "--print-ready"]) == 0
    m = json.loads((folder / "out" / f"{name}.print.json").read_text(encoding="utf-8"))
    assert m["hints"]["goal"] == goal
