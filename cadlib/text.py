"""Lettering on parts: the same font on any OS, and any font the owner adds.

build123d asks for the system Arial by default. Linux has none, and OCCT silently takes a single-line
font that gives an open mesh. So the default font comes from matplotlib: DejaVu Sans Bold
(free licence, Cyrillic included), installed with the project's dependencies. The bold weight
prints cleaner: the regular weight's thin strokes are one line wide with a 0.4 nozzle.

Other fonts (a .ttf or .otf from Google Fonts and the like) go into `fonts/` when their licence lets
anyone share them (SIL OFL, Apache, Ubuntu Font Licence: committed, so the server has them too), or
into `fonts/local/` otherwise (gitignored, on this PC and in its backup only). `label(..., font=name)`
finds one by its file name or its family name. Nothing here downloads a font: the workshop never goes
online.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path

from build123d import Align, Sketch, Text

FONT_FILE = "DejaVuSans-Bold.ttf"
FONT_SUFFIXES = (".ttf", ".otf")
FONTS_DIR = Path(__file__).resolve().parent.parent / "fonts"
LOCAL_DIR = FONTS_DIR / "local"
OPEN_LICENCES = ("open font license", "ofl", "apache", "ubuntu font licence", "ubuntu font license",
                 "public domain", "cc0")
UKRAINIAN = "ҐґЄєІіЇї"


def font_path(font: str | None = None) -> Path:
    """The font file for `font` (None: DejaVu Sans Bold from matplotlib, without importing it)."""
    if font:
        return find_font(font).path
    return _default_font()


def _occt_path(path: Path) -> Path:
    """`path`, or a copy of it at an ASCII path: OCCT cannot open a font file whose path has other
    letters (a Cyrillic file or folder name) and silently takes Arial instead (on Linux, an open
    single-line font). ValueError when no ASCII place is at hand."""
    import hashlib
    import shutil
    import tempfile

    if str(path).isascii():
        return path
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    for base in (Path(tempfile.gettempdir()), FONTS_DIR.parent / ".cache"):
        target = base / "cad-workshop-fonts" / f"{digest}{path.suffix.lower()}"
        if str(target).isascii():
            if not target.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
            return target
    raise ValueError(f"{path}: the font's path has non-Latin letters and there is no Latin-only folder "
                     "to copy it to: rename it")


def _default_font() -> Path:
    spec = find_spec("matplotlib")
    if spec is None or not spec.submodule_search_locations:
        raise RuntimeError("matplotlib is not installed: uv sync")
    path = Path(spec.submodule_search_locations[0]) / "mpl-data" / "fonts" / "ttf" / FONT_FILE
    if not path.is_file():
        raise RuntimeError(f"no font at {path}")
    return path


def label(txt: str, size_mm: float, align: tuple[Align, Align] = (Align.CENTER, Align.CENTER),
          font: str | None = None) -> Sketch:
    """Flat lettering size_mm high; then extrude it to the relief height, or subtract it.
    `font`: a font in fonts/ or fonts/local/ by file or family name (`cad.py fonts` lists them)."""
    return Text(txt, font_size=size_mm, font_path=str(_occt_path(font_path(font))), align=align)


@dataclass(frozen=True)
class FontInfo:
    path: Path
    family: str
    style: str
    licence: str        # the font's own licence text or URL, "" when it names none
    local: bool         # in fonts/local/ (not committed)

    @property
    def open(self) -> bool:
        low = self.licence.lower()
        return any(word in low for word in OPEN_LICENCES)

    @property
    def ukrainian(self) -> bool:
        return not missing_glyphs(UKRAINIAN, self.path)


def _name(font, *ids: int) -> str:
    table = font["name"]
    for name_id in ids:
        record = table.getDebugName(name_id)
        if record:
            return record.strip()
    return ""


def read_font(path: Path) -> FontInfo:
    """A font file's family, style and licence from its name table. ValueError for a file that is
    not a font."""
    from fontTools.ttLib import TTFont, TTLibError

    try:
        font = TTFont(str(path), lazy=True)
    except (TTLibError, OSError) as e:
        raise ValueError(f"{path.name}: not a font ({e})") from e
    licence = _name(font, 13) or _name(font, 14)
    return FontInfo(path, _name(font, 16, 1) or path.stem, _name(font, 17, 2) or "Regular", licence,
                    path.parent == LOCAL_DIR)


def list_fonts() -> list[FontInfo]:
    """Every font in fonts/ and fonts/local/, committed ones first, by family and style."""
    out = []
    for folder in (FONTS_DIR, LOCAL_DIR):
        if folder.is_dir():
            for path in sorted(folder.iterdir()):
                if path.suffix.lower() in FONT_SUFFIXES and path.is_file():
                    out.append(read_font(path))
    return out


def find_font(name: str) -> FontInfo:
    """A font by its file name (with or without the extension) or its family name, case ignored;
    a family with several styles gives its Bold, else Regular, else the first. ValueError names the
    fonts there are."""
    fonts = list_fonts()
    key = name.strip().lower()
    for f in fonts:
        if key in (f.path.name.lower(), f.path.stem.lower()):
            return f
    family = [f for f in fonts if f.family.lower() == key]
    for style in ("bold", "regular"):
        for f in family:
            if f.style.lower() == style:
                return f
    if family:
        return family[0]
    have = ", ".join(sorted({f.family for f in fonts})) or "none"
    raise ValueError(f"no font {name!r} in fonts/ or fonts/local/ (there are: {have}); "
                     "put its .ttf or .otf there, `cad.py fonts` lists them")


@lru_cache(maxsize=16)
def _cmap(path: Path) -> frozenset[int]:
    from fontTools.ttLib import TTFont

    return frozenset(TTFont(str(path), lazy=True).getBestCmap())


def missing_glyphs(text: str, path: Path | None = None) -> list[str]:
    """The characters of `text` the font at `path` (default: DejaVu Sans Bold) has no glyph for;
    spaces are fine."""
    have = _cmap(path or font_path())
    return sorted({ch for ch in text if not ch.isspace() and ord(ch) not in have})
