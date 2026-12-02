"""Roadmap 7e: the optimised outline reduced to key points, and the frame drawn on them."""

from __future__ import annotations

import re

import numpy as np
import pytest
from build123d import Align, Box, Pos

from cadlib import topology as tp
from cadlib.topology.skins.skeleton import _rdp, key_points, merge_points


def _profile():
    from cadlib.config import load_profile

    return load_profile()


def test_rdp_keeps_the_real_bend_only():
    t = np.linspace(0, 1, 50)
    pts = np.concatenate([np.column_stack([40 * t, 0.2 * np.sin(30 * t)]),
                          np.column_stack([40 + 0 * t, 40 * t])[1:]])
    keep = _rdp(pts, 1.0)
    assert [tuple(np.round(pts[i]).astype(int)) for i in keep] == [(0, 0), (40, 0), (40, 40)]


def test_points_closer_than_merge_become_one():
    pts = np.array([[0, 0], [1, 0], [0, 1], [30, 0]], float)
    got = merge_points(pts, 3.0)
    assert len(got) == 2
    assert np.allclose(sorted(got.tolist()), [[1 / 3, 1 / 3], [30, 0]])


def test_an_L_band_reduces_to_its_ends_and_corner():
    w = 6.0
    loop = np.array([[0, 0], [60, 0], [60, 60], [60 - w, 60], [60 - w, w], [0, w]], float)
    pts = key_points([loop], merge=2 * w)
    assert 3 <= len(pts) <= 4
    assert np.min(np.linalg.norm(pts - [60 - w / 2, w / 2], axis=1)) < w          # the corner


def _bracket(**load):
    R, H, D = 120.0, 90.0, 20.0
    domain = Pos(-6, 0, 0) * Box(R + 6, H, D, align=(Align.MIN,) * 3)
    plate = Pos(-6, 0, 0) * Box(6, H, D, align=(Align.MIN,) * 3)
    loads = [{"n": 60, "at": (R - 8, H - 8, D / 2), "dir": "-y", **load}]
    return domain, plate, loads


@pytest.mark.slow
def test_the_bracket_frame_is_a_few_load_sized_members(tmp_path):
    """The 60 N bracket: a tie and a strut (2-3 members), each at least the style's floor wide, widths in
    WIDTH_STEP steps, one solid."""
    from cadlib.style.log import drain
    from cadlib.topology.skins.hitech import WIDTH_STEP

    domain, plate, loads = _bracket()
    drain()
    body = tp.styled("hitech", domain, _profile(), loads, tp.face("-x"), keep=[plate], print_down="-z",
                     planar=True, frozen=tmp_path / "t.npz")
    notes = [n.message for n in drain()]
    assert body.is_valid and len(body.solids()) == 1
    floor = next(n for n in notes if "members at least" in n)
    floor_mm = float(floor.split("at least ")[1].split(" mm")[0])
    sized = next(n for n in notes if n.startswith("hitech:") and " bars inside" in n)
    assert 2 <= int(sized.split(":")[1].split()[0]) <= 3
    lo, hi = (float(w) for w in re.search(r"([\d.]+)-([\d.]+) mm wide", sized).groups())
    for w in (lo, hi):
        assert w >= floor_mm - 1e-6 and abs(w / WIDTH_STEP - round(w / WIDTH_STEP)) < 1e-6


@pytest.mark.slow
def test_an_eye_has_an_open_hole_and_a_ring(tmp_path):
    domain, plate, loads = _bracket(contact={"kind": "eye", "d": 5})
    body = tp.styled("plain", domain, _profile(), loads, tp.face("-x"), keep=[plate], print_down="-z",
                     planar=True, frozen=tmp_path / "a.npz")
    x, y, z = loads[0]["at"]
    assert not body.is_inside((x, y, z))                          # the pin's hole is open
    assert body.is_inside((x, y - 4.0, z)) and body.is_inside((x + 4.0, y, z))   # the ring round it


@pytest.mark.slow
def test_a_pad_keeps_the_top_flat_where_the_board_lies(tmp_path):
    """A shelf bracket: a 100 mm board on top. The pad is solid along its whole length, at least
    CONTACT_WALLS walls deep, and the body is one piece."""
    from cadlib.topology import CONTACT_WALLS

    R, H, D = 120.0, 90.0, 20.0
    domain = Pos(-6, 0, 0) * Box(R + 6, H, D, align=(Align.MIN,) * 3)
    plate = Pos(-6, 0, 0) * Box(6, H, D, align=(Align.MIN,) * 3)
    loads = [{"n": 60, "at": (R - 50, H, D / 2), "dir": "-y", "contact": {"kind": "pad", "length": 100}}]
    body = tp.styled("hitech", domain, _profile(), loads, tp.face("-x"), keep=[plate], print_down="-z",
                     planar=True, frozen=tmp_path / "t.npz")
    assert body.is_valid and len(body.solids()) == 1
    depth = CONTACT_WALLS * _profile().min_wall_mm
    for x in np.linspace(R - 98, R - 2, 9):
        assert body.is_inside((x, H - depth / 2, D / 2)), x


@pytest.mark.slow
@pytest.mark.parametrize("style", ["parametric", "biomech"])
def test_a_lattice_skin_fills_the_frames_panel(tmp_path, style):
    from cadlib.style.log import drain

    domain, plate, loads = _bracket()
    drain()
    body = tp.styled(style, domain, _profile(), loads, tp.face("-x"), keep=[plate], print_down="-z",
                     planar=True, frozen=tmp_path / "t.npz")
    note = next(n.message for n in drain() if "members as a frame" in n.message)
    assert note.startswith(f"{style}:")
    assert int(note.split("frame, ")[1].split()[0]) > 15            # cells in the panel
    assert body.is_valid and len(body.solids()) == 1


def test_a_warren_web_zigzags_in_equal_bays_between_two_members():
    from cadlib.topology.skins.hitech import warren

    tip = np.array([100.0, 90.0])
    bars = [(np.array([0.0, 90.0]), tip, 7.0, 50.0), (np.array([0.0, 0.0]), tip, 7.0, -60.0)]
    web = warren(bars, bay=25.0, width=3.5)
    n = round(100.0 / 25.0)
    assert len(web) == 2 * n - 1 and all(w == 3.5 and f == 0.0 for *_, w, f in web)
    assert warren([bars[0], (np.array([100.0, 0.0]), tip, 7.0, -60.0)], 25.0, 3.5) == []   # square: no panel
