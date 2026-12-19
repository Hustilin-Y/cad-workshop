"""Parts packed onto as few plates as fit, with the clearance each needs (cadlib.plate, cad.py kit)."""

import random
import re
import zipfile

import pytest
import trimesh

from cad import main
from cadlib import copies, plate
from cadlib.config import load_profile
from cadlib.export import layout_plate
from cadlib.plate import Item, lower_bound, pack

P = load_profile()
R = plate.rules(P)
BED = (256.0, 256.0)
MARGIN = 5.0

# The owner's Gridfinity bins of 2026-12-19: cells wide x deep -> how many; a bin is n * 42 - 0.5 mm a side.
GRIDFINITY = [((1, 1), 20), ((1, 2), 1), ((2, 1), 1), ((1, 4), 3), ((4, 1), 2), ((3, 1), 3), ((1, 5), 2),
              ((2, 2), 11), ((3, 2), 3), ((2, 4), 4), ((3, 4), 2), ((2, 5), 4), ((5, 3), 1)]


def _gridfinity() -> list[tuple[float, float]]:
    return [(a * 42 - 0.5, b * 42 - 0.5) for (a, b), n in GRIDFINITY for _ in range(n)]


def _random_boxes(seed: int, n: int) -> list[tuple[float, float]]:
    rnd = random.Random(seed)
    return [(round(rnd.uniform(12, 150), 1), round(rnd.uniform(12, 150), 1)) for _ in range(n)]


FIXTURES = {
    "gridfinity": _gridfinity(),
    "random-12": _random_boxes(1, 12),
    "random-30": _random_boxes(2, 30),
    "random-60": _random_boxes(3, 60),
    "long-bars": [(200.0, 18.0)] * 9 + [(18.0, 200.0)] * 7,
    "squares": [(79.0, 79.0)] * 13,
    "one": [(240.0, 240.0)],
}


def _levels(boxes, gaps=(10.0, 7.0, 4.0), brim=0.0, turn=True) -> list[list[Item]]:
    return [[Item(w, d, g / 2 + brim, brim, turn) for w, d in boxes] for g in gaps]


def _rows_before(boxes) -> int:
    """How many plates the layout of before 2026-12 made of these boxes: as listed, all turned long
    side along X, along Y (one plate only when all fit), else plates filled in the order listed."""
    def fits(group, along=None):
        meshes = []
        for w, d in group:
            if (along == "x" and d > w) or (along == "y" and w > d):
                w, d = d, w
            meshes.append(trimesh.creation.box((w, d, 5)))
        try:
            layout_plate(meshes, BED, MARGIN)
            return True
        except ValueError:
            return False

    if fits(boxes) or fits(boxes, "x") or fits(boxes, "y"):
        return 1
    groups: list[list] = []
    for box in boxes:
        if groups and fits(groups[-1] + [box]):
            groups[-1].append(box)
        else:
            groups.append([box])
    return len(groups)


def _boxes_on_bed(items, plate_places):
    """Per part of a plate: (x0, y0, x1, y1) of its box on the bed, its halo, its brim."""
    out = []
    for i, place in plate_places.items():
        it = items[i]
        w, d = (it.d, it.w) if place.turned else (it.w, it.d)
        out.append(((place.x - w / 2, place.y - d / 2, place.x + w / 2, place.y + d / 2), it.halo, it.brim))
    return out


def _check(items, packed, exclude=()):
    """Every part placed once, on the usable bed with its brim, the sum of two halos from every neighbour."""
    seen = sorted(i for p in packed.plates for i in p)
    assert seen == list(range(len(items)))
    for places in packed.plates:
        if set(places) & set(packed.alone):
            continue
        boxes = _boxes_on_bed(items, places)
        for (x0, y0, x1, y1), _, brim in boxes:
            assert x0 - brim >= MARGIN - 1e-6 and y0 - brim >= MARGIN - 1e-6
            assert x1 + brim <= BED[0] - MARGIN + 1e-6 and y1 + brim <= BED[1] - MARGIN + 1e-6
            for e in exclude:
                assert x1 <= e[0] + 1e-6 or x0 >= e[2] - 1e-6 or y1 <= e[1] + 1e-6 or y0 >= e[3] - 1e-6
        for k, (a, ha, _) in enumerate(boxes):
            for b, hb, _ in boxes[k + 1:]:
                apart = max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3])
                assert apart >= ha + hb - 1e-6


