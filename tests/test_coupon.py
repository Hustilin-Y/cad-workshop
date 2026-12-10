"""Coupon generator: labelled step series for any fit."""

import math
import shutil

import numpy as np
import pytest

from cadlib import coupon as cp
from cadlib import magnets as mg
from cadlib.config import load_profile
from cadlib.export import shape_to_mesh
from cadlib.preview import section_loops
from cadlib.threads import minor_diameter

P = load_profile()


def _hole_diameters(part, z):
    """Sorted X widths of every inner contour of the section Z=z (holes, pockets)."""
    loops = section_loops(shape_to_mesh(part), "z", z)
    outer = max(np.ptp(lp[:, 0]) for lp in loops)
    return sorted(round(float(np.ptp(lp[:, 0])), 2) for lp in loops if np.ptp(lp[:, 0]) < outer - 1e-6)


# --- values and the registry ---------------------------------------------------------------------


def test_values():
    assert cp.values(0, 0.5, 0.1) == [0.0, 0.1, 0.2, 0.3, 0.4, 0.5]
    assert cp.values(0.15, 0.5, 0.05) == [0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5]
    assert cp.values(0.2, 0.2, 0.05) == [0.2]


@pytest.mark.parametrize("args", [(0.5, 0.0, 0.1), (0.0, 0.5, 0.0), (0.0, 0.5, -0.1)])
def test_values_rejects_bad_range(args):
    with pytest.raises(ValueError, match="--from|--step"):
        cp.values(*args)


def test_label_text():
    assert [cp.label_text(c) for c in (0.0, 0.05, 0.5, 0.25)] == [".00", ".05", ".50", ".25"]


def test_unknown_feature_lists_known():
    with pytest.raises(ValueError, match="hole.*magnet"):
        cp.make("bolt", P)


# --- hole ----------------------------------------------------------------------------------------


def test_hole_coupon():
    c = cp.make("hole", P)
    assert c.key == "hole_clearance_mm" and c.bodies == 1 and c.name == "coupon-hole-d8"
    assert len(c.body.solids()) == 1
    assert _hole_diameters(c.body, 1.0) == pytest.approx([8.0, 8.1, 8.2, 8.3, 8.4, 8.5], abs=0.05)


def test_wraps_into_rows_on_the_bed():
    c = cp.make("hole", P, start=0.0, stop=2.9, step=0.1)   # 30 holes
    bb = c.body.bounding_box()
    w, d, _ = P.usable_volume_mm
    assert bb.size.X <= w and bb.size.Y <= d
    assert bb.size.Y > 2 * (8 + 2.9)                        # more than one row
    assert len(_hole_diameters(c.body, 1.0)) == 30


def test_too_many_samples_raise():
    with pytest.raises(ValueError, match="at most"):
        cp.make("hole", P, start=0.0, stop=20.0, step=0.05)


# --- press, slide --------------------------------------------------------------------------------


def test_press_coupon_holes_pins_and_key():
    c = cp.make("press", P)
    assert c.key == "press_fit_mm" and c.bodies == 2 and len(c.body.solids()) == 2
    cs = cp.values(0.0, 0.25, 0.05)
    plate, key = sorted(c.body.solids(), key=lambda s: -s.volume)
    assert _hole_diameters(plate, 1.0) == pytest.approx([8 + x for x in cs], abs=0.05)
    pins = section_loops(shape_to_mesh(plate), "z", cp.PLATE_T + 2)
    assert sorted(round(float(np.ptp(lp[:, 0])), 2) for lp in pins) == pytest.approx(
        sorted(8 - x for x in cs), abs=0.05)
    assert _hole_diameters(key, 1.0) == pytest.approx([8.0], abs=0.05)
    assert [round(float(np.ptp(lp[:, 0])), 2) for lp in section_loops(shape_to_mesh(key), "z", cp.PLATE_T + 2)] \
        == pytest.approx([8.0], abs=0.05)


def test_slide_defaults():
    c = cp.make("slide", P)
    assert c.key == "slide_fit_mm"
    plate = max(c.body.solids(), key=lambda s: s.volume)
    assert len(_hole_diameters(plate, 1.0)) == 8              # 0.05 … 0.40


# --- magnet --------------------------------------------------------------------------------------


def test_magnet_d_and_h_go_together():
    with pytest.raises(ValueError, match="--d and --h"):
        cp.make("magnet", P, d=6)
    with pytest.raises(ValueError, match="--size or"):
        cp.make("magnet", P, d=6, h=2, size="5x4")


