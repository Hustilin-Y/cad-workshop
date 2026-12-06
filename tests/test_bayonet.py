"""Bayonet lugs and slots (cadlib.bayonet)."""

import pytest
from build123d import Cylinder, Pos, Rot

from cadlib import bayonet as by
from cadlib.config import load_profile

P = load_profile()


def _socket(b):
    """A socket ring, mouth at z = 0, the slots cut."""
    body = Pos(0, 0, -7) * Cylinder(b.d / 2 + b.lug_h + 4, 14)
    return body - by.slots(b)


def _plug_lugs(b, z, turn):
    return Rot(0, 0, turn) * Pos(0, 0, z) * by.lugs(b)


@pytest.mark.parametrize("keyed", [False, True])
def test_lugs_go_down_the_entries_and_lock_after_the_turn(keyed):
    b = by.Bayonet(d=40, p=P, keyed=keyed)
    sock = _socket(b)
    floor = -b.entry_depth + b.gap
    assert (sock & _plug_lugs(b, -2.0, 0)).volume == pytest.approx(0, abs=1e-3)          # in the entries
    assert (sock & _plug_lugs(b, floor, -b.turn)).volume == pytest.approx(0, abs=1e-3)   # turned clockwise, locked
    assert (sock & _plug_lugs(b, floor, -b.turn - 5)).volume > 0.1                       # the end stop
    assert (sock & _plug_lugs(b, floor + b.lug_t, -b.turn)).volume > 0.1                 # can't pull out when locked


def test_keyed_goes_in_one_way_only():
    b = by.Bayonet(d=40, p=P, keyed=True)
    sock = _socket(b)
    assert (sock & _plug_lugs(b, -2.0, 120)).volume > 0.1
    plain = by.Bayonet(d=40, p=P)
    assert (_socket(plain) & _plug_lugs(plain, -2.0, 120)).volume == pytest.approx(0, abs=1e-3)


def test_detent_bump_sits_just_before_the_locked_place():
    b = by.Bayonet(d=40, p=P)
    no_bump = by.Bayonet(d=40, p=P, detent=0)
    assert by.slots(no_bump).volume > by.slots(b).volume


def test_check_refuses_what_does_not_fit():
    with pytest.raises(ValueError, match="fewer or narrower"):
        by.check(by.Bayonet(d=20, p=P, lugs=6, turn=40))
    with pytest.raises(ValueError, match="too small"):
        by.check(by.Bayonet(d=40, p=P, lug_h=0.4))
    with pytest.raises(ValueError, match="entry_depth"):
        by.check(by.Bayonet(d=40, p=P, entry_depth=3))
    with pytest.raises(ValueError, match="at least two"):
        by.check(by.Bayonet(d=40, p=P, lugs=1))
