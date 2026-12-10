"""Print manifest model: PRINT_HINTS validation, check summary, hashes, stable JSON."""

import hashlib
import json

import pytest

from cadlib.checks import Report
from cadlib.config import load_profile
from cadlib.manifest import (
    HINT_KEYS,
    build_manifest,
    checks_summary,
    remove_stale,
    validate_hints,
    write_manifest,
)

FULL_HINTS = {
    "walls": 4,
    "infill_pct": 25,
    "infill_pattern": "gyroid",
    "supports": "tree",
    "brim": "outer",
    "material": "PETG",
    "material_reason": "near a lamp",
    "goal": ["strength", "fit"],
    "goal_reason": "a bracket with a press fit",
}


def test_hint_keys_are_the_closed_list():
    assert set(HINT_KEYS) == set(FULL_HINTS) | {"loads"}   # loads: set by the build from LOADS only


def test_validate_hints_accepts_full_set():
    assert validate_hints(dict(FULL_HINTS), load_profile()) == FULL_HINTS


def test_validate_hints_accepts_empty_and_none():
    assert validate_hints({}, load_profile()) == {}
    assert validate_hints(None, load_profile()) == {}


def test_validate_hints_rejects_unknown_key():
    with pytest.raises(ValueError) as err:
        validate_hints({"wall": 3}, load_profile())
    assert "wall" in str(err.value) and "walls" in str(err.value)


@pytest.mark.parametrize("value", [True, False])
def test_validate_hints_refuses_loads_in_print_hints(value):
    with pytest.raises(ValueError, match="loads.*LOADS"):
        validate_hints({"loads": value}, load_profile())


def test_loads_hint_follows_the_declared_loads():
    from cadlib.manifest import HINT_KEYS, with_loads

    ok, _ = HINT_KEYS["loads"]
    assert ok(True) and ok(False) and not ok(1) and not ok("yes")
    assert with_loads({"walls": 3}, True) == {"walls": 3, "loads": True}
    assert with_loads({"walls": 3}, False) == {"walls": 3}


def test_validate_hints_rejects_bad_value():
    with pytest.raises(ValueError, match="supports"):
        validate_hints({"supports": "yes"}, load_profile())


@pytest.mark.parametrize(
    "key, value",
    [
        ("walls", 0), ("walls", 11), ("walls", True), ("walls", 3.0), ("walls", "3"),
        ("infill_pct", -1), ("infill_pct", 101), ("infill_pct", False),
        ("infill_pattern", "triangles"), ("infill_pattern", 1),
        ("supports", None), ("brim", "inner"),
        ("material_reason", "x" * 201), ("material_reason", 5),
    ],
)
def test_validate_hints_rejects_out_of_range(key, value):
    with pytest.raises(ValueError, match=key):
        validate_hints({key: value}, load_profile())


def test_validate_hints_boundaries_pass():
    hints = {"walls": 10, "infill_pct": 0, "material_reason": "x" * 200}
    assert validate_hints(hints, load_profile()) == hints
    assert validate_hints({"walls": 1, "infill_pct": 100}, load_profile())["infill_pct"] == 100


def test_validate_hints_not_a_dict():
    with pytest.raises(ValueError, match="PRINT_HINTS"):
        validate_hints(["walls"], load_profile())


def test_validate_hints_material_must_exist():
    with pytest.raises(ValueError, match="material") as err:
        validate_hints({"material": "NYLON"}, load_profile())
    assert "PETG" in str(err.value)
    with pytest.raises(ValueError, match="material"):
        validate_hints({"material": "petg"}, load_profile())  # keys of [materials.*] are exact


def test_validate_hints_returns_a_copy():
    hints = {"walls": 3}
    out = validate_hints(hints, load_profile())
    out["walls"] = 5
    assert hints["walls"] == 3


def _report(*checks):
    r = Report()
    for c in checks:
        r.add(*c[:3], data=c[3] if len(c) > 3 else None)
    return r


def test_checks_summary_from_report():
    r = _report(
        ("5. Islands", "warn",
         "places where printing starts in the air: 2: Z 3.0 mm at (1, 2); Z 4.0 mm at (5, 6). Needs supports or another orientation",
         {"count": 2}),
        ("6. Overhangs", "warn", "40.0% of the area overhangs steeper than 45°: it won't print without supports, or turn the part"),
        ("5. Base", "ok", "10.0 mm² on the bed (50% of the footprint)"),
    )
    s = checks_summary(r)
    assert s == {
        "failed": False, "islands": 2, "bodies_above_bed": 0,
        "overhang_warn": True, "base_warn": False, "supports_suggested": True,
    }


