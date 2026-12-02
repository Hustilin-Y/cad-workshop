"""Design for assembly: a kit's part count and why each part is separate (cad.py kit).

Every separate part has to earn it: it moves against the parts it joins, it is another material, it
has to be separate to get the others together, or the printer forces the split (too big, a side that
needs another orientation). A part with none of these is a candidate to merge into its neighbour.
A part's model says which in `SEPARATE_BECAUSE`; the kit counts the parts that say so (N_min, the base
part always counts) against all parts (N) and lists the rest.

Two different parts that look almost the same get swapped in assembly. The kit flags pairs whose
volume and size agree closely (mirror pairs above all) unless one of them says in `DISTINCT_BY`
what tells them apart (a mark from cadlib.marks, a colour).

A separate part under 6 mm in its largest size, or under 2 mm in its smallest, takes tweezers or a
fingernail to pick up and place: the kit warns, to join it to a larger part or make it bigger.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

import numpy as np
import trimesh

from .checks import Report

REASONS = {
    "moves": "moves against the parts it joins",
    "material": "another material, or kept apart from the rest",
    "assembly": "the other parts could not go together without it being separate",
    "print": "the printer forces the split (bed size, another orientation)",
}
ALIKE_VOLUME = 0.03     # look-alike parts: volumes within 3 %
ALIKE_SIZE_MM = 0.5     # and each sorted bounding-box side within 0.5 mm
GRAB_MIN_MM = 6.0       # a part shorter than this in its largest size is hard to pick up (DFMA 3.7)
GRAB_THIN_MM = 2.0      # one thinner than this in its smallest size too


@dataclass
class KitPart:
    """One part folder in a kit: its object name, how many copies, and what its model declares."""
    folder: str
    name: str
    count: int
    mesh: trimesh.Trimesh
    reasons: tuple[str, ...] = ()
    distinct_by: str = ""


def separate_because(value: object, where: str) -> tuple[str, ...]:
    """A model's SEPARATE_BECAUSE: one reason or a list of them, from REASONS; None means none given."""
    if value is None:
        return ()
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, (list, tuple)) or not items:
        raise ValueError(f"{where}SEPARATE_BECAUSE is one of {', '.join(REASONS)} or a list of them")
    bad = [r for r in items if r not in REASONS]
    if bad:
        raise ValueError(f"{where}SEPARATE_BECAUSE {bad[0]!r} is not one of {', '.join(REASONS)}")
    return tuple(dict.fromkeys(items))


def distinct_by(value: object, where: str) -> str:
    """A model's DISTINCT_BY: what tells it apart from a look-alike part, in words."""
    if value is None:
        return ""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}DISTINCT_BY is a short text: what tells this part from its look-alike")
    return value.strip()


def fasteners(value: object, kits: Sequence[str], where: str) -> dict[str, dict[str, int]]:
    """kit.py's FASTENERS = {kit name: {"M3x10 countersunk": 4, ...}}: bought parts the kit needs."""
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ValueError(f"{where}FASTENERS is {{kit name: {{fastener: count}}}}")
    out = {}
    for kit, items in value.items():
        if kit not in kits:
            raise ValueError(f"{where}FASTENERS names kit {kit!r}, KITS has {', '.join(map(repr, kits))}")
        if not isinstance(items, Mapping) or not all(
                isinstance(k, str) and k.strip() and isinstance(n, int) and not isinstance(n, bool) and n > 0
                for k, n in items.items()):
            raise ValueError(f"{where}FASTENERS[{kit!r}] is {{fastener: count}}, counts whole and positive")
        out[kit] = dict(items)
    return out


def _alike(a: trimesh.Trimesh, b: trimesh.Trimesh) -> bool:
    va, vb = abs(a.volume), abs(b.volume)
    if max(va, vb) <= 0 or abs(va - vb) > ALIKE_VOLUME * max(va, vb):
        return False
    sa, sb = np.sort(a.extents), np.sort(b.extents)
    return bool(np.all(np.abs(sa - sb) <= ALIKE_SIZE_MM))


def summary(parts: Sequence[KitPart], bought: Mapping[str, int] | None = None) -> Report:
    """The DFA lines for one kit. parts[0] is the base part: it counts in N_min with or without a reason."""
    report = Report()
    bought = dict(bought or {})
    n = sum(p.count for p in parts)
    n_fast = sum(bought.values())
    n_min = sum(p.count for i, p in enumerate(parts) if i == 0 or p.reasons)
    kinds = len(parts)
    fast = f", {n_fast} bought ({', '.join(f'{c} × {k}' for k, c in bought.items())})" if bought else ""
    report.add("DFA parts", "info",
               f"{n} printed ({kinds} kinds){fast}; N_min {n_min} of {n}: the base part and the parts that say why they are separate",
               id="dfa_parts", data={"parts": n, "kinds": kinds, "fasteners": n_fast, "n_min": n_min})
    if n > 1:
        loose = [p for i, p in enumerate(parts) if i and not p.reasons]
        if loose:
            names = ", ".join(p.name for p in loose)
            report.add("DFA separate", "info",
                       f"{names}: no SEPARATE_BECAUSE. Merge into a neighbour, or say why ({', '.join(REASONS)})",
                       id="dfa_separate", data={"parts": [p.folder for p in loose]})
    if n_fast:
        report.add("DFA fasteners", "info",
                   "each bought fastener is a part too: a snap or press fit does it in print where the joint need not open",
                   id="dfa_fasteners", data={"count": n_fast})
    alike, told = [], []
    for i, a in enumerate(parts):
        for b in parts[i + 1:]:
            if _alike(a.mesh, b.mesh):
                (told if a.distinct_by or b.distinct_by else alike).append((a, b))
    if alike:
        pairs = "; ".join(f"{a.name} and {b.name}" for a, b in alike)
        report.add("DFA look-alike", "warn",
                   f"{pairs} are nearly the same size and volume and will get swapped: mark them "
                   "(cadlib.marks) or make them one part, then say how in DISTINCT_BY",
                   id="dfa_look_alike", data={"pairs": [[a.folder, b.folder] for a, b in alike]})
    for a, b in told:
        how = "; ".join(f"{x.name}: {x.distinct_by}" for x in (a, b) if x.distinct_by)
        report.add("DFA look-alike", "info", f"{a.name} and {b.name} look alike, told apart by {how}",
                   id="dfa_look_alike_marked", data={"pair": [a.folder, b.folder]})
    small = [(p, sorted(p.mesh.extents)) for p in parts]
    small = [(p, e) for p, e in small if e[-1] < GRAB_MIN_MM or e[0] < GRAB_THIN_MM]
    if small:
        what = "; ".join(f"{p.name} {e[-1]:.1f} × {e[0]:.1f} mm" for p, e in small)
        report.add("DFA handling", "warn",
                   f"{what}: under {GRAB_MIN_MM:g} mm long or {GRAB_THIN_MM:g} mm thick, hard to pick up and place. "
                   "Join it to a larger part or make it bigger",
                   id="dfa_handling", data={"parts": [p.folder for p, _ in small]})
    return report
