"""Heights on whole layers (cadlib.layers)."""

import pytest

from cadlib import layers as ly
from cadlib.config import load_profile

P = load_profile()                 # 0.4 nozzle, 0.2 mm layers
COARSE = load_profile(nozzle=0.6)  # 0.3 mm layers


def test_snap_up_down_nearest():
    assert ly.snap(1.3, P) == pytest.approx(1.4)
    assert ly.snap(1.3, P, "down") == pytest.approx(1.2)
    assert ly.snap(1.25, P, "nearest") == pytest.approx(1.2)
    assert ly.snap(1.2, P) == pytest.approx(1.2)          # already on the grid: unchanged, no float creep
    assert ly.snap(1.2, P, "down") == pytest.approx(1.2)
    with pytest.raises(ValueError, match="how"):
        ly.snap(1.3, P, "round")


def test_count_and_on_layers_follow_the_nozzle():
    assert ly.count(1.2, P) == 6 and ly.count(1.2, COARSE) == 4
    assert ly.on_layers(1.2, P) and ly.on_layers(1.2, COARSE)
    assert ly.on_layers(1.0, P) and not ly.on_layers(1.0, COARSE)
    assert ly.on_layers(1.205, P) and not ly.on_layers(1.25, P)


def test_check_on_layers_names_every_height_off_the_grid():
    ly.check_on_layers(P, LID_T=1.2, FLOOR=0.8)
    with pytest.raises(ValueError) as e:
        ly.check_on_layers(P, LID_T=1.3, FLOOR=0.8, RIM=2.5)
    msg = str(e.value)
    assert "LID_T 1.3: take 1.2 or 1.4" in msg and "RIM 2.5: take 2.4 or 2.6" in msg and "FLOOR" not in msg


def test_at_least():
    ly.at_least(1.2, 6, P, "FLOOR")
    with pytest.raises(ValueError, match="FLOOR 1.1 mm is under 6 layers"):
        ly.at_least(1.1, 6, P, "FLOOR")


def test_magnet_pocket_depth_is_on_layers():
    from cadlib.magnets import magnet, pocket_depth

    for size in ("5x4", "6x2", "10x3"):
        assert ly.on_layers(pocket_depth(magnet(size), P), P)


def test_lock_reasons_are_collected_once_and_drained():
    from cadlib.magnets import magnet, pocket_depth

    ly.drain_locks()
    pocket_depth(magnet("6x2"), P)
    pocket_depth(magnet("5x4"), P)
    ly.check_on_layers(P, LID_T=1.2)
    reasons = ly.drain_locks()
    assert len(reasons) == 2 and "magnet" in reasons[0] and "LID_T" in reasons[1]
    assert ly.drain_locks() == []
    with pytest.raises(ValueError):
        ly.check_on_layers(P, LID_T=1.3)
    assert ly.drain_locks() == []                 # a failed check locks nothing
