"""Skins over the load-driven shape (roadmap 7d) and planar mode in any plane."""

from __future__ import annotations

import re

import numpy as np
import pytest
from build123d import Align, Box, Cylinder, Pos, Rot

from cadlib import topology as tp
from cadlib.topology import frame


def _profile():
    from cadlib.config import load_profile

    return load_profile()


def _plate_xy():
    domain = Box(60, 30, 6, align=(Align.MIN, Align.MIN, Align.MIN))
    holes = [Pos(4, y, 3) * Cylinder(1.6, 10) for y in (5, 25)]
    loads = [{"n": 40, "at": (58, 15, 3), "dir": "-y"}]
    support = [tp.hole((4, 5, 3), "z", 3.2), tp.hole((4, 25, 3), "z", 3.2)]
    return domain, holes, loads, support


def test_frame_round_trip_and_sides():
    for plane in frame.PLANES:
        m = frame.matrix(plane)
        assert np.allclose(m @ m.T, np.eye(3)) and np.isclose(np.linalg.det(m), 1.0)
    assert frame.side_to("-z", "yz") == "-y"
    assert frame.side_to("+x", "yz") == "+z"
    assert frame.axes_to("x", "yz") == "z"
    assert frame.side_to("-y", "xz") == "+z"
    b = Box(10, 20, 30, align=(Align.MIN, Align.MIN, Align.MIN))
    back = frame.shape_from(frame.shape_to(b, "yz"), "yz")
    assert back.volume == pytest.approx(b.volume)
    bb = frame.shape_to(b, "yz").bounding_box()
    assert (bb.max.X - bb.min.X, bb.max.Y - bb.min.Y, bb.max.Z - bb.min.Z) == pytest.approx((20, 30, 10))


@pytest.mark.slow
def test_plain_skin_draws_smooth_members(tmp_path):
    """7e: styled plain is the optimised layout drawn as a few smooth, load-sized members (not the raw
    outline, which tp.optimize still gives)."""
    from cadlib.style.log import drain

    domain, holes, loads, support = _plate_xy()
    drain()
    b = tp.styled("plain", domain, _profile(), loads, support, avoid=holes, print_down="-z", planar=True,
                  frozen=tmp_path / "t.npz")
    assert b.is_valid and len(b.solids()) == 1 and not b.is_inside((4, 5, 3))
    assert any("smooth members" in n.message for n in drain())
    with pytest.raises(ValueError, match="skin"):
        tp.styled("rococo", domain, _profile(), loads, support, planar=True, frozen=tmp_path / "t.npz")


@pytest.mark.slow
def test_planar_mode_in_the_yz_plane_is_the_xy_result_turned(tmp_path):
    domain, holes, loads, support = _plate_xy()
    flat = tp.optimize(domain, _profile(), loads, support, avoid=holes, print_down="-z", planar=True,
                       frozen=tmp_path / "a.npz")
    # the same plate standing in Y-Z: model = Pᵀ · optimiser frame
    to_model = lambda s: frame.shape_from(s, "yz")
    loads_yz = [{"n": 40, "at": tuple(frame.matrix("yz").T @ np.array(loads[0]["at"], float)),
                 "dir": tuple(frame.matrix("yz").T @ np.array([0.0, -1.0, 0.0]))}]
    support_yz = [tp.hole(tuple(frame.matrix("yz").T @ np.array(r.centre)), "x", 3.2) for r in support]
    standing = tp.optimize(to_model(domain), _profile(), loads_yz, support_yz,
                           avoid=[to_model(h) for h in holes], print_down="-x", planar=True, plane="yz",
                           frozen=tmp_path / "b.npz")
    assert standing.volume == pytest.approx(flat.volume, rel=1e-3)
    bb = standing.bounding_box()
    assert bb.max.X - bb.min.X == pytest.approx(6.0, abs=1e-3)       # the thickness now runs along X


def test_hitech_layout_is_michells_two_bars():
    """A load P at L from a held edge, inside a square envelope: two bars at ±45° (Michell 1904)."""
    from cadlib.topology.skins.hitech import layout

    loops = [np.array([[0, -40], [40, -40], [40, 40], [0, 40]], float)]
    bars = layout(loops, [], lambda pts: pts[:, 0] < 0.5, [[(np.array([40.0, 0.0]), np.array([0.0, -100.0]))]],
                  10.0, 2000.0, 6.0, 1.8)
    assert len(bars) == 2
    angles = sorted(round(float(np.degrees(np.arctan2(b[1] - a[1], b[0] - a[0])))) for a, b, _, _ in bars)
    assert angles == [-45, 45]
    tie, strut = sorted(bars, key=lambda m: m[3])[::-1]
    assert tie[3] == pytest.approx(100 / np.sqrt(2), rel=1e-6) and strut[3] == pytest.approx(-100 / np.sqrt(2), rel=1e-6)
    assert strut[2] > tie[2]                           # the strut is sized for buckling too


@pytest.mark.slow
def test_hitech_skin_on_a_plate(tmp_path):
    domain, holes, loads, support = _plate_xy()
    from cadlib.style.log import drain

    drain()
    body = tp.styled("hitech", domain, _profile(), loads, support, avoid=holes, print_down="-z", planar=True,
                     frozen=tmp_path / "t.npz")
    assert body.is_valid and len(body.solids()) == 1
    assert any(n.message.startswith("hitech:") for n in drain())
    assert not body.is_inside((4, 5, 3))                # the screw holes stay open
    with pytest.raises(ValueError, match="planar"):
        tp.styled("hitech", Box(30, 20, 20, align=(Align.MIN,) * 3), _profile(),
                  [{"n": 10, "at": (29, 10, 18), "dir": "-z"}], tp.face("-x"), frozen=tmp_path / "u.npz")


