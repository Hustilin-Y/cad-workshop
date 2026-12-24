"""The CAD workshop's CLI: `uv run cad.py <command>`.

  new part <name>   create parts/<name>/ from the template
  new remix <name> <file>  create remix/<name>/, the original in source/ (read-only), then inspect
  build <folder>    build model.py/remix.py: export, preview, checks, report
  preview <path>    only the PNG preview (a model folder or an STL/3MF/STEP file)
  check <file>      checks of any file, including someone else's
  inspect <file>    size, volume, bodies, base, flat faces: before a remix
  orient <path>     best sides to print on, with PNGs and a PRINT_DOWN line
  build --all       build every part, remix and the calibration; one line each
  mesh-preview <folder>  the Mini App's 3D preview from built 3MFs, no rebuild (--all for every folder)
  kit <folder>      every part of a set in one 3MF, a plate each, as <folder>/kit.py lists them
  assembly <folder> the parts of a set put together as in use (kit.py ASSEMBLY): a PNG and a 3D preview
  names <folder> <list>  one model, a copy per text in the list: one 3MF and one manifest
  fonts             the lettering fonts: family, style, licence, Ukrainian letters
  probe <folder>    a fit probe: only the slices around a part's mating and thread faces, printed first
  coupon <feature>  a calibration coupon: hole, press, slide, magnet, thread, leak, bend, shaft, snap, friction,
                    detent, pilot (calibration/coupons/out/)
  order new <slug>  open a customer order: orders/<date>-<slug>/ with brief, questions, measure sheet (--customer NAME)
  order list        every order: id, status, customer, deadline, parts
  order quote <id>  the order's price from printer.toml [pricing], written to quote_uah
  order sheet <id>  the customer's approval sheet; order approve <id> records their yes
  order fit <id> <print>  the print whose part fitted; order deliver <id> --verdict TEXT [--hours H] hands it over
  order pilot       the pilot table: per delivered order the days, owner hours, tokens, prints to fit, verdict
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import io
import importlib.util
import json
import math
import re
import shutil
import stat
import sys
import time
from datetime import date
from pathlib import Path, PureWindowsPath
from types import ModuleType

ENTRY_FILES = ("model.py", "remix.py")


def main(argv: list[str] | None = None) -> int:
    # Without explicit UTF-8, output into a pipe (Git Bash, ssh, an agent) goes out as cp1252 or ASCII and mm³, ×, ° turn into "?".
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    try:
        return args.func(args)
    except UserError as e:
        print(f"Error: {e}")
        return 2


class UserError(Exception):
    """An error the user can act on, shown without a traceback."""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cad.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def profile_flags(p: argparse.ArgumentParser) -> None:
        p.add_argument("--nozzle", type=float, help="nozzle, mm (default from printer.toml)")
        p.add_argument("--material", help="plastic: PLA/PETG/ABS/ASA (default from printer.toml)")

    p = sub.add_parser("new", help="create a part folder from the template")
    new_sub = p.add_subparsers(dest="kind", required=True)
    np_ = new_sub.add_parser("part", help="a part from scratch: parts/<name>/")
    np_.add_argument("name")
    np_.set_defaults(func=cmd_new_part)
    nr = new_sub.add_parser("remix", help="a remix of someone else's model: remix/<name>/, the original is copied into source/")
    nr.add_argument("name")
    nr.add_argument("file", type=Path)
    nr.set_defaults(func=cmd_new_remix)

    def set_flag(p: argparse.ArgumentParser) -> None:
        p.add_argument("--set", action="append", metavar="NAME=VALUE",
                       help="override a model parameter for this run, e.g. --set WIDTH=45 --set LOGO=False "
                            "(a shared module's: --set hanger.ROUND_R=2); the model file is not changed")

    p = sub.add_parser("build", help="build a model")
    p.add_argument("path", type=Path, nargs="?")
    p.add_argument("--all", action="store_true", help="build every part, remix and the calibration")
    p.add_argument("--section", choices=("x", "y", "z"), help="add a section to the preview (through the centre)")
    p.add_argument("--print-ready", action="store_true",
                   help="export STL/3MF turned for printing (PRINT_DOWN on the bed); STEP keeps the design orientation")
    p.add_argument("--fea", action="store_true",
                   help="also check a part with LOADS by FEA (minutes, cached; needs uv sync --group fea)")
    p.add_argument("--topo", action="store_true",
                   help="a load-driven part (cadlib.topology): run the full optimisation (minutes) instead of "
                        "the preliminary one, and freeze it in topology.npz")
    set_flag(p)
    profile_flags(p)
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("probe", help="a fit probe: the part cut to its mating and thread zones, to print before the part")
    p.add_argument("path", type=Path, help="the model folder")
    p.add_argument("--margin", type=float, default=0.0,
                   help="mm added around each zone, beyond printer.toml's zone_margin_mm (default 0)")
    p.add_argument("--height", type=float,
                   help="keep only the lowest so many mm of each piece as printed (a long thread: a few turns)")
    set_flag(p)
    profile_flags(p)
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("kit", help="every part of a set in one 3MF, plate by plate (from <folder>/kit.py)")
    p.add_argument("path", type=Path, help="the folder with kit.py")
    profile_flags(p)
    p.set_defaults(func=cmd_kit)

    p = sub.add_parser("names", help="one model, a list of texts: a copy per value in one 3MF and one manifest")
    p.add_argument("path", type=Path, help="the part folder")
    p.add_argument("list", help="a .txt file (one value per line), a .csv file (a header of parameters) "
                                "or values separated by commas")
    p.add_argument("--param", metavar="NAME", help="the model parameter that takes the text "
                                                   "(default: the model's TEXT_PARAM)")
    profile_flags(p)
    set_flag(p)
    p.set_defaults(func=cmd_names)

    p = sub.add_parser("fonts", help="the lettering fonts in fonts/ and fonts/local/: family, style, licence, Ukrainian letters")
    p.set_defaults(func=cmd_fonts)

    p = sub.add_parser("assembly", help="the parts of a set put together as in use: a PNG and a 3D preview (from <folder>/kit.py ASSEMBLY)")
    p.add_argument("path", type=Path, help="the folder with kit.py")
    profile_flags(p)
    p.set_defaults(func=cmd_assembly)

    p = sub.add_parser("preview", help="only the preview")
    p.add_argument("path", type=Path)
    p.add_argument("--section", choices=("x", "y", "z"))
    p.add_argument("--out", type=Path, help="where to put the PNG")
    set_flag(p)
    profile_flags(p)
    p.set_defaults(func=cmd_preview)

    p = sub.add_parser("mesh-preview", help="the Mini App's 3D preview (out/<name>.preview.bin) from built 3MFs, no rebuild")
    p.add_argument("path", type=Path, nargs="?", help="a model folder")
    p.add_argument("--all", action="store_true", help="every part, remix and calibration folder")
    p.set_defaults(func=cmd_mesh_preview)

    p = sub.add_parser("orient", help="best sides to print on")
    p.add_argument("path", type=Path, help="a model folder or an STL/3MF/STEP file")
    p.add_argument("--top", type=int, default=3, help="how many orientations to show (default 3)")
    p.add_argument("--no-png", action="store_true", help="skip the preview of each orientation")
    set_flag(p)
    profile_flags(p)
    p.set_defaults(func=cmd_orient)

    p = sub.add_parser("check", help="check a file")
    p.add_argument("file", type=Path)
    p.add_argument("--bodies", type=int, default=1, help="expected number of bodies")
    p.add_argument("--down", help="which side of the model goes on the bed: +x/-x/+y/-y/+z/-z (default -z, as in the file)")
    profile_flags(p)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("coupon", help="a calibration coupon: a labelled step series of one fit")
    p.add_argument("feature", help="hole, press, slide, magnet, thread, leak, bend, shaft, snap, friction, detent, "
                                   "pilot (cadlib.coupon FEATURES)")
    p.add_argument("--from", dest="start", type=float, help="first value on the diameter, mm")
    p.add_argument("--to", dest="stop", type=float, help="last value on the diameter, mm")
    p.add_argument("--step", type=float, help="step, mm")
    p.add_argument("--d", type=float, help="nominal diameter, mm (magnet: a measured magnet, with --h)")
    p.add_argument("--h", type=float, help="a measured magnet's height, mm (with --d)")
    p.add_argument("--size", help="thread: M6…M12; magnet: nominal DxH sizes, comma-separated (default 5x4,6x2,10x3); "
                                  "shaft: a cadlib.shafts name (default pot-6d)")
    p.add_argument("--series", help="bend: A (lying), B (standing), C (solid lying); default A")
    p.add_argument("--print-ready", action="store_true", help="also write the print manifest")
    profile_flags(p)
    p.set_defaults(func=cmd_coupon)

    p = sub.add_parser("order", help="customer orders in orders/ (local only, never committed)")
    order_sub = p.add_subparsers(dest="action", required=True)
    on = order_sub.add_parser("new", help="open an order: orders/<yyyy-mm-dd>-<slug>/ from templates/order/")
    on.add_argument("slug", help="lowercase Latin letters, digits and hyphens, e.g. hose-cap")
    on.add_argument("--customer", default="", help="the customer's name for brief.md")
    on.set_defaults(func=cmd_order_new)
    ol = order_sub.add_parser("list", help="every order: id, status, customer, deadline, parts")
    ol.set_defaults(func=cmd_order_list)
    osh = order_sub.add_parser("sheet", help="the customer's approval sheet: approval-<date>[-N].png and its .json "
                                                "record in the order's folder")
    osh.add_argument("id", help="the order's folder name under orders/")
    osh.set_defaults(func=cmd_order_sheet)
    oap = order_sub.add_parser("approve", help="record the customer's yes to the newest sheet: status printing, "
                                                "approved_on, the sheet's model hashes")
    oap.add_argument("id", help="the order's folder name under orders/")
    oap.add_argument("--words", default="", help="the customer's yes in their words, kept in the brief")
    oap.set_defaults(func=cmd_order_approve)
    oq = order_sub.add_parser("quote", help="the order's price from printer.toml [pricing]: design level, print cost "
                                            "with a margin, hardware, finishing, minimum, rush; written to quote_uah")
    oq.add_argument("id", help="the order's folder name under orders/")
    oq.add_argument("--dry-run", action="store_true", help="print the breakdown, write nothing")
    oq.add_argument("--force", action="store_true",
                    help="write the new price into an order the customer has approved (then send a new sheet)")
    oq.set_defaults(func=cmd_order_quote)
    of = order_sub.add_parser("fit", help="record the print whose part fitted (one of the brief's prints): fit_print")
    of.add_argument("id", help="the order's folder name under orders/")
    of.add_argument("print", help="the bambu-mcp print id, as in the brief's prints")
    of.set_defaults(func=cmd_order_fit)
    od = order_sub.add_parser("deliver", help="hand the order over: status delivered, delivered_on, the customer's "
                                              "verdict and the owner's hours")
    od.add_argument("id", help="the order's folder name under orders/")
    od.add_argument("--verdict", required=True, help="the customer's words on the result")
    od.add_argument("--hours", type=float, help="the owner's own hours on the order (kept when not given)")
    od.set_defaults(func=cmd_order_deliver)
    op = order_sub.add_parser("pilot", help="per delivered order: days, owner hours, Claude Code tokens, prints to "
                                            "fit, verdict; then notes")
    op.add_argument("--logs", type=Path, help="Claude Code's session logs (default ~/.claude/projects)")
    op.set_defaults(func=cmd_order_pilot)

    p = sub.add_parser("inspect", help="a summary of a file")
    p.add_argument("file", type=Path)
    p.set_defaults(func=cmd_inspect)
    return parser


# --- a model from a folder --------------------------------------------------


def load_model(folder: Path) -> ModuleType:
    folder = folder.resolve()
    if not folder.is_dir():
        raise UserError(f"{folder} is not a folder; build expects parts/<name> or remix/<name>")
    entry = next((folder / f for f in ENTRY_FILES if (folder / f).exists()), None)
    if entry is None:
        raise UserError(f"no {' or '.join(ENTRY_FILES)} in {folder}")
    spec = importlib.util.spec_from_file_location(f"cadmodel_{folder.name.replace('-', '_')}", entry)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except SyntaxError as e:
        raise UserError(f"{e.filename or entry.name}, line {e.lineno}: {e.msg}") from e
    if not hasattr(module, "build"):
        raise UserError(f"{entry.name} has no build(p) function")
    return module


# Declarations a model may leave out but --set can still give (cadlib.service).
OPTIONAL_SETTINGS = ("ENVIRONMENT", "SERVICE_TEMP_C", "COPIES", "COPIES_GAP", "COPIES_STAGGER")
_ABSENT = object()


def apply_overrides(module: ModuleType, items: list[str] | None):
    """--set NAME=VALUE: change UPPER_CASE parameters of the model (or of a module it holds, as
    hanger.ROUND_R) for one run. Values are Python literals (45, 0.3, False, "text", (1, 2));
    anything else is taken as text. Returns a function that puts the old values back.

    A value computed from a set parameter at import (TOTAL = WIDTH + 2 * WALL at module level) is
    computed again from the new value, its line run once more in source order; a name also given
    with --set keeps the given value.
    """
    saved = []
    names: dict[ModuleType, set[str]] = {}
    try:
        for item in items or []:
            name, sep, raw = item.partition("=")
            name = name.strip()
            if not sep or not name:
                raise UserError(f"--set {item!r}: expected NAME=VALUE")
            target, attr = module, name
            if "." in name:
                owner, attr = name.rsplit(".", 1)
                target = getattr(module, owner, None)
                if not isinstance(target, ModuleType):
                    raise UserError(f"--set {name}: the model has no module {owner!r}")
            optional = target is module and attr in OPTIONAL_SETTINGS
            if not attr.isupper() or not (hasattr(target, attr) or optional):
                raise UserError(f"--set {name}: no parameter {attr} in {getattr(target, '__name__', 'the model')}")
            try:
                value = ast.literal_eval(raw.strip())
            except (ValueError, SyntaxError):
                value = raw.strip()
            saved.append((target, attr, getattr(target, attr, _ABSENT)))
            names.setdefault(target, set()).add(attr)
            setattr(target, attr, value)
            was = "not set" if saved[-1][2] is _ABSENT else repr(saved[-1][2])
            print(f"  set {name} = {value!r} (was {was})")
        for target, attrs in names.items():
            _recompute(target, attrs, saved)
    except Exception:
        _restore(saved)
        raise
    return lambda: _restore(saved)


def _recompute(target: ModuleType, attrs: set[str], saved: list) -> None:
    """Runs again the module-level lines that compute an UPPER_CASE name from the set ones."""
    given = {a: getattr(target, a) for a in attrs}
    for node, names in _derived(target, attrs):
        old = {n: getattr(target, n, _ABSENT) for n in names}
        saved.extend((target, n, v) for n, v in old.items())
        try:
            exec(compile(ast.Module([node], type_ignores=[]), str(target.__file__), "exec"), target.__dict__)
        except Exception as e:
            where = getattr(target, "__name__", "the model")
            raise UserError(f"--set: {where} line {node.lineno} computes {', '.join(names)} from a set value "
                            f"and failed on the new one ({type(e).__name__}: {e}); set {', '.join(names)} too") from e
        for a, v in given.items():  # a line like `A, B = ...` must not undo a value given with --set
            setattr(target, a, v)
        for n in names:
            was = "not set" if old[n] is _ABSENT else repr(old[n])
            print(f"  recomputed {n} = {getattr(target, n)!r} (was {was})")


def derived_from(module: ModuleType, changed: set[str]) -> dict[str, tuple[int, set[str]]]:
    """UPPER_CASE module-level names whose value is computed at import from one of `changed`, directly
    or through another such name: {name: (line, the changed names behind it)}. Read from the source."""
    found: dict[str, tuple[int, set[str]]] = {}
    _derived(module, changed, found)
    return found


def _derived(module: ModuleType, changed: set[str], found: dict | None = None) -> list[tuple[ast.stmt, list[str]]]:
    """The module-level statements behind derived_from, in source order, each with its UPPER_CASE names."""
    found = {} if found is None else found
    out: list[tuple[ast.stmt, list[str]]] = []
    try:
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, TypeError, ValueError):
        return out
    for node in tree.body:  # in source order, so a chain A -> B -> C resolves in one pass
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        uses = {n.id for n in ast.walk(value) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            uses.add(node.target.id)
        src = set(uses & changed)
        for u in uses & found.keys():
            src |= found[u][1]
        if not src:
            continue
        hit = []
        for t in targets:
            for n in ast.walk(t):
                if isinstance(n, ast.Name) and n.id.isupper() and n.id not in changed:
                    found[n.id] = (node.lineno, src)
                    hit.append(n.id)
        if hit:
            out.append((node, hit))
    return out


def _restore(saved) -> None:
    for target, attr, value in reversed(saved):
        if value is _ABSENT:
            delattr(target, attr)
        else:
            setattr(target, attr, value)


def run_model(module: ModuleType, profile):
    """Calls the model's build(p); the result is a build123d solid or a trimesh mesh, or a list of
    pieces [(name, solid or mesh, count), ...] for a part printed in several pieces."""
    import trimesh
    from build123d import Shape

    try:
        result = module.build(profile)
    except ValueError as e:
        # A model's _validate(p) and cadlib.mesh operations explain the error in words; a traceback only gets in the way.
        raise UserError(f"the model did not build: {e}") from e
    if isinstance(result, list):
        return _check_pieces(result)
    if isinstance(result, dict):
        return _check_colours(result)
    if not isinstance(result, (Shape, trimesh.Trimesh)):
        raise UserError(f"build() returned {type(result).__name__}, expected a build123d solid or a trimesh.Trimesh")
    return result


def _whole(result, command: str):
    """A model's result as one body for a command that draws or turns the part: a part in colours is
    fused (cadlib.colours.union), a part in pieces is refused (each piece prints on its own)."""
    if isinstance(result, list):
        raise UserError(f"{command} does not take a part in pieces: `build` draws and checks each piece, "
                        "or make a piece a model of its own")
    if isinstance(result, dict):
        from cadlib import colours

        return colours.union(list(result.values()))
    return result


def _check_colours(result: dict) -> dict:
    """A part in colours (cadlib.colours): {colour name: build123d solid}."""
    from build123d import Shape

    if not result:
        raise UserError("build() returned an empty dict of colours")
    for key, body in result.items():
        if not isinstance(key, str) or not isinstance(body, Shape):
            raise UserError(f"build() colour {key!r:.40}: expected a name and a build123d solid "
                            "(a mesh part cannot be split into colours yet)")
    return result


def _check_pieces(result: list) -> list:
    import trimesh
    from build123d import Shape

    if not result:
        raise UserError("build() returned an empty list of pieces")
    seen = set()
    for item in result:
        ok = (isinstance(item, tuple) and len(item) == 3 and isinstance(item[0], str)
              and isinstance(item[1], (Shape, trimesh.Trimesh)) and isinstance(item[2], int) and item[2] >= 1)
        if not ok:
            raise UserError(f"build() piece {item!r:.80}: expected (name, solid or mesh, count ≥ 1)")
        if not NAME_RE.match(item[0]) or item[0] in seen:
            raise UserError(f"build() piece name {item[0]!r}: lowercase letters, digits and hyphens, each once")
        seen.add(item[0])
    return result


def _profile(args):
    from cadlib.config import load_profile

    try:
        return load_profile(nozzle=args.nozzle, material=args.material)
    except ValueError as e:
        raise UserError(str(e)) from e


# --- commands ---------------------------------------------------------------

ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT / "templates"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _render_template(src: Path, dst: Path, name: str, extra: dict[str, str] | None = None) -> None:
    text = src.read_text(encoding="utf-8").replace("{{name}}", name).replace("{{date}}", date.today().isoformat())
    if extra:   # one pass: a value (a downloaded file's name) is never scanned for other keys
        text = re.sub("|".join(map(re.escape, extra)), lambda m: extra[m.group(0)], text)
    dst.write_text(text, encoding="utf-8")


def _new_folder(kind_dir: str, name: str) -> Path:
    if not NAME_RE.match(name):
        raise UserError(f"name {name!r}: lowercase Latin letters, digits and hyphens only (e.g. wall-hook)")
    folder = ROOT / kind_dir / name
    if folder.exists():
        raise UserError(f"{_rel(folder)} already exists")
    folder.mkdir(parents=True)
    return folder


def cmd_new_part(args) -> int:
    folder = _new_folder("parts", args.name)
    _render_template(TEMPLATES / "part_model.py", folder / "model.py", args.name)
    _render_template(TEMPLATES / "part_README.md", folder / "README.md", args.name)
    print(f"Created: {_rel(folder)}  (model.py, README.md)")
    print(f"Next: fill in the parameters in model.py and `uv run cad.py build {_rel(folder)}`")
    return 0


def cmd_order_new(args) -> int:
    from cadlib import orders

    try:
        folder = orders.create(ROOT / "orders", TEMPLATES / "order", args.slug, args.customer)
    except orders.OrderError as e:
        raise UserError(str(e)) from e
    print(f"Created: {_rel(folder)}  ({orders.BRIEF}, {', '.join(orders.COPIED)}, {'/, '.join(orders.SUBFOLDERS)}/)")
    print(f"Next: ask the questions in questions.md for the part type, send measure-sheet.md to the customer, "
          f"and fill in {orders.BRIEF} (customer, contact, need, deadline)")
    return 0


def cmd_order_list(args) -> int:
    from cadlib import orders

    rows = orders.list_orders(ROOT / "orders")
    if not rows:
        print("No orders yet: `uv run cad.py order new <slug>` opens one.")
        return 0
    for line in orders.format_table(rows):
        print(line)
    return 0


def _today() -> date:
    return date.today()


def _order_brief(order_id: str) -> tuple[Path, str]:
    from cadlib import orders

    folder = ROOT / "orders" / order_id
    brief = folder / orders.BRIEF
    if not order_id or not brief.is_file():
        raise UserError(f"no order {order_id} (cad.py order list)")
    return folder, brief.read_bytes().decode("utf-8")  # bytes: line endings stay as they are


def _write_brief(folder: Path, text: str) -> None:
    from cadlib import orders

    with open(folder / orders.BRIEF, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _order_parts(meta: dict) -> list[str]:
    """The brief's `parts` checked: a list of strings inside ROOT, no two with the same folder name."""
    from cadlib import orders

    raw = meta.get("parts") or []
    if not isinstance(raw, list) or not all(isinstance(p, str) for p in raw):
        raise UserError(f"{orders.BRIEF}: parts must be a list, e.g. [\"parts/cap\"]")
    root = ROOT.resolve()
    seen: dict[str, str] = {}
    for part in raw:
        # Absolute on either system: a brief written on Windows (C:/...) is read on the Linux server too.
        absolute = PureWindowsPath(part).is_absolute() or PureWindowsPath(part).drive or part.startswith(("/", "\\"))
        if not part.strip() or absolute or not (root / part).resolve().is_relative_to(root):
            raise UserError(f"{orders.BRIEF}: part {part!r} is outside the project (use a folder like parts/cap)")
        name = Path(part).name
        if name in seen:
            raise UserError(f"{orders.BRIEF}: parts {seen[name]} and {part} have the same folder name {name!r}")
        seen[name] = part
    return list(raw)