def test_magnet_default_sizes_one_strip_each():
    c = cp.make("magnet", P)
    assert c.name == "coupon-magnet-5x4-6x2-10x3" and c.bodies == 3 == len(c.body.solids())
    cs = cp.values(0.0, 0.3, 0.05)
    floor = cp.magnet_floor(P)
    for strip, (d, h) in zip(sorted(c.body.solids(), key=lambda s: -s.bounding_box().center().Y),
                             [(5, 4), (6, 2), (10, 3)]):
        depth = mg.pocket_depth(mg.Magnet(d, h), P)
        assert strip.bounding_box().min.Z == pytest.approx(0, abs=0.01)
        assert _hole_diameters(strip, floor + depth / 2) == pytest.approx([d + x for x in cs], abs=0.05)
        assert min(_hole_diameters(strip, floor + depth - 0.05)) == pytest.approx(d, abs=0.05)
    bb = c.body.bounding_box()
    assert bb.size.X <= P.usable_volume_mm[0] and bb.size.Y <= P.usable_volume_mm[1]


def test_magnet_size_list():
    c = cp.make("magnet", P, size="8x2, 3x1")
    assert c.name == "coupon-magnet-8x2-3x1" and c.bodies == 2


def test_magnet_pockets():
    c = cp.make("magnet", P, d=6, h=2)
    assert c.key == "magnet_fit_mm" and c.name == "coupon-magnet-d6x2"
    depth = mg.pocket_depth(mg.Magnet(6, 2), P)
    floor = cp.magnet_floor(P)
    assert floor >= P.min_wall_mm
    cs = cp.values(0.0, 0.3, 0.05)
    assert _hole_diameters(c.body, floor + depth / 2) == pytest.approx([6 + x for x in cs], abs=0.05)
    push = _hole_diameters(c.body, floor / 2)                 # push-out holes under each pocket
    assert len(push) == len(cs) and max(push) < 6


def test_magnet_fit_in_profile():
    assert load_profile().magnet_fit_mm == pytest.approx(0.05)                   # magnet coupon, 2026-11-28
    assert load_profile(material="PETG").magnet_fit_mm == pytest.approx(0.10)


# --- thread --------------------------------------------------------------------------------------


def test_thread_rings():
    c = cp.make("thread", P)
    cs = cp.values(*cp.FEATURES["thread"].defaults)
    assert c.key == "thread_clearance_mm" and c.name == "coupon-thread-M8"
    solids = c.body.solids()
    assert len(solids) == c.bodies == len(cs)
    # every ring's crest radius matches the printable minor diameter of 8 + c
    found = []
    for s in solids:
        assert s.bounding_box().min.Z == pytest.approx(0, abs=0.01)
        inner = min(section_loops(shape_to_mesh(s), "z", 3.0), key=lambda lp: np.ptp(lp[:, 0]))
        # the ring's axis: centred in X, one ring radius (outer Ø 16 for M8) below the top; the tab runs to −Y
        bb = s.bounding_box()
        cx, cy = bb.center().X, bb.max.Y - 8.0
        found.append(round(2 * float(np.hypot(inner[:, 0] - cx, inner[:, 1] - cy).min()), 2))
    assert sorted(found) == pytest.approx(sorted(minor_diameter(8 + x, 1.25) for x in cs), abs=0.08)


def test_thread_unknown_size():
    with pytest.raises(ValueError, match="M8"):
        cp.make("thread", P, size="M7")


# --- CLI -----------------------------------------------------------------------------------------


@pytest.fixture
def workshop(tmp_path, monkeypatch):
    import cad
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    shutil.copytree(root / "calibration" / "coupons", tmp_path / "calibration" / "coupons")
    monkeypatch.setattr(cad, "ROOT", tmp_path)
    return tmp_path


@pytest.mark.parametrize("argv,name", [
    (["hole"], "coupon-hole-d8"),
    (["press"], "coupon-press-d8"),
    (["slide"], "coupon-slide-d8"),
    (["magnet", "--d", "6", "--h", "2"], "coupon-magnet-d6x2"),
    (["magnet"], "coupon-magnet-5x4-6x2-10x3"),
    (["magnet", "--size", "8x2"], "coupon-magnet-8x2"),
    (["thread", "--size", "M6"], "coupon-thread-M6"),
])
def test_cli_builds_each_feature(workshop, capsys, argv, name):
    from cad import main

    assert main(["coupon", *argv]) == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out and "WARN" not in out
    assert "printer.toml" in out                              # says where the result goes
    for ext in ("stl", "3mf", "png"):
        assert (workshop / "calibration" / "coupons" / "out" / f"{name}.{ext}").stat().st_size > 0


