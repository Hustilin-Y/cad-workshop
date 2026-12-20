"""Parts packed onto as few plates as fit, each keeping the clearance its print needs.

The model, its sources and its limits are in docs/superpowers/specs/2026-12-19-plate-nesting-design.md.
In short: every part is its box in plan (as it lies for printing) with a halo, half the clearance it
keeps to a neighbour (`halo`); two parts stand at least the sum of their halos apart. A part may be
turned in plan by 90 degrees, which keeps the side on the bed on the bed. `pack` puts the boxes on
plates with the MaxRects heuristics (Jylänki 2010) in a fixed set of orders and keeps the result
with the fewest plates, then the widest clearance, then the fullest first plates. The same input
always gives the same layout: nothing is random and nothing depends on time.

Parts whose outline leaves much of their box empty (an L, an arch, a ring) can share room the
boxes cannot: `cadlib.nesting` then moves the parts of the emptiest plate into the others by their
outlines.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path

from .config import PRINTER_TOML, Profile, material, printer_data

EPS = 1e-6   # mm: float noise in the sums of sizes, far below anything a printer resolves


# --- the clearance rule -------------------------------------------------------------------------

@dataclass(frozen=True)
class Rules:
    """printer.toml's [plate] table for one plastic (see the design note for each value's source)."""
    gap_min_mm: float            # least free distance between two low parts, the plastic's addition included
    gap_comfort_mm: float        # the distance used while it costs no extra plate
    tall_aspect: float           # a gap between two walls is at least their height divided by this
    brim_mm: float               # room a part with a brim takes on each side
    exclude_mm: tuple[tuple[float, float, float, float], ...]   # bed regions no part may cover: x0, y0, x1, y1
    outline_fill_max: float      # a part whose shadow fills less of its box than this is nested by its outline
    outline_cell_mm: float       # the raster the outlines are compared on
    outline_angles_deg: tuple[float, ...]   # turns in plan tried for a part nested by its outline


def rules(profile: Profile, plastic: str | None = None, path: Path = PRINTER_TOML) -> Rules:
    """The plate rules from printer.toml for the profile's plastic (or `plastic`, a part's own)."""
    table = printer_data(path).get("plate")
    if not isinstance(table, dict):
        raise ValueError("printer.toml has no [plate] table (the clearances between parts on a plate)")
    add = float(material(plastic or profile.material, path).get("plate_gap_add_mm", 0.0))
    exclude = tuple(tuple(float(v) for v in box) for box in table.get("exclude_mm", []))
    if any(len(box) != 4 or box[0] >= box[2] or box[1] >= box[3] for box in exclude):
        raise ValueError("printer.toml [plate] exclude_mm: each region is [x0, y0, x1, y1] in mm on the bed")
    return Rules(
        gap_min_mm=float(table["gap_min_mm"]) + add,
        gap_comfort_mm=float(table["gap_comfort_mm"]),
        tall_aspect=float(table["tall_aspect"]),
        brim_mm=float(table["brim_mm"]),
        exclude_mm=exclude,
        outline_fill_max=float(table["outline_fill_max"]),
        outline_cell_mm=float(table["outline_cell_mm"]),
        outline_angles_deg=tuple(float(a) for a in table["outline_angles_deg"]),
    )


def clearance(height: float, profile: Profile, r: Rules) -> float:
    """The free distance (mm) a part `height` mm tall keeps to a neighbour like itself, brims aside:
    the plastic's least gap, never under two minimum walls (closer, the first layers' squish and the
    strings between them weld neighbours), and a gap no deeper than `tall_aspect` times its width,
    so the fan's air still reaches the walls between two tall parts. The height's share stops at the
    comfortable gap: past it nothing is gained."""
    floor = max(r.gap_min_mm, 2 * profile.min_wall_mm)
    return max(floor, min(height / r.tall_aspect, max(r.gap_comfort_mm, floor)))


def brim(hints: dict | None, r: Rules) -> float:
    """The room a part's brim takes on each side: `brim_mm` when its PRINT_HINTS ask for one."""
    return r.brim_mm if (hints or {}).get("brim") in ("auto", "outer") else 0.0


