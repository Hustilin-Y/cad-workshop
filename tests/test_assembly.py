"""cad.py assembly: the parts of a set drawn together as in use, from kit.py's ASSEMBLY."""

import pytest

from cad import main
from cadlib.webpreview import read_preview

PART = '''
from build123d import Align, Box

NAME = "{name}"


def build(p):
    return Box(20, 10, 5, align=(Align.MIN, Align.MIN, Align.MIN))
'''


def _set(tmp_path, assembly):
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "model.py").write_text(PART.format(name=name), encoding="utf-8")
    (tmp_path / "a" / "kit.py").write_text(assembly, encoding="utf-8")
    return tmp_path / "a"


def test_assembly_draws_the_parts_at_their_offsets(tmp_path):
    folder = _set(tmp_path, 'ASSEMBLY = {"pair": [(".", (0, 0, 0)), ("../b", (0, 0, 30))]}\n')
    assert main(["assembly", str(folder)]) == 0
    out = folder / "out"
    assert (out / "pair.assembly.png").is_file()
    preview = read_preview(out / "pair.assembly.preview.bin")
    assert len(preview["groups"]) == 2
    assert preview["bbox"][5] == pytest.approx(35, abs=0.1)   # b sits 30 mm up, 5 mm tall


def test_assembly_needs_an_assembly_in_kit_py(tmp_path, capsys):
    folder = _set(tmp_path, 'KITS = {"pair": [[(".", 1)]]}\n')
    assert main(["assembly", str(folder)]) == 2
    assert "ASSEMBLY" in capsys.readouterr().out
