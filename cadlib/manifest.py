"""Print manifest (``out/<name>.print.json``, schema 1) for the slicing connector.

CAD Workshop never slices and never talks to the printer: it only writes down what was built
(file hash, checks, weight estimate, the author's print hints) so a separate tool can pick the
file up. The shape is pinned by the consumer's fixtures; its reader is strict on hint values.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Callable, Final

from .checks import Report
from .config import PRINTER_TOML, ROOT, Profile, material_names

SCHEMA: Final = 1
INFILL_PATTERNS: Final = (
    "grid", "gyroid", "honeycomb", "cubic", "line",
    "rectilinear", "zig-zag", "adaptivecubic", "lightning",
)
MAX_REASON_CHARS: Final = 200
# bambu-mcp's caps (its manifest.py): a manifest past one is refused whole, so it is never written.
NAME_RE: Final = re.compile(r"[A-Za-z0-9._ -]{1,100}")   # name, file and role map file name
MAX_PLATES: Final = 50
MAX_OBJECTS: Final = 200          # per plate
MAX_LOCK_REASONS: Final = 20
MAX_LOCK_REASON_LEN: Final = 300
# Print goals for PRINT_HINTS["goal"]: one key or [primary, secondary]; bambu-mcp defines their settings.
GOAL_KEYS: Final = ("balanced", "speed", "strength", "quality", "cheap", "light", "fit", "watertight")


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _one_of(*allowed: str) -> tuple[Callable[[object], bool], str]:
    return (lambda v: isinstance(v, str) and v in allowed), "one of " + ", ".join(allowed)


def _is_goal(v: object) -> bool:
    if isinstance(v, str):
        return v in GOAL_KEYS
    return (
        isinstance(v, list)
        and 1 <= len(v) <= 2
        and all(isinstance(k, str) and k in GOAL_KEYS for k in v)
        and len(set(v)) == len(v)
    )


# key -> (validator, human description of the allowed values). `material` is checked separately
# against printer.toml (the consumer only requires a non-empty string).
HINT_KEYS: Final[dict[str, tuple[Callable[[object], bool], str]]] = {
    "walls": (lambda v: _is_int(v) and 1 <= v <= 10, "an integer 1..10"),
    "infill_pct": (lambda v: _is_int(v) and 0 <= v <= 100, "an integer 0..100"),
    "infill_pattern": _one_of(*INFILL_PATTERNS),
    "supports": _one_of("none", "auto", "tree", "normal"),
    "brim": _one_of("none", "auto", "outer"),
    "material": (lambda v: isinstance(v, str) and bool(v.strip()), "a key of [materials.*] in printer.toml"),
    "material_reason": (
        lambda v: isinstance(v, str) and len(v) <= MAX_REASON_CHARS,
        f"a string of at most {MAX_REASON_CHARS} characters",
    ),
    "goal": (_is_goal, "one of " + ", ".join(GOAL_KEYS) + ", or a list of two different ones"),
    "goal_reason": (
        lambda v: isinstance(v, str) and len(v) <= MAX_REASON_CHARS,
        f"a string of at most {MAX_REASON_CHARS} characters",
    ),
    # true when the part declares LOADS: bambu-mcp warns about a weak plastic. Set by the build only.
    "loads": (lambda v: isinstance(v, bool), "true or false"),
}
# Hints the build sets itself: a model may not give them in PRINT_HINTS.
AUTO_HINTS: Final = {"loads": "it is set by the build from LOADS (declare the loads there)"}


def validate_hints(hints: object, profile: Profile, printer_toml: Path = PRINTER_TOML) -> dict:
    """Check a part's PRINT_HINTS and return a cleaned copy; ValueError names the bad key and the allowed values.

    `profile` is accepted for symmetry with the other cadlib entry points: the list of plastics
    comes from printer.toml (a Profile only knows the selected one).
    """
    if hints is None:
        return {}
    if not isinstance(hints, dict):
        raise ValueError(f"PRINT_HINTS must be a dict, got {type(hints).__name__}")
    for key, value in hints.items():
        if key in AUTO_HINTS:
            raise ValueError(f"PRINT_HINTS: leave out {key}: {AUTO_HINTS[key]}")
        if key not in HINT_KEYS:
            allowed = ", ".join(k for k in HINT_KEYS if k not in AUTO_HINTS)
            raise ValueError(f"PRINT_HINTS: unknown key {key!r} (allowed: {allowed})")
        ok, allowed = HINT_KEYS[key]
        if not ok(value):
            raise ValueError(f"PRINT_HINTS: {key} must be {allowed}, got {value!r}")
        if key == "material":
            names = material_names(printer_toml)
            if value not in names:
                raise ValueError(
                    f"PRINT_HINTS: material {value!r} isn't described in printer.toml, there are: {', '.join(names)}"
                )
    return dict(hints)


def with_loads(hints: dict, loads: bool) -> dict:
    """The hints with `loads` set when the part declares LOADS (cadlib.loads)."""
    return {**hints, "loads": True} if loads else dict(hints)


def _count(report: Report, id: str) -> int:
    """The count a warning check carries in its data; matched by id, never by its wording."""
    for c in report.checks:
        if c.id == id and c.level == "warn":
            if "count" not in c.data:
                raise ValueError(f"check {c.name!r} ({id}) warns without its count in data")
            return int(c.data["count"])
    return 0


def _warns(report: Report, id: str) -> bool:
    return any(c.id == id and c.level == "warn" for c in report.checks)


def checks_summary(report: Report) -> dict:
    """The few check results the slicing connector needs (a missing check counts as 0 / False)."""
    islands = _count(report, "islands")
    bodies = _count(report, "bodies_above_the_bed")
    overhang = _warns(report, "overhangs")
    return {
        "failed": report.failed,
        "islands": islands,
        "bodies_above_bed": bodies,
        "overhang_warn": overhang,
        "base_warn": _warns(report, "base"),
        "supports_suggested": islands > 0 or bodies > 0 or overhang,
    }


_CHECK_INTS: Final = ("islands", "bodies_above_bed")
_CHECK_BOOLS: Final = ("failed", "overhang_warn", "base_warn")


def merge_checks(summaries: list[dict], how: str) -> dict:
    """Combine checks_summary() dicts: flags are OR-ed, counts take the worst ("max") or add up ("sum")."""
    if how not in ("max", "sum"):
        raise ValueError(f"how must be 'max' or 'sum', got {how!r}")
    pick = max if how == "max" else sum
    merged: dict = {k: any(s[k] for s in summaries) for k in _CHECK_BOOLS}
    merged.update({k: pick([s[k] for s in summaries] or [0]) for k in _CHECK_INTS})
    merged["supports_suggested"] = any(s["supports_suggested"] for s in summaries)
    return merged


def plate_hints(hints: list[dict]) -> tuple[dict, list[str]]:
    """Hints of the parts on one plate: the common hints when all parts agree, else ({}, sorted conflicting keys).

    A key one part sets and another leaves out is a conflict too: the plate would print one of them
    with settings it never asked for. `loads` is no conflict: the plate carries it when any of its
    parts does, conflicts or not (it only makes bambu-mcp warn about a weak plastic)."""
    loads = any(h.get("loads") for h in hints)
    hints = [{k: v for k, v in h.items() if k != "loads"} for h in hints]
    keys = sorted({k for h in hints for k in h})
    conflicts = [
        k for k in keys
        if len({json.dumps(h[k], sort_keys=True) if k in h else None for h in hints}) > 1
    ]
    merged = {} if conflicts or not hints else dict(hints[0])
    return with_loads(merged, loads), conflicts


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT, capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    commit = out.stdout.strip()
    return commit if out.returncode == 0 and commit else None


def _check_caps(name: str, file: str, roles: str | None, plates: list[dict], locked: list[str]) -> None:
    """ValueError naming the reason when bambu-mcp would refuse the manifest."""
    names = "1..100 characters of A-Z a-z 0-9 . _ - space, not starting with a dot"
    for what, value in (("name", name), ("file", file), ("roles", roles)):
        if value is not None and (not NAME_RE.fullmatch(value) or value.startswith(".") or not value.strip()):
            raise ValueError(f"the manifest {what} {value!r} must be {names} (bambu-mcp refuses others): "
                             "give the part a NAME like that")
    if len(plates) > MAX_PLATES:
        raise ValueError(f"{len(plates)} plates, bambu-mcp takes at most {MAX_PLATES}: split the kit")
    for plate in plates:
        if len(plate.get("objects", [])) > MAX_OBJECTS:
            raise ValueError(f"plate {plate.get('index')}: {len(plate['objects'])} objects, bambu-mcp takes at "
                             f"most {MAX_OBJECTS} a plate")
    if len(locked) > MAX_LOCK_REASONS:
        raise ValueError(f"the layer height is locked for {len(locked)} reasons, bambu-mcp takes at most "
                         f"{MAX_LOCK_REASONS}")
    long = [r for r in locked if len(r) > MAX_LOCK_REASON_LEN or not r.strip()]
    if long:
        raise ValueError(f"a layer lock reason must be 1..{MAX_LOCK_REASON_LEN} characters: {long[0][:60]!r}")


def build_manifest(
    *,
    kind: str,
    name: str,
    file: Path,
    print_ready: bool,
    model_path: Path,
    overrides: dict[str, str],
    profile: Profile,
    plates: list[dict],
    checks: dict,
    estimate_g: float,
    hints: dict,
    original_sha256: str | None,
    layer_locked: list[str] | None = None,
    roles: str | None = None,
    rules: dict[str, dict[str, int]] | None = None,
    calibration: dict | None = None,
    filaments: list[dict] | None = None,
    copies: int = 1,
) -> dict:
    """`layer_locked`: why the geometry needs the profile's layer height (cadlib.layers.lock); the
    slicing side keeps `profile.layer_mm` when the list is not empty. `roles`: the file name of the
    part's role map (cadlib.rolemap), an optional top-level key left out when there is none.

    `rules`: the geometry rules (cadlib.rules) that changed the part and how many things each changed,
    `{"bed_chamfer": {"edges": 4}, "teardrop": {"holes": 2}}` (units: cadlib.rules.UNITS; a kit or a
    part in pieces adds up its objects), so the slice summary can say what the build changed. An
    optional top-level key, left out when no rule changed anything. `calibration`: the block of
    cadlib.calibration for a calibration print; the key is left out when None. `copies`: a part laid
    out N times on its plate (cadlib.copies), an object per copy; the key is left out for one copy.

    ValueError when the manifest breaks one of bambu-mcp's caps (name, plates, objects, lock reasons)."""
    locked = sorted(set(layer_locked or []))
    _check_caps(name, Path(file).name, roles, plates, locked)
    model_sha = _sha256(model_path)
    commit = _git_commit()
    manifest = {
        "schema": SCHEMA,
        "kind": kind,
        "name": name,
        "file": Path(file).name,
        "file_sha256": _sha256(file),
        "model_sha256": model_sha,
        "git_commit": commit,
        "print_ready": print_ready,
        "profile": {
            "material": profile.material,
            "nozzle_mm": profile.nozzle_mm,
            "layer_mm": profile.layer_mm,
            "layer_locked": locked,
            "tolerances": {
                "hole_mm": profile.hole_clearance_mm,
                "press_mm": profile.press_fit_mm,
                "slide_mm": profile.slide_fit_mm,
                "shaft_press_mm": profile.shaft_press_mm,
                "shaft_slide_mm": profile.shaft_slide_mm,
                "thread_mm": profile.thread_clearance_mm,
            },
        },
        "estimate": {"grams": estimate_g},
        "checks": checks,
        "hints": hints,
        "plates": plates,
        "source": {
            "git_commit": commit,
            "model_sha256": model_sha,
            "original_sha256": original_sha256,
            "overrides": dict(overrides),
        },
    }
    if roles is not None:
        manifest["roles"] = roles
    if rules:
        manifest["rules"] = {name: dict(counts) for name, counts in rules.items()}
    if calibration is not None:
        manifest["calibration"] = calibration
    if copies > 1:
        manifest["copies"] = copies
    if filaments:
        # A part in colours (cadlib.colours): bambu-mcp's contract, {index, material, color, name?}
        # per filament; each plate lists the indexes it uses.
        manifest["filaments"] = filaments
    return manifest


def write_manifest(manifest: dict, path: Path) -> None:
    """UTF-8, LF, indent 1, keys sorted, trailing newline."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(manifest, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def remove_stale(path: Path) -> None:
    """A stale manifest must never describe a file that is not print-ready."""
    Path(path).unlink(missing_ok=True)
