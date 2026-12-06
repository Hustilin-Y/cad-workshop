"""Role-aware orientation: cosmetic faces off the bed, a seam zone up the height, layers along the load.

Role terms count only what the model asked for (a `cosmetic` override, a `seam` face): a part without
such marks scores exactly as without roles.
"""

from pathlib import Path

import pytest
import trimesh
from build123d import Align, Axis, Box, Cylinder, Pos, Rot

from cad import main
from cadlib import roles, seams
from cadlib.config import load_profile
from cadlib.facemesh import drop_degenerate, tessellate
from cadlib.orient import (
    PENALTY_COSMETIC_BED,
    PENALTY_LOAD,
    evaluate,
    load_direction,
    rank_orientations,
)


@pytest.fixture
def profile():
    return load_profile()


def part_roles(part):
    """(mesh to rank, roles) for a B-rep part, the marks drained as `orient` drains them."""
    fm = drop_degenerate(tessellate(part))
    return fm.mesh, (fm, roles.drain(), part)


def by_label(ranked):
    return {o.label: o for o in ranked}


def test_score_unchanged_without_roles(profile):
    # helper marks, a mating and a hidden override: none of them is a cosmetic override or a seam
    hole = roles.mark_tool(Cylinder(3, 30), "mating", "slide", source="test.hole")
    part = Box(40, 20, 10, align=(Align.CENTER, Align.CENTER, Align.MIN)) - Pos(0, 0, 5) * Rot(90, 0, 0) * hole
    roles.mark(part.faces().sort_by(Axis.Z)[0], "hidden")
    roles.mark(part.faces().sort_by(Axis.Z)[-1], "mating", "free")
    mesh, with_roles = part_roles(part)

    plain = rank_orientations(mesh, profile)
    scored = rank_orientations(mesh, profile, roles=with_roles)
    assert [(o.label, o.score) for o in scored] == [(o.label, o.score) for o in plain]
    assert all(o.cosmetic_on_bed == 0 and o.seam_reach == 1 and o.load_across_layers == 0 for o in scored)

    one = evaluate(mesh, (0, -1, 0), profile)
    assert evaluate(mesh, (0, -1, 0), profile, roles=with_roles).score == one.score


def test_auto_cosmetic_faces_are_neutral(profile):
    part = Box(60, 40, 4, align=(Align.CENTER, Align.CENTER, Align.MIN))
    mesh, with_roles = part_roles(part)
    assert with_roles[1] == []
    assert [o.score for o in rank_orientations(mesh, profile, roles=with_roles)] == \
        [o.score for o in rank_orientations(mesh, profile)]


def test_cosmetic_face_kept_off_the_bed(profile):
    part = Box(60, 40, 4, align=(Align.CENTER, Align.CENTER, Align.MIN))
    roles.mark(part.faces().sort_by(Axis.Z)[-1], "cosmetic")
    roles.mark(part.faces().sort_by(Axis.Z)[0], "hidden")
    mesh, with_roles = part_roles(part)

    ranked = rank_orientations(mesh, profile, roles=with_roles)
    assert ranked[0].label == "-Z"
    assert ranked[0].cosmetic_on_bed == 0
    flipped = by_label(ranked)["+Z"]
    assert flipped.cosmetic_on_bed == pytest.approx(1)
    assert flipped.score - ranked[0].score == pytest.approx(PENALTY_COSMETIC_BED, abs=1e-6)
    assert "cosmetic" in " ".join(flipped.notes)


def seam_plate(profile):
    """A plate 60 × 10 × 30 with a seam channel up its -Y face, along Z."""
    tool = seams.seam_channel(30, profile)
    return Box(60, 10, 30, align=(Align.CENTER, Align.MIN, Align.MIN)) - tool.at(Pos(0, 0, 0))


def test_seam_zone_reachable(profile):
    mesh, with_roles = part_roles(seam_plate(profile))
    assert any(m.role == "seam" for m in with_roles[1])

    plain = rank_orientations(mesh, profile)
    assert plain[0].label in ("+Y", "-Y")   # lying flat is lowest without roles

    ranked = rank_orientations(mesh, profile, roles=with_roles)
    vertical = [o for o in ranked if o.label in ("+Z", "-Z")]
    flat = [o for o in ranked if o.label not in ("+Z", "-Z")]
    assert max(o.score for o in vertical) < min(o.score for o in flat)
    assert all(o.seam_reach == pytest.approx(1) for o in vertical)
    assert all(o.seam_reach < 0.2 for o in flat)


