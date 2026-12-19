"""Pilot metrics: `cad.py order fit`, `order deliver` and `order pilot`, against a temporary ROOT and a
fake Claude Code logs folder (no real orders/ or ~/.claude touched)."""

import json
from datetime import date

import pytest

import cad
from cad import main
from cadlib import orders, pilot

TEMPLATES = cad.TEMPLATES / "order"
NEW_KEYS = {"delivered_on": "", "owner_hours": 0, "fit_print": 0, "verdict": ""}


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(cad, "ROOT", tmp_path)
    monkeypatch.setattr(cad, "_today", lambda: date(2026, 12, 20))
    return tmp_path


def _order(root, slug, created=date(2026, 12, 10), **front) -> str:
    folder = orders.create(root / "orders", TEMPLATES, slug, "Ann", today=created)
    brief = folder / "brief.md"
    text = brief.read_text(encoding="utf-8")
    for key, value in front.items():
        text = orders.set_front(text, key, value)
    brief.write_text(text, encoding="utf-8")
    return folder.name


def _meta(root, order_id) -> dict:
    return orders.front_matter((root / "orders" / order_id / "brief.md").read_text(encoding="utf-8"))


def _old_brief(root, order_id, front: str) -> None:
    """A brief from before the pilot keys: only what the test gives."""
    folder = root / "orders" / order_id
    folder.mkdir(parents=True)
    (folder / "brief.md").write_text(f"+++\n{front}+++\n\n# Order\n\n## Revisions\n\n- opened\n", encoding="utf-8")


# --- logs -----------------------------------------------------------------------------------------

def _assistant(mid, i=0, o=0, cr=0, cw=0, text="ok") -> dict:
    return {"type": "assistant", "sessionId": "s", "message": {
        "id": mid, "role": "assistant", "content": [{"type": "text", "text": text}],
        "usage": {"input_tokens": i, "output_tokens": o, "cache_read_input_tokens": cr,
                  "cache_creation_input_tokens": cw, "service_tier": "standard"}}}


def _user(text) -> dict:
    return {"type": "user", "sessionId": "s", "message": {"role": "user", "content": text}}


def _log(path, *entries, raw: tuple[str, ...] = ()) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(e) for e in entries] + list(raw)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _win(order_id, name="brief.md") -> str:
    return f"C:\\work\\cad-workshop\\orders\\{order_id}\\{name}"


def _pilot(logs, capsys) -> tuple[dict, list[str]]:
    """Run `order pilot`: (rows by id as lists of cells, the note lines)."""
    assert main(["order", "pilot", "--logs", str(logs)]) == 0
    out = capsys.readouterr().out.splitlines()
    head = out[0].split()
    assert head[0] == "id"
    rows = {}
    for line in out[2:]:
        if not line.strip():
            break
        rows[line.split()[0]] = line
    notes = [ln for ln in out if ln.startswith("- ")]
    return rows, notes


def _tokens(row: str) -> list[str]:
    """in, out, cache read, cache write cells of a pilot row."""
    return row.split()[3:7]


# --- template -------------------------------------------------------------------------------------

def test_template_has_the_pilot_keys(tmp_path):
    folder = orders.create(tmp_path, TEMPLATES, "check", "C", today=date(2026, 12, 10))
    meta = orders.front_matter((folder / "brief.md").read_text(encoding="utf-8"))
    for key, value in NEW_KEYS.items():
        assert meta[key] == value, key
    template = (TEMPLATES / "brief.md").read_text(encoding="utf-8")
    for key in NEW_KEYS:
        line = next(ln for ln in template.splitlines() if ln.startswith(f"{key} "))
        assert "#" in line, f"{key} has no comment"


# --- order fit ------------------------------------------------------------------------------------

def test_fit_records_the_print(root, capsys):
    oid = _order(root, "cap", prints=[101, 102, 103])
    assert main(["order", "fit", oid, "102"]) == 0
    assert _meta(root, oid)["fit_print"] == 102
    assert "2 of 3" in capsys.readouterr().out


def test_fit_takes_text_print_ids(root):
    oid = _order(root, "cap", prints=["p-1", "p-2"])
    assert main(["order", "fit", oid, "p-1"]) == 0
    assert _meta(root, oid)["fit_print"] == "p-1"


