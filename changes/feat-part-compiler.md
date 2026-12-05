### Added
- Role map sidecar `out/<name>.roles.json` for a single part built with `--print-ready`: every face of the part (every region of a mesh part) gets a role (`bed`, `mating`, `thread`, `cosmetic`, `hidden`, `seam`) and a range of triangles in the 3MF, whose triangles are now written in role order; mating and thread faces carry a reinforce zone (`printer.toml [rules] zone_margin_mm`) flagged when it reaches a cosmetic face. The build report gains a "Roles" line with the area per role. Parts in pieces, kits and parts over 300 000 triangles get no role map.
- Print manifest: the optional top-level key `"roles"` names the role map (schema stays 1, absent without a role map).
- Seam channel `cadlib.seams.seam_channel(height, p)`: a vertical square groove (width and depth 3 nozzle widths by default, under 2 refused) whose walls the role map tags `seam`; place it with `.at(loc)`, which records where its walls went (`roles.mark_at`, a positional mark that ranks as a helper mark).

### Follow-up
- Switch `calibration/quality-seam` to `cadlib.seams` once cad-workshop PR #61 lands in `dev`.
