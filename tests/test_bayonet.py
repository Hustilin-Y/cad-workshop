"""Bayonet lugs and slots (cadlib.bayonet)."""

import math

import pytest
from build123d import Cone, Cylinder, Pos, Rot, Vector

from cadlib import bayonet as by
from cadlib.config import load_profile

P = load_profile()


def _socket(b):
    """A socket ring, mouth at z = 0, the slots cut."""
    body = Pos(0, 0, -7) * Cylinder(b.d / 2 + b.lug_h + 4, 14)
    return body - by.slots(b)


def _plug_lugs(b, z, turn):
    return Rot(0, 0, turn) * Pos(0, 0, z) * by.lugs(b)


def _geometry(b):
    r, g = b.d / 2, b.gap
    floor = -b.entry_depth
    ramp = math.degrees((2 * g - b.lock_gap) / math.tan(math.radians(by.RAMP_DEG)) / r)
    return dict(r_in=r + g, r_out=r + b.lug_h + g, floor=floor, free=floor + b.lug_t + g,
                locked=floor + b.lug_t + b.lock_gap - g, half=by._deg(b.width + 2 * g, r) / 2, ramp=ramp)


@pytest.mark.parametrize("keyed", [False, True])
def test_lugs_go_down_the_entries_and_turn_to_the_stop(keyed):
    b = by.Bayonet(d=40, p=P, keyed=keyed, lock_gap=0)
    sock = _socket(b)
    floor = -b.entry_depth                                                              # the plug rests on the floor
    assert (sock & _plug_lugs(b, -2.0, 0)).volume == pytest.approx(0, abs=1e-3)          # in the entries
    above = sock & Pos(0, 0, floor + 1 + 10) * Cylinder(b.d, 20)
    assert (above & _plug_lugs(b, floor - 0.01, -b.turn)).volume == pytest.approx(0, abs=1e-3)  # turned, locked
    assert (sock & _plug_lugs(b, floor, -b.turn - 5)).volume > 0.1                       # the end stop
    assert (sock & _plug_lugs(b, floor + b.lug_t, -b.turn)).volume > 0.1                 # can't pull out when locked


def test_keyed_goes_in_one_way_only():
    b = by.Bayonet(d=40, p=P, keyed=True)
    sock = _socket(b)
    assert (sock & _plug_lugs(b, -2.0, 120)).volume > 0.1
    plain = by.Bayonet(d=40, p=P)
    assert (_socket(plain) & _plug_lugs(plain, -2.0, 120)).volume == pytest.approx(0, abs=1e-3)


def test_the_locked_lug_is_wedged_with_an_interference_and_free_before_the_ramp():
    # test plate 2026-12-05: a channel a gap taller than the lug wobbled and unscrewed itself
    b = by.Bayonet(d=40, p=P, lock_gap=-0.2)                      # an interference, to see the wedge
    sock = _socket(b)
    gm = _geometry(b)
    floor = gm["floor"]
    before = -1.0                                                  # turned a little: the ramp has only just begun
    assert (sock & _plug_lugs(b, floor + 0.01, before)).volume == pytest.approx(0, abs=1e-3)
    assert (sock & _plug_lugs(b, floor + b.gap, before)).volume == pytest.approx(0, abs=1e-3)   # room above it
    locked = (sock & _plug_lugs(b, floor + 0.01, -b.turn)).volume
    assert locked > 0.05                                           # pressed between the floor and the ceiling
    above = sock & Pos(0, 0, floor + 1 + 10) * Cylinder(b.d, 20)   # the ceiling, not the floor
    assert (above & _plug_lugs(b, floor - 0.2 - 0.01, -b.turn)).volume == pytest.approx(0, abs=1e-3)   # by the interference
    assert (above & _plug_lugs(b, floor - 0.2 + 0.03, -b.turn)).volume > 0.1                        # and no less
    assert by.RAMP_DEG < math.degrees(math.atan(0.32))             # under PLA's friction angle: self-locking