@pytest.mark.slow
@pytest.mark.parametrize("style", ["parametric", "biomech"])
def test_lattice_skins_cut_cells_inside_the_outline(tmp_path, style):
    from cadlib.style.log import drain

    domain = Box(80, 50, 6, align=(Align.MIN, Align.MIN, Align.MIN))
    holes = [Pos(5, y, 3) * Cylinder(1.6, 10) for y in (8, 42)]
    loads = [{"n": 60, "at": (78, 48, 3), "dir": "-y"}]
    support = [tp.hole((5, 8, 3), "z", 3.2), tp.hole((5, 42, 3), "z", 3.2)]
    kw = dict(avoid=holes, print_down="-z", planar=True, frozen=tmp_path / "t.npz")
    drain()
    plain = tp.styled("plain", domain, _profile(), loads, support, **kw)
    drain()
    body = tp.styled(style, domain, _profile(), loads, support, **kw)
    note = next(n.message for n in drain() if n.message.startswith(f"{style}:") and " cells" in n.message)
    cells = int(re.search(r"(\d+) (?:lattice )?cells", note).group(1))
    assert cells > 0
    assert body.is_valid and len(body.solids()) == 1
    assert not body.is_inside((5, 8, 3))
    # the lattice skin's envelope is sized for more safety (its cells take the slack), so it is not the plain one
    assert body.volume != pytest.approx(plain.volume, rel=1e-3)


def test_gaudi_arches_alone_carry_a_load_between_two_footings():
    """Compression only: a load on top between two footings is carried by struts alone."""
    from cadlib.topology.skins.hitech import layout

    loops = [np.array([[0, 0], [80, 0], [80, 40], [0, 40]], float)]
    held = lambda pts: ((pts[:, 0] < 6) | (pts[:, 0] > 74)) & (pts[:, 1] < 3)
    bars = layout(loops, [], held, [[(np.array([40.0, 38.0]), np.array([0.0, -80.0]))]], 10.0, 2000.0, 6.0, 1.8,
                  compression_only=True)
    assert bars and all(f <= 1e-9 for *_, f in bars)


@pytest.mark.slow
def test_gaudi_skins_on_a_plate(tmp_path):
    """With ties the skin builds; arches alone cannot carry a cantilever, so it adds ties and says so."""
    from cadlib.style.log import drain

    domain, holes, loads, support = _plate_xy()
    kw = dict(avoid=holes, print_down="-z", planar=True, frozen=tmp_path / "t.npz")
    drain()
    body = tp.styled("gaudi", domain, _profile(), loads, support, **kw)
    assert body.is_valid and len(body.solids()) == 1
    assert any("arches and" in n.message for n in drain())
    tp.styled("gaudi-arches", domain, _profile(), loads, support, **kw)
    assert any("ties added" in n.message for n in drain())


@pytest.mark.slow
def test_3d_parametric_skin_is_a_closed_gyroid(tmp_path):
    from cadlib.style.log import drain

    domain = Box(60, 24, 40, align=(Align.MIN, Align.MIN, Align.MIN))
    loads = [{"n": 120, "at": (58, 12, 36), "dir": "-z"}]
    drain()
    gyr = tp.styled("parametric", domain, _profile(), loads, tp.face("-x"), print_down="-x", frozen=tmp_path / "a.npz")
    assert gyr.is_watertight and len(gyr.split(only_watertight=False)) == 1
    assert any("gyroid" in n.message for n in drain())


def test_axis_branches_follow_an_L_with_its_width():
    from cadlib.topology.skins.axis import branches, thin

    img = np.zeros((20, 20), bool)
    img[5:15, 2:18] = True
    sk = thin(img)
    assert sk.sum() < img.sum() / 3 and sk[5:15, 2:18].any()
    L = [np.array([[0, 0], [80, 0], [80, 12], [12, 12], [12, 60], [0, 60]], float)]
    (centre, widths), = branches(L, min_length=10)
    assert np.median(widths) == pytest.approx(12.0, abs=1.0)
    ends = sorted([tuple(np.round(centre[0])), tuple(np.round(centre[-1]))])
    assert ends[0][0] < 15 and ends[0][1] > 45 and ends[1][0] > 65 and ends[1][1] < 15


@pytest.mark.slow
def test_lattice_skin_widens_slender_members(tmp_path):
    """A slender bracket: the lattice skin widens its members to fit a row of cells and chains cells
    along them."""
    from cadlib.style.log import drain

    domain = Box(90, 50, 6, align=(Align.MIN, Align.MIN, Align.MIN))
    loads = [{"n": 15, "at": (88, 48, 3), "dir": "-y"}]
    drain()
    body = tp.styled("biomech", domain, _profile(), loads, tp.face("-x"), print_down="-z", planar=True,
                     frozen=tmp_path / "t.npz")
    notes = [n.message for n in drain()]
    assert body.is_valid and len(body.solids()) == 1
    cut = next(n for n in notes if "lattice cells cut" in n)
    assert int(cut.split(":")[1].split()[0]) > 0


@pytest.mark.slow
def test_example_styles_driven_through_tp_styled(repo_copy):
    """DRIVEN builds the bracket through tp.styled (the archetype's plate and eye kept), LEGACY through the
    deprecated cantilever_for_load."""
    from cad import main

    folder = repo_copy("parts/example-styles")
    assert main(["build", str(folder), "--set", "STYLE='hitech'", "--set", "DRIVEN=True"]) == 0
    assert (folder / "topology.npz").is_file()
    assert main(["build", str(folder), "--set", "STYLE='gothic'", "--set", "DRIVEN=True"]) != 0