def _sheet_deadline(value) -> date:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            pass
    raise UserError("brief.md: deadline is empty or not a date (write 2026-12-31)")


def _part_mesh(module, profile, pieces: bool = False):
    """The model's mesh, or with `pieces` [(mesh, copies), ...]: one per piece of a part in pieces."""
    import trimesh

    from cadlib.export import shape_to_mesh

    def mesh_of(body):
        if isinstance(body, dict):
            return trimesh.util.concatenate([shape_to_mesh(s) for s in body.values()])
        return body if isinstance(body, trimesh.Trimesh) else shape_to_mesh(body)

    result = run_model(module, profile)
    if isinstance(result, list):
        if not pieces:
            raise UserError("a part in pieces is not covered by the sheet")
        return [(mesh_of(body), count) for _, body, count in result]
    return [(mesh_of(result), 1)] if pieces else mesh_of(result)


def _order_material(meta: dict) -> str | None:
    """The order's plastic as a key of printer.toml [materials] (any case), None when the brief has none
    yet; a UserError listing the known ones otherwise."""
    from cadlib import orders
    from cadlib.config import material_names

    material = str(meta.get("material") or "").strip()
    if not material:
        return None
    known = {m.lower(): m for m in material_names()}
    if material.lower() not in known:
        raise UserError(f"{orders.BRIEF}: material {material!r} is not in printer.toml, there are: "
                        f"{', '.join(known.values())}")
    return known[material.lower()]


def _order_part(part: str, profile, pieces: bool = False):
    """(module, mesh) of one of an order's parts, built quietly; a UserError naming the part otherwise.
    With `pieces` the mesh is [(mesh, copies), ...] (see _part_mesh)."""
    from cadlib import orders

    path = ROOT / part
    if orders.entry_file(path) is None:
        raise UserError(f"part {part}: no folder or no model.py/remix.py (kits are not covered yet)")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            module = load_model(path)
            return module, _part_mesh(module, profile, pieces)
    except UserError as e:
        raise UserError(f"part {part}: {e}") from e
    except Exception as e:
        raise UserError(f"part {part}: the model did not build: {type(e).__name__}: {e}") from e


def _order_hardware(parts: list[str], quantity: int) -> float:
    """The parts' declared HARDWARE for `quantity` copies at hardware.toml prices; refuses a missing price."""
    from cadlib import hardware, orders

    items = []
    for part in parts:
        path = ROOT / part
        if orders.entry_file(path) is None:
            raise UserError(f"part {part}: no folder or no model.py/remix.py (kits are not covered yet)")
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                module = load_model(path)
            items += hardware.declared(getattr(module, "HARDWARE", None), f"part {part}: ") or []
        except UserError as e:
            raise UserError(f"part {part}: {e}") from e
        except ValueError as e:
            raise UserError(str(e)) from e
    try:
        c = hardware.cost(items, hardware.load_prices(), quantity)
    except ValueError as e:
        raise UserError(str(e)) from e
    if c.missing:
        raise UserError(f"no price in hardware.toml for {', '.join(c.missing)}: add it (pack_uah, pack_count)")
    return c.total


def cmd_order_quote(args) -> int:
    from cadlib import orders, pricing
    from cadlib.config import load_profile, printer_data
    from cadlib.estimate import estimate

    folder, text = _order_brief(args.id)
    try:
        meta = orders.front_matter(text)
        rules = pricing.load_pricing(printer_data().get("pricing", {}))
    except ValueError as e:
        raise UserError(str(e)) from e
    level = str(meta.get("design_level") or "").strip()
    if not level:
        raise UserError(f"{orders.BRIEF}: design_level is empty: one of {', '.join(rules.levels)}")
    quantity = orders.whole_over_zero(meta.get("quantity", 1))
    if quantity is None:
        raise UserError(f"{orders.BRIEF}: quantity must be a whole number over 0")
    sums = {}
    for key in ("print_cost_uah", "hardware_uah", "finishing_uah"):
        value = meta.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise UserError(f"{orders.BRIEF}: {key} must be a number of UAH, 0 or more")
        sums[key] = float(value)
    rush = meta.get("rush", False)
    if not isinstance(rush, bool):
        raise UserError(f"{orders.BRIEF}: rush must be true or false")

    firm = sums["print_cost_uah"] > 0
    grams_note = ""
    if firm:
        print_cost = sums["print_cost_uah"]
    else:
        parts = _order_parts(meta)
        material = _order_material(meta)
        profile = load_profile(material=material) if material else load_profile()
        grams = sum(estimate(mesh, profile).printed_g * copies for part in parts
                    for mesh, copies in _order_part(part, profile, pieces=True)[1]) * quantity
        print_cost = grams * rules.preliminary_uah_per_g
        grams_note = (f" ({grams:.0f} g of {profile.material} for {quantity} cop{'y' if quantity == 1 else 'ies'}, "
                      f"{rules.preliminary_uah_per_g:g} UAH/g)" if parts else " (no parts yet: print not counted)")
    parts_hardware = _order_hardware(_order_parts(meta), quantity)
    try:
        q = pricing.quote(rules, level, print_cost, firm, sums["hardware_uah"], sums["finishing_uah"], rush,
                          parts_hardware)
    except ValueError as e:
        raise UserError(f"{orders.BRIEF}: {e}") from e

    print(f"== {folder.name}: {'firm' if firm else 'preliminary'} quote")
    for label, uah in q.lines:
        note = grams_note if label.startswith("print") else ""
        print(f"  {label:<44} {uah:>9.2f} UAH{note}")
    print(f"  {'total':<44} {q.total:>9d} UAH")
    if args.dry_run:
        print("  --dry-run: brief.md not changed")
        return 0
    approved, agreed = str(meta.get("approved_on") or "").strip(), meta.get("quote_uah")
    if approved and not args.force:
        # The customer said yes to the sheet's price: a later quote never changes it silently.
        if isinstance(agreed, (int, float)) and not isinstance(agreed, bool) and q.total != agreed:
            diff = q.total - agreed
            print(f"  the customer approved {agreed:g} UAH on {approved}: this quote is {diff:+g} UAH")
        else:
            print(f"  the customer approved {agreed} UAH on {approved}: the same")
        print("  brief.md not changed. To charge the new price, agree it with the customer, then run "
              "`order quote --force` and send a new sheet (`order sheet`)")
        return 0
    breakdown = ", ".join(f"{label} {uah:.0f}" for label, uah in q.lines)
    if approved and q.total != agreed:   # --force: the customer's yes was to the old price
        text = _withdraw_approval(text, meta, f"the price changed from {agreed} to {q.total} UAH", args.id)
    text = orders.set_front(text, "quote_uah", q.total)
    text = orders.add_line(text, "Quote", f"{_today().isoformat()}: {q.total} UAH, "
                                          f"{'firm' if firm else 'preliminary'} ({breakdown})")
    _write_brief(folder, text)
    print(f"  quote_uah = {q.total} written to {_rel(folder / orders.BRIEF)}")
    return 0


def _withdraw_approval(text: str, meta: dict, why: str, order_id: str) -> str:
    """The brief without the customer's yes (it was to an earlier sheet): status approval again. An
    order already delivered or cancelled keeps its record."""
    from cadlib import orders

    if not str(meta.get("approved_on") or "").strip() or meta.get("status") in ("delivered", "cancelled"):
        return text
    text = orders.set_front(text, "status", "approval")
    text = orders.set_front(text, "approved_on", "")
    text = orders.set_front(text, "approved_models", {})
    text = orders.add_line(text, "Approval", f"{_today().isoformat()}: the approval of {meta['approved_on']} "
                                             f"no longer holds: {why}")
    print(f"  the approval of {meta['approved_on']} no longer holds ({why}): status approval, wait for the "
          f"customer's yes (`order approve {order_id}`)")
    return text


SHEET_TERMS = ("quote_uah", "quantity", "material", "colour", "deadline")


def _sheet_terms(meta: dict) -> dict:
    """What the customer approves besides the model, checked, as the sheet shows and its sidecar keeps it."""
    from cadlib import orders

    quote = orders.whole_over_zero(meta.get("quote_uah"))
    if quote is None:
        raise UserError(f"{orders.BRIEF}: quote_uah must be a whole number of UAH over 0 "
                        "(the total for the order, the customer approves the price too)")
    for key in ("material", "colour"):
        if not str(meta.get(key) or "").strip():
            raise UserError(f"{orders.BRIEF}: {key} is empty (the customer approves it too)")
    deadline = _sheet_deadline(meta.get("deadline"))
    quantity = orders.whole_over_zero(meta.get("quantity", 1))
    if quantity is None:
        raise UserError(f"{orders.BRIEF}: quantity must be a whole number over 0")
    return {"quote_uah": quote, "quantity": quantity, "material": str(meta["material"]),
            "colour": str(meta["colour"]), "deadline": deadline.isoformat()}