def test_fit_refuses_a_print_not_in_prints(root, capsys):
    oid = _order(root, "cap", prints=[101])
    before = (root / "orders" / oid / "brief.md").read_bytes()
    assert main(["order", "fit", oid, "999"]) == 2
    assert "999" in capsys.readouterr().out
    assert (root / "orders" / oid / "brief.md").read_bytes() == before


def test_fit_on_an_old_brief_adds_the_key(root):
    _old_brief(root, "2026-12-01-old", 'status = "printing"\nprints = [7]\n')
    assert main(["order", "fit", "2026-12-01-old", "7"]) == 0
    assert _meta(root, "2026-12-01-old")["fit_print"] == 7


def test_fit_unknown_order(root, capsys):
    assert main(["order", "fit", "2026-12-01-none", "1"]) == 2
    assert "no order" in capsys.readouterr().out


# --- order deliver --------------------------------------------------------------------------------

def test_deliver_records_everything(root, capsys):
    oid = _order(root, "cap", approved_on=date(2026, 12, 12), status="printing")
    assert main(["order", "deliver", oid, "--verdict", "Fits «perfectly»", "--hours", "2.5"]) == 0
    meta = _meta(root, oid)
    assert meta["status"] == "delivered"
    assert meta["delivered_on"] == date(2026, 12, 20)
    assert meta["verdict"] == "Fits «perfectly»"
    assert meta["owner_hours"] == 2.5
    text = (root / "orders" / oid / "brief.md").read_text(encoding="utf-8")
    revisions = text.split("## Revisions")[1].split("## ")[0]
    assert "- 2026-12-20: delivered" in revisions and "Fits «perfectly»" in revisions
    assert "delivered" in capsys.readouterr().out


def test_deliver_whole_hours_are_an_integer(root):
    oid = _order(root, "cap", approved_on=date(2026, 12, 12))
    assert main(["order", "deliver", oid, "--verdict", "ok", "--hours", "3"]) == 0
    assert _meta(root, oid)["owner_hours"] == 3
    assert "owner_hours = 3 " in (root / "orders" / oid / "brief.md").read_text(encoding="utf-8")


def test_deliver_without_hours_keeps_them(root):
    oid = _order(root, "cap", approved_on=date(2026, 12, 12), owner_hours=4)
    assert main(["order", "deliver", oid, "--verdict", "ok"]) == 0
    assert _meta(root, oid)["owner_hours"] == 4


@pytest.mark.parametrize("approved", ["", None])
def test_deliver_refuses_without_approval(root, capsys, approved):
    if approved is None:
        _old_brief(root, "2026-12-01-old", 'status = "printing"\n')
        oid = "2026-12-01-old"
    else:
        oid = _order(root, "cap", status="printing")
    before = (root / "orders" / oid / "brief.md").read_bytes()
    assert main(["order", "deliver", oid, "--verdict", "ok"]) == 2
    assert "approved_on" in capsys.readouterr().out
    assert (root / "orders" / oid / "brief.md").read_bytes() == before


@pytest.mark.parametrize("args", [["--verdict", "  "], ["--verdict", "ok", "--hours", "-1"],
                                  ["--verdict", "ok", "--hours", "nan"]])
def test_deliver_refuses_bad_input(root, capsys, args):
    oid = _order(root, "cap", approved_on=date(2026, 12, 12))
    assert main(["order", "deliver", oid, *args]) == 2
    assert _meta(root, oid)["status"] == "brief"


def test_deliver_an_old_brief_adds_the_keys(root):
    _old_brief(root, "2026-12-01-old", 'status = "printing"\ncreated = 2026-12-01\napproved_on = 2026-12-05\n')
    assert main(["order", "deliver", "2026-12-01-old", "--verdict", "good", "--hours", "1"]) == 0
    meta = _meta(root, "2026-12-01-old")
    assert (meta["status"], meta["delivered_on"], meta["verdict"], meta["owner_hours"]) == \
        ("delivered", date(2026, 12, 20), "good", 1)


# --- order pilot ----------------------------------------------------------------------------------

def test_pilot_no_delivered_orders(root, tmp_path, capsys):
    _order(root, "cap")
    assert main(["order", "pilot", "--logs", str(tmp_path / "logs")]) == 0
    assert "No delivered orders" in capsys.readouterr().out


