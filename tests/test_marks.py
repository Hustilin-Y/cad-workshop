"""Marks on parts (cadlib.marks): arrows, turn arrows, locks, index pointers, tags, and their relief."""

import pytest
from build123d import Box, Pos

from cadlib import marks as mk
from cadlib.config import load_profile

P = load_profile()
FINE = load_profile(nozzle=0.2)


@pytest.mark.parametrize("make", [
    lambda: mk.arrow(12, P),
    lambda: mk.turn_arrow(12, P),
    lambda: mk.turn_arrow(12, P, ccw=False),
    lambda: mk.lock(12, P),
    lambda: mk.lock(12, P, open=True),
    lambda: mk.index(8, P),
    lambda: mk.tag("L", 6, P),
])
def test_symbols_are_flat_faces_about_their_size(make):
    sketch = make()
    assert sketch.area > 1.0
    bb = sketch.bounding_box()
    assert bb.size.Z == pytest.approx(0, abs=1e-6)
    assert max(bb.size.X, bb.size.Y) <= 14.5


def test_arrow_points_along_x():
    bb = mk.arrow(20, P).bounding_box()
    assert bb.size.X == pytest.approx(20, abs=0.01) and bb.size.Y < 20


def test_turn_arrows_are_mirror_images():
    ccw, cw = mk.turn_arrow(12, P).bounding_box(), mk.turn_arrow(12, P, ccw=False).bounding_box()
    assert ccw.min.Y == pytest.approx(-cw.max.Y, abs=0.01) and ccw.max.Y == pytest.approx(-cw.min.Y, abs=0.01)


def test_open_lock_stands_taller_than_closed():
    assert mk.lock(12, P, open=True).bounding_box().size.Y > mk.lock(12, P).bounding_box().size.Y + 1


def test_strokes_follow_the_nozzle():
    assert mk.stroke(10, P) == pytest.approx(max(2 * 0.4, 0.12 * 10))
    assert mk.stroke(10, FINE) < mk.stroke(10, load_profile(nozzle=0.8))


def test_too_small_is_refused():
    with pytest.raises(ValueError, match="small"):
        mk.arrow(2, P)
    with pytest.raises(ValueError, match="small"):
        mk.tag("L", 3, P)
    assert mk.tag("L", 3, FINE).area > 0          # a 0.2 nozzle prints it
    with pytest.raises(ValueError, match="empty"):
        mk.tag("  ", 6, P)


def test_relief_heights_follow_the_layer():
    up = mk.relief(mk.arrow(12, P), P).bounding_box()
    assert up.max.Z == pytest.approx(3 * P.layer_mm, abs=0.01) and up.min.Z <= 0
    down = mk.relief(mk.arrow(12, P), P, "deboss", layers=2).bounding_box()
    assert down.min.Z == pytest.approx(-2 * P.layer_mm, abs=0.01) and down.max.Z >= 0
    with pytest.raises(ValueError, match="mode"):
        mk.relief(mk.arrow(12, P), P, "engrave")


def test_emboss_fuses_with_the_face_and_deboss_cuts_it():
    block = Pos(0, 0, 5) * Box(40, 40, 10)
    raised = block + Pos(0, 0, 10) * mk.relief(mk.lock(14, P), P)
    assert len(raised.solids()) == 1 and raised.volume > block.volume
    sunk = block - Pos(0, 0, 10) * mk.relief(mk.tag("R", 8, P), P, "deboss")
    assert len(sunk.solids()) == 1 and sunk.volume < block.volume


@pytest.mark.parametrize("make", [
    lambda: mk.arrow(12, P), lambda: mk.turn_arrow(12, P), lambda: mk.turn_arrow(12, P, ccw=False),
    lambda: mk.lock(12, P), lambda: mk.lock(12, P, open=True), lambda: mk.index(8, P), lambda: mk.tag("M4", 7, P),
])
def test_every_part_of_a_symbol_stands_up_and_is_one_piece(make):
    sketch = make()
    up = mk.relief(sketch, P)
    assert up.bounding_box().min.Z >= -0.02                        # nothing extruded down into the part
    assert up.volume == pytest.approx(sketch.area * (3 * P.layer_mm + mk.EPS), rel=1e-3)
    on_plate = Pos(0, 0, 1) * Box(30, 30, 2) + Pos(0, 0, 2) * up
    assert len(on_plate.solids()) == 1