def cmd_order_sheet(args) -> int:
    from cadlib import approval, orders
    from cadlib.config import load_profile

    folder, text = _order_brief(args.id)
    try:
        meta = orders.front_matter(text)
        measures = orders.measurements(text)
    except ValueError as e:
        raise UserError(f"{orders.BRIEF}: {e}") from e
    parts = _order_parts(meta)
    if not parts:
        raise UserError(f"{orders.BRIEF}: parts is empty (list the part folders, e.g. [\"parts/hose-cap\"])")
    terms = _sheet_terms(meta)

    profile = load_profile(material=_order_material(meta))   # the fits the customer's plastic gets
    started = orders.entry_hashes(ROOT, parts)
    meshes, values = [], {}
    for part in parts:
        path = ROOT / part
        module, mesh = _order_part(part, profile)
        meshes.append((path.name, mesh))
        # every UPPER_CASE name: one that is not a number gets its own error from approval.rows
        values[path.name] = {k: v for k, v in vars(module).items() if k.isupper()}
    try:
        table = approval.rows(measures, values)
    except ValueError as e:
        raise UserError(f"{orders.BRIEF}: {e}") from e

    # after the builds: the first build of a load-driven part freezes its topology.npz, which counts
    hashes = orders.model_hashes(ROOT, parts)
    now = orders.entry_hashes(ROOT, parts)
    edited = [p for p in started if now.get(p) != started[p]]
    if edited:
        raise UserError(f"{', '.join(edited)}: the model was edited while the sheet was drawn, run it again")

    today = _today()
    sheet = approval.Sheet(order_id=folder.name, day=today, meshes=meshes, rows=table,
                           material=terms["material"], colour=terms["colour"], quantity=terms["quantity"],
                           quote_uah=terms["quote_uah"], deadline=date.fromisoformat(terms["deadline"]))
    png = approval.draw(sheet, orders.next_sheet(folder, today))
    bad = [r for r in table if r.mismatch]
    record = {"models": hashes, "png_sha256": hashlib.sha256(png.read_bytes()).hexdigest(), "mismatches": len(bad),
              "fits": orders.fits_hash(profile), **terms}   # the terms as on the sheet: approve refuses when the brief moved on
    orders.sidecar(png).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")

    if meta.get("status") in ("brief", "measuring", "modelling"):
        text = orders.set_front(text, "status", "approval")
    text = _withdraw_approval(text, meta, f"a new sheet {png.name}", args.id)
    text = orders.add_line(text, "Approval", f"{today.isoformat()}: sheet {png.name}")
    _write_brief(folder, text)

    print(f"  PNG {_rel(png)}")
    for r in bad:
        print(f"  WARN {r.size}: customer {approval.fmt_mm(r.customer_mm)}, model {approval.fmt_mm(r.model_mm)}")
    return 1 if bad else 0


def _sheet_record(png: Path, order_id: str) -> dict:
    """The sidecar of a sheet, checked: {"models": {part: sha256}, "png_sha256": str, "mismatches": int}, plus
    the SHEET_TERMS as on the sheet (older sidecars lack them)."""
    from cadlib import orders

    again = f"run `cad.py order sheet {order_id}` again and send the new sheet"
    path = orders.sidecar(png)
    if not path.is_file():
        raise UserError(f"sheet {png.name} has no {path.name} (made by hand or before sidecars): {again}")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise UserError(f"{path.name} is not valid JSON ({e}): {again}") from e
    models = record.get("models") if isinstance(record, dict) else None
    if (not isinstance(models, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in models.items())
            or not isinstance(record.get("png_sha256"), str)
            or isinstance(record.get("mismatches"), bool) or not isinstance(record.get("mismatches"), int)):
        raise UserError(f"{path.name} is not a sheet record (models, png_sha256, mismatches): {again}")
    return record


def cmd_order_approve(args) -> int:
    from cadlib import orders
    from cadlib.config import load_profile

    folder, text = _order_brief(args.id)
    try:
        meta = orders.front_matter(text)
    except ValueError as e:
        raise UserError(f"{orders.BRIEF}: {e}") from e
    if meta.get("status") == "cancelled":
        raise UserError(f"order {folder.name} is cancelled: set its status in {orders.BRIEF} first to approve it")
    png = orders.newest_sheet(folder)
    if png is None:
        raise UserError(f"no approval sheet in {_rel(folder)} (cad.py order sheet {args.id})")
    record = _sheet_record(png, args.id)
    parts = _order_parts(meta)
    if set(orders.model_hashes(ROOT, parts)) != set(record["models"]) or orders.changed_models(ROOT, record["models"]):
        raise UserError(f"the model changed since {png.name}: run `cad.py order sheet {args.id}` again "
                        "and send the new sheet")
    recorded = [k for k in SHEET_TERMS if k in record]
    if recorded:
        now = _sheet_terms(meta)
        changed = [f"{k} {record[k]} → {now[k]}" for k in recorded if record[k] != now[k]]
        if changed:
            raise UserError(f"{orders.BRIEF} changed since {png.name} ({', '.join(changed)}): "
                            f"run `cad.py order sheet {args.id}` again and send the new sheet")
    if "fits" in record and record["fits"] != orders.fits_hash(load_profile(material=_order_material(meta))):
        raise UserError(f"the printer profile (clearances, nozzle) changed since {png.name}, so the model builds "
                        f"differently: run `cad.py order sheet {args.id}` again and send the new sheet")
    unchecked = [k for k in SHEET_TERMS if k not in record]
    today = _today()
    text = orders.set_front(text, "approved_on", today)
    text = orders.set_front(text, "status", "printing")
    text = orders.set_front(text, "approved_models", record["models"])
    words = args.words.strip()
    seen = f"{png.name} (sha256 {record['png_sha256'][:12]})"
    text = orders.add_line(text, "Approval", f"{today.isoformat()}: approved {seen}" + (f": «{words}»" if words else ""))
    _write_brief(folder, text)
    print(f"Approved {folder.name} on {today.isoformat()}: status printing, sheet {seen}")
    if unchecked:   # a sidecar from before the terms were recorded
        print(f"  WARN {png.name} records no {', '.join(unchecked)} (an older sheet): not checked against "
              f"{orders.BRIEF}, make sure the customer saw the current ones")
    if record["mismatches"]:
        print(f"  WARN {png.name} had {record['mismatches']} size(s) that differ from the model: "
              "approved as the customer saw it")
    return 0


def _order_meta(order_id: str) -> tuple[Path, str, dict]:
    from cadlib import orders

    folder, text = _order_brief(order_id)
    try:
        return folder, text, orders.front_matter(text)
    except ValueError as e:
        raise UserError(f"{orders.BRIEF}: {e}") from e


def cmd_order_fit(args) -> int:
    from cadlib import orders

    folder, text, meta = _order_meta(args.id)
    prints = meta.get("prints", [])
    if not isinstance(prints, list):
        raise UserError(f"{orders.BRIEF}: prints must be a list of bambu-mcp print ids")
    place = next((i for i, p in enumerate(prints) if str(p) == args.print), None)
    if place is None:
        listed = ", ".join(str(p) for p in prints) or "none"
        raise UserError(f"print {args.print} is not in the prints of {folder.name} ({listed}): "
                        f"add it to prints in {orders.BRIEF} first")
    text = orders.set_front(text, "fit_print", prints[place])
    _write_brief(folder, text)
    print(f"Fit recorded for {folder.name}: print {prints[place]}, {place + 1} of {len(prints)} prints")
    return 0


def cmd_order_deliver(args) -> int:
    from cadlib import orders

    folder, text, meta = _order_meta(args.id)
    if meta.get("status") == "cancelled":
        raise UserError(f"order {folder.name} is cancelled: set its status in {orders.BRIEF} first to deliver it")
    if not str(meta.get("approved_on") or ""):
        raise UserError(f"order {folder.name} has no approved_on: nothing is delivered without the customer's yes "
                        f"(cad.py order approve {args.id})")
    verdict = " ".join(args.verdict.split())
    if not verdict:
        raise UserError("--verdict is empty: write the customer's words on the result")
    hours = args.hours
    if hours is not None and not (math.isfinite(hours) and hours >= 0):
        raise UserError("--hours must be a number of hours, 0 or more")
    today = _today()
    text = orders.set_front(text, "status", "delivered")
    text = orders.set_front(text, "delivered_on", today)
    text = orders.set_front(text, "verdict", verdict)
    if hours is not None:
        text = orders.set_front(text, "owner_hours", int(hours) if hours.is_integer() else hours)
    said = f", owner hours {hours:g}" if hours is not None else ""
    text = orders.add_line(text, "Revisions", f"{today.isoformat()}: delivered{said}: «{verdict}»")
    _write_brief(folder, text)
    print(f"Delivered {folder.name} on {today.isoformat()}: status delivered{said}")
    if "fit_print" not in meta or meta.get("fit_print") in (0, ""):
        print(f"  Next: record the print that fitted with `cad.py order fit {args.id} <print>`")
    return 0


