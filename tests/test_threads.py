"""cadlib.threads: the turns merge into one body, the profile and volume are right."""

import math

import numpy as np
import pytest
from build123d import Pos, Rot, Sphere

from cadlib.export import export_all, shape_to_mesh
from cadlib.meshio import load_mesh
from cadlib.preview import section_loops
from cadlib.checks import overhang_fraction
from cadlib.threads import ISO_THREAD_H, external_thread_rod, internal_thread_tube, minor_diameter, thread_height


def test_printable_profile_height():
    assert thread_height(3.0, None) == pytest.approx(ISO_THREAD_H * 3.0)
    # root 7P/8, crest P/8, flanks tan45 + tan30
    assert thread_height(3.0) == pytest.approx(0.75 * 3.0 / (1 + math.tan(math.radians(30))))
    assert thread_height(3.0, +1) == pytest.approx(thread_height(3.0, -1))
    with pytest.raises(ValueError):
        thread_height(3.0, 0)


@pytest.mark.parametrize("major_d, pitch, length, down", [(38.35, 4.0, 10.0, None), (38.35, 4.0, 50.0, -1),
                                                          (12.3, 1.75, 15.0, -1), (12.3, 1.75, 15.0, +1)])
def test_internal_thread_tube_is_one_solid_with_ridges(major_d, pitch, length, down):
    outer = major_d + 10
    tube = internal_thread_tube(outer, major_d, pitch, length, down)
    plain = math.pi * ((outer / 2) ** 2 - (major_d / 2) ** 2) * length
    # The turns take about (7P/8 + crest)/2 · h per pitch around the mean-radius circle.
    h = thread_height(pitch, down)
    crest = 0.25 if down is None else 0.125
    ridge_per_mm = (0.875 + crest) / 2 * pitch * h * 2 * math.pi * (major_d / 2 - h / 2) / pitch
    assert tube.is_valid
    assert tube.volume == pytest.approx(plain + ridge_per_mm * length, rel=0.03)
    bb = tube.bounding_box()
    assert bb.min.Z == pytest.approx(0, abs=1e-6) and bb.max.Z == pytest.approx(length, abs=1e-6)


def test_thread_profile_in_section():
    tube = internal_thread_tube(48, 38.35, 4.0, 20)
    loops = section_loops(shape_to_mesh(tube), "y", 0.0)
    inner_x = np.concatenate([loop[:, 0] for loop in loops])
    inner_x = np.abs(inner_x[np.abs(inner_x) < 23])
    assert inner_x.min() == pytest.approx(minor_diameter(38.35, 4.0) / 2, abs=0.05)   # thread crests
    assert inner_x.max() == pytest.approx(38.35 / 2, abs=0.05)                       # bottom of the grooves = the wall


@pytest.mark.parametrize("major_d, pitch, length, down", [(46.0, 3.0, 6.0, None), (46.0, 3.0, 6.0, -1),
                                                          (12.0, 1.75, 15.0, -1)])
def test_external_thread_rod_is_one_solid_with_ridges(major_d, pitch, length, down):
    rod = external_thread_rod(major_d, pitch, length, down)
    core = math.pi * (minor_diameter(major_d, pitch, down) / 2) ** 2 * length
    h = thread_height(pitch, down)
    root = 0.75 if down is None else 0.875
    ridge_per_mm = (root + 0.125) / 2 * pitch * h * 2 * math.pi * (major_d / 2 - h / 2) / pitch
    assert rod.is_valid
    assert rod.volume == pytest.approx(core + ridge_per_mm * length, rel=0.03)
    bb = rod.bounding_box()
    assert bb.min.Z == pytest.approx(0, abs=1e-6) and bb.max.Z == pytest.approx(length, abs=1e-6)
    assert bb.max.X == pytest.approx(major_d / 2, abs=0.05)


def _clash(rod_down, nut_down) -> float:
    # Both helices start at the same angle; screwed together they meet half a turn apart.
    rod = Rot(0, 0, 180) * external_thread_rod(46.0, 3.0, 6.0, rod_down)
    nut = internal_thread_tube(52.0, 46.0 + 0.3, 3.0, 6.0, nut_down)
    clash = rod & nut
    return 0.0 if clash is None else sum(s.volume for s in clash.solids())


@pytest.mark.parametrize("rod_down, nut_down", [(None, None), (None, -1), (None, +1), (-1, +1), (+1, -1)])
def test_external_thread_fits_internal_with_clearance(rod_down, nut_down):
    # A printable nut fits an ISO (metal) bolt either way up; a printed pair faces its 45° flanks at each other.
    assert _clash(rod_down, nut_down) < 1e-3


def test_printed_pair_with_45_flanks_on_the_same_side_clashes():
    assert _clash(-1, -1) > 1.0