def test_a_ramp_with_no_room_is_refused():
    with pytest.raises(ValueError, match="larger lock_gap"):
        by.check(by.Bayonet(d=30, p=P, turn=12, lugs=3))


def test_check_refuses_what_does_not_fit():
    with pytest.raises(ValueError, match="fewer or narrower"):
        by.check(by.Bayonet(d=20, p=P, lugs=6, turn=40))
    with pytest.raises(ValueError, match="too small"):
        by.check(by.Bayonet(d=40, p=P, lug_h=0.4))
    with pytest.raises(ValueError, match="entry_depth"):
        by.check(by.Bayonet(d=40, p=P, entry_depth=4.5))
    with pytest.raises(ValueError, match="at least two"):
        by.check(by.Bayonet(d=40, p=P, lugs=1))


def test_channel_roof_grows_inward_from_the_outer_wall():
    # printed mouth up, each layer of the channel's roof must rest on the one below: the roof is lowest
    # at the outer wall and rises at 45° towards the bore (2026-12-05: the other way round it drooped)
    b = by.Bayonet(d=30, p=P)
    cut = by.slots(b)
    gm = _geometry(b)
    ch = gm["locked"]
    a = math.radians(-b.turn - gm["half"] + 2)                     # in the locked part, by the end stop

    def void(rad, z):
        return cut.is_inside(Vector(rad * math.cos(a), rad * math.sin(a), z))

    r_in, r_out = gm["r_in"], gm["r_out"]
    assert not void(r_out - 0.1, ch + 0.2)                         # just above the channel at the outer wall: plastic
    assert void(r_in + 0.1, ch + 0.2)                              # near the bore the roof is still higher
    for dz in (0.3, 0.6, 0.9, 1.2):                                # the roof at radius r sits at ch + (r_out - r)
        rad = r_out - dz
        assert void(rad, ch + dz - 0.05) and not void(rad, ch + dz + 0.05), dz


@pytest.mark.parametrize("kw", [{}, {"entry_depth": 7}, {"keyed": True}, {"d": 50, "lugs": 4, "turn": 20}])
def test_channel_roof_survives_the_union(kw):
    # the roof's top can reach into the mouth's chamfer cone: fused in the wrong order, OCC dropped it
    b = by.Bayonet(p=P, **({"d": 30} | kw))
    gm = _geometry(b)
    r_in, r_out, ch = gm["r_in"], gm["r_out"], gm["locked"]
    rise = r_out - r_in
    lo = -gm["half"] - b.turn
    roof = by._sector(r_in + 0.05, r_out, lo, lo + b.turn - gm["ramp"], ch + 0.02, ch + rise)
    roof &= Pos(0, 0, ch - 0.01) * Cone(r_out, r_in - 0.01, rise + 0.01, align=None)
    assert (by.slots(b) & roof).volume == pytest.approx(roof.volume, rel=0.01)


def test_the_default_lock_gap_comes_from_printer_toml_and_is_left_at_the_end():
    # v3 jammed 6° in, v4 2026-12-06: .20 closed tight with no play; the print closes the model's gap
    b = by.Bayonet(d=40, p=P)
    assert b.lock_gap == pytest.approx(P.bayonet_lock_gap_mm) == pytest.approx(0.2)
    above = _socket(b) & Pos(0, 0, -b.entry_depth + 1 + 10) * Cylinder(b.d, 20)
    floor = -b.entry_depth
    assert (above & _plug_lugs(b, floor + b.lock_gap - 0.01, -b.turn)).volume == pytest.approx(0, abs=1e-3)
    assert (above & _plug_lugs(b, floor + b.lock_gap + 0.03, -b.turn)).volume > 0.1
    with pytest.raises(ValueError, match="no ramp"):
        by.check(by.Bayonet(d=40, p=P, lock_gap=2 * P.print_in_place_gap_mm))
