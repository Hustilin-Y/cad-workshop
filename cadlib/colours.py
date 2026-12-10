"""A part in several colours: one body per filament, printed together on the AMS (order readiness C10).

A model returns a dict from `build(p)`, colour name → solid, and declares the colours:

    COLOURS = {
        "base": "#FFFFFF",                                          # filament 1, the plastic of the build
        "text": {"color": "#1E1E1E", "name": "black"},              # filament 2
        "rim": {"color": "#D32F2F", "material": "PETG", "name": "red"},
    }

    def build(p):
        plate = ...
        letters = label("ANNA", 8).moved(...)
        return {"base": plate - letters, "text": letters}

Filament numbers follow the order of `COLOURS` (1, 2, ...). The bodies must not overlap: a colour
set into another is cut out of it (an inlay), raised lettering sits on top. The build checks,
exports STL and STEP, and runs the geometry rules on the union of the bodies, as for any part. The
3MF holds one object with a part per colour, each part with its filament number, which Bambu Studio
and bambu-mcp read as they are; the print manifest lists the filaments (`filaments`, bambu-mcp's
contract), and bambu-mcp maps each to an AMS slot.

After the rules, every colour but the first is the ruled union cut to its own body, and the first
takes the rest: material the rules added (a sacrificial bridge) prints in the first colour, material
they removed (a bed chamfer) is gone from every colour.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
KEY_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_FILAMENTS = 16          # bambu-mcp's manifest limit; the AMS at hand has 4 slots
AMS_SLOTS = 4               # more colours than this need a second AMS


@dataclass(frozen=True)
class Filament:
    index: int              # its number in the 3MF and the manifest, 1-based
    key: str                # the colour's name in the model
    color: str              # #RRGGBB, upper case
    material: str
    name: str | None = None

    def manifest(self) -> dict:
        out = {"index": self.index, "material": self.material, "color": self.color}
        if self.name:
            out["name"] = self.name
        return out


def parse(colours: object, keys: list[str], default_material: str) -> list[Filament]:
    """The model's COLOURS against the keys `build(p)` returned; ValueError says what is wrong."""
    if not isinstance(colours, dict) or not colours:
        raise ValueError("build() returned colours, so the model needs COLOURS = {name: '#RRGGBB', ...}")
    if len(colours) > MAX_FILAMENTS:
        raise ValueError(f"COLOURS has {len(colours)} colours, at most {MAX_FILAMENTS}")
    missing = [k for k in keys if k not in colours]
    unused = [k for k in colours if k not in keys]
    if missing or unused:
        parts = []
        if missing:
            parts.append(f"build() returned {', '.join(missing)} with no colour in COLOURS")
        if unused:
            parts.append(f"COLOURS names {', '.join(unused)} that build() did not return")
        raise ValueError("; ".join(parts))
    out = []
    for index, (key, spec) in enumerate(colours.items(), 1):
        if not isinstance(key, str) or not KEY_RE.match(key):
            raise ValueError(f"COLOURS key {key!r}: lowercase letters, digits and hyphens")
        if isinstance(spec, str):
            spec = {"color": spec}
        if not isinstance(spec, dict):
            raise ValueError(f"COLOURS[{key!r}]: '#RRGGBB' or {{'color': '#RRGGBB', 'material': ..., 'name': ...}}")
        unknown = set(spec) - {"color", "material", "name"}
        if unknown:
            raise ValueError(f"COLOURS[{key!r}]: unknown keys {', '.join(sorted(unknown))}")
        color = spec.get("color")
        if not isinstance(color, str) or not COLOR_RE.match(color):
            raise ValueError(f"COLOURS[{key!r}]: color must be '#RRGGBB', got {color!r}")
        material = spec.get("material", default_material)
        if not isinstance(material, str) or not material.strip():
            raise ValueError(f"COLOURS[{key!r}]: material must be a plastic's name")
        name = spec.get("name")
        if name is not None and (not isinstance(name, str) or not name.strip() or len(name) > 100):
            raise ValueError(f"COLOURS[{key!r}]: name must be a short text")
        out.append(Filament(index, key, color.upper(), material.strip().upper(), name))
    return out


