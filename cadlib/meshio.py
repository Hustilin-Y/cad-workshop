"""Loads any supported file (STL/3MF/STEP) into a trimesh.Trimesh in mm."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr, unescape

import trimesh

SUPPORTED = (".stl", ".3mf", ".obj", ".step", ".stp")
MM_UNITS = ("mm", "millimeter", "millimeters")
MAX_UNPACKED_BYTES = 500_000_000   # a 3MF's files unpacked, all of them: they are read into memory at once
SKIPPED = "skipped_volumes"        # mesh.metadata: what a 3MF held besides the printed part, a line each


def load_mesh(path: Path) -> trimesh.Trimesh:
    """One mesh from a file; scenes (a 3MF with several objects) are merged into one.

    A 3MF's volumes that are not the part (modifiers, negative parts, support blockers, objects switched
    off for printing) are left out and named in `mesh.metadata["skipped_volumes"]`. A file that cannot be
    read is a ValueError with the reason."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext not in SUPPORTED:
        raise ValueError(f"format {ext} isn't supported, expected: {', '.join(SUPPORTED)}")
    if ext in (".step", ".stp"):
        from build123d import import_step

        from .export import shape_to_mesh

        try:
            return shape_to_mesh(import_step(path))
        except MemoryError:
            raise
        except Exception as e:
            raise ValueError(_unreadable(path, e)) from e
    skipped: list[str] = []
    try:
        if ext == ".3mf":
            data, skipped = _printed_only(path)
            loaded = trimesh.load(path if data is None else data, file_type="3mf", force="mesh", process=True)
        else:
            loaded = trimesh.load(path, force="mesh", process=True)
    except (MemoryError, _Refused):
        raise
    except Exception as e:   # a damaged file fails in as many ways as there are parsers
        raise ValueError(_unreadable(path, e)) from e
    if not isinstance(loaded, trimesh.Trimesh) or len(loaded.faces) == 0:
        raise ValueError(f"could not read a mesh from {path}")
    # 3MF stores units (unit="inch" etc.); trimesh records them but doesn't convert. STL has no units: take mm.
    if loaded.units and loaded.units.lower() not in MM_UNITS:
        loaded.convert_units("millimeters")
    if skipped:
        loaded.metadata[SKIPPED] = skipped
    return loaded


class _Refused(ValueError):
    """A file this module refuses on purpose: the message is complete."""


def _unreadable(path: Path, e: Exception) -> str:
    return f"could not read {path.name}: is it damaged or not a {path.suffix.lower()} file? ({type(e).__name__}: {e})"


# --- what a 3MF holds besides the part -----------------------------------------------------------
# Bambu Studio and OrcaSlicer keep modifiers, negative parts and support blockers as meshes beside the
# part's own. trimesh reads geometry only, so each would come back as solid material. PrusaSlicer keeps
# them as triangle ranges inside the part's mesh: those are only told about.

_NOT_PRINTED = {
    "modifier_part": "a modifier (slicer settings for a region)",
    "negative_part": "a negative part: the slicer cuts it out of the model, here the cut is missing, make it with mesh.subtract",
    "support_blocker": "a support blocker",
    "support_enforcer": "a support enforcer",
}
_PRUSA_VOLUME = re.compile(rb"\b(ParameterModifier|NegativeVolume|SupportBlocker|SupportEnforcer)\b")
_TAG = re.compile(rb"<(/?)(?:\w+:)?(object|component|item|part|metadata|volume)\b([^<>]*)>")
_ATTR = re.compile(rb"([\w:]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")


def _attrs(raw: bytes) -> dict[str, str]:
    return {k.decode().rsplit(":", 1)[-1]: unescape((a or b).decode("utf-8", "replace"), {"&quot;": '"', "&apos;": "'"})
            for k, a, b in _ATTR.findall(raw)}


def _part_types(config: bytes) -> dict[tuple[str, str], tuple[str, str]]:
    """{(object id, part id): (subtype, name)} of Metadata/model_settings.config."""
    out, obj, part = {}, None, None
    for close, tag, raw in _TAG.findall(config):
        if tag == b"object":
            obj = None if close else _attrs(raw).get("id")
        elif tag == b"part":
            part = None
            if not close and obj is not None:
                a = _attrs(raw)
                part = (obj, a.get("id", ""))
                out[part] = (a.get("subtype", "normal_part"), "")
        elif tag == b"metadata" and part is not None:
            a = _attrs(raw)
            if a.get("key") == "name":
                out[part] = (out[part][0], a.get("value", ""))
    return out