def cmd_order_pilot(args) -> int:
    from cadlib import orders, pilot

    rows, until = [], {}
    for folder in sorted(d for d in (ROOT / "orders").glob("*") if d.is_dir() and not d.name.startswith(".")):
        try:
            meta = orders.front_matter((folder / orders.BRIEF).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue   # `order list` shows the broken ones
        if meta.get("status") == "delivered":
            rows.append(pilot.pilot_row(folder.name, meta))
            until[folder.name] = pilot._day(meta.get("delivered_on"))
    if not rows:
        print("No delivered orders yet: `cad.py order deliver <id> --verdict ...` records one.")
        return 0
    logs = args.logs or pilot.default_logs()
    notes = []
    if logs.is_dir():
        found = pilot.scan(logs, [r.id for r in rows], until)
        for r in rows:
            r.tokens = found.tokens.get(r.id)
        for label, owners in found.shared:
            notes.append(f"session {label} touched {' and '.join(owners)}: its tokens count in each")
        notes += [f"{r.id}: no session found in {logs} (tokens unknown)" for r in rows if r.tokens is None]
    else:
        notes.append(f"no logs folder {logs}: tokens not counted")
    for line in pilot.format_rows(rows):
        print(line)
    if notes:
        print()
        print("Notes:")
        for note in notes:
            print(f"- {note}")
    return 0


def cmd_build(args) -> int:
    if getattr(args, "all", False):
        if args.path is not None or getattr(args, "set", None):
            raise UserError("build --all takes no folder and no --set")
        return cmd_build_all(args)
    if args.path is None:
        raise UserError("build: give a model folder, or --all")
    try:
        module = load_model(args.path)
    except BaseException:   # the model no longer loads: no manifest built from it may stay
        for old in (args.path / "out").glob("*.print.json"):
            old.unlink()
        raise
    _remove_manifest(args.path.resolve() / "out", getattr(module, "NAME", args.path.resolve().name))
    restore = apply_overrides(module, getattr(args, "set", None))
    try:
        return _build(args, module)
    finally:
        restore()


def _remove_manifest(out_dir: Path, name: str) -> None:
    """The print manifest and the role map of an earlier build: gone before anything can fail."""
    from cadlib.manifest import remove_stale

    remove_stale(out_dir / f"{name}.print.json")
    remove_stale(out_dir / f"{name}.roles.json")


PRINT_SUFFIXES = (".3mf", ".stl", ".step")


def _failed_files(out_dir: Path, name: str) -> list[Path]:
    """`<name>.failed.3mf` and so on: where a build whose checks fail leaves its files."""
    return [out_dir / f"{name}.failed{s}" for s in PRINT_SUFFIXES]


def _settle_files(out_dir: Path, name: str, failed: bool) -> None:
    """After the checks: the files of a failed build are renamed to `<name>.failed.*`, so nobody prints
    or sends them by mistake; a good build removes the ones a failed build left."""
    for path, aside in zip((out_dir / f"{name}{s}" for s in PRINT_SUFFIXES), _failed_files(out_dir, name)):
        try:
            aside.unlink(missing_ok=True)
            if failed and path.exists():
                path.rename(aside)
                print(f"  not for printing: {_rel(aside)}")
        except OSError as e:   # open in the slicer (Windows)
            print(f"  WARN {_rel(path)} failed its checks and could not be renamed ({e.strerror}): do not print it"
                  if failed else f"  WARN {_rel(aside)} is from an earlier failed build and could not be removed")


def _build(args, module) -> int:
    from cadlib.estimate import estimate
    from cadlib.export import DEFAULT_FORMATS
    from cadlib.preview import render_preview

    t0 = time.perf_counter()
    profile = _profile(args)
    folder = args.path.resolve()
    name = getattr(module, "NAME", folder.name)
    formats = tuple(getattr(module, "FORMATS", DEFAULT_FORMATS))
    expected_bodies = int(getattr(module, "EXPECTED_BODIES", 1))
    print_down = _print_down(getattr(module, "PRINT_DOWN", None), "PRINT_DOWN")
    section = args.section or getattr(module, "SECTION", None)
    out_dir = folder / "out"
    manifest_path = out_dir / f"{name}.print.json"
    roles_path = out_dir / f"{name}.roles.json"
    from cadlib.manifest import validate_hints

    _remove_manifest(out_dir, name)   # as cmd_build does first; NAME may have come with --set
    source, source_hash = _source(module, folder)

    try:
        hints = validate_hints(getattr(module, "PRINT_HINTS", None), profile)
    except ValueError as e:
        raise UserError(str(e)) from e
    service = _service(module)
    declared = _loads(module)
    rules_off = _rules_off(module)
    n_copies, copies_gap, copies_stagger = _copies_spec(module, profile)
    from cadlib.manifest import with_loads

    hints = with_loads(hints, declared is not None)

    from cadlib import roles, rules
    from cadlib.layers import drain_locks
    from cadlib.style.log import drain

    drain()  # clears leftovers of an earlier build
    drain_locks()
    roles.drain()
    rules.drain_bridges()
    import cadlib.topology as topology

    topology.MODE = "full" if getattr(args, "topo", False) else "auto"
    result = run_model(module, profile)
    locks = drain_locks()
    marks = roles.drain()
    bridges = rules.drain_bridges()
    if isinstance(result, list):
        if declared is not None:
            raise UserError("LOADS on a part in pieces: the beam estimate needs one body, "
                            "declare the loads on a part built whole")
        if n_copies > 1:
            raise UserError("COPIES on a part in pieces: give each piece its count in build(p) instead")
        return _build_pieces(args, module, profile, out_dir, name, formats, expected_bodies, print_down,
                             section, hints, result, t0, service, locks, marks, rules_off, bridges)
    filaments = bodies = None
    if isinstance(result, dict):   # a part in colours: checked, ruled and exported as their union
        from cadlib import colours

        try:
            filaments = colours.parse(getattr(module, "COLOURS", None), list(result), profile.material)
        except ValueError as e:
            raise UserError(str(e)) from e
        bodies = [result[f.key] for f in filaments]
        shared = colours.overlaps(filaments, bodies)
        if shared:
            raise UserError("colour bodies overlap (" + ", ".join(shared) + "): cut the inlay out of the body "
                            "it sits in, each spot of the part gets one colour")
        result = colours.union(bodies)
    result, rule_lines, rules_delta, rules_applied = _apply_rules(result, marks, profile, print_down, rules_off,
                                                                  bridges)
    print_ready = getattr(args, "print_ready", False)
    if n_copies > 1:   # before anything is written
        if "3mf" not in formats:
            raise UserError("COPIES needs 3mf in FORMATS: each copy is an object of the 3MF")
        _fit_copies(result, n_copies, copies_gap, copies_stagger, profile, print_down if print_ready else None, hints)
    files, mesh, plate_mesh, report = _make_part(args, profile, out_dir, name, result, formats,
                                                 expected_bodies, print_down,
                                                 marks=marks if filaments is None else None, rule_lines=rule_lines)
    from cadlib import hardware

    holes = hardware.cuts_holes(marks)
    del marks   # they hold faces of the part: not needed past the role map
    colour_meshes = None
    if filaments is not None:
        colour_meshes = _colour_3mf(report, files, name, result, bodies, filaments, profile, print_down,
                                    print_ready)
    corners, raised = _part_checks(report, module, folder, mesh, profile, print_down, hints, service, declared,
                                   source, source_hash, rules_delta, filaments)
    if getattr(args, "fea", False):
        _add_fea(report, declared, mesh, hints, profile, print_down, out_dir / f"{name}.fea.json", corners, raised)
    _add_layer_lock(report, locks, profile)
    report.add("Weight", "info", estimate(mesh, profile).summary(profile))
    _add_hardware(report, module, holes)

    if n_copies > 1:
        _copies_3mf(report, files["3mf"], name, plate_mesh, colour_meshes, n_copies, copies_gap, copies_stagger,
                    profile, roles_path, out_dir, hints)
    else:
        png = render_preview(mesh, out_dir / f"{name}.png", name, section=section, print_down=print_down)
        print(f"  PNG  {_rel(png)}")
        _write_web_preview([(plate_mesh, None, 0)], out_dir / f"{name}.preview.bin")
    if print_ready and not report.failed:
        if "3mf" in files:
            roles_file = _roles_file(report)
            _write_print_manifest(args, module, name, files["3mf"], plate_mesh, profile, report, hints, source_hash,
                                  locks, roles_file, rules_applied, filaments=filaments, copies=n_copies)
            print(f"  JSON {_rel(manifest_path)}")
            if roles_file:
                print(f"  JSON {_rel(roles_path)}")
        else:
            print("  no manifest: FORMATS has no 3mf")
    if report.failed:
        roles_path.unlink(missing_ok=True)   # no manifest points at it
    _settle_files(out_dir, name, report.failed)
    print()
    print(report.format())
    print()
    elapsed = time.perf_counter() - t0
    if report.failed:
        print(f"BUILD FAILED ({elapsed:.1f} s): fix the FAIL lines above.")
        return 1
    print(f"Done in {elapsed:.1f} s. Open the STL/3MF in Bambu Studio and make sure it shows no mesh warnings.")
    return 0


MESH_CHECK_IDS = frozenset({"mesh", "volume", "bodies", "cavities"})   # the file's own mesh, not its placement
MESH_PART_RULES = "geometry rules: mesh part, skipped"


def _rules_off(module, where: str = "") -> frozenset[str]:
    """The model's RULES_OFF, checked against cadlib.rules.RULE_NAMES."""
    from cadlib.rules import validate_off

    try:
        return validate_off(getattr(module, "RULES_OFF", None))
    except ValueError as e:
        raise UserError(f"{where}{e}") from e


def _apply_rules(result, marks, profile, print_down, off, bridges=()) -> tuple[object, list[str], float, dict]:
    """The part compiler's geometry rules (cadlib.rules) on a B-rep body, lying on PRINT_DOWN as the
    role map has it → (body, the report lines, the volume the rules changed in mm³, the rules that
    changed it with their counts for the manifest's "rules" key). A mesh body comes back as it is.
    `bridges`: the bridge candidates drained with the marks.

    The topology key and the frozen topology.npz are made inside build(p), before the rules: a rule
    never invalidates them.
    """
    import trimesh

    from cadlib.checks import down_vector
    from cadlib.rules import run_rules

    if isinstance(result, trimesh.Trimesh):
        return result, [MESH_PART_RULES], 0.0, {}
    down = tuple(down_vector(print_down)) if print_down is not None else (0.0, 0.0, -1.0)
    ruled = run_rules(result, down, marks, profile, off, bridges)
    delta = 0.0 if ruled.shape is result else ruled.shape.volume - result.volume
    return ruled.shape, ruled.lines, delta, ruled.applied


NO_ROLE_MAP = "no role map (face roles cover single parts only)"


def _add_notes(report, notes) -> None:
    """Notes the model's tools logged: "Topology" lines from cadlib.topology, "Style" from the rest."""
    for n in notes:
        if n.tool == "topology":
            report.add("Topology", n.level, n.message)
        else:
            report.add("Style", n.level, f"{n.tool}: {n.message}")


def _make_part(args, profile, out_dir, name, result, formats, expected_bodies, print_down, marks=None,
               rule_lines=()):
    """Export one body, turn it for --print-ready, check it; → (files, mesh, plate mesh, report).

    `rule_lines`: what the geometry rules did (`_apply_rules`), as the report's "Rules" lines.

    `marks` (cadlib.roles, a part built whole; None for a piece): the report gets a "Roles" line with
    the area per role and the classifier's notes. A --print-ready build also writes the 3MF from the
    per-face mesh in role order, turned as printed, and its role map `<name>.roles.json` beside it; its
    "roles" line carries the role map's file name. The mesh the checks, loads and FEA see is the one
    read back from the STL, as without a role map.
    """
    import gc

    import trimesh

    from cadlib.checks import check_mesh
    from cadlib.export import export_all, export_mesh
    from cadlib.meshio import load_mesh
    from cadlib.style.log import drain

    fm = None
    if isinstance(result, trimesh.Trimesh):
        files = export_mesh(result, out_dir, name, formats)
    else:
        files = export_all(result, out_dir, name, formats)
        fm, files.face_mesh = files.face_mesh, None

    print(f"== {name} ({profile.printer}, nozzle {profile.nozzle_mm:g}, {profile.material})")
    for fmt, path in files.items():
        print(f"  {fmt.upper():4} {_rel(path)}  {path.stat().st_size / 1024:.0f} KB")

    print_ready = getattr(args, "print_ready", False)
    source = files["stl"] if "stl" in files else next(iter(files.values()))
    mesh = load_mesh(source) if source.suffix == ".3mf" else None   # read before the role map rewrites it
    role_lines, roles_3mf = [], False
    if marks is not None and print_ready and "3mf" in files:
        role_lines, roles_3mf = _role_map(profile, name, result, fm, marks, files["3mf"], print_down)
    elif marks is not None:
        role_lines = _role_lines(result, fm, marks, print_down)
    if fm is not None:
        del fm
        gc.collect()   # a trimesh mesh refers to itself (its visuals): let the per-face mesh go before the checks
    if mesh is None:
        mesh = load_mesh(source)
    plate_mesh = mesh  # what lies on the bed: the turned mesh for --print-ready with PRINT_DOWN
    if print_ready:
        if print_down is None:
            print("  print-ready: no PRINT_DOWN, the files already lie as printed (bottom on the bed)")
        else:
            from cadlib.checks import down_vector
            from cadlib.orient import label_for, print_ready as turn

            turned = turn(mesh, print_down)
            done = ("step", "3mf") if roles_3mf else ("step",)   # the role map wrote its 3MF turned already
            export_mesh(turned, out_dir, name, tuple(f for f in formats if f not in done))
            plate_mesh = turned
            print(f"  print-ready: STL/3MF turned with {label_for(down_vector(print_down))} on the bed; STEP as designed")
    report = check_mesh(mesh, profile, expected_bodies, print_down)
    _add_notes(report, drain())
    for line in rule_lines:
        report.add("Rules", "info", line)
    for level, message, data in role_lines:
        report.add("Roles", level, message, id="roles" if data is not None else None, data=data)
    if "3mf" in files and "stl" in files:
        mesh_3mf = load_mesh(files["3mf"])
        for c in check_mesh(mesh_3mf, profile, expected_bodies).checks:
            # The 3MF is checked only for its own mesh; bed and support are the same as the STL's.
            if c.level == "fail" and c.id in MESH_CHECK_IDS:
                report.add(f"3MF {c.name}", "fail", c.message, id=f"3mf_{c.id}", data=c.data)
        del mesh_3mf  # a second copy of the part: let it go before the PNG and the 3D preview
    return files, mesh, plate_mesh, report


def _roles_file(report) -> str | None:
    """The role map's file name the report's "roles" line carries, or None without a role map."""
    check = report.get("roles")
    return check.data.get("file") if check is not None else None


def _classify_part(result, fm, marks, print_down):
    """The face roles of a single part as designed, with PRINT_DOWN as `down` → (fm, rm, None), or
    (None, None, (level, why not)) over roles.ROLE_MAX_TRIANGLES or roles.ROLE_MAX_FACES (a mesh part:
    its regions) or when the classifier fails.

    fm: the per-face mesh of a B-rep part (None for a mesh part: its regions stand for faces, found here).
    """
    import trimesh

    from cadlib import roles
    from cadlib.checks import down_vector
    from cadlib.facemesh import from_mesh

    if fm is None and not isinstance(result, trimesh.Trimesh):
        return None, None, ("info", "no face mesh (FORMATS has no stl or 3mf)")   # a B-rep part exported as STEP only
    triangles = len(fm.face) if fm is not None else len(result.faces)
    why = roles.over_cap(triangles, None if fm is None else roles.face_count(fm))
    if why:
        return None, None, ("info", why)
    shape = None if fm is None else result
    down = tuple(down_vector(print_down)) if print_down is not None else (0.0, 0.0, -1.0)
    try:
        if fm is None:
            fm = from_mesh(result)
            why = roles.over_cap(triangles, roles.face_count(fm), "regions")
            if why:
                return None, None, ("info", why)
        rm = roles.classify(shape, fm, marks, down)
    except Exception as e:  # noqa: BLE001 - the roles are an extra on top of the part
        return None, None, ("warn", f"the classifier failed ({type(e).__name__}: {e})")
    return fm, rm, None


def _role_lines(result, fm, marks, print_down) -> list:
    """The report's "Roles" line (area per role) and the classifier's notes for a build without a role
    map: (level, message, None) each. The role map itself is written by --print-ready only."""
    from cadlib.rolemap import summary

    fm, rm, failed = _classify_part(result, fm, marks, print_down)
    if failed:
        level, why = failed
        return [(level, f"no face roles: {why}", None)]
    return [("info", summary(rm), None)] + [("info", note, None) for note in rm.notes]


def _role_map(profile, name, result, fm, marks, path_3mf: Path, print_down) -> tuple[list, bool]:
    """Classify the part's faces, rewrite its 3MF in role order (turned as printed) and write the role map.

    fm: the per-face mesh of a B-rep part (None for a mesh part: its regions stand for faces). The faces
    are classified as designed, with PRINT_DOWN as `down`, then the triangles turned: a rigid turn keeps
    every role, and the marks the model made stay in the model's coordinates.
    Returns the report lines (level, message, data; data for the "roles" line) and whether the 3MF was
    rewritten. Over roles.ROLE_MAX_TRIANGLES or roles.ROLE_MAX_FACES, or when the classifier fails, the
    3MF stays as exported.
    """
    from cadlib.export import write_3mf
    from cadlib.rolemap import in_role_order, summary, turn_for_print, write_role_map, zones

    fm, rm, failed = _classify_part(result, fm, marks, print_down)
    if failed:
        level, why = failed
        return [(level, f"no role map: {why}", {})], False
    fm = in_role_order(fm, rm)
    if print_down is not None:
        turn_for_print(fm, print_down)
    write_3mf(fm.mesh, path_3mf, name)
    roles_path = path_3mf.with_name(f"{name}.roles.json")
    write_role_map(roles_path, fm, rm, path_3mf.name, _sha256(path_3mf), zones(fm, rm, profile.zone_margin_mm))
    return [("info", summary(rm), {"file": roles_path.name})] + [("info", note, None) for note in rm.notes], True


def _build_pieces(args, module, profile, out_dir, name, formats, expected_bodies, print_down, section,
                  hints, pieces, t0, service=None, locks=(), marks=(), rules_off=frozenset(), bridges=()) -> int:
    """A part in several pieces: each piece built and checked as its own part (<name>-<piece>.*),
    then <name>.3mf with a plate per copy and, for --print-ready, its manifest. The geometry rules
    run on each B-rep piece, with all the model's marks."""
    from cadlib.estimate import estimate
    from cadlib.export import write_plates_3mf
    from cadlib.orient import print_ready
    from cadlib.preview import render_preview

    for attr in ("SOURCE", "EXPECTED_VOLUME_DELTA"):
        if getattr(module, attr, None) is not None:
            raise UserError(f"{attr} is not supported for a model built in pieces: build the remix whole, "
                            "then split it in a model of its own")
    keep = {f"{name}-{piece}" for piece, _, _ in pieces}
    for old in out_dir.glob(f"{name}-*"):   # a piece from an earlier build that is gone now
        stem = old.name[: -len(".preview.bin")] if old.name.endswith(".preview.bin") else old.stem
        if old.suffix in (".stl", ".step", ".3mf", ".png", ".bin") and stem not in keep:
            old.unlink()
    from cadlib import hardware

    holes = hardware.cuts_holes(marks)
    plates, plate_parts, failed = [], [], []
    for piece, body, count in pieces:
        pname = f"{name}-{piece}"
        body, rule_lines, _, applied = _apply_rules(body, list(marks), profile, print_down, rules_off, bridges)
        _, mesh, plate_mesh, report = _make_part(args, profile, out_dir, pname, body, formats,
                                                 expected_bodies, print_down, rule_lines=rule_lines)
        if print_down is not None and plate_mesh is mesh:
            plate_mesh = print_ready(mesh, print_down)
        _add_service(report, service, hints, profile)
        _add_layer_lock(report, locks, profile)
        if not plates:   # HARDWARE is per copy of the whole part: told once, with the first piece
            _add_hardware(report, module, holes)
        report.add("Weight", "info", estimate(mesh, profile).summary(profile))
        png = render_preview(mesh, out_dir / f"{pname}.png", pname, section=section, print_down=print_down)
        print(f"  PNG  {_rel(png)}")
        _write_web_preview([(plate_mesh, None, 0)], out_dir / f"{pname}.preview.bin")
        print()
        print(report.format())
        print()
        if report.failed:
            failed.append(pname)
        info = {"hints": hints, "report": report, "locks": list(locks), "rules": applied}
        for k in range(count):
            plates.append([(pname if count == 1 else f"{pname}#{k + 1}", plate_mesh)])
            plate_parts.append([info])
    path = out_dir / f"{name}.3mf"
    elapsed = time.perf_counter() - t0
    try:
        write_plates_3mf(plates, path, profile.build_volume_mm[:2], profile.bed_margin_mm)
    except ValueError as e:
        print(f"BUILD FAILED ({elapsed:.1f} s): {name}: {e}")
        return 1
    print(f"== {name}: {len(pieces)} pieces, {len(plates)} plates")
    print(f"  3MF  {_rel(path)}  {path.stat().st_size / 1024:.0f} KB")
    _write_pieces_preview(path, len(plates), tuple(profile.build_volume_mm[:2]))
    for piece, _, _ in pieces:
        _settle_files(out_dir, f"{name}-{piece}", f"{name}-{piece}" in failed)
    _settle_files(out_dir, name, bool(failed))
    if failed:
        print(f"BUILD FAILED ({elapsed:.1f} s): {', '.join(failed)} fail their checks (FAIL lines above).")
        return 1
    if getattr(args, "print_ready", False):
        _write_plates_manifest(name, path, plates, plate_parts, profile, Path(module.__file__), _overrides(args))
        print(f"  JSON {_rel(out_dir / f'{name}.print.json')}")
        print(f"  {NO_ROLE_MAP}: a part in pieces")
    print(f"Done in {elapsed:.1f} s. Open the 3MF in Bambu Studio and make sure it shows no mesh warnings.")
    return 0


def _source(module, folder: Path, where: str = "") -> tuple[Path | None, str | None]:
    """A remix's original (SOURCE) and its hash before the build, or (None, None)."""
    if not getattr(module, "SOURCE", None):
        return None, None
    source = folder / module.SOURCE
    if not source.is_file():
        raise UserError(f"{where}SOURCE = {module.SOURCE!r}: no such file in {_rel(folder)}")
    return source, _sha256(source)


def _add_hardware(report, module, holes: bool, where: str = ""):
    """The `Hardware` line: the part's HARDWARE priced from hardware.toml, or a warning when the
    fastener or magnet helpers cut holes and the model declares nothing. Returns the items."""
    from cadlib import hardware

    try:
        items = hardware.declared(getattr(module, "HARDWARE", None), where)
        prices = hardware.load_prices()
    except ValueError as e:
        raise UserError(str(e)) from e
    if items is None:
        if holes:
            report.add("Hardware", "warn", "the part cuts holes for screws, inserts or magnets but declares no "
                       "HARDWARE: list what it takes, e.g. HARDWARE = [(\"screw M3x12\", 4)] (cadlib/hardware.py)",
                       id="hardware_missing")
        return None
    c = hardware.cost(items, prices)
    report.add("Hardware", "info", f"per copy: {hardware.summary(c)}", id="hardware",
               data={"items": [[k, n] for k, n, _ in c.lines], "uah": round(c.total, 2)})
    if c.missing:
        report.add("Hardware", "warn", f"no price in hardware.toml for {', '.join(c.missing)}", id="hardware_price")
    return items


def _part_checks(report, module, folder: Path, mesh, profile, print_down, hints, service, declared,
                 source: Path | None, source_hash: str | None, rules_delta: float = 0.0,
                 filaments=None) -> tuple[list, float]:
    """The checks `build` and `kit` both add after the mesh checks: service environment, the beam
    estimate from LOADS, and for a remix its untouched original and the volume change against it
    (`rules_delta`: the volume the geometry rules changed, not part of the model's own edit)."""
    _add_service(report, service, hints, profile, filaments)
    corners, raised = _add_loads(report, declared, mesh, hints, profile, print_down)
    if source:
        _check_source(folder, source, source_hash, mesh, module, report, rules_delta)
    return corners, raised


def _service(module, where: str = ""):
    """The model's ENVIRONMENT / SERVICE_TEMP_C (cadlib.service), checked before building."""
    from cadlib.service import service_of

    try:
        return service_of(module)
    except ValueError as e:
        raise UserError(f"{where}{e}") from e


def _add_service(report, service, hints, profile, filaments=None) -> None:
    """The environment lines: the plastic of PRINT_HINTS if the model names one, else the build's. A part
    in colours prints in its filaments' plastics: each of them is checked."""
    if service is None:
        return
    from cadlib.service import check_service

    if filaments:
        for material in dict.fromkeys(f.material for f in filaments):
            check_service(report, service, material, material)   # cadlib.colours.notes tells of a mix
        return
    check_service(report, service, hints.get("material") or profile.material, profile.material)


def _write_pieces_preview(path: Path, plates: int = 1, bed_xy: tuple[float, float] = (256.0, 256.0)) -> None:
    """The 3D preview of a pieces 3MF, read back from it so the pieces lie as on its plates.

    Each piece is tagged with the plate whose bed area holds its centre, so the Mini App shows one
    plate at a time (Стол 1, 2, …) instead of every plate around a single bed outline."""
    import trimesh

    from cadlib.export import plate_origin

    try:
        loaded = trimesh.load(path, process=False)
    except Exception as e:  # noqa: BLE001 - the preview is an extra, never a reason to fail the build
        print(f"  PREV skipped: {e}")
        return
    meshes = loaded.dump() if isinstance(loaded, trimesh.Scene) else [loaded]
    origins = [plate_origin(i, plates, bed_xy) for i in range(plates)]

    def plate_of(m) -> int:
        if plates < 2:
            return 0
        cx, cy = (m.bounds[0][:2] + m.bounds[1][:2]) / 2
        near = min(range(plates), key=lambda i: (cx - origins[i][0] - bed_xy[0] / 2) ** 2 + (cy - origins[i][1] - bed_xy[1] / 2) ** 2)
        return near + 1

    _write_web_preview([(m, None, plate_of(m)) for m in meshes if len(m.faces)], path.with_name(path.stem + ".preview.bin"))


def _loads(module, where: str = ""):
    """The model's LOADS and SUPPORT (cadlib.loads), checked before building."""
    from cadlib.loads import loads_of

    try:
        return loads_of(module)
    except ValueError as e:
        raise UserError(f"{where}{e}") from e


def _add_loads(report, declared, mesh, hints, profile, print_down) -> tuple[list, float]:
    """The beam estimate (with the shell the print goal gives) and the inside corners on the part as
    designed, for the plastic of PRINT_HINTS or the build's. Returns the corners (cadlib.corners) for
    the FEA to leave out and the shell's stress factor."""
    if declared is None:
        return [], 1.0
    from cadlib.corners import check_corners
    from cadlib.loads import check_loads
    from cadlib.shell import shell_of

    material = (hints.get("material") or profile.material).upper()
    if material != profile.material.upper() and not any(c.name == "Plastic" for c in report.checks):
        report.add("Plastic", "warn", f"loads checked for {material} (PRINT_HINTS), but the fits were computed "
                                      f"for {profile.material}: build with --material {material.lower()}")
    try:
        raised = check_loads(report, declared, mesh, material, print_down, layer=profile.layer_mm,
                             shell=shell_of(hints, profile))
    except ValueError as e:
        raise UserError(f"LOADS: {e}") from e
    return check_corners(report, mesh), raised


def _add_fea(report, declared, mesh, hints, profile, print_down, cache, corners, raised) -> None:
    """build --fea: the FEA check (cadlib.fea), cached next to the part's files."""
    if declared is None:
        report.add("FEA", "info", "not run: the part declares no LOADS")
        return
    from cadlib.fea import check_fea

    material = (hints.get("material") or profile.material).upper()
    spots = [(c.point, max(1.0, c.wall / 2)) for c in corners if c.radius == 0]   # a fillet's peak is real
    try:
        check_fea(report, declared, mesh, material, print_down, cache=cache, layer=profile.layer_mm,
                  exclude=spots, shell_factor=raised)
    except (ValueError, RuntimeError) as e:
        report.add("FEA", "warn", f"did not run: {e}")


def _overrides(args) -> dict[str, str]:
    overrides = {}
    for item in getattr(args, "set", None) or []:
        key, _, raw = item.partition("=")
        overrides[key.strip()] = raw.strip()
    return overrides


def _kit_filaments(plate_parts) -> list | None:
    """The filaments of a kit or list with parts in colours: theirs, which must agree (one COLOURS);
    None when every part is one colour (each prints in filament 1)."""
    found = None
    for used in plate_parts:
        for info in used:
            mine = info.get("filaments")
            if mine is None:
                continue
            if found is None:
                found = mine
            elif [f.manifest() for f in mine] != [f.manifest() for f in found]:
                raise ValueError(f"parts in colours with different COLOURS ({info['folder']}): give them the same filaments")
    return found


def _write_plates_manifest(name, path, plates, plate_parts, profile, model_path, overrides,
                           filaments=None) -> None:
    """The manifest of a 3MF with several plates (a kit, a part in pieces): per plate its objects,
    checks, hints and weight. `filaments`: a kit with parts in colours (`_kit_filaments`): the
    manifest lists them and each plate the indexes its objects use (a part in one colour uses 1)."""
    from cadlib.colours import split
    from cadlib.estimate import estimate
    from cadlib.manifest import checks_summary, merge_checks, plate_hints, write_manifest
    from cadlib.rules import merge_applied

    manifest_plates = []
    for n, (plate, used) in enumerate(zip(plates, plate_parts), start=1):
        hints, conflicts = plate_hints([i["hints"] for i in used])
        entry = {
            "index": n,
            "objects": [
                {
                    "name": oname,
                    "bbox_mm": [round(float(v), 3) for v in mesh.extents],
                    "volume_mm3": round(float(mesh.metadata.get("volume_mm3", mesh.volume)), 3),
                }
                for oname, mesh in plate
            ],
            "checks": merge_checks([checks_summary(i["report"]) for i in used], "max"),
            "hints": hints,
            "estimate": {"grams": round(sum(estimate(m.metadata.get("union", m), profile).printed_g
                                            for _, m in plate), 1)},
        }
        if filaments:
            used_indexes = set()
            for _, mesh in plate:
                parts = split(mesh)
                used_indexes |= {f for _, _, f in parts} if parts else {1}
            entry["filaments"] = sorted(used_indexes)
        if conflicts:
            entry["hint_conflicts"] = conflicts
        manifest_plates.append(entry)
    manifest = _build_manifest(
        kind="kit",
        name=name,
        file=path,
        print_ready=True,
        model_path=model_path,
        overrides=overrides,
        profile=profile,
        plates=manifest_plates,
        checks=merge_checks([p["checks"] for p in manifest_plates], "sum"),
        estimate_g=round(sum(p["estimate"]["grams"] for p in manifest_plates), 1),
        hints={},
        original_sha256=None,
        layer_locked=[r for used in plate_parts for i in used for r in i.get("locks", [])],
        rules=merge_applied([i.get("rules", {}) for used in plate_parts for i in used]),   # per object on the plates
        filaments=[f.manifest() for f in filaments] if filaments else None,
    )
    write_manifest(manifest, path.parent / f"{name}.print.json")


def _layer_lock_line(locks) -> str:
    return "; ".join(locks)


def _add_layer_lock(report, locks, profile) -> None:
    """An INFO line when the geometry needs the profile's layer height: the manifest asks the slicer to keep it."""
    if locks:
        report.add("Layer", "info", f"built on {profile.layer_mm:g} mm layers ({_layer_lock_line(locks)}): "
                   "the print manifest keeps that layer height whatever the print goal", id="layer_locked",
                   data={"layer_mm": profile.layer_mm, "reasons": list(locks)})


def _calibration(module, profile, mesh) -> dict | None:
    """The model's CALIBRATION(p) block (cadlib.calibration), checked against the built height."""
    make = getattr(module, "CALIBRATION", None)
    if make is None:
        return None
    if not callable(make):
        raise UserError("CALIBRATION must be a function of the profile, CALIBRATION(p) -> dict")
    try:
        block = make(profile)
    except ValueError as e:
        raise UserError(f"CALIBRATION: {e}") from e
    sections = block.get("sections") if isinstance(block, dict) else None
    if sections:
        top, height = sections[-1]["z_to_mm"], float(mesh.extents[2])
        if abs(top - height) > 0.01:
            raise UserError(f"CALIBRATION: the sections end at {top:g} mm, the print is {height:.3f} mm high")
    return block


def _colour_3mf(report, files, name, ruled, bodies, filaments, profile, print_down, print_ready) -> list | None:
    """A part in colours: its 3MF rewritten as one object with a part per colour (cadlib.colours),
    the colour bodies cut to the ruled union and turned as the union was. Returns the colour meshes
    written, (colour key, mesh, filament) each, or None when none was."""
    import trimesh

    from cadlib import colours
    from cadlib.checks import down_vector
    from cadlib.export import shape_to_mesh, write_colour_3mf

    report.add("Colours", "info", colours.report_line(filaments), id="colours",
               data={"filaments": [f.manifest() for f in filaments]})
    for note in colours.notes(filaments, profile.material):
        report.add("Colours", "warn", note)
    report.add("Roles", "info", "no role map: a part in colours (the 3MF holds a part per colour)")
    if "3mf" not in files:
        return None
    meshes = []
    for f, body in zip(filaments, colours.split_after_rules(ruled, bodies)):
        m = shape_to_mesh(body) if body is not None else None
        if m is None:
            report.add("Colours", "fail", f"colour {f.key}: nothing of it is left after the geometry rules",
                       id="colour_mesh")
            return None
        if m.is_empty or not m.is_watertight:
            report.add("Colours", "fail", f"colour {f.key}: its body is empty or not closed after the cut to the union",
                       id="colour_mesh")
            return None
        meshes.append((f.key, m, f.index))
    if print_ready and print_down is not None:
        turn = trimesh.geometry.align_vectors(down_vector(print_down), [0, 0, -1])
        for _, m, _ in meshes:
            m.apply_transform(turn)
        dz = -min(float(m.bounds[0][2]) for _, m, _ in meshes)
        for _, m, _ in meshes:
            m.apply_translation((0, 0, dz))
    write_colour_3mf(meshes, files["3mf"], name)
    return meshes


def _build_manifest(**kw) -> dict:
    """cadlib.manifest.build_manifest; a manifest bambu-mcp would refuse whole fails with the reason."""
    from cadlib.manifest import build_manifest

    try:
        return build_manifest(**kw)
    except ValueError as e:
        raise UserError(f"{kw['name']}: no print manifest: {e}") from e


def _write_print_manifest(args, module, name, file, mesh, profile, report, hints, original_sha256,
                          locks=(), roles=None, rules=None, filaments=None, copies=1) -> None:
    """`mesh`: one copy as printed. With `copies` > 1 the plate lists an object per copy (cadlib.copies),
    the weight is the plate's and the manifest carries `copies`."""
    from cadlib import copies as copies_module
    from cadlib.estimate import estimate
    from cadlib.manifest import checks_summary, write_manifest

    calibration = _calibration(module, profile, mesh)
    overrides = _overrides(args)
    objects = [
        {
            "name": oname,
            "bbox_mm": [round(float(v), 3) for v in mesh.extents],
            "volume_mm3": round(float(mesh.volume), 3),
        }
        for oname in (copies_module.names(name, copies) if copies > 1 else [name])
    ]
    manifest = _build_manifest(
        kind="part",
        name=name,
        file=file,
        print_ready=True,
        model_path=Path(module.__file__),
        overrides=overrides,
        profile=profile,
        plates=[{"index": 1, "objects": objects, **({"filaments": [f.index for f in filaments]} if filaments else {})}],
        checks=checks_summary(report),
        estimate_g=round(copies * estimate(mesh, profile).printed_g, 1),
        hints=hints,
        original_sha256=original_sha256,
        layer_locked=list(locks),
        roles=roles,
        rules=rules,
        calibration=calibration,
        filaments=[f.manifest() for f in filaments] if filaments else None,
        copies=copies,
    )
    write_manifest(manifest, file.parent / f"{name}.print.json")


def _copies_spec(module, profile, where: str = "") -> tuple[int, float | None, bool]:
    """The model's COPIES, COPIES_GAP and COPIES_STAGGER checked (cadlib.copies)."""
    from cadlib import copies

    try:
        return (copies.count(getattr(module, "COPIES", None)),
                copies.gap_mm(getattr(module, "COPIES_GAP", None), profile),
                copies.stagger(getattr(module, "COPIES_STAGGER", None)))
    except ValueError as e:
        raise UserError(f"{where}{e}") from e


def _fit_copies(result, n, gap, stagger, profile, print_down, hints=None) -> None:
    """Refuse COPIES that don't fit the bed before anything is written: the part's footprint from a
    coarse tessellation (a B-rep) or its vertices (a mesh), turned as the 3MF will lie."""
    import numpy as np
    import trimesh

    from cadlib import copies
    from cadlib.checks import down_vector

    if isinstance(result, trimesh.Trimesh):
        pts = np.asarray(result.vertices, dtype=float)
    else:
        verts, _ = result.tessellate(0.1, 0.3)
        pts = np.array([(v.X, v.Y, v.Z) for v in verts], dtype=float)
    if print_down is not None:
        pts = pts @ trimesh.geometry.align_vectors(down_vector(print_down), [0, 0, -1])[:3, :3].T
    extents, radius = copies.footprint(pts)
    height = float(pts[:, 2].max() - pts[:, 2].min())
    try:
        copies.place(extents, radius, height, n, profile, gap, stagger, hints)
    except ValueError as e:
        raise UserError(f"COPIES: {e}") from e


def _copies_3mf(report, path: Path, name, plate_mesh, colour_meshes, n, gap, stagger, profile, roles_path: Path,
                out_dir: Path, hints=None) -> None:
    """Rewrite the part's 3MF with an object per copy on one plate (cadlib.copies), move its role map
    (if any) to describe one copy in the object's own coordinates, and draw the plate."""
    import trimesh

    from cadlib import colours, copies
    from cadlib.estimate import estimate
    from cadlib.export import write_plates_3mf

    if colour_meshes:
        one = colours.combined(colour_meshes, plate_mesh)
    else:   # the copy exactly as the 3MF holds it: the role map's triangle runs stay valid
        one = trimesh.load(path, force="mesh", process=False)
    extents, radius = copies.footprint(one.vertices)
    bed_xy = tuple(profile.build_volume_mm[:2])
    try:
        gap, centres = copies.place(extents, radius, float(one.extents[2]), n, profile, gap, stagger, hints)
    except ValueError as e:
        raise UserError(f"COPIES: {e}") from e
    plates = [[(oname, one) for oname in copies.names(name, n)]]
    layouts = write_plates_3mf(plates, path, bed_xy, profile.bed_margin_mm, layouts=[centres])
    if roles_path.is_file():
        _move_role_map(roles_path, path, one)
    grams = n * estimate(plate_mesh, profile).printed_g
    report.add("Copies", "info", f"{n} copies on one plate, {gap:g} mm apart{' in staggered rows' if stagger else ''}: "
               f"{grams:.0f} g of plastic in all; each copy is its own object, so the printer can skip one",
               id="copies", data={"count": n})
    _plates_preview(name, plates, layouts, path, out_dir, bed_xy)


def _move_role_map(roles_path: Path, path_3mf: Path, one) -> None:
    """The role map of one copy for the copies' 3MF: its zones moved as write_plates_3mf moves each
    object's mesh (box centred on X and Y, bottom at Z = 0), its sha256 the new file's."""
    from cadlib.manifest import write_manifest
    from cadlib.rolemap import BBOX_DECIMALS

    lo, hi = one.bounds
    shift = (-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2])
    doc = json.loads(roles_path.read_text(encoding="utf-8"))
    for zone in doc["zones"]:
        zone["bbox_mm"] = [[round(float(v) + d, BBOX_DECIMALS) for v, d in zip(corner, shift)]
                           for corner in zone["bbox_mm"]]
    doc["file_sha256"] = _sha256(path_3mf)
    write_manifest(doc, roles_path)