def overlaps(filaments: list[Filament], bodies: list, tol_mm3: float = 0.01) -> list[str]:
    """Pairs of colour bodies that share volume, as "a/b 1.2 mm3": each spot of the part has one colour."""
    out = []
    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            common = _one(bodies[i].intersect(bodies[j]))
            vol = float(common.volume) if common is not None else 0.0
            if vol > tol_mm3:
                out.append(f"{filaments[i].key}/{filaments[j].key} {vol:.1f} mm3")
    return out


def union(bodies: list):
    """The bodies fused into one solid (build123d)."""
    first, *rest = bodies
    return first.fuse(*rest).clean() if rest else first


def split_after_rules(ruled, bodies: list) -> list:
    """The colour bodies made to match the ruled union: each but the first cut to its own body, the
    first the rest of the union."""
    others = [_one(ruled.intersect(b)) for b in bodies[1:]]
    tools = [o for o in others if o is not None]
    first = _one(ruled.cut(*tools)) if tools else ruled
    return [first, *others]


def _one(shape):
    """A boolean's result as one shape: build123d may return a ShapeList, or None when nothing is left."""
    from build123d import Compound, ShapeList

    if isinstance(shape, ShapeList):
        items = list(shape)
        if not items:
            return None
        return items[0] if len(items) == 1 else Compound(items)
    return shape


def report_line(filaments: list[Filament]) -> str:
    parts = [f"{f.index} {f.key} {f.color}" + (f" {f.name}" if f.name else "") + f" {f.material}" for f in filaments]
    return f"{len(filaments)} filaments: " + ", ".join(parts)


def notes(filaments: list[Filament], profile_material: str) -> list[str]:
    out = []
    if len(filaments) > AMS_SLOTS:
        out.append(f"{len(filaments)} colours, the AMS has {AMS_SLOTS} slots: a second AMS or fewer colours")
    mixed = sorted({f.material for f in filaments})
    if len(mixed) > 1:
        out.append(f"plastics mixed ({', '.join(mixed)}): they may not bond where they meet")
    elif mixed[0] != profile_material.upper():
        out.append(f"every colour is {mixed[0]}, the build's profile is {profile_material}: build with --material {mixed[0]}")
    return out


# --- a part in colours as one mesh, for kits and lists (cad.py kit, cad.py names) -----------------

def combined(parts: list, union):
    """The colour parts as one trimesh mesh whose faces carry their filament number
    (`face_attributes["filament"]`), so turning or moving it moves every colour. `union` (the
    checked whole part) gives the volume and the weight estimate, which the parts' shared walls
    would spoil: `metadata["union"]`, `metadata["volume_mm3"]`. `parts`: (colour key, mesh, filament)."""
    import numpy as np
    import trimesh

    meshes = [m for _, m, _ in parts]
    out = trimesh.util.concatenate(meshes)
    out.face_attributes["filament"] = np.concatenate(
        [np.full(len(m.faces), f, dtype=np.int64) for (_, m, f) in parts])
    out.metadata["colour_keys"] = {int(f): k for k, _, f in parts}
    out.metadata["union"] = union
    out.metadata["volume_mm3"] = float(union.volume)
    return out


def split(mesh) -> list | None:
    """A `combined` mesh back into (colour key, mesh, filament) parts in filament order; None for a
    mesh without colours."""
    import numpy as np

    faces = getattr(mesh, "face_attributes", {}).get("filament")
    if faces is None or len(faces) != len(mesh.faces):
        return None
    keys = mesh.metadata.get("colour_keys", {})
    out = []
    for f in sorted(int(v) for v in np.unique(faces)):
        part = mesh.submesh([np.flatnonzero(faces == f)], append=True, repair=False)
        out.append((keys.get(f, f"colour-{f}"), part, f))
    return out