def halo(height: float, hints: dict | None, profile: Profile, r: Rules, at_least: float = 0.0) -> tuple[float, float]:
    """(halo, brim) of a part: half its clearance (or half of `at_least`, a wider gap asked for the
    whole plate) plus its brim. Two parts stand the sum of their halos apart, so their brims never
    meet and the gap between the brims is the mean of the two parts' clearances."""
    b = brim(hints, r)
    return max(clearance(height, profile, r), at_least) / 2 + b, b


# --- boxes on plates ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Item:
    """A part as the packer sees it: its box in plan, its halo, how much of the halo is brim (and
    so must stay on the usable bed), and whether it may be turned by 90 degrees."""
    w: float
    d: float
    halo: float = 0.0
    brim: float = 0.0
    turn: bool = True


@dataclass(frozen=True)
class Place:
    """Where a part goes: the centre of its box on the bed and whether it is turned by 90 degrees."""
    x: float
    y: float
    turned: bool = False


@dataclass
class Packed:
    """`plates`: per plate, {item index: Place}, the indexes ascending. `alone`: the items too big
    for the bed even alone (each also has a plate of its own, centred, for the writer to refuse).
    `level`: the clearance level the layout was packed at (0 the widest)."""
    plates: list[dict[int, Place]]
    alone: list[int]
    level: int = 0


class _Bin:
    """One plate being filled: the free room as maximal rectangles (MaxRects). Coordinates are the
    usable bed's, (0, 0) its front left corner; a part's halo may hang over the usable bed's edge,
    its brim may not."""

    def __init__(self, w: float, d: float, over: float, exclude=()):
        self.w, self.d = w, d
        self.free: list[tuple[float, float, float, float]] = [(-over, -over, w + over, d + over)]
        self.used: dict[int, tuple[float, float, float, float]] = {}   # item -> its box with the halo
        self.turned: dict[int, bool] = {}
        for box in exclude:
            self._cut(box)

    def find(self, item: Item, rule: str):
        """The best spot for the item by `rule`: (score, x0, y0, turned) or None."""
        best = None
        over = item.halo - item.brim
        for turned in ((False, True) if item.turn and abs(item.w - item.d) > EPS else (False,)):
            w, d = (item.d, item.w) if turned else (item.w, item.d)
            w, d = w + 2 * item.halo, d + 2 * item.halo
            for fx0, fy0, fx1, fy1 in self.free:
                x0, y0 = max(fx0, -over), max(fy0, -over)
                rx, ry = min(fx1, self.w + over) - x0 - w, min(fy1, self.d + over) - y0 - d
                if rx < -EPS or ry < -EPS:
                    continue
                if rule == "short":      # best short side fit: the tightest leftover
                    score = (min(rx, ry), max(rx, ry), y0, x0)
                elif rule == "long":     # best long side fit
                    score = (max(rx, ry), min(rx, ry), y0, x0)
                elif rule == "area":     # best area fit: the smallest free rectangle that takes it
                    score = ((fx1 - fx0) * (fy1 - fy0), min(rx, ry), y0, x0)
                elif rule == "touch":    # contact point: the most of its edge against what is placed
                    score = (-self._contact(x0, y0, x0 + w, y0 + d), y0, x0, 0.0)
                else:                    # bottom left
                    score = (y0 + d, x0, 0.0, 0.0)
                score = tuple(round(v, 6) for v in score)
                if best is None or score < best[0]:
                    best = (score, x0, y0, turned)
        return best

    def _contact(self, x0, y0, x1, y1) -> float:
        """The length of the box's edge that lies against a placed box or along the plate's edge."""
        total = 0.0
        for a0, b0, a1, b1 in self.used.values():
            if abs(a1 - x0) < 1e-3 or abs(a0 - x1) < 1e-3:
                total += max(0.0, min(b1, y1) - max(b0, y0))
            if abs(b1 - y0) < 1e-3 or abs(b0 - y1) < 1e-3:
                total += max(0.0, min(a1, x1) - max(a0, x0))
        if x0 < 1e-3 or x1 > self.w - 1e-3:
            total += y1 - y0
        if y0 < 1e-3 or y1 > self.d - 1e-3:
            total += x1 - x0
        return total

    def put(self, index: int, item: Item, x0: float, y0: float, turned: bool) -> None:
        w, d = (item.d, item.w) if turned else (item.w, item.d)
        box = (x0, y0, x0 + w + 2 * item.halo, y0 + d + 2 * item.halo)
        self.used[index] = box
        self.turned[index] = turned
        self._cut(box)

    def _cut(self, box) -> None:
        """Take `box` out of the free room: every free rectangle it meets is replaced by the up to
        four maximal rectangles left around it, and rectangles inside another are dropped."""
        bx0, by0, bx1, by1 = box
        out = []
        for f in self.free:
            fx0, fy0, fx1, fy1 = f
            if bx0 >= fx1 - EPS or bx1 <= fx0 + EPS or by0 >= fy1 - EPS or by1 <= fy0 + EPS:
                out.append(f)
                continue
            if bx0 > fx0 + EPS:
                out.append((fx0, fy0, bx0, fy1))
            if bx1 < fx1 - EPS:
                out.append((bx1, fy0, fx1, fy1))
            if by0 > fy0 + EPS:
                out.append((fx0, fy0, fx1, by0))
            if by1 < fy1 - EPS:
                out.append((fx0, by1, fx1, fy1))
        out = sorted(set(out))
        self.free = [a for a in out if not any(
            a is not b and b[0] <= a[0] + EPS and b[1] <= a[1] + EPS and b[2] >= a[2] - EPS and b[3] >= a[3] - EPS
            for b in out)]

    def area(self, items) -> float:
        return sum(items[i].w * items[i].d for i in self.used)