def _check_source(folder: Path, source: Path, hash_before: str, result_mesh, module, report,
                  rules_delta: float = 0.0) -> None:
    """The original is untouched (hash before/after the build and the one in SOURCE.md) + check 7.

    EXPECTED_VOLUME_DELTA is the model's own edit: the geometry rules' `rules_delta` is left out of it."""
    from cadlib.checks import compare_to_original
    from cadlib.meshio import load_mesh

    if _sha256(source) != hash_before:
        report.add("Original", "fail", f"{_rel(source)} changed during the build: remix.py writes into source/")
    recorded = _recorded_hash(folder / "SOURCE.md")
    if recorded and recorded != hash_before:
        report.add("Original", "fail", f"the hash of {source.name} differs from SOURCE.md: the source was replaced or changed")
    elif recorded:
        report.add("Original", "ok", f"{source.name} unchanged (SHA-256 matches SOURCE.md)")
    from cadlib import licence

    verdict = licence.for_folder(folder)
    if verdict is not None:   # a warning only: the owner decides about each model (C8)
        report.add("Licence", "warn" if verdict.warns else "info", verdict.message, id="licence",
                   data={"kind": verdict.kind, "licence": verdict.licence})
    compare_to_original(load_mesh(source), result_mesh, report, getattr(module, "EXPECTED_VOLUME_DELTA", None),
                        rules_delta_mm3=rules_delta)


