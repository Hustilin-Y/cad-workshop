# Pilot metrics per order (short design)

Approved by the owner 2026-12-10.

## Intent

The order-readiness roadmap ends in a pilot: three to five orders from people the owner knows. Per
order it measures the time, the tokens, the prints until the part fits and the customer's verdict;
these numbers decide what of C7 to C9 is needed. `cad.py order` records none of them today.

## Decided

- Time: the calendar days from `created` to `delivered_on` (automatic) plus the owner's own hours,
  entered at the end (`owner_hours`).
- Tokens: automatic, from the Claude Code session logs on the PC (`~/.claude/projects/*/*.jsonl`):
  the sessions that touched the order's folder `orders/<id>`, summed per kind (input, output, cache
  read, cache write), each assistant message counted once. Sessions of the assistant on the server
  are not counted; a session that touched two orders counts for both and the report says so.
- Prints until fit: `fit_print`, the bambu-mcp print id that fitted, recorded by `order fit`; the
  count is its 1-based place in the order's `prints` list (probes are prints too). cad-workshop still
  never talks to bambu-mcp: Claude fills `prints` as today.
- Verdict: the customer's words, recorded by `order deliver`.

## Interface

- `brief.md` front matter, new keys: `delivered_on = ""`, `owner_hours = 0`, `fit_print = 0`,
  `verdict = ""`.
- `cad.py order fit <id> <print>`: the print must be in `prints` (refuse otherwise, exit 2).
- `cad.py order deliver <id> --verdict "..." [--hours H]`: status `delivered`, `delivered_on` today,
  `verdict`, `owner_hours`. Refuses without an approval (`approved_on`), as printing does.
- `cad.py order pilot [--logs DIR]`: one row per delivered order: id, days, owner hours, tokens
  (in, out, cache read, cache write), prints to fit (`-` when no `fit_print`), verdict; then the
  notes (shared sessions, orders with no session found).

## Left to the builder

Log parsing details (the JSONL shape, deduplication by message id), output formatting, test fixtures
(a fake logs directory). `orders/` stays local, never committed.
