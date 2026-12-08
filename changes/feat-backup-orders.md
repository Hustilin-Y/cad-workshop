### Added
- Order records: `uv run cad.py order new <slug> [--customer NAME]` opens `orders/<yyyy-mm-dd>-<slug>/` with `brief.md` (a TOML front matter of status, customer, contact, deadline, quantity, material, colour, `quote_uah`, `approved_on`, part folders and bambu-mcp job and print ids, then sections for the need, measurements, photos, revisions, quote, approval, delivery and notes), the questions and the measure sheet, and empty `photos/` and `files/`. `uv run cad.py order list` prints id, status, customer, deadline and parts, showing a broken brief as `?` with the reason and marking an unknown status. Code in `cadlib/orders.py`.
- Order templates in `templates/order/`: `questions.md` (common questions and a section per part type: fits onto an object, mount or bracket, replacement of a broken part, box or enclosure, organiser or Gridfinity, sign or name plate, pot or vase, plus what we do not print) and `measure-sheet.md` (for the customer: tools, inside and outside diameters, depth, hole spacing, three readings in mm, photos with a ruler, ranges that catch a wrong unit). Each order keeps its own copy.

- Design for the backup (C6), orders (C1) and the brief and measurement sheet (C2): `docs/superpowers/specs/2026-12-09-backup-and-orders-design.md`. The backup itself lives in the separate repository `workshop-backup`, since this one never goes online.

### Changed
- `orders/` is gitignored: customer data never reaches the repository.
- Roadmap: order readiness C1, C2 and C6 built.