RULES = ("short", "area", "touch", "long", "bottom")


def _orders(items: list[Item], ids: list[int]) -> list[list[int]]:
    """The orders the parts are offered in: largest first by several measures, then as listed."""
    keys = (
        lambda i: -(items[i].w * items[i].d),
        lambda i: (-max(items[i].w, items[i].d), -min(items[i].w, items[i].d)),
        lambda i: (-min(items[i].w, items[i].d), -max(items[i].w, items[i].d)),
        lambda i: -(items[i].w + items[i].d),
        lambda i: 0,
    )
    out = []
    for key in keys:
        order = sorted(ids, key=lambda i: (key(i), i))
        if order not in out:
            out.append(order)
    return out


def _first_fit(items, order, size, over, exclude, rule) -> list[_Bin]:
    """Each part in turn into the first plate with room for it, a new plate when none has."""
    bins: list[_Bin] = []
    for i in order:
        for b in bins:
            spot = b.find(items[i], rule)
            if spot:
                b.put(i, items[i], *spot[1:])
                break
        else:
            b = _Bin(*size, over, exclude)
            spot = b.find(items[i], rule)
            b.put(i, items[i], *spot[1:])
            bins.append(b)
    return bins


def _plate_by_plate(items, order, size, over, exclude, rule) -> list[_Bin]:
    """One plate at a time: of all the parts left, the one that fits a free spot best goes next
    (the earlier in `order` on a tie), until none of them fits; then the next plate."""
    left = list(order)
    bins: list[_Bin] = []
    while left:
        b = _Bin(*size, over, exclude)
        while left:
            best = None
            seen = set()
            for rank, i in enumerate(left):
                it = items[i]
                kind = (it.w, it.d, it.halo, it.brim, it.turn)
                if kind in seen:      # a copy of a part already tried: the same answer
                    continue
                seen.add(kind)
                spot = b.find(it, rule)
                if spot and (best is None or (spot[0], rank) < (best[0][0], best[1])):
                    best = (spot, rank, i)
            if best is None:
                break
            spot, _, i = best
            b.put(i, items[i], *spot[1:])
            left.remove(i)
        bins.append(b)
    return bins