def test_checks_summary_bodies_base_and_failed():
    r = _report(
        ("1. Manifold", "fail", "open edges"),
        ("5. Bodies above the bed", "warn", "3 of the bodies don't touch the bed (bottom at 1.0, 2.0, 3.0 mm): they print only on supports",
         {"count": 3}),
        ("5. Base", "warn", "almost no flat base (0.00 mm²): turn the part"),
        ("6. Overhangs", "info", "3.0% of the area overhangs steeper than 45°"),
    )
    s = checks_summary(r)
    assert s["failed"] is True
    assert s["bodies_above_bed"] == 3 and s["islands"] == 0
    assert s["base_warn"] is True and s["overhang_warn"] is False
    assert s["supports_suggested"] is True


def test_checks_summary_clean_and_missing():
    assert checks_summary(Report()) == {
        "failed": False, "islands": 0, "bodies_above_bed": 0,
        "overhang_warn": False, "base_warn": False, "supports_suggested": False,
    }
    r = _report(("5. Support", "ok", "every layer rests on the one below"))
    assert checks_summary(r)["supports_suggested"] is False


def test_checks_summary_warning_without_its_count_is_an_error():
    r = _report(("5. Islands", "warn", "something unexpected"))
    with pytest.raises(ValueError, match="Islands"):
        checks_summary(r)


def test_checks_summary_reads_ids_and_data_not_wording():
    r = _report(("5. Islands", "warn", "reworded: three spots float", {"count": 3}))
    assert checks_summary(r)["islands"] == 3


def test_check_ids_from_names_and_explicit():
    c = Report()
    c.add("5. Bodies above the bed", "warn", "x", data={"count": 1})
    c.add("Weight", "info", "y")
    c.add("3MF 1. Mesh", "fail", "z", id="3mf_mesh")
    assert [x.id for x in c.checks] == ["bodies_above_the_bed", "weight", "3mf_mesh"]
    assert c.get("bodies_above_the_bed").data == {"count": 1} and c.get("nothing") is None


def _manifest(tmp_path, **over):
    f = tmp_path / "p.3mf"
    f.write_bytes(b"3mf-bytes")
    m = tmp_path / "model.py"
    m.write_bytes(b"print('model')\n")
    kw = dict(
        kind="part", name="p", file=f, print_ready=True, model_path=m,
        overrides={"WIDTH": "45"}, profile=load_profile(),
        plates=[{"index": 1, "objects": []}], checks=checks_summary(Report()),
        estimate_g=14.2, hints={"walls": 3}, original_sha256=None,
    )
    kw.update(over)
    return build_manifest(**kw), f, m