def _printed_only(path: Path) -> tuple[io.BytesIO | None, list[str]]:
    """(the 3MF rewritten without the volumes that are not the part, a note per volume left out); None
    for the 3MF when there is nothing to rewrite, so the file itself is read.

    Objects kept in files of their own (`p:path`, how Bambu Studio saves a project) move into the main
    model on the way: trimesh takes every mesh of such a file for each reference to one of them."""
    with zipfile.ZipFile(path) as z:
        size = sum(i.file_size for i in z.infolist())
        if size > MAX_UNPACKED_BYTES:
            raise _Refused(f"{path.name} unpacks to {size / 1e6:.0f} MB, the limit is {MAX_UNPACKED_BYTES / 1e6:.0f} MB: "
                           "simplify the mesh first, or it is not a plain model")
        names = {n.lower().lstrip("/"): n for n in z.namelist()}
        main = next((n for n in z.namelist() if "3d/3dmodel.model" in n.lower()), None)   # as trimesh picks it
        if main is None:
            raise _Refused(f"{path.name} holds no 3D/3dmodel.model: not a 3MF model")
        config = names.get("metadata/model_settings.config")
        subtypes = _part_types(z.read(config)) if config else {}
        prusa = names.get("metadata/slic3r_pe_model.config")
        inside = sorted({m.decode() for m in _PRUSA_VOLUME.findall(z.read(prusa))}) if prusa else []
        here = main.lower().lstrip("/")
        files = {here: z.read(main)}
        objects = {here: _objects(files[here])}

        def target(a: dict[str, str]) -> tuple[str, str]:
            """(file, object id) a component or an item points to, the file read when first named."""
            file = a.get("path", here).lower().lstrip("/")
            if file not in objects:
                files[file] = z.read(names[file]) if file in names else b""
                objects[file] = _objects(files[file])
            return file, a.get("objectid", "")

        notes = [f"PrusaSlicer volumes read as solid ({', '.join(inside)}): save the part alone from the slicer"] if inside else []
        edits: list[tuple[int, int, bytes]] = []    # what replaces a span of the main model
        moved: dict[tuple[str, str], str] = {}      # an object of another file -> its id in the main model

        def point(span: tuple[int, int], a: dict[str, str], tag: str) -> None:
            """The reference written for an object moved into the main model."""
            ref = target(a)
            if ref[0] == here:
                return
            oid = moved.setdefault(ref, f"moved-{len(moved) + 1}")
            turn = f" transform={quoteattr(a['transform'])}" if "transform" in a else ""
            edits.append((*span, f"<{tag} objectid=\"{oid}\"{turn}/>".encode()))

        kept: dict[str, bool] = {}                  # an object of components -> whether any of them stays
        items = []
        obj = None
        model = files[here]
        for m in _TAG.finditer(model):
            close, tag, raw = m.groups()
            if tag == b"object":
                obj = None if close else _attrs(raw).get("id")
            elif close or (tag == b"component" and obj is None):
                continue
            elif tag == b"component":
                a = _attrs(raw)
                part_id = a.get("objectid", "")
                subtype, name = subtypes.get((obj, part_id), ("normal_part", ""))
                file, _ = ref = target(a)
                why = (_NOT_PRINTED.get(subtype, subtype) if subtype != "normal_part"
                       else _type_note(objects[file].get(part_id, ("model", 0, 0))[0]))
                kept[obj] = kept.get(obj, False) or why is None
                if why is None:
                    point(_element(model, m), a, "component")
                else:
                    notes.append(f"left out {name or f'object {ref[1]}'}: {why}")
                    edits.append((*_element(model, m), b""))
            elif tag == b"item":
                items.append((m, _attrs(raw)))
        printed = 0
        for m, a in items:
            file, oid = target(a)
            why = ("switched off for printing in the file" if a.get("printable", "1") in ("0", "false")
                   else _type_note(objects[file].get(oid, ("model", 0, 0))[0]))
            if why is not None:
                notes.append(f"left out object {oid}: {why}")
            if why is None and (file != here or kept.get(oid, True)):
                printed += 1
                point(_element(model, m), a, "item")
            else:
                edits.append((*_element(model, m), b""))
        if items and not printed:
            raise _Refused(f"{path.name} holds nothing that prints: " + "; ".join(notes))
        if not edits:
            return None, notes
        if moved:
            at = model.rfind(b"</", 0, model.rfind(b"resources>"))   # the end tag of <resources>
            bodies = []
            for (file, oid), new in moved.items():
                if oid not in objects[file]:
                    raise _Refused(f"{path.name}: {file} holds no object {oid}: the file is damaged")
                _, start, end = objects[file][oid]
                bodies.append(f'<object id="{new}" type="model">'.encode() + files[file][start:end] + b"</object>")
            edits.append((at, at, b"".join(bodies)))
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as slim:   # small: it is held in memory
            with slim.open("3D/3dmodel.model", "w", force_zip64=True) as f:
                last = 0
                for start, end, text in sorted(edits):
                    f.write(model[last:start])
                    f.write(text)
                    last = end
                f.write(model[last:])
        out.seek(0)
        return out, notes


def _objects(model: bytes) -> dict[str, tuple[str, int, int]]:
    """{object id: (its 3MF type, the span of its content)} of a model file."""
    out, opened = {}, None
    for m in _TAG.finditer(model):
        if m[2] != b"object":
            continue
        if m[1] and opened is not None:
            oid, kind, start = opened
            out[oid] = (kind, start, m.start())
            opened = None
        elif not m[1]:
            a = _attrs(m[3])
            opened = (a.get("id", ""), a.get("type", "model"), m.end())
    return out


def _element(model: bytes, start: re.Match) -> tuple[int, int]:
    """The span of a whole component or item: its tag alone, or up to its end tag."""
    if start[3].rstrip().endswith(b"/"):
        return start.span()
    end = re.compile(rb"</(?:\w+:)?" + start[2] + rb"\s*>").search(model, start.end())
    return start.start(), end.end() if end else start.end()


def _type_note(kind: str) -> str | None:
    """Why an object of this 3MF type is not the part, or None for a model."""
    if kind in ("model", "surface", ""):
        return None
    return "support material" if kind in ("support", "solidsupport") else f"an object of type {kind!r}, not a model"
