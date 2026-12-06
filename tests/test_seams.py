"""The seam channel: a vertical groove whose faces the classifier tags `seam` wherever the model puts it."""

import pytest
from build123d import Align, Axis, Box, Part, Pos, Rot

from cadlib import roles, seams
from cadlib.config import load_profile
from cadlib.facemesh import tessellate


@pytest.fixture
def profile():
    return load_profile()


def classify(part) -> roles.RoleMap:
    return roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))


def test_seam_channel_faces_are_seam(profile):
    tool = seams.seam_channel(20, profile)
    part = Box(30, 30, 20, align=(Align.CENTER, Align.MIN, Align.MIN)) - tool.at(Pos(0, 0, 0))
    rm = roles.classify(part, tessellate(part), roles.drain(), down=(0, 0, -1))
    w = 3 * profile.nozzle_mm
    assert rm.areas()["seam"] == pytest.approx(3 * w * 20, rel=0.02)


def test_too_narrow_channel_is_refused(profile):
    with pytest.raises(ValueError):
        seams.seam_channel(20, profile, width=profile.nozzle_mm)


def test_too_shallow_channel_is_refused(profile):
    with pytest.raises(ValueError, match="depth"):
        seams.seam_channel(20, profile, depth=1.5 * profile.nozzle_mm)


def test_turned_channel_on_another_wall_is_seam(profile):
    w, d = 4 * profile.nozzle_mm, 2 * profile.nozzle_mm
    tool = seams.seam_channel(20, profile, width=w, depth=d)
    part = Box(30, 30, 20, align=(Align.CENTER, Align.CENTER, Align.MIN)) - tool.at(Pos(15, 5, 0) * Rot(0, 0, 90))
    rm = classify(part)
    assert rm.areas()["seam"] == pytest.approx((2 * d + w) * 20, rel=0.02)
    seam_faces = [f for f in rm.faces if f.role == "seam"]
    assert len(seam_faces) == 3
    assert {f.reason for f in seam_faces} == {"helper:seams.seam_channel"}
    assert not any("no face" in n for n in rm.notes)


def test_placed_tool_is_a_plain_part(profile):
    placed = seams.seam_channel(20, profile).at(Pos(1, 2, 3))
    assert type(placed) is Part
    assert placed.bounding_box().min.Z == pytest.approx(3)


def test_tool_moved_without_at_is_noted(profile):
    tool = seams.seam_channel(20, profile)
    wall = Pos(0, 10, 0) * Box(30, 30, 20, align=(Align.CENTER, Align.MIN, Align.MIN))
    part = wall - Pos(0, 10, 0) * tool                # moved, but the mark stays at the origin
    rm = classify(part)
    assert "seam" not in rm.areas()
    assert any("seam" in n and "no face" in n and ".at(" in n for n in rm.notes)


def test_override_beats_the_seam_mark(profile):
    tool = seams.seam_channel(20, profile)
    part = Box(30, 30, 20, align=(Align.CENTER, Align.MIN, Align.MIN)) - tool.at(Pos(0, 0, 0))
    back = part.faces().filter_by(Axis.Y).sort_by(Axis.Y)[-2]   # the groove's back wall, before the far side
    roles.mark(back, "cosmetic")
    rm = classify(part)
    w = 3 * profile.nozzle_mm
    assert rm.areas()["seam"] == pytest.approx(2 * w * 20, rel=0.02)
    assert sum(f.area_mm2 for f in rm.faces if f.reason == "override") == pytest.approx(w * 20, rel=0.02)