def test_build_manifest_hashes_and_schema(tmp_path):
    man, f, m = _manifest(tmp_path)
    assert man["schema"] == 1
    assert man["file_sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()
    assert man["model_sha256"] == hashlib.sha256(m.read_bytes()).hexdigest()
    assert man["file"] == "p.3mf" and man["kind"] == "part" and man["print_ready"] is True
    assert man["estimate"] == {"grams": 14.2}
    assert man["hints"] == {"walls": 3}
    assert man["profile"]["material"] == "PLA" and man["profile"]["nozzle_mm"] == 0.4
    assert isinstance(man["profile"]["tolerances"], dict) and man["profile"]["tolerances"]
    src = man["source"]
    assert src["model_sha256"] == man["model_sha256"] and src["git_commit"] == man["git_commit"]
    assert src["overrides"] == {"WIDTH": "45"} and src["original_sha256"] is None
    assert man["git_commit"] is None or isinstance(man["git_commit"], str)
    json.dumps(man)  # serialisable


def test_build_manifest_git_unavailable(tmp_path, monkeypatch):
    import cadlib.manifest as mod

    def boom(*a, **k):
        raise FileNotFoundError("git")

    monkeypatch.setattr(mod.subprocess, "run", boom)
    man, _, _ = _manifest(tmp_path)
    assert man["git_commit"] is None and man["source"]["git_commit"] is None


def test_write_manifest_is_sorted_lf(tmp_path):
    man, _, _ = _manifest(tmp_path)
    out = tmp_path / "out" / "p.print.json"
    write_manifest(man, out)
    raw = out.read_bytes()
    assert raw.endswith(b"\n") and b"\r" not in raw
    text = raw.decode("utf-8")
    assert json.loads(text) == man
    assert text == json.dumps(man, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    assert text.index('"checks"') < text.index('"file"') < text.index('"schema"')


def test_remove_stale(tmp_path):
    p = tmp_path / "p.print.json"
    remove_stale(p)  # missing: no error
    p.write_text("{}", encoding="utf-8")
    remove_stale(p)
    assert not p.exists()


def test_merge_checks_worst_and_sum():
    from cadlib.manifest import merge_checks

    a = {"failed": False, "islands": 2, "bodies_above_bed": 0, "overhang_warn": False, "base_warn": False, "supports_suggested": True}
    b = {"failed": False, "islands": 3, "bodies_above_bed": 1, "overhang_warn": True, "base_warn": False, "supports_suggested": True}
    assert merge_checks([a, b], "max") == {
        "failed": False, "islands": 3, "bodies_above_bed": 1, "overhang_warn": True, "base_warn": False, "supports_suggested": True}
    assert merge_checks([a, b], "sum")["islands"] == 5


def test_plate_hints_agree_or_conflict():
    from cadlib.manifest import plate_hints

    assert plate_hints([{"walls": 3}, {"walls": 3}]) == ({"walls": 3}, [])
    assert plate_hints([{"walls": 3, "brim": "none"}, {"walls": 4, "brim": "none"}]) == ({}, ["walls"])
    assert plate_hints([{"walls": 3}, {}]) == ({}, ["walls"])
    assert plate_hints([{}, {}]) == ({}, [])


def test_plate_hints_loads_when_any_part_loads():
    from cadlib.manifest import plate_hints

    assert plate_hints([{"walls": 3, "loads": True}, {"walls": 3}]) == ({"walls": 3, "loads": True}, [])
    assert plate_hints([{"walls": 3, "loads": True}, {"walls": 4}]) == ({"loads": True}, ["walls"])
    assert plate_hints([{"loads": True}, {"loads": True}]) == ({"loads": True}, [])


def test_goal_hint_accepts_one_or_two_keys():
    for goal in ("balanced", "speed", "strength", "quality", "cheap", "light", "fit", "watertight"):
        assert validate_hints({"goal": goal}, load_profile()) == {"goal": goal}
    assert validate_hints({"goal": ["speed", "cheap"]}, load_profile()) == {"goal": ["speed", "cheap"]}
    assert validate_hints({"goal": ["fit"]}, load_profile()) == {"goal": ["fit"]}


@pytest.mark.parametrize("goal", [
    "fast", "", None, 3, [], ["speed", "cheap", "light"], ["speed", "speed"], ["speed", "nope"], ["speed", 1], ("speed",),
])
def test_goal_hint_rejects_unknown_and_three_keys(goal):
    with pytest.raises(ValueError, match="goal"):
        validate_hints({"goal": goal}, load_profile())


def test_goal_reason_length():
    assert validate_hints({"goal_reason": "x" * 200}, load_profile()) == {"goal_reason": "x" * 200}
    with pytest.raises(ValueError, match="goal_reason"):
        validate_hints({"goal_reason": "x" * 201}, load_profile())
    with pytest.raises(ValueError, match="goal_reason"):
        validate_hints({"goal_reason": 5}, load_profile())


def test_config_is_the_one_reader_of_the_plastics():
    from cadlib.config import material, material_names

    names = material_names()
    assert names[:4] == ["PLA", "PETG", "ABS", "ASA"]
    assert material("pla") == material("PLA") and "clearance_add_mm" in material("PLA")
    assert material("nylon") == {}


# --- bambu-mcp's caps: a manifest it would refuse whole is never written -----------------------------

@pytest.mark.parametrize("name", ["Тримач", "a&b", "a+b", ".hidden", "x" * 101, ""])
def test_build_manifest_refuses_a_name_bambu_mcp_refuses(tmp_path, name):
    with pytest.raises(ValueError, match="name"):
        _manifest(tmp_path, name=name)


@pytest.mark.parametrize("name", ["wall-hook", "Coupon_1.5 mm", "x" * 100])
def test_build_manifest_takes_a_name_bambu_mcp_takes(tmp_path, name):
    assert _manifest(tmp_path, name=name)[0]["name"] == name


def test_build_manifest_refuses_a_file_or_role_map_name_bambu_mcp_refuses(tmp_path):
    f = tmp_path / "ключ.3mf"
    f.write_bytes(b"3mf")
    with pytest.raises(ValueError, match="file"):
        _manifest(tmp_path, file=f)
    with pytest.raises(ValueError, match="roles"):
        _manifest(tmp_path, roles="ключ.roles.json")
    assert _manifest(tmp_path, roles="p.roles.json")[0]["roles"] == "p.roles.json"


def test_build_manifest_refuses_too_many_plates_objects_or_lock_reasons(tmp_path):
    obj = {"name": "o", "bbox_mm": [1, 1, 1], "volume_mm3": 1}
    plates = [{"index": i, "objects": [obj]} for i in range(1, 52)]
    with pytest.raises(ValueError, match="51 plates.*50"):
        _manifest(tmp_path, kind="kit", plates=plates)
    _manifest(tmp_path, kind="kit", plates=plates[:50])
    with pytest.raises(ValueError, match="201 objects.*200"):
        _manifest(tmp_path, plates=[{"index": 1, "objects": [obj] * 201}])
    with pytest.raises(ValueError, match="21 reasons.*20"):
        _manifest(tmp_path, layer_locked=[f"reason {i}" for i in range(21)])
    with pytest.raises(ValueError, match="300"):
        _manifest(tmp_path, layer_locked=["x" * 301])
    assert len(_manifest(tmp_path, layer_locked=["same"] * 30)[0]["profile"]["layer_locked"]) == 1