def test_pilot_row_days_hours_fit_verdict(root, tmp_path, capsys):
    oid = _order(root, "cap", status="delivered", approved_on=date(2026, 12, 12), delivered_on=date(2026, 12, 17),
                 owner_hours=1.5, prints=[11, 12, 13], fit_print=12, verdict="Fits well")
    _order(root, "open")   # not delivered: no row
    logs = tmp_path / "logs"
    _log(logs / "E--Projects-cad-workshop" / "s1.jsonl", _user(f"read {_win(oid)}"), _assistant("m1", 10, 20, 30, 40))
    rows, notes = _pilot(logs, capsys)
    assert list(rows) == [oid]
    cells = rows[oid].split()
    assert cells[1:3] == ["7", "1.5"]
    assert _tokens(rows[oid]) == ["10", "20", "30", "40"]
    assert cells[7] == "2"
    assert rows[oid].endswith("Fits well")
    assert notes == []


def test_pilot_old_brief_shows_dashes(root, tmp_path, capsys):
    _old_brief(root, "2026-12-01-old", 'status = "delivered"\napproved_on = 2026-12-05\n')
    rows, notes = _pilot(tmp_path / "logs", capsys)
    cells = rows["2026-12-01-old"].split()
    assert cells[1:3] == ["-", "-"] and cells[7:] == ["-", "-"]


def test_pilot_fit_print_not_in_prints_is_unknown(root, tmp_path, capsys):
    oid = _order(root, "cap", status="delivered", prints=[1, 2], fit_print=9)
    rows, _ = _pilot(tmp_path / "logs", capsys)
    assert rows[oid].split()[7] == "-"


def test_pilot_dedupes_by_message_id(root, tmp_path, capsys):
    oid = _order(root, "cap", status="delivered")
    logs = tmp_path / "logs"
    _log(logs / "p" / "s1.jsonl",
         _user(f"cd orders/{oid}/files"),
         _assistant("m1", 5, 1, 100, 7, text="thinking"),   # one message, three content blocks
         _assistant("m1", 5, 1, 100, 7, text="tool use"),
         _assistant("m1", 5, 9, 100, 7, text="answer"),     # the last block carries the final output count
         _assistant("m2", 1, 2, 3, 4))
    # a resumed session repeats an earlier message: still once
    _log(logs / "p" / "s2.jsonl", _user(f"orders/{oid}"), _assistant("m2", 1, 2, 3, 4))
    rows, _ = _pilot(logs, capsys)
    assert _tokens(rows[oid]) == ["6", "11", "103", "11"]


def test_pilot_prefix_of_another_id_does_not_match(root, tmp_path, capsys):
    short = _order(root, "cap", status="delivered")
    longer = _order(root, "cap-ring", status="delivered")
    word = _order(root, "caps", status="delivered")
    logs = tmp_path / "logs"
    _log(logs / "p" / "s1.jsonl", _user(f"edit {_win(longer)}"), _assistant("a", 1, 1, 1, 1))
    _log(logs / "p" / "s2.jsonl", _user(f"ls orders/{word}/"), _assistant("b", 2, 2, 2, 2))
    _log(logs / "p" / "s3.jsonl", _user(f'cd "orders/{short}"'), _assistant("c", 3, 3, 3, 3))
    rows, notes = _pilot(logs, capsys)
    assert _tokens(rows[short]) == ["3", "3", "3", "3"]
    assert _tokens(rows[longer]) == ["1", "1", "1", "1"]
    assert _tokens(rows[word]) == ["2", "2", "2", "2"]
    assert not any("matched" in n for n in notes)


@pytest.mark.parametrize("mention", ["orders/{id}", "orders\\{id}\\brief.md", "orders/{id}/files/x.stl",
                                     "see orders/{id}.", "orders//{id}"])
def test_pilot_separators(root, tmp_path, capsys, mention):
    oid = _order(root, "cap", status="delivered")
    logs = tmp_path / "logs"
    _log(logs / "p" / "s.jsonl", _user(mention.format(id=oid)), _assistant("m", 1, 1, 1, 1))
    rows, notes = _pilot(logs, capsys)
    assert _tokens(rows[oid]) == ["1", "1", "1", "1"], notes


