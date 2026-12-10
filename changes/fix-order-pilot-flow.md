### Fixed
- `order pilot` counts only the order's part of a session: messages from the first line that names `orders/<id>` (a sub-agent's from the time its parent first named it) to the end of the delivery day. A long session that also did other work used to count whole: a dry-run order of 1.5 hours showed 679 million cache-read tokens.
- `order quote` after the customer's yes (`approved_on`) keeps the approved price: it shows the difference and writes nothing, unless `--force`.

### Changed
- The brief template asks for sizes and the colour in the customer's language: the approval sheet shows them as written.