def _recorded_hash(source_md: Path) -> str | None:
    if not source_md.exists():
        return None
    match = re.search(r"SHA-256:\s*`?([0-9a-f]{64})", source_md.read_text(encoding="utf-8"))
    return match.group(1) if match else None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check_file_name(file_name: str) -> None:
    import unicodedata

    bad = sorted({f"U+{ord(c):04X}" for c in file_name if unicodedata.category(c) in ("Cc", "Cs")})
    if bad:
        raise UserError(f"file name {file_name!r} has a control character ({', '.join(bad)}): rename the file first")


def _remix_replacements(file_name: str, digest: str) -> dict[str, str]:
    """Template values for a new remix. The original's name is data: remix.py gets the whole literal
    "source/{{file}}" as a Python literal and the name escaped for its docstring ({{file_doc}}), so no
    name can break it or inject code. The templates stay valid Python."""
    _check_file_name(file_name)
    return {
        "{{sha256}}": digest,
        '"source/{{file}}"': repr(f"source/{file_name}"),
        "{{file_doc}}": file_name.replace("\\", "\\\\").replace('"', '\\"'),
        "{{file}}": file_name,
    }


def cmd_new_remix(args) -> int:
    from cadlib.meshio import SUPPORTED

    original = args.file.resolve()
    if not original.is_file():
        raise UserError(f"no such file: {args.file}")
    if not NAME_RE.match(args.name) or (ROOT / "remix" / args.name).exists():
        _new_folder("remix", args.name)   # raises: a bad name or a taken folder is told before the file is read
    ext = original.suffix.lower()
    if ext not in SUPPORTED:
        raise UserError(f"format {ext} isn't supported, expected: {', '.join(SUPPORTED)}")
    _check_file_name(original.name)   # before the folder is made
    mesh = _load_file(original)       # and so is a damaged file
    folder = _new_folder("remix", args.name)
    source_dir = folder / "source"
    source_dir.mkdir()
    copy = source_dir / original.name
    shutil.copy2(original, copy)
    copy.chmod(stat.S_IREAD)  # read-only: an accidental write fails loudly
    digest = _sha256(copy)

    is_step = ext in (".step", ".stp")
    replacements = _remix_replacements(original.name, digest)
    _render_template(TEMPLATES / ("remix_step.py" if is_step else "remix_mesh.py"), folder / "remix.py", args.name, replacements)
    _render_template(TEMPLATES / "remix_SOURCE.md", folder / "SOURCE.md", args.name, replacements)
    _render_template(TEMPLATES / "remix_README.md", folder / "README.md", args.name, replacements)

    print(f"Created: {_rel(folder)}  (source/{original.name} read-only, remix.py, SOURCE.md, README.md)")
    print("Fill in the link, the author and the licence in SOURCE.md.\n")
    _print_info(copy.name, mesh)
    return 0


def cmd_preview(args) -> int:
    import trimesh

    from cadlib.export import shape_to_mesh
    from cadlib.meshio import load_mesh
    from cadlib.preview import render_preview

    path = args.path.resolve()
    print_down = None
    if path.is_dir():
        module = load_model(path)
        restore = apply_overrides(module, getattr(args, "set", None))
        try:
            result = _whole(run_model(module, _profile(args)), "preview")
        finally:
            restore()
        mesh = result if isinstance(result, trimesh.Trimesh) else shape_to_mesh(result)
        name = getattr(module, "NAME", path.name)
        section = args.section or getattr(module, "SECTION", None)
        print_down = _print_down(getattr(module, "PRINT_DOWN", None), "PRINT_DOWN")
        out = args.out or path / "out" / f"{name}.png"
    else:
        mesh = _load_file(path)
        name = path.stem
        section = args.section
        out = args.out or _out_dir_for(path) / f"{name}.png"
    render_preview(mesh, out, name, section=section, print_down=print_down)
    print(f"PNG: {_rel(out)}")
    return 0


def cmd_check(args) -> int:
    from cadlib.checks import check_mesh
    from cadlib.estimate import estimate
    from cadlib.meshio import SKIPPED

    mesh = _load_file(args.file)
    profile = _profile(args)
    report = check_mesh(mesh, profile, args.bodies, _print_down(args.down, "--down"))
    for note in mesh.metadata.get(SKIPPED, []):
        report.add("Not the part", "warn", note, id="skipped_volume")
    report.add("Weight", "info", estimate(mesh, profile).summary(profile))
    print(f"== {args.file.name}")
    print(report.format())
    return 1 if report.failed else 0


def cmd_coupon(args) -> int:
    """Builds a coupon from cadlib.coupon through the normal build: checks, PNG, files, manifest."""
    from cadlib import coupon, roles, rules

    profile = _profile(args)
    opts = {"d": args.d, "h": args.h, "size": args.size, "series": args.series}
    roles.drain()
    rules.drain_bridges()
    try:
        if args.feature in coupon.fit_features():   # the range against bambu-mcp's caps, before any geometry
            from cadlib.calibration import block

            samples = coupon.samples(coupon.series(args.feature, args.start, args.stop, args.step))
            block("fit", coupon.FEATURES[args.feature].key, samples=samples)
        made = coupon.make(args.feature, profile, start=args.start, stop=args.stop, step=args.step, **opts)
    except ValueError as e:
        raise UserError(str(e)) from e
    marks = roles.drain()   # the build clears the registry before build(p): the coupon's marks go back in there
    bridges = rules.drain_bridges()   # and so do its bridge candidates
    module = ModuleType(f"coupon_{args.feature}")
    module.__file__ = coupon.__file__
    module.NAME = made.name
    module.EXPECTED_BODIES = made.bodies
    hints = dict(made.hints or {})
    if made.goal is not None:
        hints["goal"] = made.goal if isinstance(made.goal, str) else list(made.goal)
        hints["goal_reason"] = f"calibration coupon for {made.key or made.goes_into}"
    module.PRINT_HINTS = hints

    def build(p):
        roles.restore(marks)
        rules.restore_bridges(bridges)
        return made.body

    module.build = build
    if args.feature in coupon.fit_features():
        module.CALIBRATION = lambda p: block("fit", made.key, samples=samples)
    recorded = [f"FEATURE={args.feature}"] + [f"{k.upper()}={v}" for k, v in
                                              {**opts, "from": args.start, "to": args.stop, "step": args.step}.items()
                                              if v is not None]
    build_args = argparse.Namespace(path=ROOT / "calibration" / "coupons", section=None, set=recorded,
                                    print_ready=args.print_ready, nozzle=args.nozzle, material=args.material)
    try:
        code = _build(build_args, module)
    except RuntimeError as e:
        raise UserError(f"the coupon did not build: {e}") from e
    if code == 0:
        print(f"Reading it: {made.how_to}")
        from cadlib.config import FIT_KEYS, printer_data

        own = made.key in FIT_KEYS and profile.material != printer_data()["printer"]["material"].upper()
        if made.goes_into:
            print(f"The result goes into {made.goes_into}.")
        elif own:
            print(f"Printed in {profile.material}: the value that fit goes into [materials.{profile.material}] "
                  f"{made.key} in printer.toml (tell me what fit, I'll write it). A fit measured in a plastic "
                  "replaces [tolerances] plus its clearance_add_mm.")
        else:
            print(f"The value goes into [tolerances] {made.key} in printer.toml (tell me what fit, I'll write it).")
    return code


def cmd_inspect(args) -> int:
    _print_info(args.file.name, _load_file(args.file))
    return 0


def _print_info(name: str, mesh) -> None:
    from cadlib.info import describe

    print(f"== {name}")
    rows = describe(mesh)
    width = max(len(k) for k, _ in rows)
    for k, v in rows:
        print(f"  {k:<{width}}  {v}")


def cmd_orient(args) -> int:
    from cadlib.checks import down_vector
    from cadlib.orient import label_for, print_ready, rank_orientations
    from cadlib.preview import render_preview

    profile = _profile(args)
    path = args.path.resolve()
    current = load_dir = part_roles = None
    if path.is_dir():
        module = load_model(path)
        restore = apply_overrides(module, getattr(args, "set", None))
        try:
            load_dir = _load_dir(module)
            mesh, part_roles = _orient_model(module, profile)
        finally:
            restore()
        name = getattr(module, "NAME", path.name)
        out_dir = path / "out"
        current = _print_down(getattr(module, "PRINT_DOWN", None), "PRINT_DOWN")
    else:
        mesh = _load_file(path)
        name = path.stem
        out_dir = _out_dir_for(path)

    try:
        ranked = rank_orientations(mesh, profile, roles=part_roles, load_dir=load_dir)
    except Exception as e:  # noqa: BLE001 - the roles are an extra on top of the support checks, as in the build
        if part_roles is None:
            raise
        print(f"  roles not scored: the classifier failed ({type(e).__name__}: {e})")
        ranked = rank_orientations(mesh, profile, load_dir=load_dir)
    del part_roles   # faces of the part: not needed past the ranking
    current_label = label_for(down_vector(current)) if current is not None else "-Z"
    print(f"== {name}: {len(ranked)} candidate sides, best first (now printed with {current_label} on the bed)")
    if load_dir is not None:
        print(f"  LOAD_DIR ({', '.join(f'{c:.3f}' for c in load_dir)}): layers along the load preferred")
    print(f"  {'#':>2}  {'on the bed':<20} {'height':>8} {'base':>9} {'base %':>6} {'overhang':>8}  notes")
    for k, o in enumerate(ranked[: max(args.top, 1)], 1):
        mark = "  <- now" if o.label == current_label else ""
        notes = ", ".join(o.notes) or "-"
        print(f"  {k:>2}  {o.label:<20} {o.height_mm:>5.1f} mm {o.base_mm2:>6.0f} mm² {o.base_share * 100:>5.0f}% "
              f"{o.overhang_share * 100:>7.1f}%  {notes}{mark}")
        if not args.no_png:
            png = render_preview(print_ready(mesh, o.down), out_dir / f"{name}-orient-{k}.png",
                                 f"{name} #{k}: {o.label} on the bed")
            print(f"      PNG {_rel(png)}")
    best = ranked[0]
    if not best.fits_bed:
        print("No side fits the bed: the part needs splitting (cadlib.mesh.split_by_plane) or scaling.")
        return 1
    print(f"Best: PRINT_DOWN = {best.print_down}   (in model.py; for a file: check --down / build --print-ready)")
    return 0


def _load_dir(module):
    """The model's LOAD_DIR as a unit vector, or None; checked up front."""
    from cadlib.orient import load_direction

    try:
        return load_direction(getattr(module, "LOAD_DIR", None))
    except ValueError as e:
        raise UserError(str(e)) from e


def _orient_model(module, profile):
    """Run the model for `orient` → (the mesh to rank, the roles for `rank_orientations` or None).

    The marks are cleared before build(p) and drained after, as the build does. Only marks that can
    change a score (`orient.marks_matter`) get the part meshed face by face, and then that per-face mesh
    is the one ranked: the part is never held twice. A mesh part over roles.ROLE_MAX_TRIANGLES, or a part
    with more faces (regions) than roles.ROLE_MAX_FACES, gets no roles.
    """
    import trimesh

    from cadlib import roles, rules
    from cadlib.export import shape_to_mesh
    from cadlib.facemesh import drop_degenerate, from_mesh, tessellate
    from cadlib.orient import marks_matter

    roles.drain()
    rules.drain_bridges()
    result = _whole(run_model(module, profile), "orient")
    marks = roles.drain()
    rules.drain_bridges()   # the bridge candidates serve the build's rules only
    is_mesh = isinstance(result, trimesh.Trimesh)
    if not marks_matter(marks) or (is_mesh and len(result.faces) > roles.ROLE_MAX_TRIANGLES):
        return (result if is_mesh else shape_to_mesh(result)), None
    fm = from_mesh(result) if is_mesh else drop_degenerate(tessellate(result))
    if roles.over_cap(len(fm.face), roles.face_count(fm)):
        return (result if is_mesh else fm.mesh), None
    return fm.mesh, (fm, marks, None if is_mesh else result)


