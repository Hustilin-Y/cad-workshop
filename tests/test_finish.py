"""cadlib.finish: edge roundings and chamfers, falling back to half the size when OCCT refuses."""

import math

import pytest
from build123d import Axis, Box, Pos

from cadlib.finish import bevel, soften

W, D, H = 20.0, 20.0, 10.0


def block():
    return (Pos(0, 0, H / 2) * Box(W, D, H)).solids()[0]


def vertical_edges(body):
    return body.edges().filter_by(Axis.Z)


def corner(r):
    """The area a rounding of radius r takes off a right angle."""
    return r * r * (1 - math.pi / 4)


def test_soften_vertical_edges():
    body, done = soften(block(), vertical_edges(block()), 2.0)
    assert done == 4 and body.is_valid
    assert body.volume == pytest.approx(W * D * H - 4 * corner(2.0) * H, rel=1e-4)


def test_soften_falls_back_to_half_radius():
    # 12 + 12 > 20: neighbouring roundings don't fit at the full radius, 6 does
    body, done = soften(block(), vertical_edges(block()), 12.0)
    assert done == 4
    assert body.volume == pytest.approx(W * D * H - 4 * corner(6.0) * H, rel=1e-4)


def test_bevel_bottom_edges():
    b = block()
    bottom = b.edges().group_by(Axis.Z)[0]
    body, done = bevel(b, bottom, 0.6)
    assert done == 4 and body.is_valid
    removed = W * D * H - body.volume
    # a 0.6 × 0.6 chamfer round the bottom: ≈ perimeter × s²/2 (a little less at the corners)
    assert removed == pytest.approx(2 * (W + D) * 0.6 * 0.6 / 2, rel=0.03)


def test_impossible_rounding_leaves_the_part_alone():
    b = block()
    body, done = soften(b, vertical_edges(b), 40.0)   # both 40 and 20 are over half the side
    assert done == 0 and body.volume == pytest.approx(W * D * H)


def test_a_result_that_lost_volume_is_refused():
    """OCCT can return a 'valid' single solid that lost a whole lobe; _apply must keep the body then."""
    from cadlib.finish import _apply

    body = Box(20, 20, 20).solids()[0]
    shrunk = Box(10, 10, 10)

    def broken(edges, size):
        return shrunk

    result, done = _apply(broken, body, list(body.edges())[:1], 1.0)
    assert done == 0
    assert result.volume == pytest.approx(body.volume)


def test_soften_notes_dropped_edges():
    from cadlib.style import log

    log.drain()
    body, done = soften(block(), vertical_edges(block()), 50.0)  # far too big for a 20 mm block
    assert body.is_valid and len(body.solids()) == 1
    notes = log.drain()
    assert notes and notes[0].tool == "finish" and "skipped" in notes[0].message


def test_the_note_says_where_the_skipped_edges_are():
    from cadlib.style import log

    log.drain()
    soften(block(), vertical_edges(block()), 50.0)
    (n,) = log.drain()
    assert "4 skipped (at (" in n.message and "10.0" in n.message


def test_strict_raises_instead_of_halving_or_skipping():
    with pytest.raises(ValueError, match="strict=True"):
        soften(block(), vertical_edges(block()), 12.0, strict=True)     # would halve
    with pytest.raises(ValueError, match="skipped"):
        soften(block(), vertical_edges(block()), 50.0, strict=True)     # would skip
    body, done = soften(block(), vertical_edges(block()), 2.0, strict=True)
    assert done == 4
