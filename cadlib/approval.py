"""Approval sheet for a customer order: the customer's measurements beside the model's values, as a PNG.

`rows` compares a brief's measurements with the parts' parameter values, `draw` makes the picture
(Ukrainian text, drawn with matplotlib's default DejaVu Sans, which has the letters).
"""

from __future__ import annotations

import math
import textwrap
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import trimesh

from .orders import Measure
from .preview import PREVIEW_DPI, PREVIEW_WIDTH_IN, VIEWS, _draw_view, _for_drawing, plt

MISMATCH_MM = 0.01          # a difference over this is a mismatch
RED = "#c62828"
GREY = "#555555"
MARGIN_IN = 0.45
TITLE_PT = 22
TABLE_PT = 14               # the table stays readable on a phone
FOOT_PT = 14
CAPTION_PT = 13
RENDER_HEIGHT_IN = 3.4
ROW_HEIGHT_IN = 0.42
WRAP_CHARS = 38             # a longer size name wraps onto a second line
SIZE_NAME_MAX_LINES = 3


@dataclass
class Row:
    size: str
    customer_mm: float
    model_mm: float | None
    mismatch: bool


@dataclass
class Sheet:
    order_id: str
    day: date
    meshes: list[tuple[str, trimesh.Trimesh]]
    rows: list[Row]
    material: str
    colour: str
    quantity: int
    quote_uah: int
    deadline: date


def fmt_mm(v: float) -> str:
    """One decimal unless the value needs two (25 -> 25.0, 25.35 -> 25.35, 0.05 -> 0.05)."""
    r = round(float(v), 2)
    one = f"{r:.1f}"
    return one if abs(float(one) - r) < 1e-9 else f"{r:.2f}"


def _date(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def rows(measures: list[Measure], values: dict[str, dict[str, object]]) -> list[Row]:
    """Compare each measurement with the model's value of its parameter (`PARAM` or `part.PARAM`).
    `values` holds every UPPER_CASE attribute of each part's model, numbers or not."""
    result = []
    for m in measures:
        model = None
        if m.parameter:
            model = _lookup(m, values)
            # rounded: 25.0 vs 25.01 differs by 0.0100000000000016 in floats, which is not a mismatch
            if round(abs(m.value_mm - model), 6) > MISMATCH_MM:
                result.append(Row(m.size, m.value_mm, model, True))
                continue
        result.append(Row(m.size, m.value_mm, model, False))
    return result


def _lookup(m: Measure, values: dict[str, dict[str, object]]) -> float:
    where = f"{m.size}:"
    if "." in m.parameter:
        part, name = m.parameter.split(".", 1)
        if part not in values:
            raise ValueError(f"{where} no part {part} for {m.parameter} (parts: {', '.join(values) or 'none'})")
    else:
        name = m.parameter
        if len(values) != 1:
            hint = " or ".join(f"{p}.{name}" for p in values) or name
            raise ValueError(f"{where} {_count(len(values))} parts, write {hint}")
        part = next(iter(values))
    if name not in values[part]:
        raise ValueError(f"{where} no parameter {name} in {part}")
    value = values[part][name]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{where} parameter {name} in {part} is not a number ({value!r})")
    if not math.isfinite(value):
        raise ValueError(f"{where} parameter {name} in {part} is not a finite number ({value!r})")
    return float(value)


def _count(n: int) -> str:
    return {0: "no", 2: "two", 3: "three", 4: "four"}.get(n, str(n))


def draw(sheet: Sheet, path: Path) -> Path:
    """Write the sheet's PNG (about 1300 px wide) and return the path."""
    width = PREVIEW_WIDTH_IN
    lines = [_wrap(r.size) for r in sheet.rows]
    table_h = ROW_HEIGHT_IN * (1 + sum(len(x) for x in lines)) + 0.15
    title_h, foot_h = 0.9, 1.2
    height = title_h + RENDER_HEIGHT_IN + 0.6 + table_h + foot_h
    fig = plt.figure(figsize=(width, height), dpi=PREVIEW_DPI, facecolor="white")
    page = fig.add_axes((0, 0, 1, 1))  # page coordinates: inches, y downward
    page.set_xlim(0, width)
    page.set_ylim(height, 0)
    page.axis("off")

    y = 0.55
    page.text(MARGIN_IN, y, f"Замовлення {sheet.order_id}", fontsize=TITLE_PT, fontweight="bold", va="center")
    page.text(width - MARGIN_IN, y, _date(sheet.day), fontsize=TITLE_PT - 4, color=GREY, va="center", ha="right")
    y = title_h
    page.plot([MARGIN_IN, width - MARGIN_IN], [y, y], color="#999999", lw=1)

    _draw_parts(fig, page, sheet, y + 0.1, width)
    y += RENDER_HEIGHT_IN + 0.6
    page.plot([MARGIN_IN, width - MARGIN_IN], [y, y], color="#999999", lw=1)

    y = _draw_table(page, sheet, lines, y + 0.1, width)
    page.plot([MARGIN_IN, width - MARGIN_IN], [y, y], color="#999999", lw=1)

    foot = f"{sheet.material}, {sheet.colour} · {sheet.quantity} шт · {sheet.quote_uah} грн разом · до {_date(sheet.deadline)}"
    page.text(MARGIN_IN, y + 0.3, foot, fontsize=FOOT_PT, va="center")
    page.text(MARGIN_IN, y + 0.75, "Перевірте розміри. Друк після вашого «так».", fontsize=FOOT_PT,
              fontweight="bold", va="center")

    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=PREVIEW_DPI)
    plt.close(fig)
    return path