def _rows(items, ids, size, over, exclude, along: str | None) -> list[_Bin] | None:
    """The layout of before this module, as one more candidate: the parts in the order listed, in
    rows from the left, every part turned long side along `along` ("x", "y", None as it lies), a new
    plate when the next part no longer fits. None with bed regions to avoid (rows cannot)."""
    if exclude:
        return None
    w, d = size

    def box(i):
        it = items[i]
        turned = it.turn and ((along == "x" and it.d > it.w + EPS) or (along == "y" and it.w > it.d + EPS))
        a, b = (it.d, it.w) if turned else (it.w, it.d)
        return a + 2 * it.halo, b + 2 * it.halo, turned

    def lay(group):
        """The rows of a group as (index, x0, y0, turned) or None when they overflow the plate."""
        lo = -min(items[i].halo - items[i].brim for i in group)   # the smallest overhang: fits every part
        rows, x, y, height = [], lo, lo, 0.0
        for i in group:
            bw, bd, turned = box(i)
            if x > lo and x + bw > w - lo + EPS:
                x, y, height = lo, y + height, 0.0
            if x + bw > w - lo + EPS or y + bd > d - lo + EPS:
                return None
            rows.append((i, x, y, turned))
            x += bw
            height = max(height, bd)
        return rows

    groups: list[list[int]] = []
    for i in ids:
        if groups and lay(groups[-1] + [i]) is not None:
            groups[-1].append(i)
        else:
            groups.append([i])
    bins = []
    for group in groups:
        b = _Bin(w, d, over)
        for i, x0, y0, turned in lay(group):
            b.put(i, items[i], x0, y0, turned)
        bins.append(b)
    return bins


def _empty_last(items, bins: list[_Bin], rule: str) -> list[_Bin]:
    """Move the parts of the emptiest plate into the free room of the others when all of them fit."""
    while len(bins) > 1:
        victim = min(range(len(bins)), key=lambda k: (bins[k].area(items), -k))
        others = [b for k, b in enumerate(bins) if k != victim]
        saved = [(list(b.free), dict(b.used), dict(b.turned)) for b in others]
        for i in sorted(bins[victim].used, key=lambda i: (-(items[i].w * items[i].d), i)):
            for b in others:
                spot = b.find(items[i], rule)
                if spot:
                    b.put(i, items[i], *spot[1:])
                    break
            else:
                for b, (free, used, turned) in zip(others, saved):
                    b.free, b.used, b.turned = free, used, turned
                return bins
        bins = others
    return bins


def _measure(items, bins: list[_Bin]) -> tuple:
    """Smaller is better: fewer plates, then the parts gathered on the first plates (the last plate
    the emptiest: it is the one to wait for more parts, or the short print)."""
    areas = sorted((b.area(items) for b in bins), reverse=True)
    return (len(bins), tuple(-round(a, 3) for a in areas))


def _pack_level(items: list[Item], ids: list[int], size, exclude) -> list[_Bin]:
    over = max((items[i].halo - items[i].brim for i in ids), default=0.0)
    best = None
    candidates = []
    for along in (None, "x", "y"):
        candidates.append(lambda along=along: _rows(items, ids, size, over, exclude, along))
    for order in _orders(items, ids):
        for rule in RULES:
            candidates.append(lambda o=order, r=rule: _empty_last(
                items, _plate_by_plate(items, o, size, over, exclude, r), r))
            candidates.append(lambda o=order, r=rule: _empty_last(
                items, _first_fit(items, o, size, over, exclude, r), r))
    for make in candidates:
        bins = make()
        if bins is None:
            continue
        m = _measure(items, bins)
        if best is None or m < best[0]:
            best = (m, bins)
    return best[1]


def _fits_alone(item: Item, size, exclude) -> bool:
    b = _Bin(*size, item.halo - item.brim, exclude)
    return b.find(item, "bottom") is not None