def test_cli_print_ready_and_range(workshop, capsys):
    from cad import main

    assert main(["coupon", "hole", "--from", "0.1", "--to", "0.3", "--step", "0.1", "--print-ready"]) == 0
    assert (workshop / "calibration" / "coupons" / "out" / "coupon-hole-d8.print.json").exists()


def test_cli_print_ready_coupon_keeps_its_helper_marks(workshop, capsys):
    """The coupon is made before its build clears the role marks: the thread's faces still come out thread."""
    import json

    from cad import main

    assert main(["coupon", "thread", "--size", "M6", "--print-ready"]) == 0
    out = workshop / "calibration" / "coupons" / "out"
    roles = json.loads((out / "coupon-thread-M6.roles.json").read_text(encoding="utf-8"))
    assert "thread" in roles["areas_mm2"]
    assert json.loads((out / "coupon-thread-M6.print.json").read_text(encoding="utf-8"))["roles"] == "coupon-thread-M6.roles.json"


def test_cli_magnet_bad_size_is_a_user_error(workshop, capsys):
    from cad import main

    assert main(["coupon", "magnet", "--size", "5"]) == 2
    assert "DxH" in capsys.readouterr().out


def test_build_all_skips_coupons_folder():
    import cad

    folders = [d.name for d in (cad.ROOT / "calibration").glob("*") if (d / "model.py").exists()]
    assert "coupons" not in folders


# --- review fixes --------------------------------------------------------------------------------


def test_label_text_keeps_three_decimals():
    assert [cp.label_text(c) for c in (0.075, 0.025, 0.1, 1.125)] == [".075", ".025", ".10", "1.125"]


@pytest.mark.parametrize("feature,opts", [("hole", {"d": 0}), ("hole", {"d": -3}),
                                          ("magnet", {"d": 6, "h": 0}), ("magnet", {"d": 0, "h": 2})])
def test_sizes_must_be_positive(feature, opts):
    with pytest.raises(ValueError, match="above 0"):
        cp.make(feature, P, **opts)


def test_foreign_option_is_an_error():
    with pytest.raises(ValueError, match="--size"):
        cp.make("hole", P, size="M8")
    with pytest.raises(ValueError, match="--d"):
        cp.make("thread", P, d=8)


@pytest.mark.parametrize("size", ["M3", "M4", "M5"])
def test_small_threads_say_why(size):
    with pytest.raises(ValueError, match="M6"):
        cp.make("thread", P, size=size)


def test_small_magnet_keeps_a_ledge():
    c = cp.make("magnet", P, d=2, h=1)
    floor = cp.magnet_floor(P)
    pockets = _hole_diameters(c.body, floor + 0.1)
    push = _hole_diameters(c.body, floor - 0.1)
    assert min(pockets) == pytest.approx(2.0, abs=0.05)
    assert not push or max(push) <= 2.0 - 2 * 0.45          # at least ~0.5 mm ledge per side


def test_magnet_pocket_bottom_is_the_floor():
    c = cp.make("magnet", P, d=6, h=2)
    floor = cp.magnet_floor(P)
    assert min(_hole_diameters(c.body, floor + 0.05)) > 5.9      # pockets start right at the floor
    assert max(_hole_diameters(c.body, floor - 0.05)) < 3.0      # below it only the push-out holes


def test_cli_names_the_material_correction(workshop, capsys):
    from cad import main

    assert main(["coupon", "hole", "--from", "0.1", "--to", "0.2", "--material", "petg"]) == 0
    out = capsys.readouterr().out
    assert "[materials.PETG] hole_clearance_mm" in out


# --- leak ----------------------------------------------------------------------------------------


def test_leak_coupon_cups():
    from cadlib import vessel as vs

    c = cp.make("leak", P)
    assert c.name == "coupon-leak" and c.key == "watertight_lines" and c.bodies == 3
    assert c.whole and c.goal == "watertight"
    assert len(c.body.solids()) == 3
    bb = c.body.bounding_box()
    assert bb.size.X <= P.usable_volume_mm[0] and bb.size.Y <= P.usable_volume_mm[1]
    walls = sorted(round(vs.vessel(cp.LEAK_PROFILE, P, lines=n).wall, 2) for n in (2, 4, 6))
    assert walls == [0.8, 1.61, 2.43]
    assert cp.leak_labels([2.0, 4.0, 6.0]) == ["2", "4", "6"]
    assert cp.FEATURES["leak"].defaults == (2.0, 6.0, 2.0)


