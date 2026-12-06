"""Stage 3: the bracket example and the new part command."""

import math
from pathlib import Path

import pytest

import cad
from cad import main
from cadlib.meshio import load_mesh

ROOT = Path(__file__).resolve().parent.parent
BRACKET = ROOT / "parts" / "example-bracket"


def _expected_bracket_volume(m, hole_d: float) -> float:
    """The bracket's volume worked out by hand: the L profile ± roundings, minus holes and chamfers."""
    t, r, ro, c = m.THICKNESS, m.INNER_FILLET, m.OUTER_FILLET, m.ENTRY_CHAMFER
    corner = lambda radius: radius**2 * (1 - math.pi / 4)  # noqa: E731  area of a rounding's "corner"
    profile = m.LEG_X * t + (m.LEG_Z - t) * t + corner(r) - corner(ro)
    r1, r2 = hole_d / 2, hole_d / 2 + c
    chamfer_extra = math.pi * c / 3 * (r1**2 + r1 * r2 + r2**2) - math.pi * r1**2 * c
    holes = 2 * (math.pi * r1**2 * t + chamfer_extra)
    return profile * m.WIDTH - holes


def test_bracket_builds_with_expected_volume(capsys, repo_copy):
    bracket = repo_copy("parts/example-bracket")
    # the volume by hand has the outer rounding; the overhang chamfer (tangent to it, ruling P25) adds the
    # sliver between the arc and its 45 deg face, +118 mm3, over this test's 0.2 %
    model = bracket / "model.py"
    model.write_bytes(model.read_bytes() + b'RULES_OFF = {"overhang_chamfer"}\n')
    assert main(["build", str(bracket)]) == 0
    out = capsys.readouterr().out
    # the bracket is a thin L: 174 of 200 layers under 200 mm2, so "Small layers" is the one right warning
    warns = [line for line in out.splitlines() if "[WARN]" in line]
    assert "FAIL" not in out and len(warns) == 1 and "Small layers" in warns[0]

    module = cad.load_model(bracket)
    from cadlib.config import load_profile

    hole_d = 4.3 + load_profile().hole_clearance_mm
    mesh = load_mesh(bracket / "out" / "example-bracket.stl")
    assert mesh.volume == pytest.approx(_expected_bracket_volume(module, hole_d), rel=0.002)
    assert tuple(round(v, 2) for v in mesh.extents) == (40.0, 25.0, 40.0)
    for ext in ("step", "stl", "3mf", "png"):
        assert (bracket / "out" / f"example-bracket.{ext}").exists()


def test_bracket_rejects_thin_wall(monkeypatch):
    module = cad.load_model(BRACKET)
    monkeypatch.setattr(module, "THICKNESS", 1.0)
    from cadlib.config import load_profile

    with pytest.raises(ValueError, match="minimum wall"):
        module.build(load_profile())


def test_new_part_from_template(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cad, "ROOT", tmp_path)
    assert main(["new", "part", "wall-hook"]) == 0
    folder = tmp_path / "parts" / "wall-hook"
    assert (folder / "model.py").read_text(encoding="utf-8").count('NAME = "wall-hook"') == 1
    assert "# wall-hook" in (folder / "README.md").read_text(encoding="utf-8")
    assert main(["build", str(folder)]) == 0

    assert main(["new", "part", "wall-hook"]) == 2       # already exists
    assert main(["new", "part", "Крюк"]) == 2            # an invalid name
    out = capsys.readouterr().out
    assert "already exists" in out and "lowercase Latin letters" in out


def test_make_part_does_not_hold_the_face_mesh(tmp_path, capsys):
    """The per-face mesh is let go right after export: checks and FEA run with one mesh in memory."""
    import argparse

    from build123d import Box, Pos

    from cadlib.config import load_profile

    files, mesh, _, _ = cad._make_part(argparse.Namespace(print_ready=False), load_profile(), tmp_path, "box",
                                       Pos(0, 0, 5) * Box(10, 10, 10), ("stl", "3mf"), 1, None)
    assert files.face_mesh is None
    assert len(mesh.faces) > 0


@pytest.mark.parametrize("print_down", [None, (1, 0, 0)])
def test_make_part_lets_the_role_map_go_before_the_checks(tmp_path, monkeypatch, capsys, print_down):
    """With a role map (--print-ready), the per-face mesh, its role-ordered copy and the role map are
    gone by the time the checks run: checks and FEA see one mesh, read back from the STL."""
    import argparse
    import weakref

    from build123d import Box, Pos

    import cadlib.checks
    import cadlib.export
    import cadlib.rolemap
    from cadlib.config import load_profile

    alive = []
    export_all, write_role_map, check_mesh = cadlib.export.export_all, cadlib.rolemap.write_role_map, cadlib.checks.check_mesh

    def exporting(*a, **k):
        files = export_all(*a, **k)
        alive.append(weakref.ref(files.face_mesh.mesh))
        return files

    def writing(path, fm, rm, *a, **k):
        alive.extend((weakref.ref(fm.mesh), weakref.ref(rm)))
        return write_role_map(path, fm, rm, *a, **k)

    def checking(*a, **k):
        assert len(alive) == 3 and all(ref() is None for ref in alive)
        return check_mesh(*a, **k)

    monkeypatch.setattr(cadlib.export, "export_all", exporting)
    monkeypatch.setattr(cadlib.rolemap, "write_role_map", writing)
    monkeypatch.setattr(cadlib.checks, "check_mesh", checking)
    files, mesh, _, report = cad._make_part(argparse.Namespace(print_ready=True), load_profile(), tmp_path, "box",
                                            Pos(0, 0, 5) * Box(10, 10, 10), ("stl", "3mf"), 1, print_down, marks=[])
    assert (tmp_path / "box.roles.json").is_file() and cad._roles_file(report) == "box.roles.json"
    assert mesh.extents == pytest.approx([10, 10, 10])
