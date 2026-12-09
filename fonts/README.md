# Lettering fonts

`cadlib.text.label(text, height_mm, font="Comfortaa")` takes a font from here by its file name or
family name. Without `font` it uses DejaVu Sans Bold, which comes with matplotlib.

- `fonts/`: fonts whose licence lets anyone share them: SIL Open Font License (most of Google
  Fonts), Apache, Ubuntu Font Licence. They are committed, so a build on the server finds them.
  Put the licence file next to the font (`OFL.txt` from the font's download), as the OFL asks.
- `fonts/local/`: every other font (a bought font, "free for personal use"). Gitignored: it stays on
  this PC and in its backup (workshop-backup), and a build on the server does not have it.

`uv run cad.py fonts` lists them with their licence and whether they have the Ukrainian letters
(many fonts do not), and warns about a font here whose licence is not open. A test fails on one too.
The workshop never downloads a font itself: download the .ttf or .otf and drop it here.