def cmd_probe(args) -> int:
    """A fit probe (cadlib.probe): build the part print-ready, then cut it to the boxes of its role map's
    zones. Writes <name>-probe.3mf, its PNG and its print manifest beside the part's files."""
    import trimesh

    from cadlib import probe
    from cadlib.checks import check_mesh
    from cadlib.estimate import estimate
    from cadlib.export import write_plates_3mf
    from cadlib.manifest import checks_summary, merge_checks, remove_stale, write_manifest
    from cadlib.meshio import load_mesh
    from cadlib.preview import render_preview

    folder = args.path.resolve()
    module = load_model(folder)
    name = getattr(module, "NAME", folder.name)
    out_dir = folder / "out"
    pname = f"{name}-probe"
    for old in (out_dir / f"{pname}.3mf", out_dir / f"{pname}.png", out_dir / f"{pname}.print.json"):
        remove_stale(old)
    code = cmd_build(argparse.Namespace(path=args.path, all=False, section=None, print_ready=True, set=args.set,
                                        nozzle=args.nozzle, material=args.material, fea=False, topo=False))
    if code != 0:
        print("PROBE: the part's build failed: no probe.")
        return code
    roles_path, part_manifest = out_dir / f"{name}.roles.json", out_dir / f"{name}.print.json"
    if not roles_path.exists():
        raise UserError(f"{_rel(folder)}: the build wrote no role map, so the probe has no zones "
                        "(a part in pieces or over the role map's size: probe one piece as a model of its own)")
    zones = json.loads(roles_path.read_text(encoding="utf-8"))["zones"]
    if not zones:
        raise UserError(f"{_rel(folder)}: no mating or thread faces, nothing to probe. Fits come from the "
                        "cadlib helpers (fasteners, shafts, snaps, threads...) or roles.mark in the model")
    profile = _profile(args)
    part = json.loads(part_manifest.read_text(encoding="utf-8")) if part_manifest.exists() else {}
    if part.get("copies", 1) > 1:   # the zones describe one copy in its object's own coordinates
        scene = trimesh.load(out_dir / f"{name}.3mf", process=True)
        mesh = next(iter(scene.geometry.values()))
    else:
        mesh = load_mesh(out_dir / f"{name}.3mf")
    try:
        cut = probe.pieces(mesh, zones, args.margin, args.height)
    except ValueError as e:
        raise UserError(str(e)) from e
    if not cut:
        raise UserError(f"{_rel(folder)}: the zones catch none of the part")

    print()
    print(f"== {pname}: {len(cut)} piece{'s' if len(cut) > 1 else ''} around {len(zones)} zone{'s' if len(zones) > 1 else ''}")
    summaries, objects, grams = [], [], 0.0
    for k, piece in enumerate(cut, 1):
        bodies = len(piece.mesh.split(only_watertight=False))
        report = check_mesh(piece.mesh, profile, bodies)
        g = estimate(piece.mesh, profile).printed_g
        grams += g
        size = " × ".join(f"{v:.1f}" for v in piece.mesh.extents)
        print(f"  piece {k}: {piece.box.label()}, Z {piece.z_from_mm:.1f} to {piece.z_to_mm:.1f} mm of the part, "
              f"{size} mm, ≈ {g:.1f} g")
        for c in report.checks:   # every layer of a probe is small: that warning tells nothing here
            if c.level in ("warn", "fail") and c.id != "small_layers":
                print(f"    [{c.level.upper()}] {c.message}")
        summaries.append(checks_summary(report))
        objects.append({"name": f"{pname}-{k}", "bbox_mm": [round(float(v), 3) for v in piece.mesh.extents],
                        "volume_mm3": round(float(piece.mesh.volume), 3)})
    whole_g = estimate(mesh, profile).printed_g
    print(f"  probe ≈ {grams:.1f} g, the part ≈ {whole_g:.1f} g ({100 * probe.share(cut, mesh):.0f} % of its volume)")

    path = out_dir / f"{pname}.3mf"
    try:
        write_plates_3mf([[(f"{pname}-{k}", p.mesh) for k, p in enumerate(cut, 1)]], path,
                         profile.build_volume_mm[:2], profile.bed_margin_mm)
    except ValueError as e:
        raise UserError(f"{pname}: {e}") from e
    print(f"  3MF  {_rel(path)}")
    shown, x = [], 0.0
    for p in cut:   # side by side for the picture: the pieces overlap where they were in the part
        m = p.mesh.copy()
        m.apply_translation((x - m.bounds[0][0], -m.bounds[0][1], 0))
        x = float(m.bounds[1][0]) + 5.0
        shown.append(m)
    png = render_preview(trimesh.util.concatenate(shown), out_dir / f"{pname}.png", pname)
    print(f"  PNG  {_rel(png)}")

    _settle_files(out_dir, pname, any(s["failed"] for s in summaries))
    if any(s["failed"] for s in summaries):   # as build: no manifest for a failed check (the stale one went above)
        print("PROBE FAILED: a piece fails its checks (FAIL lines above).")
        return 1
    manifest = _build_manifest(
        kind="part", name=pname, file=path, print_ready=True, model_path=Path(module.__file__),
        overrides=_overrides(args), profile=profile,
        plates=[{"index": 1, "objects": objects}],
        checks=merge_checks(summaries, "sum"),
        estimate_g=round(grams, 1),
        hints=part.get("hints", {}),   # the part's own slicer settings: the probe shows the fit the part gets
        original_sha256=part.get("source", {}).get("original_sha256"),
        layer_locked=part.get("profile", {}).get("layer_locked", []),
    )
    write_manifest(manifest, out_dir / f"{pname}.print.json")
    print(f"  JSON {_rel(out_dir / f'{pname}.print.json')}")
    print("Print the probe first, try it on the mating object, then print the part.")
    return 0


def cmd_build_all(args) -> int:
    """Build every model folder with its own settings; print one line each and the failures in full."""
    folders = [ROOT / "calibration"] + sorted(
        d for base in ("calibration", "parts", "remix") for d in (ROOT / base).glob("*") if d.is_dir()
    )
    folders = [d for d in folders if any((d / f).exists() for f in ENTRY_FILES)]
    if not folders:
        raise UserError("no model folders found")
    print(f"== building {len(folders)} models")
    failed = skipped = 0
    for folder in folders:
        buffer = io.StringIO()
        t0 = time.perf_counter()
        try:
            with contextlib.redirect_stdout(buffer):
                code = cmd_build(argparse.Namespace(
                    path=folder, all=False, section=None, print_ready=False, set=None,
                    nozzle=args.nozzle, material=args.material))
        except UserError as e:
            code = 2
            buffer.write(f"Error: {e}\n")
        except FileNotFoundError as e:
            from cadlib.logo import LogoMissing

            if not isinstance(e, LogoMissing):
                code = 3
                buffer.write(f"{type(e).__name__}: {e}\n")
            else:  # a logo-only part in a copy without the private logo data: nothing to build here
                skipped += 1
                print(f"  {_rel(folder):<40} {'skipped':<12}   no logo data in this copy")
                continue
        except Exception as e:  # noqa: BLE001  one broken model must not stop the rest
            code = 3
            buffer.write(f"{type(e).__name__}: {e}\n")
        text = buffer.getvalue()
        warns = text.count("[WARN]")
        status = {0: "ok", 1: "FAIL", 2: "error", 3: "crash"}.get(code, f"exit {code}")
        if status == "ok" and warns:
            status = f"ok, {warns} warn"
        print(f"  {_rel(folder):<40} {status:<12} {time.perf_counter() - t0:5.1f} s")
        if code:
            failed += 1
            for line in text.strip().splitlines()[-12:]:
                print(f"      {line}")
    built = len(folders) - failed - skipped
    print(f"{built} of {len(folders)} built" + (f", {failed} failed" if failed else "") + (f", {skipped} skipped" if skipped else ""))
    return 1 if failed else 0


def _write_web_preview(groups, path: Path) -> None:
    """The Mini App's light 3D preview next to the 3MF. A failure here never fails the build."""
    from cadlib.webpreview import write_preview

    try:
        info = write_preview(groups, path)
    except Exception as e:  # noqa: BLE001 - the preview is an extra, the build's files are what count
        print(f"  PREV skipped: {e}")
        return
    print(f"  PREV {_rel(path)}  {info.bytes / 1024:.0f} KB, {info.triangles} triangles")


def _model_out_dirs(root: Path) -> list[Path]:
    """The out/ folders of every part, remix and calibration under root."""
    found = []
    for kind in ("parts", "remix", "calibration"):
        found += [d for d in (root / kind / "out", *sorted((root / kind).glob("*/out"))) if d.is_dir()]
    return found


def cmd_mesh_preview(args) -> int:
    import trimesh

    if args.all:
        out_dirs = _model_out_dirs(ROOT)
    elif args.path is not None:
        out_dirs = [args.path.resolve() / "out"]
    else:
        raise UserError("mesh-preview: give a model folder, or --all")
    for out_dir in out_dirs:
        for model in sorted(out_dir.glob("*.3mf")):
            if model.name.endswith((".gcode.3mf", ".failed.3mf")):
                continue
            target = model.with_name(model.name[: -len(".3mf")] + ".preview.bin")
            if target.exists() and target.stat().st_mtime >= model.stat().st_mtime:
                print(f"  up to date: {_rel(target)}")
                continue
            loaded = trimesh.load(model, process=False)
            meshes = loaded.dump() if isinstance(loaded, trimesh.Scene) else [loaded]
            _write_web_preview([(m, None, 0) for m in meshes if len(m.faces)], target)
    return 0


def _build_kit_part(path: Path, module, profile, label: str | None = None) -> dict:
    """One part of a kit or of a list (cad.py names) built, checked and turned as printed.

    Its checks run on the mesh as designed with its PRINT_DOWN (check_mesh turns it itself). A part
    in colours (cadlib.colours) is checked and ruled as the union of its bodies, and its mesh is the
    colour parts in one (`colours.combined`), so turning it in plan turns every colour."""
    import trimesh

    from cadlib import dfa
    from cadlib.checks import check_mesh
    from cadlib.export import shape_to_mesh
    from cadlib.manifest import validate_hints
    from cadlib.orient import print_ready

    where = f"{label or _rel(path)}: "
    try:
        hints = validate_hints(getattr(module, "PRINT_HINTS", None), profile)
    except ValueError as e:
        raise UserError(f"{where}{e}") from e
    service = _service(module, where)
    declared = _loads(module, where)
    rules_off = _rules_off(module, where)
    from cadlib.manifest import with_loads

    hints = with_loads(hints, declared is not None)
    source, source_hash = _source(module, path, where)
    try:
        reasons = dfa.separate_because(getattr(module, "SEPARATE_BECAUSE", None), where)
        told = dfa.distinct_by(getattr(module, "DISTINCT_BY", None), where)
    except ValueError as e:
        raise UserError(str(e)) from e
    from cadlib import roles, rules
    from cadlib.layers import drain_locks
    from cadlib.style.log import drain

    drain()
    drain_locks()
    roles.drain()
    rules.drain_bridges()
    if getattr(module, "COPIES", None) not in (None, 1):
        print(f"  {where}COPIES = {getattr(module, 'COPIES')!r} ignored: the kit's or the list's count sets the copies")
    result = run_model(module, profile)
    locks = drain_locks()
    marks = roles.drain()   # a kit gets no role map: its parts' marks serve the rules only
    bridges = rules.drain_bridges()
    down = _print_down(getattr(module, "PRINT_DOWN", None), f"{where}PRINT_DOWN")
    if isinstance(result, list):
        raise UserError(f"{where}a part in pieces cannot go into a kit: list its pieces as parts")
    filaments = bodies = None
    if isinstance(result, dict):
        from cadlib import colours

        try:
            filaments = colours.parse(getattr(module, "COLOURS", None), list(result), profile.material)
        except ValueError as e:
            raise UserError(f"{where}{e}") from e
        bodies = [result[f.key] for f in filaments]
        shared = colours.overlaps(filaments, bodies)
        if shared:
            raise UserError(f"{where}colour bodies overlap ({', '.join(shared)})")
        result = colours.union(bodies)
    result, rule_lines, rules_delta, applied = _apply_rules(result, marks, profile, down, rules_off, bridges)
    from cadlib import hardware

    holes = hardware.cuts_holes(marks)
    del marks
    mesh = result if isinstance(result, trimesh.Trimesh) else shape_to_mesh(result)
    report = check_mesh(mesh, profile, int(getattr(module, "EXPECTED_BODIES", 1)), down)
    _add_notes(report, drain())
    for line in rule_lines:
        report.add("Rules", "info", line)
    _part_checks(report, module, path, mesh, profile, down, hints, service, declared, source, source_hash,
                 rules_delta, filaments)
    _add_layer_lock(report, locks, profile)
    bought = _add_hardware(report, module, holes, where)
    if filaments is not None:
        from cadlib import colours

        report.add("Colours", "info", colours.report_line(filaments), id="colours",
                   data={"filaments": [f.manifest() for f in filaments]})
        for note in colours.notes(filaments, profile.material):
            report.add("Colours", "warn", note)
        parts = []
        for f, body in zip(filaments, colours.split_after_rules(result, bodies)):
            part_mesh = shape_to_mesh(body) if body is not None else None
            if part_mesh is None or part_mesh.is_empty or not part_mesh.is_watertight:
                report.add("Colours", "fail", f"colour {f.key}: its body is empty or not closed after the cut "
                           "to the union", id="colour_mesh")
                break
            parts.append((f.key, part_mesh, f.index))
        else:
            mesh = colours.combined(parts, mesh)
    return {
        "name": getattr(module, "NAME", path.name),
        "folder": _rel(path),
        "mesh": print_ready(mesh, down) if down else mesh,
        "hints": hints,
        "report": report,
        "locks": locks,
        "rules": applied,
        "reasons": reasons,
        "distinct_by": told,
        "filaments": filaments,
        "hardware": bought or [],
        "turn": _plate_turn(module, where),
    }


def _plate_turn(module, where: str) -> bool:
    """The model's PLATE_TURN checked: False keeps the part as it lies on a shared plate (its top
    layer's lines then run the same way on every copy); True or absent lets the layout turn it."""
    value = getattr(module, "PLATE_TURN", True)
    if not isinstance(value, bool):
        raise UserError(f"{where}PLATE_TURN must be True or False, got {value!r}")
    return value


def _kit_hardware(counts, by_folder, fasteners) -> None:
    """One line: the kit's bought parts, its parts' HARDWARE times their counts plus kit.py's FASTENERS."""
    from cadlib import hardware

    items = [(item, n * count) for folder, count in counts.items() for item, n in by_folder[folder]["hardware"]]
    extra, unknown = hardware.from_mapping(fasteners)
    if not items and not extra and not unknown:
        return
    c = hardware.cost(items + extra, hardware.load_prices())
    print(f"  Hardware: {hardware.summary(c)}")
    missing = c.missing + unknown
    if missing:
        print(f"  Hardware: no price for {', '.join(missing)} (hardware.toml; FASTENERS names like \"M3x10\" or \"nut M3\")")


def _turned(mesh, along: str):
    """The mesh turned about Z by 90 degrees when that puts its long side along `along` ("x" or "y").
    Turning in plan keeps the print orientation: the side on the bed stays on the bed."""
    import numpy as np
    import trimesh

    w, d = mesh.extents[0], mesh.extents[1]
    if (along == "x" and d > w) or (along == "y" and w > d):
        m = mesh.copy()
        m.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, (0, 0, 1)))
        return m
    return mesh


def _split_to_fit(objects, used, profile, kit_name, before):
    """The parts listed for one plate on as few plates as fit.

    Rows of boxes as before when they fit one plate (as listed, then turned long sides along X, then
    along Y). Otherwise `cadlib.plate.lay_out`: the boxes packed with the clearance each part needs
    (printer.toml [plate]), turned by 90 degrees where that helps, then the emptiest plates emptied by
    the parts' outlines (cadlib.nesting). Never more plates than the rows gave. A part that can't fit
    even alone stays on a plate of its own, so the 3MF writer names it.

    Returns (objects, used, centres) per plate, the objects in the order listed: `centres` are their
    places for `write_plates_3mf(layouts=)`, None for a plate laid out in rows of boxes."""
    from cadlib import nesting, plate
    from cadlib.export import layout_plate

    bed_xy, margin = profile.build_volume_mm[:2], profile.bed_margin_mm
    try:
        avoid = plate.rules(profile).exclude_mm
    except (ValueError, KeyError) as e:
        raise UserError(f"printer.toml [plate]: {e}") from e

    def fits(objs) -> bool:
        try:
            layout_plate([m for _, m in objs], bed_xy, margin)
            return True
        except ValueError:
            return False

    brims = any(plate.brim(info.get("hints"), plate.rules(profile)) for info in used)
    if not avoid and not brims:   # rows know nothing of bed regions to avoid or of the room a brim takes
        if fits(objects):
            return [(objects, used, None)]
        for along in ("x", "y"):
            turned = [(name, _turned(m, along) if info.get("turn", True) else m)
                      for (name, m), info in zip(objects, used)]
            if fits(turned):
                print(f"  {kit_name}: plate {before + 1}: parts turned in plan to fit the bed")
                return [(turned, used, None)]
    layout = plate.lay_out([m for _, m in objects], [info.get("hints") for info in used],
                           [info.get("turn", True) for info in used], profile)
    out = []
    for places in layout.plates:
        if set(places) & set(layout.alone):   # too big for the bed: the writer refuses it by name
            out.append(([objects[i] for i in places], [used[i] for i in places], None))
            continue
        out.append(([(objects[i][0], nesting.turned(objects[i][1], angle)) for i, (angle, _) in places.items()],
                    [used[i] for i in places], [centre for _, centre in places.values()]))
    how = f"at least {layout.gap_mm:g} mm apart" + (
        f", {layout.nested} plate{'s' if layout.nested != 1 else ''} saved by nesting parts by their outlines"
        if layout.nested else "")
    if len(out) == 1:
        print(f"  {kit_name}: plate {before + 1}: parts packed to fit the bed ({how})")
    else:
        print(f"  {kit_name}: plate {before + 1} doesn't fit the bed: split into {len(out)} plates ({how})")
    return out


def _plate_layouts(plates, centres, bed_xy, margin):
    """The centres of every plate for write_plates_3mf: the packed ones as given, the rest in rows.
    ValueError naming the plate whose part is too big for the bed."""
    from cadlib.export import layout_plate

    out = []
    for plate, given in zip(plates, centres):
        if given is not None:
            out.append(given)
            continue
        try:
            out.append(layout_plate([m for _, m in plate], bed_xy, margin))
        except ValueError as e:   # a part too big for any plate
            raise ValueError(f"plate {len(out) + 1} ({', '.join(name for name, _ in plate)}): {e}") from e
    return out