def pack(levels: list[list[Item]], bed_xy: tuple[float, float], margin: float,
         exclude: tuple[tuple[float, float, float, float], ...] = ()) -> Packed:
    """The parts on as few plates as the heuristics find.

    `levels`: the same parts with their halos at each clearance level, the widest first (see
    `items_for`); the widest level that needs no more plates than the tightest wins. Returns the
    plates in the order they fill up, each part's box centre on the bed, the block of every plate
    centred on the bed unless that would push a part into an excluded region."""
    size = (bed_xy[0] - 2 * margin, bed_xy[1] - 2 * margin)
    exclude = tuple((x0 - margin, y0 - margin, x1 - margin, y1 - margin) for x0, y0, x1, y1 in exclude)
    n = len(levels[0])
    alone = [i for i in range(n) if not _fits_alone(replace(levels[-1][i], halo=levels[-1][i].brim), size, exclude)]
    ids = [i for i in range(n) if i not in alone]
    best = None
    for level, items in enumerate(levels):
        if not ids:
            break
        # a part that fits the bed only with a tighter halo than this level's gets one
        items = _fitted(items, levels[-1], alone, size, exclude)
        bins = _pack_level(items, ids, size, exclude)
        if best is None or len(bins) < len(best[1]):
            best = (level, bins, items)
    plates: list[dict[int, Place]] = []
    if best:
        level, bins, items = best
        for b in sorted(bins, key=lambda b: (-b.area(items), min(b.used))):
            plates.append(_centred(b, items, size, margin, exclude))
    for i in alone:
        plates.append({i: Place(bed_xy[0] / 2, bed_xy[1] / 2)})
    return Packed(plates, alone, best[0] if best else 0)


def _centred(b: _Bin, items, size, margin, exclude) -> dict[int, Place]:
    """The plate's parts by their box centres in bed coordinates, the block of boxes centred on the
    bed (even heat under it, the same distance to every edge)."""
    boxes = {}
    for i in sorted(b.used):
        x0, y0, x1, y1 = b.used[i]
        h = items[i].halo
        boxes[i] = (x0 + h, y0 + h, x1 - h, y1 - h)
    lo_x, lo_y = min(v[0] for v in boxes.values()), min(v[1] for v in boxes.values())
    hi_x, hi_y = max(v[2] for v in boxes.values()), max(v[3] for v in boxes.values())
    dx, dy = (size[0] - hi_x - lo_x) / 2, (size[1] - hi_y - lo_y) / 2
    if any(_meet((v[0] + dx - items[i].halo, v[1] + dy - items[i].halo, v[2] + dx + items[i].halo,
                  v[3] + dy + items[i].halo), e) for i, v in boxes.items() for e in exclude):
        dx = dy = 0.0
    return {i: Place(margin + (v[0] + v[2]) / 2 + dx, margin + (v[1] + v[3]) / 2 + dy, b.turned[i])
            for i, v in boxes.items()}


def _meet(a, b) -> bool:
    return a[0] < b[2] - EPS and b[0] < a[2] - EPS and a[1] < b[3] - EPS and b[1] < a[3] - EPS


def lower_bound(items: list[Item], bed_xy: tuple[float, float], margin: float) -> int:
    """No layout of these boxes has fewer plates: their area with half of every halo against the
    usable bed's (the halos may hang over its edge), and the parts too large to share a plate with
    any other large part."""
    w, d = bed_xy[0] - 2 * margin, bed_xy[1] - 2 * margin
    over = max((it.halo - it.brim for it in items), default=0.0)
    area = sum((it.w + 2 * it.halo) * (it.d + 2 * it.halo) for it in items)
    big = sum(1 for it in items if min(it.w, it.d) + 2 * it.halo > (min(w, d) + 2 * over) / 2 + EPS
              and max(it.w, it.d) + 2 * it.halo > (max(w, d) + 2 * over) / 2 + EPS)
    return max(1, math.ceil(area / ((w + 2 * over) * (d + 2 * over)) - EPS), big)


# --- meshes on plates ---------------------------------------------------------------------------

@dataclass
class Layout:
    """`plates`: per plate, {mesh index: (angle in degrees to turn the mesh in plan by, the centre
    of the turned mesh's box on the bed)}. `alone`: the meshes too big for the bed (a plate each).
    `gap_mm`: the least free distance the layout keeps between two parts, brims aside. `nested`:
    plates saved by the parts' outlines (cadlib.nesting)."""
    plates: list[dict[int, tuple[float, tuple[float, float]]]]
    alone: list[int]
    gap_mm: float
    nested: int = 0