def test_leak_counts_must_be_whole_and_two_or_more():
    with pytest.raises(ValueError, match="whole"):
        cp.make("leak", P, start=4, stop=5, step=0.5)
    with pytest.raises(ValueError, match="even"):
        cp.make("leak", P, start=3, stop=5, step=1)
    with pytest.raises(ValueError, match="2"):
        cp.make("leak", P, start=1, stop=3, step=1)


def test_cli_builds_leak(workshop, capsys):
    from cad import main

    assert main(["coupon", "leak", "--material", "petg"]) == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out and "watertight_lines" in out
    assert "clearance_add_mm" not in out                     # a line count has no plastic correction
    assert (workshop / "calibration" / "coupons" / "out" / "coupon-leak.3mf").stat().st_size > 0


# --- bend (phase 7a) -----------------------------------------------------------------------------

PETG = load_profile(material="PETG")


def test_bend_predictions_from_the_data():
    z = 10 * 4**2 / 6                                          # section modulus of a 10 x 4 bar
    assert cp.bend_prediction(PETG, "A") == pytest.approx(4 * 51 * z / 64)
    assert cp.bend_prediction(PETG, "C") == pytest.approx(4 * 51 * z / 64)
    assert cp.bend_prediction(PETG, "B") == pytest.approx(4 * 35 * 0.75 * z / 64)


@pytest.mark.parametrize("series,size", [("A", (80, 10, 4)), ("C", (80, 10, 4)), ("B", (4, 10, 80))])
def test_bend_bars_lie_or_stand(series, size):
    c = cp.make("bend", PETG, series=series)
    assert c.name == f"coupon-bend-{series.lower()}" and c.bodies == cp.BEND_BARS + 2
    bars = [s for s in c.body.solids() if s.bounding_box().size.X > 3.5 and s.bounding_box().size.Z > 3.5
            and max(s.bounding_box().size.X, s.bounding_box().size.Z) > 70]
    assert len(bars) == cp.BEND_BARS
    for s in bars:
        bb = s.bounding_box().size
        assert (round(bb.X, 1), round(bb.Y, 1), round(bb.Z, 1)) == pytest.approx(size, abs=0.6)
        assert s.bounding_box().min.Z == pytest.approx(0, abs=1e-6)


def test_bend_marks_stay_off_the_outer_fibres():
    # the span marks cut the side faces only around mid-depth: the bar's full depth survives at the marks
    c = cp.make("bend", PETG, series="A")
    mesh = shape_to_mesh(c.body)
    bar = max(c.body.solids(), key=lambda s: s.bounding_box().size.X)
    x0 = bar.bounding_box().center().X
    for dx in (-cp.BEND_SPAN / 2, 0.0, cp.BEND_SPAN / 2):
        cut = mesh.section(plane_normal=(1, 0, 0), plane_origin=(x0 + dx, 0, 0))
        zs = cut.vertices[:, 2]
        assert zs.min() == pytest.approx(0, abs=1e-3) and zs.max() == pytest.approx(4, abs=1e-3)


def test_bend_hints_and_reading():
    a = cp.make("bend", PETG, series="A")
    assert a.goal == "strength" and not a.hints
    c = cp.make("bend", PETG, series="C")
    assert c.goal is None and c.hints == {"infill_pct": 100}
    assert cp.make("bend", PETG, series="B").hints == {"brim": "outer"}
    assert "85 N" in a.how_to and "minimum" in a.how_to and "mean − 2" in a.how_to


@pytest.mark.parametrize("kw,match", [
    ({"series": "Q"}, "series"),
    ({"series": "A", "start": 1}, "--from"),
])
def test_bend_refuses(kw, match):
    with pytest.raises(ValueError, match=match):
        cp.make("bend", PETG, **kw)


def test_bend_needs_strength_data():
    with pytest.raises(ValueError, match="TPU"):
        cp.make("bend", load_profile(material="TPU"), series="A")


def test_cli_builds_bend(workshop, capsys):
    from cad import main

    assert main(["coupon", "bend", "--material", "petg", "--series", "B"]) == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out and "k_z_asprinted" in out
    assert "[tolerances]" not in out
    assert (workshop / "calibration" / "coupons" / "out" / "coupon-bend-b.3mf").stat().st_size > 0


