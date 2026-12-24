"""Stage 4: remixes: mesh operations, new remix, check 7, protecting source/, the STEP path."""

import hashlib
import math
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
import trimesh
from build123d import Box, Cylinder, Pos, export_step

import cad
from cad import main
from cadlib import mesh as m
from cadlib.config import load_profile
from cadlib.meshio import load_mesh

ROOT = Path(__file__).resolve().parent.parent


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- the repository's example ------------------------------------------------


def test_example_remix_volume_and_source_untouched(capsys, repo_copy):
    example = repo_copy("remix/example-stub")
    source = example / "source" / "stub-block.stl"
    before = _sha(source)
    assert main(["build", str(example)]) == 0
    out = capsys.readouterr().out
    assert "[OK  ] 7. Expected change" in out
    assert "[OK  ] Original" in out
    assert "FAIL" not in out and "WARN" not in out
    assert _sha(source) == before == cad._recorded_hash(example / "SOURCE.md")

    module = cad.load_model(example)
    delta = load_mesh(example / "out" / "example-stub.stl").volume - load_mesh(source).volume
    assert delta == pytest.approx(module.EXPECTED_VOLUME_DELTA, rel=0.01)


@pytest.mark.skipif(not (ROOT / ".git").exists() or shutil.which("git") is None, reason="needs a git clone of the project")
def test_example_source_is_tracked_but_foreign_sources_are_not():
    def ignored(rel: str) -> bool:
        return subprocess.run(["git", "check-ignore", "-q", rel], cwd=ROOT).returncode == 0

    assert not ignored("remix/example-stub/source/stub-block.stl")
    assert ignored("remix/some-download/source/model.stl")
    assert ignored("remix/example-stub/out/example-stub.stl")


# --- the full cycle in a clean folder -----------------------------------------


@pytest.fixture
def workshop(tmp_path, monkeypatch):
    """An empty "workshop": new part/remix write into tmp_path, the templates come from the project."""
    monkeypatch.setattr(cad, "ROOT", tmp_path)
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    return tmp_path, downloads


