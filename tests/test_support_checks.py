"""Support checks: narrow base, bodies above the bed, islands, overhangs, print orientation."""

import trimesh

from cad import main
from cadlib import mesh as m
from cadlib.checks import check_mesh, orient_for_print
from cadlib.config import load_profile


def box(size, center):
    b = trimesh.creation.box(size)
    b.apply_translation(center)
    return b


def levels(mesh, print_down=None, bodies=1):
    return {c.name: (c.level, c.message) for c in check_mesh(mesh, load_profile(), bodies, print_down).checks}


def mushroom():
    """A 4 × 4 × 20 stem with an 80 × 80 × 5 cap on top."""
    return m.add(box((4, 4, 20), (0, 0, 10)), box((80, 80, 5), (0, 0, 22.5)))


def test_mushroom_warns_about_base_and_overhangs():
    result = levels(mushroom())
    assert result["5. Base"][0] == "warn" and "tip over" in result["5. Base"][1]
    assert result["6. Overhangs"][0] == "warn"
    assert result["5. Support"][0] == "ok"  # the cap rests on the stem: an overhang, not an island


def test_mushroom_upside_down_is_fine():
    result = levels(mushroom(), print_down="+z")
    assert result["5. Base"][0] == "ok"
    assert result["6. Overhangs"][0] == "info"
    assert result["Orientation"][0] == "info" and "+Z" in result["Orientation"][1]


def test_floating_body_warns_once():
    mesh = trimesh.util.concatenate([box((20, 20, 10), (0, 0, 5)), box((10, 10, 10), (40, 0, 45))])
    result = levels(mesh, bodies=2)
    assert result["5. Bodies above the bed"][0] == "warn" and "40.0" in result["5. Bodies above the bed"][1]
    assert "5. Islands" not in result  # a floating body's bottom is not also counted as an island


def stalactite(drop):
    """A 10 × 10 × 30 post, a beam on top reaching 40 mm sideways, and a stalactite hanging `drop` mm from its end."""
    post = box((10, 10, 30), (0, 0, 15))
    beam = box((50, 10, 5), (20, 0, 27.5))
    tip = box((6, 6, drop + 1), (40, 0, 25 - drop / 2 + 0.5))
    return m.add(post, beam, tip)


def test_stalactite_is_an_island():
    level, message = levels(stalactite(10))["5. Islands"]
    assert level == "warn" and "Z 15.0 mm at (40, 0)" in message


def test_short_ledge_merges_and_is_not_an_island():
    level, message = levels(stalactite(0.5))["5. Support"]
    assert level == "ok" and "join the part within 1 mm: 1" in message


def test_pocket_floor_and_bridge_are_not_islands():
    pocket = m.subtract(box((30, 30, 10), (0, 0, 5)), box((20, 20, 6), (0, 0, 8)))
    bridge = m.add(box((10, 10, 20), (-20, 0, 10)), box((10, 10, 20), (20, 0, 10)), box((50, 10, 4), (0, 0, 22)))
    for mesh in (pocket, bridge):
        assert levels(mesh)["5. Support"][0] == "ok"


def test_orient_for_print_puts_that_side_on_the_bed():
    plate = box((100, 5, 60), (0, 0, 30))
    turned = orient_for_print(plate, "-y")
    x, y, z = (round(float(v), 3) for v in turned.extents)
    assert z == 5.0 and sorted((x, y)) == [60.0, 100.0]  # a turn about Z doesn't matter to the checks


def test_build_uses_print_down_and_check_rejects_bad_side(tmp_path, capsys):
    folder = tmp_path / "shroom"
    folder.mkdir()
    (folder / "model.py").write_text(
        "from build123d import Box, Pos\n"
        'PRINT_DOWN = "+z"\n'
        "def build(p):\n"
        "    return Pos(0, 0, 10) * Box(6, 6, 20) + Pos(0, 0, 22.5) * Box(60, 60, 5)\n",
        encoding="utf-8",
    )
    assert main(["build", str(folder)]) == 0
    out = capsys.readouterr().out
    warns = [line for line in out.splitlines() if "[WARN]" in line]
    # the 6 x 6 stem is 100 of 125 layers under 200 mm2: the new warning is right for this part
    assert len(warns) == 1 and "Small layers" in warns[0] and "+Z on the bed" in out

    stl = folder / "out" / "shroom.stl"
    assert main(["check", str(stl)]) == 0
    assert "[WARN] 5. Base" in capsys.readouterr().out
    assert main(["check", str(stl), "--down", "up"]) == 2
    assert "--down: side 'up'" in capsys.readouterr().out