@pytest.mark.parametrize("down, steep", [(None, True), (-1, False)])
def test_printable_turns_have_no_steep_overhangs(down, steep):
    # Printed as modelled, ISO flanks facing the bed are 60° from vertical; the printable ones are 45°.
    mesh = shape_to_mesh(internal_thread_tube(20.0, 12.3, 1.75, 10.0, down))
    frac = overhang_fraction(mesh, 50.0)
    assert (frac > 0.05) if steep else (frac < 0.005)


def test_sphere_export_has_no_degenerate_triangles(tmp_path):
    files = export_all(Pos(0, 0, 20) * Sphere(20), tmp_path, "ball", ("stl", "3mf"))
    for fmt in ("stl", "3mf"):
        mesh = load_mesh(files[fmt])
        assert mesh.is_watertight and len(mesh.split(only_watertight=False)) == 1
        assert np.all(mesh.area_faces > 1e-10)


def test_internal_thread_takes_the_profiles_clearance():
    from cadlib.config import load_profile

    p = load_profile()
    with_p = internal_thread_tube(20.0, 12.0, 1.75, 6.0, p=p)
    by_hand = internal_thread_tube(20.0, 12.0 + p.thread_clearance_mm, 1.75, 6.0)
    assert with_p.volume == pytest.approx(by_hand.volume, rel=1e-6)


# --- left-hand and multi-start threads -----------------------------------------------------------

def _pair_clash(rod_kw, nut_kw) -> float:
    # half a pitch apart along the axis: half a turn on one start, 180° / starts on several
    turn = 180 / nut_kw.get("starts", 1)
    rod = Rot(0, 0, turn) * external_thread_rod(46.0, 3.0, 6.0, None, **rod_kw)
    nut = internal_thread_tube(52.0, 46.0 + 0.3, 3.0, 6.0, None, **nut_kw)
    clash = rod & nut
    return 0.0 if clash is None else sum(s.volume for s in clash.solids())


LEFT = {"hand": "left", "marked": True}


def test_left_hand_pair_fits_and_does_not_take_a_right_hand_part():
    assert _pair_clash(LEFT, LEFT) < 1e-3
    assert _pair_clash({}, LEFT) > 1.0


def test_left_hand_rod_is_the_mirror_of_the_right_hand_one():
    from build123d import Plane, mirror

    right = external_thread_rod(12.0, 1.75, 8.0)
    left = external_thread_rod(12.0, 1.75, 8.0, hand="left", marked=True)
    assert left.volume == pytest.approx(right.volume, rel=1e-3)
    mirrored = mirror(right, Plane.XZ)     # y -> -y keeps the helices' common start on +X
    diff = (left - mirrored).volume + (mirrored - left).volume
    assert diff < 0.01 * right.volume


def test_left_hand_must_be_marked():
    with pytest.raises(ValueError, match="marked"):
        external_thread_rod(12.0, 1.75, 8.0, hand="left")
    with pytest.raises(ValueError, match="marked"):
        internal_thread_tube(20.0, 12.3, 1.75, 8.0, hand="left")
    with pytest.raises(ValueError, match="hand"):
        external_thread_rod(12.0, 1.75, 8.0, hand="up")


def test_two_start_pair_fits_and_does_not_take_a_single_start_part():
    two = {"starts": 2}
    assert _pair_clash(two, two) < 1e-3
    assert _pair_clash({}, two) > 1.0


def test_starts_keep_the_tooth_spacing():
    one = external_thread_rod(20.0, 2.0, 10.0)
    two = external_thread_rod(20.0, 2.0, 10.0, starts=2)
    assert two.volume == pytest.approx(one.volume, rel=0.02)      # the same teeth per length, a steeper lead
    with pytest.raises(ValueError, match="starts"):
        external_thread_rod(20.0, 2.0, 10.0, starts=0)


def test_left_mark_is_lettering():
    from cadlib.threads import left_mark

    assert left_mark(5).area > 1.0


def test_small_threads_warn_until_tested():
    from cadlib.config import load_profile
    from cadlib.style.log import drain

    p = load_profile()
    drain()
    internal_thread_tube(10.0, 6.0, 1.0, 4.0, p=p)
    external_thread_rod(10.0, 0.8, 4.0)
    notes = drain()
    assert [n.level for n in notes] == ["warn", "warn"]
    assert "Ø6 under 8" in notes[0].message and "pitch 0.8 under 1" in notes[1].message
    assert "Ø10" not in notes[1].message                      # the diameter is fine, only the pitch
    internal_thread_tube(10.0, 6.0, 1.0, 4.0, p=p, tested=True)
    external_thread_rod(8.0, 1.25, 4.0)
    assert drain() == []


def test_small_thread_warning_reaches_the_build_report(tmp_path, capsys):
    from cad import main

    folder = tmp_path / "nut"
    folder.mkdir()
    (folder / "model.py").write_text(
        "from cadlib.threads import internal_thread_tube\n"
        "def build(p):\n"
        "    return internal_thread_tube(12.0, 6.0, 1.0, 6.0, p=p)\n", encoding="utf-8")
    assert main(["build", str(folder)]) == 0
    assert "[WARN] Style: threads: internal thread Ø6 under 8" in capsys.readouterr().out