# --- shaft (phase 8) -----------------------------------------------------------------------------


def test_shaft_coupon_steps_the_bores():
    c = cp.make("shaft", P, size="nema17-5d")
    assert c.name == "coupon-shaft-nema17-5d" and c.key == "shaft_press_mm" and c.bodies == 1
    assert len(c.body.solids()) == 1
    assert cp.FEATURES["shaft"].defaults == (0.0, 0.45, 0.05)
    assert "flat" in c.how_to and "shaft_slide_mm" in c.how_to
    # one bore per step, each wider than the last
    mesh = shape_to_mesh(c.body)
    loops = section_loops(mesh, "z", cp.SHAFT_PLATE_T / 2)
    widths = sorted(float(np.ptp(lp[:, 0])) for lp in loops)[:-1]
    assert len(widths) == 10 and widths == sorted(widths)


def test_shaft_coupon_defaults_and_unknown_sizes():
    assert cp.make("shaft", P).name == "coupon-shaft-pot-6d"
    with pytest.raises(ValueError, match="nema17-5d"):
        cp.make("shaft", P, size="nema23")


def test_cli_builds_shaft(workshop, capsys):
    from cad import main

    assert main(["coupon", "shaft", "--size", "square-8"]) == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out and "shaft_press_mm" in out
    assert (workshop / "calibration" / "coupons" / "out" / "coupon-shaft-square-8.3mf").stat().st_size > 0


def test_shaft_coupon_reaches_past_the_slide_fit():
    lo, hi, _ = cp.FEATURES["shaft"].defaults
    assert hi > P.shaft_slide_mm + 0.1
    c = cp.make("shaft", P, size="square-8")
    assert "shaft_press_mm" in c.goes_into and "shaft_slide_mm" in c.goes_into


# --- snap (phase 9) ------------------------------------------------------------------------------


def test_snap_coupon_posts_sit_at_each_arms_deflection():
    from cadlib import snaps as sn

    c = cp.make("snap", P)
    assert c.name == "coupon-snap" and c.bodies == 1 and len(c.body.solids()) == 1
    assert cp.FEATURES["snap"].defaults == (1.0, 4.0, 0.5)
    assert "snap_strain_repeat" in c.goes_into and "20" in c.how_to
    for pct in (1.0, 2.5, 4.0):
        arm = sn.Arm(cp.SNAP_ARM_L, cp.SNAP_WIDTH, cp.SNAP_ARM_H, cp.snap_deflection(pct))
        assert sn.strain(arm) == pytest.approx(pct / 100)


def test_snap_coupon_gap_to_the_post():
    from build123d import Vector

    c = cp.make("snap", P, start=2.0, stop=2.0, step=1.0)
    y = cp.snap_deflection(2.0)
    tip = cp.SNAP_ARM_H / 2
    probe_x = cp.SNAP_ARM_L - 0.5
    assert not c.body.is_inside(Vector(probe_x, tip + y - 0.05, cp.SNAP_WIDTH / 2))    # air up to the post
    assert c.body.is_inside(Vector(probe_x, tip + y + 0.1, cp.SNAP_WIDTH / 2))         # then the post


def test_cli_builds_snap(workshop, capsys):
    from cad import main

    assert main(["coupon", "snap", "--material", "petg"]) == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out and "snap_strain_repeat" in out
    assert (workshop / "calibration" / "coupons" / "out" / "coupon-snap.3mf").stat().st_size > 0


def test_snap_coupon_arms_have_the_root_fillets():
    from build123d import Vector

    c = cp.make("snap", P, start=2.0, stop=2.0, step=1.0)
    h = cp.SNAP_ARM_H
    assert c.body.is_inside(Vector(0.05, h + 0.05, cp.SNAP_WIDTH / 2))
    assert c.body.is_inside(Vector(0.05, -0.05, cp.SNAP_WIDTH / 2))


# --- friction, detent, pilot ---------------------------------------------------------------------


def test_friction_ramps_and_block():
    c = cp.make("friction", P)
    cs = cp.values(*cp.FEATURES["friction"].defaults)
    assert c.bodies == len(cs) + 1 == len(c.body.solids())
    assert "friction_mu" in c.goes_into
    bb = c.body.bounding_box()
    assert bb.max.X - bb.min.X <= P.usable_volume_mm[0] and bb.max.Z - bb.min.Z == pytest.approx(cp.RAMP_T, abs=0.01)