@pytest.mark.parametrize("name", list(FIXTURES))
def test_packed_parts_keep_their_clearance_and_stay_on_the_bed(name):
    levels = _levels(FIXTURES[name])
    packed = pack(levels, BED, MARGIN)
    _check(levels[packed.level], packed)
    assert len(packed.plates) >= lower_bound(levels[-1], BED, MARGIN)


@pytest.mark.parametrize("name", list(FIXTURES))
def test_never_more_plates_than_the_rows_of_before(name):
    boxes = FIXTURES[name]
    assert len(pack(_levels(boxes), BED, MARGIN).plates) <= _rows_before(boxes)


def test_the_same_parts_always_get_the_same_layout():
    levels = _levels(FIXTURES["random-30"])
    assert pack(levels, BED, MARGIN) == pack(levels, BED, MARGIN)


def test_gridfinity_bins_take_ten_plates_where_rows_took_sixteen():
    boxes = FIXTURES["gridfinity"]
    assert _rows_before(boxes) == 16
    packed = pack(_levels(boxes), BED, MARGIN)
    # 236 cells, and no plate holds more than 5 x 5 of them (six bins are 248.5 mm): ten is the least
    assert len(packed.plates) == 10
    assert packed.level == 0                      # and that with the comfortable 10 mm between them


def test_the_widest_gap_that_costs_no_plate_wins():
    roomy = pack(_levels([(60.0, 60.0)] * 3), BED, MARGIN)
    assert len(roomy.plates) == 1 and roomy.level == 0
    tight = pack(_levels([(120.0, 120.0)] * 4), BED, MARGIN)       # 2 x 120 + 10 or + 7 overflow 246 mm
    assert len(tight.plates) == 1 and tight.level == 2
    xs = sorted({round(p.x, 3) for p in tight.plates[0].values()})
    assert xs[1] - xs[0] == pytest.approx(124)                     # 4 mm apart
    assert xs[0] + xs[1] == pytest.approx(BED[0])                  # the block centred on the bed


def test_a_part_is_turned_only_by_a_quarter_and_only_when_allowed():
    bars = [(200.0, 100.0), (100.0, 200.0)]
    turned = pack(_levels(bars), BED, MARGIN)
    assert len(turned.plates) == 1 and sum(p.turned for p in turned.plates[0].values()) == 1
    kept = pack(_levels(bars, turn=False), BED, MARGIN)
    assert len(kept.plates) == 2 and not any(p.turned for places in kept.plates for p in places.values())


def test_brims_keep_apart_and_on_the_bed():
    levels = _levels([(100.0, 100.0)] * 4, brim=5.0)
    packed = pack(levels, BED, MARGIN)
    _check(levels[packed.level], packed)
    assert len(packed.plates) == 1                # 2 x (100 + 2 x 5) + 4 between the brims = 224 mm
    assert len(pack(_levels([(116.0, 116.0)] * 4, brim=5.0), BED, MARGIN).plates) == 4   # 2 x 126 > 246


def test_bed_regions_to_avoid_stay_free():
    avoid = ((153.0, 235.0, 216.0, 256.0),)
    levels = _levels(FIXTURES["random-30"])
    packed = pack(levels, BED, MARGIN, avoid)
    items = levels[packed.level]
    for places in packed.plates:
        for (x0, y0, x1, y1), halo, _ in _boxes_on_bed(items, places):
            e = avoid[0]
            assert x1 + halo <= e[0] + 1e-6 or x0 - halo >= e[2] - 1e-6 or y1 + halo <= e[1] + 1e-6


def test_a_part_too_big_for_the_bed_gets_a_plate_of_its_own():
    packed = pack(_levels([(50.0, 50.0), (250.0, 30.0), (60.0, 60.0)]), BED, MARGIN)
    assert packed.alone == [1] and [sorted(p) for p in packed.plates] == [[0, 2], [1]]


def test_clearance_follows_height_plastic_nozzle_and_brim():
    assert plate.clearance(10, P, R) == R.gap_min_mm == 4.0                   # a low part: the least gap
    assert plate.clearance(60, P, R) == pytest.approx(60 / R.tall_aspect)     # between tall walls: wider
    assert plate.clearance(250, P, R) == R.gap_comfort_mm                     # and no wider than comfortable
    petg = load_profile(material="PETG")
    assert plate.clearance(10, petg, plate.rules(petg)) == R.gap_min_mm + 1.0   # it strings
    assert plate.rules(P, "petg").gap_min_mm == R.gap_min_mm + 1.0              # a part's own plastic
    wide = load_profile(nozzle=0.8)
    assert plate.clearance(10, wide, plate.rules(wide)) == 2 * wide.min_wall_mm   # never under two walls
    assert plate.halo(10, {"brim": "outer"}, P, R) == (2.0 + R.brim_mm, R.brim_mm)
    assert plate.halo(10, {"brim": "none"}, P, R) == (2.0, 0.0)
    assert plate.halo(10, None, P, R, at_least=10.0) == (5.0, 0.0)