def test_new_remix_stl_flow(workshop, capsys):
    root, downloads = workshop
    original = downloads / "holder.stl"
    m.to_mesh(Pos(0, 0, 10) * Box(50, 30, 20)).export(original)

    assert main(["new", "remix", "holder-fix", str(original)]) == 0
    out = capsys.readouterr().out
    assert "50.00 × 30.00 × 20.00 mm" in out                       # inspect runs right away
    folder = root / "remix" / "holder-fix"
    copy = folder / "source" / "holder.stl"
    if getattr(os, "geteuid", lambda: 1)() != 0:                   # root can write anywhere
        assert not os.access(copy, os.W_OK)                        # the original is read-only
    assert cad._recorded_hash(folder / "SOURCE.md") == _sha(original)

    # The untouched template builds but warns that nothing was edited.
    assert main(["build", str(folder)]) == 0
    assert "[WARN] 7. Edit" in capsys.readouterr().out

    # The edit: a Ø10 through hole.
    text = (folder / "remix.py").read_text(encoding="utf-8")
    text = text.replace(
        "    return body\n",
        "    return m.subtract(body, Pos(0, 0, 10) * Cylinder(5, 22))\n",
    ).replace("EXPECTED_VOLUME_DELTA = None", "EXPECTED_VOLUME_DELTA = -3.14159265 * 25 * 20")
    (folder / "remix.py").write_text(text, encoding="utf-8")
    assert main(["build", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "[OK  ] 7. Expected change" in out
    assert _sha(copy) == _sha(original)


def test_build_fails_when_source_changed(workshop, capsys):
    root, downloads = workshop
    original = downloads / "part.stl"
    m.to_mesh(Pos(0, 0, 5) * Box(20, 20, 10)).export(original)
    main(["new", "remix", "tampered", str(original)])
    folder = root / "remix" / "tampered"
    source_md = folder / "SOURCE.md"
    source_md.write_text(source_md.read_text(encoding="utf-8").replace(_sha(original), "0" * 64), encoding="utf-8")
    capsys.readouterr()
    assert main(["build", str(folder)]) == 1
    assert "[FAIL] Original" in capsys.readouterr().out


def test_new_remix_step_flow(workshop, capsys):
    """The STEP path: the edit is exact (B-rep), and a STEP comes out too."""
    root, downloads = workshop
    original = downloads / "plate.step"
    export_step(Pos(0, 0, 3) * Box(40, 40, 6), original)

    assert main(["new", "remix", "plate-holes", str(original)]) == 0
    folder = root / "remix" / "plate-holes"
    text = (folder / "remix.py").read_text(encoding="utf-8")
    assert "import_step" in text
    text = text.replace(
        "    return body\n",
        "    body -= Pos(10, 10, 6) * f.clearance_hole('M3', 6, p)\n    return body\n",
    ) + "RULES_OFF = {'bed_chamfer', 'teardrop'}\n"   # the edit alone: no bed chamfer on the plate
    (folder / "remix.py").write_text(text, encoding="utf-8")
    capsys.readouterr()
    assert main(["build", str(folder)]) == 0
    assert "FAIL" not in capsys.readouterr().out

    from build123d import import_step

    result = import_step(folder / "out" / "plate-holes.step")
    hole_d = 3.2 + load_profile().hole_clearance_mm
    assert result.volume == pytest.approx(40 * 40 * 6 - math.pi * hole_d**2 / 4 * 6, rel=1e-6)


def test_step_remix_no_edit_warning_under_the_rules(workshop, capsys):
    """The bed chamfer changes every B-rep remix's volume: check 7 still asks whether the model's own
    edit changed anything, the rules' volume left out."""
    root, downloads = workshop
    original = downloads / "plate.step"
    export_step(Pos(0, 0, 3) * Box(40, 40, 6), original)
    assert main(["new", "remix", "plate-same", str(original)]) == 0
    folder = root / "remix" / "plate-same"
    capsys.readouterr()

    assert main(["build", str(folder)]) == 0                       # the untouched template, rules on
    out = capsys.readouterr().out
    assert "[INFO] Rules: bed chamfer 0.4 mm on 4 edges" in out
    assert "[WARN] 7. Edit" in out

    text = (folder / "remix.py").read_text(encoding="utf-8").replace(
        "    return body\n", "    body -= Pos(10, 10, 6) * f.clearance_hole('M3', 6, p)\n    return body\n")
    (folder / "remix.py").write_text(text, encoding="utf-8")
    assert main(["build", str(folder)]) == 0                       # a real edit
    out = capsys.readouterr().out
    assert "[INFO] Rules: bed chamfer" in out and "7. Edit" not in out


def test_new_remix_rejects_bad_input(workshop, capsys):
    root, downloads = workshop
    (downloads / "model.blend").write_text("x")
    assert main(["new", "remix", "a", str(downloads / "missing.stl")]) == 2
    assert main(["new", "remix", "b", str(downloads / "model.blend")]) == 2
    out = capsys.readouterr().out
    assert "no such file" in out and "isn't supported" in out


def _rendered_source(tmp_path: Path, template: str, file_name: str) -> tuple[str, str]:
    """Render a remix template for an original named `file_name`: (SOURCE, the docstring)."""
    import ast

    dst = tmp_path / "remix.py"
    cad._render_template(cad.TEMPLATES / template, dst, "fix", cad._remix_replacements(file_name, "0" * 64))
    tree = ast.parse(dst.read_text(encoding="utf-8"))   # valid Python whatever the name
    (source,) = [ast.literal_eval(n.value) for n in tree.body
                 if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "SOURCE"]
    assert not [n for n in tree.body if isinstance(n, ast.Expr)][1:]   # nothing but the docstring runs
    return source, ast.get_docstring(tree)


@pytest.mark.parametrize("template", ["remix_mesh.py", "remix_step.py"])
@pytest.mark.parametrize("file_name", [
    'a"b.stl', "it's.stl", 'x"""; import os; """.stl', "back\\slash\\N.stl", 'end\\".stl',
    "Тримач для ключів v2.stl", "two  spaces .3mf",
])
def test_remix_template_takes_any_file_name_as_data(tmp_path, template, file_name):
    source, doc = _rendered_source(tmp_path, template, file_name)
    assert source == f"source/{file_name}"
    assert file_name in doc


@pytest.mark.parametrize("file_name", ["line\nbreak.stl", "nul\x00.stl", "tab\t.stl", "esc\x1b.stl"])
def test_remix_refuses_file_names_with_control_characters(file_name):
    with pytest.raises(cad.UserError, match="control character"):
        cad._remix_replacements(file_name, "0" * 64)


def test_new_remix_keeps_a_cyrillic_name_with_quotes(workshop, capsys):
    root, downloads = workshop
    original = downloads / "Тримач 'v2' копія.stl"
    m.to_mesh(Pos(0, 0, 10) * Box(20, 20, 20)).export(original)
    assert main(["new", "remix", "holder-ua", str(original)]) == 0
    folder = root / "remix" / "holder-ua"
    assert main(["build", str(folder)]) == 0
    assert "unchanged (SHA-256 matches SOURCE.md)" in capsys.readouterr().out


# --- mesh operations ----------------------------------------------------------


@pytest.fixture
def block():
    return m.to_mesh(Pos(0, 0, 10) * Box(40, 20, 20))


def test_scale_keeps_corner_on_bed(block):
    out = m.scale(block, (2, 1, 0.5))
    assert np.allclose(out.extents, (80, 20, 10))
    assert np.allclose(out.bounds[0], block.bounds[0])
    assert np.allclose(m.scale_to(block, (None, None, 50)).extents, (40, 20, 50))
    with pytest.raises(ValueError):
        m.scale(block, 0)


def test_cut_and_split(block):
    lower = m.cut(block, normal=(0, 0, -1), origin=(0, 0, 5))
    assert lower.is_watertight
    assert lower.volume == pytest.approx(40 * 20 * 5, rel=1e-5)
    left, right = m.split_by_plane(block, normal=(-1, 0, 0), origin=(0, 0, 0))
    assert left.volume + right.volume == pytest.approx(block.volume, rel=1e-5)
    assert left.bounds[1][0] == pytest.approx(0, abs=1e-4)


def test_add_and_subtract_with_build123d_tools(block):
    boss = Pos(0, 0, 22.5) * Cylinder(5, 10)             # Z 17.5…27.5: 2.5 mm inside the block, 7.5 outside
    added = m.add(block, boss)
    assert added.volume == pytest.approx(block.volume + math.pi * 25 * 7.5, rel=1e-3)
    assert m.subtract(added, boss).volume < block.volume


def test_repair_broken_download(block):
    broken = block.copy()
    broken.faces[:5] = broken.faces[:5, ::-1]             # some triangles turned inside out
    broken = trimesh.Trimesh(
        vertices=broken.vertices,
        faces=np.vstack([broken.faces, broken.faces[:3]]),   # duplicate triangles
        process=False,
    )
    result = m.repair(broken)
    assert result.changed and result.mesh.is_watertight
    assert result.mesh.volume == pytest.approx(block.volume, rel=1e-6)

    inverted = block.copy()
    inverted.invert()
    fixed = m.repair(inverted)
    assert fixed.mesh.volume > 0 and any("inside out" in n for n in fixed.notes)


def _with_t_junctions(mesh: trimesh.Trimesh, cuts: int) -> trimesh.Trimesh:
    """Split one side of an edge `cuts` times and close the gap with zero-area triangles,
    the way some exporters write a flat face: the mesh stays closed only with them."""
    faces = [list(f) for f in mesh.faces]
    vertices = [np.asarray(v, dtype=float) for v in mesh.vertices]
    a, b = faces[0][0], faces[0][1]                       # face 0 keeps its long edge a→b
    other = next(i for i, f in enumerate(faces) if i and a in f and b in f)
    x = next(v for v in faces[other] if v not in (a, b))  # the far side is b→a→x
    del faces[other]
    last = b
    for k in range(cuts, 0, -1):                          # new vertices from b toward a
        vertices.append(vertices[a] + (vertices[b] - vertices[a]) * k / (cuts + 1))
        mid = len(vertices) - 1
        faces.append([last, mid, x])                      # the far side, now in pieces
        faces.append([a, mid, last])                      # the zero-area filler
        last = mid
    faces.append([last, a, x])
    return trimesh.Trimesh(vertices=np.array(vertices), faces=np.array(faces), process=False)


@pytest.mark.parametrize("cuts", [1, 2, 3])
def test_repair_keeps_a_mesh_closed_by_zero_area_triangles(block, cuts):
    source = _with_t_junctions(block, cuts)
    assert source.is_watertight and (~source.nondegenerate_faces()).sum() == cuts

    result = m.repair(source)

    assert result.mesh.is_watertight and result.mesh.is_winding_consistent
    assert result.mesh.nondegenerate_faces().all()
    assert result.mesh.volume == pytest.approx(block.volume, rel=1e-9)
    assert len(result.mesh.faces) == len(source.faces)    # each filler and its neighbour became two real triangles
    assert any("zero-area" in n for n in result.notes)
    assert not any("open" in n for n in result.notes)
    m.subtract(result.mesh, Pos(0, 0, 10) * Cylinder(2, 30))   # fit for booleans


def test_repair_never_opens_a_closed_mesh(block, monkeypatch):
    """A zero-area triangle that cannot be flipped away stays, with a note: closed beats clean."""
    monkeypatch.setattr(m, "_flip_slivers", lambda vertices, faces: (faces, 0))
    source = _with_t_junctions(block, 2)
    result = m.repair(source)
    assert result.mesh.is_watertight
    assert result.mesh.volume == pytest.approx(block.volume, rel=1e-9)
    assert any("kept 2 zero-area" in n for n in result.notes)


def test_repair_drops_a_loose_zero_area_pair(block):
    """Two zero-area triangles back to back hold nothing closed: they go, as before."""
    n = len(block.vertices)
    line = np.array([[100.0, 0, 0], [101.0, 0, 0], [102.0, 0, 0]])
    source = trimesh.Trimesh(
        vertices=np.vstack([block.vertices, line]),
        faces=np.vstack([block.faces, [[n, n + 1, n + 2], [n + 2, n + 1, n]]]),
        process=False,
    )
    result = m.repair(source)
    assert result.mesh.is_watertight and len(result.mesh.faces) == len(block.faces)
    assert result.mesh.bounds[1][0] < 100


def test_open_mesh_rejected_with_hint(block):
    open_mesh = block.copy()
    open_mesh.update_faces(np.arange(len(open_mesh.faces) - 1))
    with pytest.raises(ValueError, match="repair"):
        m.subtract(open_mesh, Pos(0, 0, 10) * Cylinder(2, 30))