def _given(args, name: str):
    """The value --set gives `name`, as the model would get it, or None."""
    for item in getattr(args, "set", None) or []:
        key, sep, raw = item.partition("=")
        if sep and key.strip() == name:
            try:
                return ast.literal_eval(raw.strip())
            except (ValueError, SyntaxError):
                return raw.strip()
    return None


def _plates_preview(name: str, plates, layouts, path: Path, out_dir: Path, bed_xy) -> None:
    """Prints the plates of a written 3MF and draws them as placed: `<name>.png` and the Mini App's
    3D preview `<name>.preview.bin` (a kit, a list of copies)."""
    import trimesh

    from cadlib.export import plate_origin
    from cadlib.preview import render_preview

    placed = []
    placed_plates = []  # the plate number (1..) of each placed mesh, for the 3D preview
    for n, (plate, centres) in enumerate(zip(plates, layouts)):
        ox, oy = plate_origin(n, len(plates), bed_xy)
        print(f"  plate {n + 1}: {', '.join(oname for oname, _ in plate)}")
        for (_, mesh), (cx, cy) in zip(plate, centres):
            m = mesh.copy()
            lo, hi = m.bounds
            m.apply_translation((ox + cx - (lo[0] + hi[0]) / 2, oy + cy - (lo[1] + hi[1]) / 2, -lo[2]))
            placed.append(m)
            placed_plates.append(n + 1)
    print(f"  3MF  {_rel(path)}  {path.stat().st_size / 1024:.0f} KB")
    png = render_preview(trimesh.util.concatenate(placed), out_dir / f"{name}.png", f"{name}: the plates as in the 3MF")
    print(f"  PNG  {_rel(png)}")
    _write_web_preview([(m, None, n) for m, n in zip(placed, placed_plates)], out_dir / f"{name}.preview.bin")


def cmd_names(args) -> int:
    """One model, a list of texts (cadlib.names): each value built as a copy of the part with that
    text in its parameter, checked as a kit part, all copies laid out on as few plates as fit, one
    3MF `out/<NAME>-names.3mf` and one print manifest. A copy that fails its checks or does not
    build is named and no manifest is written."""
    import contextlib
    import io

    from cadlib import names
    from cadlib.export import write_plates_3mf
    from cadlib.manifest import remove_stale

    t0 = time.perf_counter()
    folder = args.path.resolve()
    module = load_model(folder)
    param = args.param or getattr(module, "TEXT_PARAM", None)
    try:
        rows = names.read_list(args.list, param, Path.cwd())
    except ValueError as e:
        raise UserError(str(e)) from e
    for key in rows[0]:
        if not key.isupper() or not hasattr(module, key):
            raise UserError(f"the model has no parameter {key!r} (an UPPER_CASE name at the top of model.py)")
    # An empty FONT cell keeps the font --set or the model gives: it is not an override to "".
    rows = [{k: v for k, v in row.items() if k != "FONT" or v} for row in rows]
    for row in rows:   # the font a copy uses: its FONT column, else --set FONT, else the model's FONT (cadlib.text)
        font = row.get("FONT") or _given(args, "FONT") or getattr(module, "FONT", None)
        for key, value in row.items():
            if key == "FONT":
                continue
            try:
                missing = names.missing_glyphs(value, font)
            except ValueError as e:
                raise UserError(str(e)) from e
            if missing:
                raise UserError(f"{value!r}: the font {font or 'DejaVu Sans Bold'} has no {' '.join(missing)}")
    profile = _profile(args)
    bed_xy = profile.build_volume_mm[:2]
    base = getattr(module, "NAME", folder.name)
    list_name = f"{base}-names"
    out_dir = folder / "out"
    out_dir.mkdir(exist_ok=True)
    remove_stale(out_dir / f"{list_name}.print.json")
    given = list(getattr(args, "set", None) or [])
    apply_overrides(module, given)()   # a bad --set fails here, once, before any copy
    labels = names.object_names(rows)
    objects, used, failures = [], [], []
    print(f"== {list_name}: {len(rows)} copies of {_rel(folder)} ({profile.printer}, {profile.material})")
    for label, row in zip(labels, rows):
        # --set and the copy's values in one call: a value --set gives is never recomputed from the text
        restore = None
        try:
            with contextlib.redirect_stdout(io.StringIO()):   # the "set NAME = ..." lines per copy
                restore = apply_overrides(module, given + [f"{k}={v!r}" for k, v in row.items()])
            info = _build_kit_part(folder, module, profile, label=label)
        except Exception as e:   # one copy's value tripping the model fails that copy, not the list
            print(f"  {label}: FAIL {e if isinstance(e, UserError) else f'{type(e).__name__}: {e}'}")
            failures.append(label)
            continue
        finally:
            if restore is not None:
                restore()
        failed = [c for c in info["report"].checks if c.level == "fail"]
        if failed:
            print(f"  {label}: FAIL " + "; ".join(f"{c.name}: {c.message}" for c in failed))
            failures.append(label)
        else:
            warned = [c for c in info["report"].checks if c.level == "warn"]
            print(f"  {label}: ok" + (f", {len(warned)} warnings ({', '.join(sorted({c.name for c in warned}))})"
                                      if warned else ""))
        objects.append((label, info["mesh"]))
        used.append(info)
    if not objects:
        print(f"NAMES FAILED ({time.perf_counter() - t0:.1f} s): no copy built")
        return 1
    plates, plate_parts, centres = [], [], []
    for group_objects, group_used, group_centres in _split_to_fit(objects, used, profile, list_name, 0):
        plates.append(group_objects)
        plate_parts.append(group_used)
        centres.append(group_centres)
    path = out_dir / f"{list_name}.3mf"
    try:
        layouts = write_plates_3mf(plates, path, bed_xy, profile.bed_margin_mm,
                                   layouts=_plate_layouts(plates, centres, bed_xy, profile.bed_margin_mm))
    except ValueError as e:
        raise UserError(f"{list_name}: {e}") from e
    from cadlib.estimate import estimate

    grams = sum(estimate(m.metadata.get("union", m), profile).printed_g for _, m in objects)
    print(f"  {len(objects)} copies on {len(plates)} plate{'s' if len(plates) != 1 else ''}, "
          f"≈ {grams:.0f} g of {profile.material}")
    _plates_preview(list_name, plates, layouts, path, out_dir, bed_xy)
    elapsed = time.perf_counter() - t0
    _settle_files(out_dir, list_name, bool(failures))
    if failures:
        print(f"NAMES FAILED ({elapsed:.1f} s): no manifest, {', '.join(failures)} "
              f"{'fails its' if len(failures) == 1 else 'fail their'} checks (cad.py build {_rel(folder)} "
              f"--set {param or 'PARAM'}=...)")
        return 1
    try:
        filaments = _kit_filaments(plate_parts)
    except ValueError as e:
        raise UserError(f"{list_name}: {e}") from e
    _write_plates_manifest(list_name, path, plates, plate_parts, profile, Path(module.__file__), _overrides(args),
                           filaments=filaments)
    print(f"  JSON {_rel(out_dir / f'{list_name}.print.json')}")
    print(f"  {NO_ROLE_MAP}: a list of copies")
    print(f"Done in {elapsed:.1f} s.")
    return 0


def cmd_fonts(args) -> int:
    """Lists the fonts `cadlib.text.label(..., font=)` can use, and warns about a font in fonts/
    (committed, public) whose licence is not an open one: it belongs in fonts/local/."""
    from cadlib import text

    try:
        fonts = text.list_fonts()
    except ValueError as e:
        raise UserError(str(e)) from e
    print("default: DejaVu Sans Bold (matplotlib), Ukrainian: yes")
    if not fonts:
        print("no fonts in fonts/ or fonts/local/: put a .ttf or .otf there (README, Lettering fonts)")
        return 0
    bad = []
    for f in fonts:
        where = "fonts/local" if f.local else "fonts"
        licence = f.licence.splitlines()[0][:70] if f.licence else "no licence in the file"
        mark = ""
        if not f.local and not f.open:
            mark = "  WARN: not an open licence, move it to fonts/local/"
            bad.append(f.path.name)
        print(f"{where:11} {f.path.name:34} {f.family} {f.style}, Ukrainian: {'yes' if f.ukrainian else 'no'}, "
              f"{licence}{mark}")
    return 1 if bad else 0


def cmd_assembly(args) -> int:
    """Build each part of every assembly in <folder>/kit.py as designed (not turned for printing), move it
    by its offset and draw them together: out/<name>.assembly.png and the Mini App's 3D preview,
    out/<name>.assembly.preview.bin. Parts designed in one shared frame take the offset (0, 0, 0)."""
    import trimesh

    from cadlib.export import shape_to_mesh
    from cadlib.preview import render_preview

    t0 = time.perf_counter()
    folder = args.path.resolve()
    kit_file = folder / "kit.py"
    if not kit_file.is_file():
        raise UserError(f"no kit.py in {_rel(folder)}")
    spec = importlib.util.spec_from_file_location(f"cadasm_{folder.name.replace('-', '_')}", kit_file)
    kit_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kit_module)
    assemblies = getattr(kit_module, "ASSEMBLY", None)
    if not isinstance(assemblies, dict) or not assemblies:
        raise UserError("kit.py needs ASSEMBLY = {name: [(part folder, (dx, dy, dz)), ...]} for an assembly")
    profile = _profile(args)
    out_dir = folder / "out"
    out_dir.mkdir(exist_ok=True)
    for name, parts in assemblies.items():
        meshes = []
        for rel, offset in parts:
            path = (folder / rel).resolve()
            try:
                result = _whole(run_model(load_model(path), profile), "assembly")
            except UserError as e:
                raise UserError(f"{_rel(path)}: {e}") from e
            mesh = result if isinstance(result, trimesh.Trimesh) else shape_to_mesh(result)
            mesh = mesh.copy()
            mesh.apply_translation(tuple(float(v) for v in offset))
            meshes.append(mesh)
            print(f"  {_rel(path)} at {tuple(offset)}")
        png = render_preview(trimesh.util.concatenate(meshes), out_dir / f"{name}.assembly.png", f"{name}: assembled")
        print(f"== {name}: {len(meshes)} parts\n  PNG  {_rel(png)}")
        _write_web_preview([(m, None, 0) for m in meshes], out_dir / f"{name}.assembly.preview.bin")
    print(f"Done in {time.perf_counter() - t0:.1f} s.")
    return 0


def cmd_kit(args) -> int:
    """Build each part of every kit in <folder>/kit.py, turn it as printed and write one 3MF per kit.

    Each part gets the same checks as `build` (mesh, environment, loads, a remix's original and its
    EXPECTED_VOLUME_DELTA); only the re-check of the written 3MF and FEA are build-only."""
    from cadlib.export import write_plates_3mf
    from cadlib.manifest import remove_stale

    t0 = time.perf_counter()
    folder = args.path.resolve()
    kit_file = folder / "kit.py"
    if not kit_file.is_file():
        raise UserError(f"no kit.py in {_rel(folder)}")
    spec = importlib.util.spec_from_file_location(f"cadkit_{folder.name.replace('-', '_')}", kit_file)
    kit_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kit_module)
    kits = getattr(kit_module, "KITS", None)
    if not isinstance(kits, dict) or not kits:
        raise UserError("kit.py needs KITS = {name: [plate, ...]}, a plate being [(part folder, count), ...]")
    from cadlib import dfa

    try:
        bought = dfa.fasteners(getattr(kit_module, "FASTENERS", None), list(kits), "kit.py: ")
    except ValueError as e:
        raise UserError(str(e)) from e
    profile = _profile(args)
    bed_xy = profile.build_volume_mm[:2]
    out_dir = folder / "out"
    out_dir.mkdir(exist_ok=True)
    for kit_name in kits:  # first of all, so that no error in one kit leaves another kit's old manifest behind
        remove_stale(out_dir / f"{kit_name}.print.json")
    failures: list[str] = []
    built: dict[Path, dict] = {}

    def part(rel: str) -> dict:
        """A part folder (relative to the kit's folder) built and turned as printed; each built once."""
        path = (folder / rel).resolve()
        if path not in built:
            built[path] = _build_kit_part(path, load_model(path), profile)
        return built[path]

    for kit_name, plate_list in kits.items():
        manifest_path = out_dir / f"{kit_name}.print.json"
        plates = []
        plate_parts = []  # per plate: the built part behind each object
        centres = []  # per plate: nested places, or None for rows of boxes
        counts: dict[str, int] = {}  # part folder -> copies in the whole kit, in kit.py's order
        for plate in plate_list:
            objects = []
            used = []
            for rel, count in plate:
                info = part(rel)
                counts[info["folder"]] = counts.get(info["folder"], 0) + count
                name = info["name"]
                objects += [(name if count == 1 else f"{name}#{k + 1}", info["mesh"]) for k in range(count)]
                used += [info] * count
            names = [n for n, _ in objects]
            dupes = sorted({n for n in names if names.count(n) > 1})
            if dupes:
                raise UserError(f"{kit_name}: duplicate object name {', '.join(map(repr, dupes))} on one plate")
            for group_objects, group_used, group_centres in _split_to_fit(objects, used, profile, kit_name, len(plates)):
                plates.append(group_objects)
                plate_parts.append(group_used)
                centres.append(group_centres)
        path = out_dir / f"{kit_name}.3mf"
        try:
            layouts = write_plates_3mf(plates, path, bed_xy, profile.bed_margin_mm,
                                       layouts=_plate_layouts(plates, centres, bed_xy, profile.bed_margin_mm))
        except ValueError as e:
            raise UserError(f"{kit_name}: {e}") from e
        print(f"== {kit_name}: {len(plates)} plates, {sum(map(len, plates))} parts ({profile.printer}, {profile.material})")
        _plates_preview(kit_name, plates, layouts, path, out_dir, bed_xy)
        by_folder = {i["folder"]: i for i in built.values()}
        dfa_report = dfa.summary([
            dfa.KitPart(f, by_folder[f]["name"], c, by_folder[f]["mesh"], by_folder[f]["reasons"], by_folder[f]["distinct_by"])
            for f, c in counts.items()], bought.get(kit_name))
        for line in dfa_report.format().splitlines():
            print(f"  {line}")
        _kit_hardware(counts, by_folder, bought.get(kit_name) or {})
        failed = sorted({i["folder"] for used in plate_parts for i in used if i["report"].failed})
        _settle_files(out_dir, kit_name, bool(failed))
        if failed:
            verb = "fails its" if len(failed) == 1 else "fail their"
            print(f"  no manifest: {', '.join(failed)} {verb} checks")
            failures.append(f"{kit_name}: {', '.join(failed)} {verb} checks (see cad.py build <part>)")
            continue
        try:
            filaments = _kit_filaments(plate_parts)
        except ValueError as e:
            raise UserError(f"{kit_name}: {e}") from e
        _write_plates_manifest(kit_name, path, plates, plate_parts, profile, kit_file, {}, filaments=filaments)
        print(f"  JSON {_rel(manifest_path)}")
        print(f"  {NO_ROLE_MAP}: a kit")
    elapsed = time.perf_counter() - t0
    if failures:
        for line in failures:
            print(f"KIT FAILED ({elapsed:.1f} s): {line}")
        return 1
    print(f"Done in {elapsed:.1f} s. Each part's own checks are in its build report (cad.py build).")
    return 0


# --- utilities --------------------------------------------------------------


def _load_file(path: Path):
    from cadlib.meshio import load_mesh

    if not path.is_file():
        raise UserError(f"no such file: {path}")
    try:
        return load_mesh(path)
    except ValueError as e:
        raise UserError(str(e)) from e


def _print_down(value, where: str):
    """The side for the bed from the model (PRINT_DOWN) or the flag (--down), checked up front."""
    if value is None:
        return None
    from cadlib.checks import down_vector

    try:
        down_vector(value)
    except ValueError as e:
        raise UserError(f"{where}: {e}") from e
    return value


def _out_dir_for(file: Path) -> Path:
    """PNGs for a file go into out/ next to it; nothing is written into source/."""
    parent = file.resolve().parent
    if parent.name == "out":  # a built file: its pictures go next to it, not into out/out/
        return parent
    return (parent.parent if parent.name == "source" else parent) / "out"


def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(Path.cwd()))
    except ValueError:
        return str(path)


if __name__ == "__main__":
    sys.exit(main())