def test_copies_take_the_widest_gap_of_the_rule_that_fits():
    assert copies.gap_mm(None, P) is None
    gap, centres = copies.place((60.0, 60.0), 43.0, 10.0, 9, P, None)          # 3 x 60 + 2 x 10 = 200 mm
    assert gap == 10.0 and len(centres) == 9
    gap, centres = copies.place((79.0, 79.0), 56.0, 10.0, 9, P, None)          # 3 x 79 + 2 x 4 = 245 mm
    assert gap == 4.0 and centres[1][0] - centres[0][0] == pytest.approx(83.0)
    gap, _ = copies.place((79.0, 79.0), 56.0, 10.0, 4, P, 6.0)                 # the model's own gap rules
    assert gap == 6.0
    with pytest.raises(ValueError, match="4 fit"):
        copies.place((79.0, 79.0), 56.0, 10.0, 9, P, None, hints={"brim": "outer"})   # brims: 14 mm apart


def test_lay_out_turns_meshes_and_reports_the_gap():
    meshes = [trimesh.creation.box((200, 100, 5)), trimesh.creation.box((100, 200, 5))]
    layout = plate.lay_out(meshes, [None, None], [True, True], P)
    assert len(layout.plates) == 1 and layout.gap_mm == 10.0 and layout.nested == 0
    assert sorted(angle for angle, _ in layout.plates[0].values()) == [0.0, 90.0]


def _box_part(root, name, size, extra=""):
    folder = root / name
    folder.mkdir()
    (folder / "model.py").write_text(
        "from build123d import Box, Pos\n"
        f"NAME = '{name}'\n"
        f"{extra}"
        "def build(p):\n"
        f"    return Pos(0, 0, 5) * Box({size[0]}, {size[1]}, 10)\n", encoding="utf-8")
    return folder


def _objects_per_plate(path):
    with zipfile.ZipFile(path) as z:
        config = z.read("Metadata/model_settings.config").decode()
    return [len(re.findall(r'key="object_id"', p)) for p in re.findall(r"<plate>(.*?)</plate>", config, re.S)]


def test_kit_packs_a_plate_the_rows_would_split(tmp_path, capsys):
    folder = _box_part(tmp_path, "slab", (120, 120))
    (folder / "kit.py").write_text("KITS = {'demo': [[('.', 4)]]}\n", encoding="utf-8")
    assert main(["kit", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "parts packed to fit the bed (at least 4 mm apart)" in out and "1 plates, 4 parts" in out
    assert _objects_per_plate(folder / "out" / "demo.3mf") == [4]


def test_kit_splits_onto_fewer_plates_than_the_order_listed(tmp_path, capsys):
    # in rows, as listed: the three slabs a plate each and the six bars two more; packed, two bars beside each slab
    bar = _box_part(tmp_path, "bar", (200, 40))
    _box_part(tmp_path, "slab", (200, 150))
    (bar / "kit.py").write_text("KITS = {'demo': [[('../slab', 3), ('.', 6)]]}\n", encoding="utf-8")
    assert main(["kit", str(bar)]) == 0
    out = capsys.readouterr().out
    assert "split into 3 plates" in out
    assert sorted(_objects_per_plate(bar / "out" / "demo.3mf")) == [3, 3, 3]


def test_kit_keeps_a_part_as_it_lies_when_its_model_says_so(tmp_path, capsys):
    folder = _box_part(tmp_path, "plank", (200, 100), "PLATE_TURN = False\n")
    _box_part(tmp_path, "cross", (100, 200), "PLATE_TURN = False\n")
    (folder / "kit.py").write_text("KITS = {'demo': [[('.', 1), ('../cross', 1)]]}\n", encoding="utf-8")
    assert main(["kit", str(folder)]) == 0
    assert "split into 2 plates" in capsys.readouterr().out
    (folder / "model.py").write_text((folder / "model.py").read_text(encoding="utf-8")
                                     .replace("PLATE_TURN = False", "PLATE_TURN = 'no'"), encoding="utf-8")
    assert main(["kit", str(folder)]) == 2
    assert "PLATE_TURN must be True or False" in capsys.readouterr().out
