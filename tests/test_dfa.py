"""Design for assembly in a kit (cadlib.dfa, cad.py kit)."""

import pytest
import trimesh

from cadlib import dfa


def _part(folder, size, count=1, reasons=(), distinct=""):
    return dfa.KitPart(folder, folder, count, trimesh.creation.box(size), tuple(reasons), distinct)


def test_n_min_counts_the_base_and_the_parts_with_a_reason():
    r = dfa.summary([_part("base", (40, 40, 5)), _part("knob", (10, 10, 12), 2, ["moves"]),
                     _part("spacer", (8, 8, 3), 4)], {"M3x10": 2})
    d = r.get("dfa_parts").data
    assert d == {"parts": 7, "kinds": 3, "fasteners": 2, "n_min": 3}
    assert r.get("dfa_separate").data["parts"] == ["spacer"]
    assert r.get("dfa_fasteners").data["count"] == 2
    assert not r.failed


def test_a_single_part_needs_no_reason():
    r = dfa.summary([_part("base", (40, 40, 5))])
    assert r.get("dfa_separate") is None and r.get("dfa_parts").data["n_min"] == 1


def test_look_alike_parts_warn_until_one_says_how_they_differ():
    a, b = _part("left", (30, 10, 5), reasons=["moves"]), _part("right", (10, 30, 5.1), reasons=["moves"])
    r = dfa.summary([_part("base", (60, 60, 5)), a, b])
    assert r.get("dfa_look_alike").level == "warn" and r.get("dfa_look_alike").data["pairs"] == [["left", "right"]]
    b.distinct_by = "an R on its face"
    r = dfa.summary([_part("base", (60, 60, 5)), a, b])
    assert r.get("dfa_look_alike") is None and "an R on its face" in r.get("dfa_look_alike_marked").message


def test_different_parts_are_not_look_alikes():
    r = dfa.summary([_part("base", (30, 10, 5)), _part("long", (30, 10, 6), reasons=["print"])])
    assert r.get("dfa_look_alike") is None


def test_declarations_are_checked():
    assert dfa.separate_because("moves", "") == ("moves",)
    assert dfa.separate_because(["print", "moves", "print"], "") == ("print", "moves")
    assert dfa.separate_because(None, "") == ()
    with pytest.raises(ValueError, match="'glue' is not one of"):
        dfa.separate_because(["moves", "glue"], "")
    with pytest.raises(ValueError, match="DISTINCT_BY"):
        dfa.distinct_by("  ", "")
    assert dfa.fasteners({"k": {"M3x10": 2}}, ["k"], "") == {"k": {"M3x10": 2}}
    with pytest.raises(ValueError, match="names kit 'x'"):
        dfa.fasteners({"x": {"M3x10": 2}}, ["k"], "")
    with pytest.raises(ValueError, match="whole and positive"):
        dfa.fasteners({"k": {"M3x10": 0}}, ["k"], "")


def test_kit_prints_the_dfa_lines(capsys):
    from cad import main

    assert main(["kit", "parts/example-hanger-kit"]) == 0
    out = capsys.readouterr().out
    assert "DFA parts: 3 printed (3 kinds)" in out and "told apart by" in out and "[WARN] DFA" not in out


def test_parts_too_small_or_thin_to_grab_warn():
    r = dfa.summary([_part("base", (40, 40, 5)), _part("pin", (3, 3, 5), reasons=["assembly"]),
                     _part("shim", (20, 10, 1.2), reasons=["print"]), _part("knob", (12, 12, 8), reasons=["moves"])])
    h = r.get("dfa_handling")
    assert h.level == "warn" and h.data["parts"] == ["pin", "shim"]
    assert "pin 5.0 × 3.0 mm" in h.message and "shim 20.0 × 1.2 mm" in h.message
    assert dfa.summary([_part("base", (40, 40, 5))]).get("dfa_handling") is None