def test_load_dir_prefers_layers_along_the_load(profile):
    block = trimesh.creation.box((30, 30, 20))
    assert rank_orientations(block, profile)[0].label in ("+Z", "-Z")

    ranked = rank_orientations(block, profile, load_dir=(0, 0, 5))
    assert ranked[0].label not in ("+Z", "-Z")
    assert ranked[0].load_across_layers == pytest.approx(0)
    across = by_label(ranked)["-Z"]
    assert across.load_across_layers == pytest.approx(1)
    assert across.score - by_label(rank_orientations(block, profile))["-Z"].score == pytest.approx(PENALTY_LOAD)


@pytest.mark.parametrize("value", [(0, 0, 0), (1, 0), "+z", (1, "a", 0), (float("nan"), 0, 1)])
def test_load_direction_refuses_a_bad_vector(value):
    with pytest.raises(ValueError, match="LOAD_DIR"):
        load_direction(value)


def test_load_direction_accepts_a_vector():
    assert load_direction(None) is None
    assert load_direction([0, 2, 0]) == (0.0, 1.0, 0.0)


SEAM_MODEL = (
    "from build123d import Align, Box, Pos\n"
    "from cadlib import seams\n"
    'NAME = "seam-plate"\n'
    "def build(p):\n"
    "    tool = seams.seam_channel(30, p)\n"
    "    return Box(60, 10, 30, align=(Align.CENTER, Align.MIN, Align.MIN)) - tool.at(Pos(0, 0, 0))\n"
)


def write_model(folder: Path, text: str) -> Path:
    folder.mkdir(parents=True)
    (folder / "model.py").write_text(text, encoding="utf-8")
    return folder


def test_orient_command_uses_the_seam_marks(tmp_path, capsys):
    folder = write_model(tmp_path / "seam-plate", SEAM_MODEL)
    roles.mark(Box(1, 1, 1), "cosmetic")   # a leftover mark the command must clear before the model runs
    assert main(["orient", str(folder), "--no-png"]) == 0
    out = capsys.readouterr().out
    assert 'Best: PRINT_DOWN = "+z"' in out or 'Best: PRINT_DOWN = "-z"' in out
    assert roles.drain() == []   # the command drained the model's marks


def test_orient_command_takes_load_dir(tmp_path, capsys):
    folder = write_model(tmp_path / "block", "from build123d import Box\nLOAD_DIR = (0, 0, 1)\n"
                         "def build(p):\n    return Box(30, 30, 20)\n")
    assert main(["orient", str(folder), "--no-png"]) == 0
    out = capsys.readouterr().out
    assert 'Best: PRINT_DOWN = "+z"' not in out and 'Best: PRINT_DOWN = "-z"' not in out
    assert "LOAD_DIR" in out


def test_orient_command_refuses_a_zero_load_dir(tmp_path, capsys):
    folder = write_model(tmp_path / "block", "from build123d import Box\nLOAD_DIR = (0, 0, 0)\n"
                         "def build(p):\n    return Box(30, 30, 20)\n")
    assert main(["orient", str(folder), "--no-png"]) == 2
    assert "LOAD_DIR" in capsys.readouterr().out


MESH_MODEL = (
    "import trimesh\n"
    "from build123d import Align, Axis, Box\n"
    "from cadlib import roles\n"
    "def build(p):\n"
    "    plate = trimesh.creation.box((60, 40, 4))\n"
    "    plate.apply_translation((0, 0, 2))\n"
    "    top = Box(60, 40, 4, align=(Align.CENTER, Align.CENTER, Align.MIN)).faces().sort_by(Axis.Z)[-1]\n"
    "    roles.mark(top, 'cosmetic')\n"
    "    return plate\n"
)


def test_orient_command_reads_marks_on_a_mesh_part(tmp_path, capsys):
    folder = write_model(tmp_path / "plate", MESH_MODEL)
    assert main(["orient", str(folder), "--no-png"]) == 0
    assert 'Best: PRINT_DOWN = "-z"' in capsys.readouterr().out
