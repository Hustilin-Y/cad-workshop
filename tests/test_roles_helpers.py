"""The cadlib hole and boss helpers register the faces they make: the classifier tags them by role and fit."""

import pytest
from build123d import Box, Cylinder, GeomType, Pos

from cadlib import fasteners as f
from cadlib import locate as lc
from cadlib import magnets as mg
from cadlib import roles
from cadlib import shafts as sh
from cadlib import threads
from cadlib.config import load_profile
from cadlib.facemesh import tessellate

P = load_profile()
ROUND = (GeomType.CYLINDER, GeomType.CONE)


def classify(part) -> roles.RoleMap:
    return roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))


def curved_area(part, kinds=None) -> float:
    """The area of the part's non-planar faces (of `kinds` only, when given)."""
    return sum(face.area for face in part.faces()
               if face.geom_type != GeomType.PLANE and (kinds is None or face.geom_type in kinds))


def tagged(rm: roles.RoleMap) -> set[tuple[str, str | None, str]]:
    return {(face.role, face.fit, face.reason) for face in rm.faces if face.reason.startswith("helper:")}


def helper_area(rm: roles.RoleMap) -> float:
    return sum(face.area_mm2 for face in rm.faces if face.reason.startswith("helper:"))


def in_block(tool, top=10.0):
    """A 30 x 30 block, its top face at Z = `top`, with the tool cut down from it."""
    return Pos(0, 0, top / 2) * Box(30, 30, top) - Pos(0, 0, top) * tool


def on_block(boss):
    """A 30 x 30 x 4 block with the boss standing on its top face."""
    return Pos(0, 0, -2) * Box(30, 30, 4) + boss


def assert_covers(part, rm, expected, kinds=None):
    """Every helper-tagged face carries `expected` (role, fit, reason), and together they cover the
    part's curved area (of `kinds` only, when given; all of it the helper's) within 2 %."""
    assert tagged(rm) == {expected}
    assert helper_area(rm) == pytest.approx(curved_area(part, kinds), rel=0.02)


@pytest.mark.parametrize("name, tool", [
    ("clearance_hole", lambda: f.clearance_hole("M3", 12, P)),
    ("counterbore_hole", lambda: f.counterbore_hole("M3", 12, P)),
    ("countersunk_hole", lambda: f.countersunk_hole("M3", 12, P)),
    ("wood_screw_countersunk_hole", lambda: f.wood_screw_countersunk_hole(4.0, 12, P)),
    ("self_tap_hole", lambda: f.self_tap_hole("M3", 8)),
])
def test_screw_holes_are_mating_free(name, tool):
    part = in_block(tool())
    assert_covers(part, classify(part), ("mating", "free", f"helper:fasteners.{name}"))


def test_nut_pocket_registers_nothing_its_faces_are_planes():
    pocket = f.nut_pocket("M3", P)
    assert roles.drain() == []          # a hexagon has no curved face; planes are never matched by signature
    rm = classify(in_block(pocket))
    assert tagged(rm) == set()


@pytest.mark.parametrize("source, tool", [
    ("fasteners.insert_hole", lambda: f.insert_hole("M3", P)),
    ("magnets.pocket", lambda: mg.pocket(mg.magnet("6x2"), P)),
])
def test_insert_hole_and_magnet_pocket_are_mating_press(source, tool):
    part = in_block(tool())
    assert_covers(part, classify(part), ("mating", "press", f"helper:{source}"))


@pytest.mark.parametrize("fit", sh.FITS)
def test_shaft_bore_takes_its_fit(fit):
    part = in_block(sh.bore(sh.shaft("pot-6d"), P, 8, fit))
    # the D's lead-in is a tapered extrusion, a B-spline no signature matches: it stays to the classifier
    assert_covers(part, classify(part), ("mating", fit, "helper:shafts.bore"), kinds=ROUND)


@pytest.mark.parametrize("fit", sh.FITS)
def test_shaft_stub_is_a_boss_with_its_fit(fit):
    part = on_block(sh.stub(sh.shaft("pot-6d"), P, 8, fit))
    assert_covers(part, classify(part), ("mating", fit, "helper:shafts.stub"))


def test_bore_set_screw_hole_stays_free():
    s = sh.shaft("pot-6d")
    tool = sh.bore(s, P, 14, "press", set_screw="M3", hub_r=sh.min_hub_r(s, P, "M3", "press") + 1)
    rm = classify(in_block(tool, top=16))
    assert ("mating", "press", "helper:shafts.bore") in tagged(rm)
    assert ("mating", "free", "helper:fasteners.clearance_hole") in tagged(rm)
    assert {fit for _, fit, _ in tagged(rm)} == {"press", "free"}


def test_printed_pins_are_bosses_with_a_slide_fit():
    part = on_block(lc.pins(lc.PinPair(pitch=20, d=4, length=6), P))
    assert_covers(part, classify(part), ("mating", "slide", "helper:locate.pins"))


def test_press_holes_are_mating_press():
    part = in_block(lc.press_holes(lc.PinPair(pitch=20, d=3, length=6, kind="bought"), P))
    assert_covers(part, classify(part), ("mating", "press", "helper:locate.press_holes"))


@pytest.mark.parametrize("kind", lc.KINDS)
def test_sockets_are_mating_slide(kind):
    part = in_block(lc.sockets(lc.PinPair(pitch=20, d=4, length=6, kind=kind), P))
    assert_covers(part, classify(part), ("mating", "slide", "helper:locate.sockets"))


def test_external_thread_rod_is_thread():
    rod = threads.external_thread_rod(8, 1.25, 10)
    rm = classify(rod)
    assert rm.areas()["thread"] > 0.8 * (rm.areas()["thread"] + rm.areas().get("cosmetic", 0))
    assert_covers(rod, rm, ("thread", None, "helper:threads.external_thread_rod"))


def test_internal_thread_tube_tags_its_helical_faces_and_strips():
    """The helical faces by signature, the root and crest strips between the turns by the thread they
    lie in (ruling P38); the tube's outer wall (radius 8) stays untagged."""
    tube = threads.internal_thread_tube(16, 10, 1.5, 10, p=P)
    rm = classify(tube)
    assert tagged(rm) == {("thread", None, "helper:threads.internal_thread_tube")}
    wall = sum(face.area for face in tube.faces() if face.geom_type == GeomType.CYLINDER
               and face.radius == pytest.approx(8))
    strips = curved_area(tube, ROUND) - wall
    helical = curved_area(tube) - curved_area(tube, ROUND)
    assert strips > 0
    assert rm.areas()["thread"] == pytest.approx(helical + strips, rel=0.02)


def test_plain_hole_of_the_tube_outer_radius_is_not_thread():
    tube = threads.internal_thread_tube(16, 10, 1.5, 10, p=P)        # outer radius 8
    block = Pos(20, 0, 5) * Box(28, 20, 10) - Pos(24, 0, 5) * Cylinder(8, 12)   # a plain Ø16 hole beside it
    part = tube + block
    rm = classify(part)
    for face, role in zip(part.faces(), rm.faces):
        if face.geom_type == GeomType.CYLINDER and face.radius == pytest.approx(8):
            assert role.role != "thread"
    strips = sum(face.area for face in part.faces() if face.geom_type == GeomType.CYLINDER
                 and face.radius < 8 - 0.1)      # the root and crest strips between the turns
    helical = curved_area(part) - curved_area(part, ROUND)
    assert rm.areas()["thread"] == pytest.approx(helical + strips, rel=0.02)