def gap_levels(r: Rules) -> list[float]:
    """The plate-wide gaps tried, the widest first: comfortable, halfway, and each part's own least."""
    return [r.gap_comfort_mm, (r.gap_comfort_mm + r.gap_min_mm) / 2, 0.0]


def lay_out(meshes, hints: list[dict | None], turnable: list[bool], profile: Profile,
            path: Path = PRINTER_TOML) -> Layout:
    """The meshes (each turned as printed, its bottom on the bed) on as few plates as found: their
    boxes packed (`pack`), then the emptiest plates emptied by outlines (cadlib.nesting.gather) when
    a part is hollow enough in plan. `hints`: each part's PRINT_HINTS (its plastic and brim count)."""
    from . import nesting

    bed_xy, margin = tuple(profile.build_volume_mm[:2]), profile.bed_margin_mm
    shared = rules(profile, path=path)
    by_plastic: dict[str | None, Rules] = {None: shared}
    for h in hints:
        plastic = (h or {}).get("material")
        if plastic not in by_plastic:
            by_plastic[plastic] = rules(profile, plastic, path)
    own = [by_plastic[(h or {}).get("material")] for h in hints]
    sizes = [(float(m.extents[0]), float(m.extents[1]), float(m.extents[2])) for m in meshes]

    def items(at_least: float) -> list[Item]:
        out = []
        for (w, d, height), h, r, turn in zip(sizes, hints, own, turnable):
            ring, b = halo(height, h, profile, r, at_least)
            out.append(Item(w, d, ring, b, turn))
        return out

    levels = [items(g) for g in gap_levels(shared)]

    def as_layout(packed: Packed, level: list[Item]) -> Layout:
        plates = [{i: (90.0 if p.turned else 0.0, (p.x, p.y)) for i, p in plate.items()} for plate in packed.plates]
        placed = [i for i in range(len(meshes)) if i not in packed.alone]
        gap = min((2 * (level[i].halo - level[i].brim) for i in placed), default=0.0)
        return Layout(plates, packed.alone, gap)

    def gathered(layout: Layout, level: list[Item]) -> Layout:
        keep = [p for p in layout.plates if not set(p) & set(layout.alone)]
        rest = [p for p in layout.plates if set(p) & set(layout.alone)]
        plates, gone = nesting.gather(meshes, [it.halo for it in level], [it.brim for it in level], turnable,
                                      keep, bed_xy, margin, shared)
        return Layout(plates + rest, layout.alone, layout.gap_mm, gone)

    packed = pack(levels, bed_xy, margin, shared.exclude_mm)
    level = _level_items(levels, packed, bed_xy, margin, shared.exclude_mm)
    best = as_layout(packed, level)
    if len(best.plates) - len(best.alone) < 2 or not nesting.hollow(meshes, shared):
        return best   # boxes all of them: their outlines say nothing the boxes did not
    best = gathered(best, level)
    if not best.nested and packed.level < len(levels) - 1:
        tight = pack(levels[-1:], bed_xy, margin, shared.exclude_mm)
        level = _level_items(levels[-1:], tight, bed_xy, margin, shared.exclude_mm)
        other = gathered(as_layout(tight, level), level)
        if len(other.plates) < len(best.plates):
            best = other
    return best


def _level_items(levels, packed: Packed, bed_xy, margin, exclude) -> list[Item]:
    """The items as `pack` used them at the level it chose (a part that fits the bed only with a
    tighter halo got one)."""
    size = (bed_xy[0] - 2 * margin, bed_xy[1] - 2 * margin)
    exclude = tuple((x0 - margin, y0 - margin, x1 - margin, y1 - margin) for x0, y0, x1, y1 in exclude)
    return _fitted(levels[packed.level], levels[-1], packed.alone, size, exclude)


def _fitted(items: list[Item], tightest: list[Item], alone: list[int], size, exclude) -> list[Item]:
    out = []
    for i, it in enumerate(items):
        if i not in alone and not _fits_alone(it, size, exclude):
            it = tightest[i] if _fits_alone(tightest[i], size, exclude) else replace(it, halo=it.brim)
        out.append(it)
    return out