def test_pilot_shared_session_counts_in_each_and_says_so(root, tmp_path, capsys):
    a = _order(root, "cap", status="delivered")
    b = _order(root, "hook", status="delivered")
    logs = tmp_path / "logs"
    _log(logs / "proj" / "shared-1.jsonl", _user(f"{_win(a)} and orders/{b}/brief.md"), _assistant("m", 4, 4, 4, 4))
    rows, notes = _pilot(logs, capsys)
    assert _tokens(rows[a]) == _tokens(rows[b]) == ["4", "4", "4", "4"]
    shared = [n for n in notes if "shared-1" in n]
    assert len(shared) == 1 and a in shared[0] and b in shared[0] and "each" in shared[0]


def test_pilot_order_without_a_session_is_noted(root, tmp_path, capsys):
    oid = _order(root, "cap", status="delivered")
    logs = tmp_path / "logs"
    _log(logs / "p" / "s.jsonl", _user("nothing here"), _assistant("m", 1, 1, 1, 1))
    rows, notes = _pilot(logs, capsys)
    assert _tokens(rows[oid]) == ["-", "-", "-", "-"]
    assert any(oid in n and "no session" in n for n in notes)


def test_pilot_missing_logs_folder(root, tmp_path, capsys):
    oid = _order(root, "cap", status="delivered")
    rows, notes = _pilot(tmp_path / "nowhere", capsys)
    assert _tokens(rows[oid]) == ["-", "-", "-", "-"]
    assert len(notes) == 1 and "nowhere" in notes[0]


def test_pilot_subagents(root, tmp_path, capsys):
    a = _order(root, "cap", status="delivered")
    b = _order(root, "hook", status="delivered")
    logs = tmp_path / "logs"
    # session s1 works on a: its sub-agents count for a even when they never name the folder
    _log(logs / "p" / "s1.jsonl", _user(f"orders/{a}"), _assistant("p1", 1, 0, 0, 0))
    _log(logs / "p" / "s1" / "subagents" / "agent-x.jsonl", _user("search the code"), _assistant("x1", 10, 0, 0, 0))
    (logs / "p" / "s1" / "subagents" / "agent-x.meta.json").write_text("{}", encoding="utf-8")
    # session s2 names no order, its sub-agent works on b
    _log(logs / "p" / "s2.jsonl", _user("hello"), _assistant("p2", 1000, 0, 0, 0))
    _log(logs / "p" / "s2" / "subagents" / "agent-y.jsonl", _user(f"orders/{b}/brief.md"), _assistant("y1", 100, 0, 0, 0))
    rows, notes = _pilot(logs, capsys)
    assert _tokens(rows[a])[0] == "11"
    assert _tokens(rows[b])[0] == "100"
    assert notes == []


def test_pilot_subagent_of_a_shared_session_not_noted_twice(root, tmp_path, capsys):
    a = _order(root, "cap", status="delivered")
    b = _order(root, "hook", status="delivered")
    logs = tmp_path / "logs"
    _log(logs / "p" / "s1.jsonl", _user(f"orders/{a} orders/{b}"), _assistant("p1", 1, 0, 0, 0))
    _log(logs / "p" / "s1" / "subagents" / "agent-x.jsonl", _assistant("x1", 10, 0, 0, 0))
    rows, notes = _pilot(logs, capsys)
    assert _tokens(rows[a])[0] == _tokens(rows[b])[0] == "11"
    assert len([n for n in notes if "s1" in n]) == 1


def test_pilot_skips_bad_lines(root, tmp_path, capsys):
    oid = _order(root, "cap", status="delivered")
    logs = tmp_path / "logs"
    bad = ("not json", '{"type": "assistant", "message": {"id": "t", "usage": {"input_tokens": 9',  # cut off
           json.dumps({"type": "assistant", "message": {"id": "u", "usage": "lots"}}),
           json.dumps({"type": "assistant", "message": "text"}),
           json.dumps(["a", "list"]),
           json.dumps(_assistant("v", "many", None, True, 2.5)))
    _log(logs / "p" / "s.jsonl", _user(f"orders/{oid}"), _assistant("m", 1, 2, 3, 4), raw=bad)
    (logs / "p" / "binary.jsonl").write_bytes(b"\xff\xfe\x00garbage orders/" + oid.encode() + b"\n")
    rows, _ = _pilot(logs, capsys)
    assert _tokens(rows[oid]) == ["1", "2", "3", "4"]


