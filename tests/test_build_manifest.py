"""`build --print-ready` writes out/<name>.print.json; any other build removes a stale one."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from cad import main

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = Path(__file__).parent / "fixtures" / "manifest" / "part.print.json"

MODEL = (
    "from build123d import Box, Pos\n"
    "NAME = 'tiny'\n"
    "WIDTH = 30.0\n"
    "{extra}"
    "def build(p):\n"
    "    return Pos(0, 0, 5) * Box(WIDTH, 20, 10)\n"
)


def _part(tmp_path: Path, extra: str = "") -> Path:
    folder = tmp_path / "tiny"
    folder.mkdir()
    (folder / "model.py").write_text(MODEL.format(extra=extra), encoding="utf-8")
    return folder


def _manifest(folder: Path) -> dict:
    return json.loads((folder / "out" / "tiny.print.json").read_text(encoding="utf-8"))


def test_print_ready_build_writes_manifest(tmp_path, capsys):
    folder = _part(tmp_path, "RULES_OFF = {'bed_chamfer', 'teardrop'}\n")   # the volume as drawn: no bed chamfer
    assert main(["build", str(folder), "--print-ready"]) == 0
    assert "JSON" in capsys.readouterr().out
    m = _manifest(folder)
    assert m["schema"] == 1
    assert m["kind"] == "part"
    assert m["print_ready"] is True
    assert m["file"] == "tiny.3mf"
    assert m["file_sha256"] == hashlib.sha256((folder / "out" / "tiny.3mf").read_bytes()).hexdigest()
    assert m["profile"]["material"] == "PLA"
    assert m["profile"]["nozzle_mm"] == 0.4
    assert m["checks"]["failed"] is False
    assert m["estimate"]["grams"] > 0
    (plate,) = m["plates"]
    assert plate["index"] == 1
    (obj,) = plate["objects"]
    assert obj["name"] == "tiny"
    assert obj["bbox_mm"] == pytest.approx([30.0, 20.0, 10.0], abs=0.01)
    assert obj["volume_mm3"] == pytest.approx(6000.0, rel=0.001)
    raw = (folder / "out" / "tiny.print.json").read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw


def test_plain_build_removes_stale_manifest(tmp_path):
    folder = _part(tmp_path)
    stale = folder / "out" / "tiny.print.json"
    stale.parent.mkdir()
    stale.write_text("{}\n", encoding="utf-8")
    assert main(["build", str(folder)]) == 0
    assert not stale.exists()


def test_failed_build_writes_no_manifest(tmp_path):
    folder = _part(tmp_path)
    stale = folder / "out" / "tiny.print.json"
    stale.parent.mkdir()
    stale.write_text("{}\n", encoding="utf-8")
    assert main(["build", str(folder), "--print-ready", "--set", "WIDTH=300"]) == 1
    assert not stale.exists()


def test_hints_from_model(tmp_path):
    folder = _part(tmp_path, "PRINT_HINTS = {'walls': 4}\n")
    assert main(["build", str(folder), "--print-ready"]) == 0
    assert _manifest(folder)["hints"] == {"walls": 4}


def test_declared_loads_set_the_loads_hint(tmp_path):
    folder = _part(tmp_path, "PRINT_HINTS = {'walls': 4}\n"
                             "LOADS = [{'kg': 0.2, 'at': (15, 0, 10), 'dir': '-z'}]\nSUPPORT = '-x'\n")
    assert main(["build", str(folder), "--print-ready"]) == 0
    assert _manifest(folder)["hints"] == {"walls": 4, "loads": True}


def test_no_loads_no_loads_hint(tmp_path):
    folder = _part(tmp_path)
    assert main(["build", str(folder), "--print-ready"]) == 0
    assert "loads" not in _manifest(folder)["hints"]


def test_invalid_hint_fails_the_build_naming_the_key(tmp_path, capsys):
    folder = _part(tmp_path, "PRINT_HINTS = {'walls': 99}\n")
    # Exit 2 is the CLI's code for every user error (a model's _validate failure too).
    assert main(["build", str(folder), "--print-ready"]) == 2
    assert "walls" in capsys.readouterr().out
    assert not (folder / "out").exists()  # fails before exporting


def test_erroring_build_leaves_no_stale_manifest(tmp_path):
    folder = _part(tmp_path, "PRINT_HINTS = {'walls': 99}\n")
    stale = folder / "out" / "tiny.print.json"
    stale.parent.mkdir()
    stale.write_text("{}\n", encoding="utf-8")
    assert main(["build", str(folder), "--print-ready"]) == 2
    assert not stale.exists()


def test_overrides_recorded(tmp_path):
    folder = _part(tmp_path)
    assert main(["build", str(folder), "--print-ready", "--set", "WIDTH=45"]) == 0
    assert _manifest(folder)["source"]["overrides"] == {"WIDTH": "45"}


def test_remix_records_original_hash(repo_copy):
    example = repo_copy("remix/example-stub")
    assert main(["build", str(example), "--print-ready"]) == 0
    m = json.loads((example / "out" / "example-stub.print.json").read_text(encoding="utf-8"))
    original = example / "source" / "stub-block.stl"
    assert m["source"]["original_sha256"] == hashlib.sha256(original.read_bytes()).hexdigest()


def test_no_print_down_still_print_ready(tmp_path):
    folder = _part(tmp_path, "PRINT_DOWN = None\n")
    assert main(["build", str(folder), "--print-ready"]) == 0
    m = _manifest(folder)
    assert m["print_ready"] is True
    assert m["plates"][0]["objects"][0]["bbox_mm"] == pytest.approx([30.0, 20.0, 10.0], abs=0.01)


def test_print_down_turns_the_plate_object(tmp_path):
    folder = _part(tmp_path, "PRINT_DOWN = '-x'\n")
    assert main(["build", str(folder), "--print-ready"]) == 0
    bbox = _manifest(folder)["plates"][0]["objects"][0]["bbox_mm"]
    assert sorted(bbox) == pytest.approx([10.0, 20.0, 30.0], abs=0.01)
    assert bbox[2] == pytest.approx(30.0, abs=0.01)


# The consumer's fixture pins the keys. Opaque (free-form) dicts are not compared inside, and
# keys only the consumer's forward-compatibility test adds are skipped.
OPAQUE = {("profile", "tolerances"), ("hints",), ("source", "overrides")}
CONSUMER_ONLY = {"extra_future_field"}
OPTIONAL = {"roles", "rules"}   # top-level keys the consumer's fixture may lack (schema 1 readers ignore extra fields)


def _same_keys(written, fixture, path=()):
    if path in OPAQUE:
        assert isinstance(written, dict)
        return
    if isinstance(fixture, dict):
        assert isinstance(written, dict), path
        expected = set(fixture) - (CONSUMER_ONLY if not path else set())
        got = set(written) - (OPTIONAL - set(fixture) if not path else set())
        assert got == expected, f"{'.'.join(path) or '<root>'}: {sorted(got)} != {sorted(expected)}"
        for key in expected:
            _same_keys(written[key], fixture[key], path + (key,))
    elif isinstance(fixture, list):
        assert isinstance(written, list), path
        if fixture and written:                      # an empty list in the fixture only fixes the type
            _same_keys(written[0], fixture[0], path + ("[]",))


def test_part_manifest_has_the_fixtures_keys(tmp_path):
    folder = _part(tmp_path, "PRINT_HINTS = {'walls': 4}\n")
    assert main(["build", str(folder), "--print-ready", "--set", "WIDTH=45"]) == 0
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    _same_keys(_manifest(folder), fixture)


def test_manifest_carries_the_layer_and_its_lock(tmp_path):
    plain = _part(tmp_path)
    assert main(["build", str(plain), "--print-ready"]) == 0
    profile = _manifest(plain)["profile"]
    assert profile["layer_mm"] == 0.2 and profile["layer_locked"] == []

    magnet = tmp_path / "magnet"
    shutil.copytree(plain, magnet, ignore=shutil.ignore_patterns("out"))
    (magnet / "model.py").write_text(
        "from build123d import Box, Pos\n"
        "from cadlib.magnets import magnet, pocket\n"
        "NAME = 'tiny'\n"
        "def build(p):\n"
        "    return Pos(0, 0, 5) * Box(30, 20, 10) - Pos(0, 0, 10) * pocket(magnet('6x2'), p)\n", encoding="utf-8")
    assert main(["build", str(magnet), "--print-ready"]) == 0
    profile = _manifest(magnet)["profile"]
    assert profile["layer_mm"] == 0.2 and any("magnet" in r for r in profile["layer_locked"])


def test_part_manifest_names_its_role_map(tmp_path):
    folder = _part(tmp_path)
    assert main(["build", str(folder), "--print-ready"]) == 0
    m = _manifest(folder)
    assert m["schema"] == 1 and m["roles"] == "tiny.roles.json"
    roles = json.loads((folder / "out" / "tiny.roles.json").read_text(encoding="utf-8"))
    assert roles["file"] == m["file"] and roles["file_sha256"] == m["file_sha256"]


def test_build_manifest_roles_key_is_optional(tmp_path):
    from cadlib.checks import Report
    from cadlib.config import load_profile
    from cadlib.manifest import build_manifest, checks_summary

    f = tmp_path / "p.3mf"
    f.write_bytes(b"3mf-bytes")
    kw = dict(kind="part", name="p", file=f, print_ready=True, model_path=f, overrides={},
              profile=load_profile(), plates=[], checks=checks_summary(Report()), estimate_g=1.0,
              hints={}, original_sha256=None)
    assert "roles" not in build_manifest(**kw)
    assert build_manifest(**kw, roles="p.roles.json")["roles"] == "p.roles.json"


# --- the "rules" key: what the geometry rules changed (ruling P37) ------------------------------------

def test_part_manifest_lists_the_rules_that_changed_it(tmp_path, capsys):
    folder = _part(tmp_path)
    assert main(["build", str(folder), "--print-ready"]) == 0
    assert "[INFO] Rules: bed chamfer 0.4 mm on 4 edges" in capsys.readouterr().out
    assert _manifest(folder)["rules"] == {"bed_chamfer": {"edges": 4}}


def test_part_manifest_has_no_rules_key_when_nothing_changed(tmp_path):
    folder = _part(tmp_path, "RULES_OFF = {'bed_chamfer'}\n")
    assert main(["build", str(folder), "--print-ready"]) == 0
    assert "rules" not in _manifest(folder)


def test_pieces_manifest_adds_up_the_rules_of_its_objects(tmp_path):
    folder = tmp_path / "tiny"
    folder.mkdir()
    (folder / "model.py").write_text(
        "from build123d import Align, Box\n"
        "NAME = 'tiny'\n"
        "def build(p):\n"
        "    low = (Align.MIN, Align.MIN, Align.MIN)\n"
        "    return [('a', Box(20, 20, 5, align=low), 2), ('b', Box(30, 10, 5, align=low), 1)]\n", encoding="utf-8")
    assert main(["build", str(folder), "--print-ready"]) == 0
    assert _manifest(folder)["rules"] == {"bed_chamfer": {"edges": 12}}      # 4 edges on each of 3 objects


def test_build_manifest_rules_key_is_optional(tmp_path):
    from cadlib.checks import Report
    from cadlib.config import load_profile
    from cadlib.manifest import build_manifest, checks_summary

    f = tmp_path / "p.3mf"
    f.write_bytes(b"3mf-bytes")
    kw = dict(kind="part", name="p", file=f, print_ready=True, model_path=f, overrides={},
              profile=load_profile(), plates=[], checks=checks_summary(Report()), estimate_g=1.0,
              hints={}, original_sha256=None)
    assert "rules" not in build_manifest(**kw) and "rules" not in build_manifest(**kw, rules={})
    applied = {"bed_chamfer": {"edges": 4}, "teardrop": {"holes": 2}}
    assert build_manifest(**kw, rules=applied)["rules"] == applied


def test_a_name_bambu_mcp_refuses_fails_the_print_ready_build(tmp_path, capsys):
    folder = tmp_path / "tiny"
    folder.mkdir()
    (folder / "model.py").write_text(MODEL.format(extra="").replace("NAME = 'tiny'", "NAME = 'Тримач'"),
                                     encoding="utf-8")
    assert main(["build", str(folder), "--print-ready"]) == 2
    assert "A-Z a-z 0-9" in capsys.readouterr().out
    assert not list((folder / "out").glob("*.print.json"))
    assert main(["build", str(folder)]) == 0   # a plain build writes no manifest: the name is fine there