def test_detent_stators_and_rotors_with_a_turning_bore():
    c = cp.make("detent", P)
    cs = cp.values(*cp.FEATURES["detent"].defaults)
    assert c.bodies == 2 * len(cs) == len(c.body.solids())
    rotors = [s for s in c.body.solids() if s.bounding_box().max.Z <= cp.DETENT_H + 0.01]
    assert len(rotors) == len(cs)
    hole = min(section_loops(shape_to_mesh(rotors[0]), "z", 1.0), key=lambda lp: np.ptp(lp[:, 0]))
    assert np.ptp(hole[:, 0]) == pytest.approx(cp.DETENT_PIN_D + P.print_in_place_gap_mm + 0.1, abs=0.1)
    assert "detent_depth_mm" in c.goes_into     # the measured depth lives in printer.toml


def test_pilot_holes_at_their_diameters():
    c = cp.make("pilot", P)
    cs = cp.values(*cp.FEATURES["pilot"].defaults)
    plate = c.body.solids()[0]
    assert len(_hole_diameters(plate, cp.PILOT_DEPTH / 2 + 2.0)) == len(cs)
    assert "SELF_TAP_D" in c.goes_into


def test_cli_help_and_docstring_list_every_coupon():
    import cad

    help_text = cad._parser()._subparsers._group_actions[0].choices["coupon"].format_help()
    doc = cad.__doc__.split("coupon <feature>")[1].split("order new")[0]   # the coupon entry and its wrap
    for kind in cp.FEATURES:
        assert kind in help_text, kind
        assert kind in doc, kind


# --- calibration block in the manifest (filament KB stage 5) -------------------------------------


def _coupon_manifest(workshop, name):
    import json

    return json.loads((workshop / "calibration" / "coupons" / "out" / f"{name}.print.json").read_text(encoding="utf-8"))


def test_coupon_manifest_has_samples(workshop, capsys):
    from cad import main

    assert main(["coupon", "press", "--print-ready"]) == 0
    cal = _coupon_manifest(workshop, "coupon-press-d8")["calibration"]
    assert cal["test"] == "fit"
    assert cal["variable"] == "press_fit_mm"
    assert cal["samples"][0] == {"label": ".00", "value": 0.0}   # label_text(0.0)
    assert [s["value"] for s in cal["samples"]] == cp.values(*cp.FEATURES["press"].defaults)
    assert [s["label"] for s in cal["samples"]] == [cp.label_text(c) for c in cp.values(0.0, 0.25, 0.05)]


def test_coupon_samples_follow_the_range(workshop, capsys):
    from cad import main

    assert main(["coupon", "hole", "--from", "0.1", "--to", "0.3", "--step", "0.1", "--print-ready"]) == 0
    cal = _coupon_manifest(workshop, "coupon-hole-d8")["calibration"]
    assert cal == {"test": "fit", "variable": "hole_clearance_mm",
                   "samples": [{"label": ".10", "value": 0.1}, {"label": ".20", "value": 0.2},
                               {"label": ".30", "value": 0.3}]}


@pytest.mark.parametrize("argv,name", [
    (["bend", "--material", "petg", "--series", "A"], "coupon-bend-a"),    # no value series at all
    (["leak", "--from", "2", "--to", "2"], "coupon-leak"),                  # line counts, not a clearance
    (["snap", "--from", "2", "--to", "2.5", "--step", "0.5"], "coupon-snap"),  # percent, two possible keys
])
def test_coupon_that_is_not_a_fit_has_no_block(workshop, capsys, argv, name):
    from cad import main

    assert main(["coupon", *argv, "--print-ready"]) == 0
    assert "calibration" not in _coupon_manifest(workshop, name)


def test_fit_features_are_the_ones_with_a_block():
    assert sorted(cp.fit_features()) == ["hole", "magnet", "press", "shaft", "slide", "thread"]


@pytest.mark.parametrize("argv, words", [
    (["hole", "--from", "2.0", "--to", "2.5", "--step", "0.1"], "0..2"),
    (["hole", "--from", "0", "--to", "0.31", "--step", "0.01"], "32 samples"),
])
def test_cli_coupon_range_past_bambu_mcp_caps_is_refused_before_building(workshop, capsys, monkeypatch, argv, words):
    from cad import main
    from cadlib import coupon

    def no_build(*a, **k):
        raise AssertionError("built anyway")

    monkeypatch.setattr(coupon, "make", no_build)
    assert main(["coupon", *argv]) == 2
    assert words in capsys.readouterr().out