def test_a_slab_sticking_out_sideways_is_a_ceiling():
    # an L lying so that its arm sticks out sideways from a wall: never an island, a small share of
    # the area, but its underside is a 60 x 40 mm ceiling over nothing
    from build123d import Align, Box, Pos

    from cadlib.checks import check_mesh
    from cadlib.config import load_profile
    from cadlib.export import shape_to_mesh

    low = (Align.MIN, Align.MIN, Align.MIN)
    wall = Box(5, 40, 80, align=low)
    slab = Pos(5, 0, 60) * Box(60, 40, 5, align=low)
    report = check_mesh(shape_to_mesh(wall + slab), load_profile())
    lines = {c.name: c.level for c in report.checks}
    assert lines.get("5. Ceilings") == "warn"


def test_a_bridged_hole_is_not_a_ceiling():
    from build123d import Align, Box, Pos

    from cadlib.checks import check_mesh
    from cadlib.config import load_profile
    from cadlib.export import shape_to_mesh

    low = (Align.MIN, Align.MIN, Align.MIN)
    block = Box(40, 20, 20, align=low) - Pos(15, -1, 5) * Box(8, 22, 8, align=low)   # an 8 mm tunnel
    report = check_mesh(shape_to_mesh(block), load_profile())
    assert "5. Ceilings" not in {c.name for c in report.checks}


# --- sealed cavities and round ceilings of holes lying along the bed ---------------------------------

def _report(shape, print_down=None):
    from cadlib.checks import check_mesh
    from cadlib.config import load_profile
    from cadlib.export import shape_to_mesh

    return {c.name: (c.level, c.message) for c in check_mesh(shape_to_mesh(shape), load_profile(), 1, print_down).checks}


def test_a_sealed_cavity_warns_and_is_not_a_second_body():
    from build123d import Box, Pos

    shut = Pos(0, 0, 10) * Box(30, 30, 20) - Pos(0, 0, 10) * Box(10, 10, 10)
    lines = _report(shut)
    assert lines["2. Cavities"][0] == "warn" and "1000" in lines["2. Cavities"][1]
    assert lines["2. Bodies"][0] == "ok"
    vented = shut - Pos(0, 0, 18) * Box(2, 2, 8)
    assert "2. Cavities" not in _report(vented)


def _tunnel(d, roof=False):
    """A block with a hole of diameter d along X, 10 mm above the bed; with roof: a 45° teardrop."""
    import math

    from build123d import Box, Cylinder, Pos, Rot

    r = d / 2
    tool = Cylinder(r, 60)
    if roof:   # a square standing on a corner, its upper half: two 45° faces meeting r·√2 above the axis
        square = Rot(0, 0, 45) * Box(2 * r, 2 * r, 60)              # half-diagonal r·√2: the apex
        tool += square & Pos(0, r, 0) * Box(4 * r, 2 * r, 60)
    return Pos(0, 0, 10) * Box(40, 30, 20) - Pos(0, 0, 10) * Rot(0, 90, 0) * Rot(0, 0, 90) * tool


def test_round_ceiling_of_a_wide_hole_along_the_bed_warns():
    level, msg = _report(_tunnel(10))["6. Round ceilings"]
    assert level == "warn" and "Ø10" in msg and "up=" in msg


def test_round_ceiling_of_a_screw_hole_is_info():
    level, msg = _report(_tunnel(4.5))["6. Round ceilings"]
    assert level == "info" and "Ø4" in msg


def test_a_teardrop_hole_has_no_round_ceiling():
    assert "6. Round ceilings" not in _report(_tunnel(10, roof=True))


def test_vertical_holes_threads_and_rounded_undersides_are_not_round_ceilings():
    from build123d import Box, Cylinder, Pos, fillet

    from cadlib.threads import internal_thread_tube

    assert "6. Round ceilings" not in _report(Pos(0, 0, 10) * Box(30, 30, 20) - Pos(0, 0, 10) * Cylinder(5, 30))
    assert "6. Round ceilings" not in _report(internal_thread_tube(20.0, 12.3, 1.75, 10.0))
    rounded = Pos(0, 0, 10) * Box(30, 30, 20)
    rounded = fillet(rounded.edges(), 4)
    assert "6. Round ceilings" not in _report(Pos(0, 0, 3) * rounded + Pos(0, 0, 1.5) * Box(10, 10, 3))


def test_round_ceilings_follow_print_down():
    # the same tunnel printed standing on its end: the hole is vertical, nothing to report
    assert "6. Round ceilings" not in _report(_tunnel(10), print_down="-x")