def test_pilot_counts_only_assistant_usage(root, tmp_path, capsys):
    oid = _order(root, "cap", status="delivered")
    logs = tmp_path / "logs"
    other = _assistant("u1", 50, 50, 50, 50)
    other["type"] = "user"
    _log(logs / "p" / "s.jsonl", _user(f"orders/{oid}"), other, _assistant("m", 1, 1, 1, 1))
    rows, _ = _pilot(logs, capsys)
    assert _tokens(rows[oid]) == ["1", "1", "1", "1"]


def test_pilot_default_logs_folder(root, tmp_path, monkeypatch, capsys):
    oid = _order(root, "cap", status="delivered")
    home = tmp_path / "home"
    _log(home / ".claude" / "projects" / "p" / "s.jsonl", _user(f"orders/{oid}"), _assistant("m", 7, 7, 7, 7))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    assert main(["order", "pilot"]) == 0
    row = next(ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(oid))
    assert _tokens(row) == ["7", "7", "7", "7"]


def test_scan_ignores_files_outside_the_layout(tmp_path):
    logs = tmp_path / "logs"
    _log(logs / "top.jsonl", _user("orders/x"), _assistant("a", 1, 1, 1, 1))              # not in a project folder
    _log(logs / "p" / "s" / "tool-results" / "r.jsonl", _user("orders/x"), _assistant("b", 1, 1, 1, 1))
    scan = pilot.scan(logs, ["x"])
    assert scan.tokens == {}


# --- the order's part of a session ---------------------------------------------------------------

def _at(entry: dict, when: str) -> dict:
    """The entry with a log timestamp (UTC, as Claude Code writes it)."""
    return {**entry, "timestamp": when}


def test_pilot_counts_a_session_only_from_the_first_mention(root, tmp_path, capsys):
    """A long session that did other work first: only the messages from the order's first mention count."""
    oid = _order(root, "cap", status="delivered", delivered_on=date(2026, 12, 12))
    logs = tmp_path / "logs"
    _log(logs / "p" / "long.jsonl",
         _assistant("before", 1000, 1000, 1000, 1000),
         _user(f"open orders/{oid}/brief.md"),
         _assistant("during", 1, 2, 3, 4),
         _user("back to something else"),
         _assistant("after-but-same-day", 10, 10, 10, 10))
    rows, _ = _pilot(logs, capsys)
    assert _tokens(rows[oid]) == ["11", "12", "13", "14"]


def test_pilot_stops_counting_after_the_delivery_day(root, tmp_path, capsys):
    oid = _order(root, "cap", status="delivered", delivered_on=date(2026, 12, 12))
    logs = tmp_path / "logs"
    _log(logs / "p" / "s.jsonl",
         _at(_user(f"orders/{oid}"), "2026-12-11T09:00:00Z"),
         _at(_assistant("m1", 1, 1, 1, 1), "2026-12-11T09:01:00Z"),
         _at(_assistant("m2", 2, 2, 2, 2), "2026-12-12T12:00:00Z"),
         _at(_assistant("later", 500, 500, 500, 500), "2026-12-15T12:00:00Z"))
    rows, _ = _pilot(logs, capsys)
    assert _tokens(rows[oid]) == ["3", "3", "3", "3"]


def test_pilot_subagent_counts_from_its_parents_first_mention(root, tmp_path, capsys):
    oid = _order(root, "cap", status="delivered", delivered_on=date(2026, 12, 12))
    logs = tmp_path / "logs"
    _log(logs / "p" / "s1.jsonl",
         _at(_assistant("p0", 100, 0, 0, 0), "2026-12-11T08:00:00Z"),
         _at(_user(f"orders/{oid}"), "2026-12-11T09:00:00Z"),
         _at(_assistant("p1", 1, 0, 0, 0), "2026-12-11T09:01:00Z"))
    _log(logs / "p" / "s1" / "subagents" / "agent-early.jsonl",
         _at(_assistant("e1", 1000, 0, 0, 0), "2026-12-11T08:30:00Z"))
    _log(logs / "p" / "s1" / "subagents" / "agent-late.jsonl",
         _at(_assistant("l1", 10, 0, 0, 0), "2026-12-11T10:00:00Z"))
    rows, _ = _pilot(logs, capsys)
    assert _tokens(rows[oid])[0] == "11"