def _wrap(text: str) -> list[str]:
    parts = textwrap.wrap(text, WRAP_CHARS) or [""]
    if len(parts) > SIZE_NAME_MAX_LINES:
        parts = parts[:SIZE_NAME_MAX_LINES]
        parts[-1] = parts[-1][: WRAP_CHARS - 1] + "…"
    return parts


def _draw_parts(fig, page, sheet: Sheet, top: float, width: float) -> None:
    """One isometric render per part side by side, each with its overall size under it."""
    n = max(len(sheet.meshes), 1)
    inner = width - 2 * MARGIN_IN
    slot = inner / n
    caption_h = 0.5
    _, basis, _ = VIEWS[0]
    height = fig.get_figheight()
    for i, (name, mesh) in enumerate(sheet.meshes):
        left = MARGIN_IN + i * slot
        ax = fig.add_axes((left / width, 1 - (top + RENDER_HEIGHT_IN - caption_h) / height,
                           slot / width, (RENDER_HEIGHT_IN - caption_h) / height))
        _draw_view(ax, _for_drawing(mesh), "", basis, None)
        x, y, z = (fmt_mm(v) for v in mesh.extents)
        centre = left + slot / 2
        if n > 1:
            page.text(centre, top + RENDER_HEIGHT_IN - caption_h + 0.12, name, fontsize=CAPTION_PT, color=GREY,
                      ha="center", va="center")
        page.text(centre, top + RENDER_HEIGHT_IN - caption_h + (0.4 if n > 1 else 0.25),
                  f"Габарит {x} × {y} × {z} мм", fontsize=CAPTION_PT, ha="center", va="center")


def _draw_table(page, sheet: Sheet, lines: list[list[str]], top: float, width: float) -> float:
    right = width - MARGIN_IN
    col_customer, col_model = width * 0.66, right
    y = top
    for text, x, ha in (("Розмір", MARGIN_IN, "left"), ("Ваш замір", col_customer, "right"),
                        ("У моделі", col_model, "right")):
        page.text(x, y + ROW_HEIGHT_IN / 2, text, fontsize=TABLE_PT, fontweight="bold", color=GREY, ha=ha, va="center")
    y += ROW_HEIGHT_IN
    for row, parts in zip(sheet.rows, lines):
        colour = RED if row.mismatch else "black"
        weight = "bold" if row.mismatch else "normal"
        centre = y + ROW_HEIGHT_IN * len(parts) / 2
        page.text(MARGIN_IN, centre, "\n".join(parts), fontsize=TABLE_PT, color=colour, fontweight=weight,
                  va="center", linespacing=1.1)
        page.text(col_customer, centre, fmt_mm(row.customer_mm), fontsize=TABLE_PT, color=colour,
                  fontweight=weight, ha="right", va="center")
        if row.model_mm is None:
            model = "—"
        else:
            model = ("≠ " if row.mismatch else "") + fmt_mm(row.model_mm)
        page.text(col_model, centre, model, fontsize=TABLE_PT, color=colour, fontweight=weight, ha="right",
                  va="center")
        y += ROW_HEIGHT_IN * len(parts)
    return y + 0.15
