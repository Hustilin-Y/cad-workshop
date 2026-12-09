### Added
- `cad.py names <folder> <list>`: one model, a list of texts (a .txt, a .csv with several parameters, or a comma list), a copy per value checked as a kit part, all copies in one 3MF on as few plates as fit, one print manifest. Cyrillic names as they are, a missing glyph or a failing copy is named.
- Kits take parts in colours: each is one object of a part per filament, the manifest lists the filaments.
- Lettering fonts: `label(..., font=)` takes any .ttf or .otf from `fonts/` (open licences, committed) or `fonts/local/` (gitignored). `cad.py fonts` lists them with licence and Ukrainian letters and warns about a closed font in `fonts/`. `cad.py names` checks the letters against each copy's font.
