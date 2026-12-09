from datetime import date

import pytest
import trimesh
from PIL import Image

from cadlib import approval
from cadlib.approval import Row, Sheet
from cadlib.orders import Measure


def test_rows_compare_and_flag():
    r = approval.rows(
        [Measure("Ø", 25.0, "ROD_D"), Measure("L", 60.0, ""), Measure("H", 10.0, "H")],
        {"cap": {"ROD_D": 25.0, "H": 10.2}},
    )
    assert r == [Row("Ø", 25.0, 25.0, False), Row("L", 60.0, None, False), Row("H", 10.0, 10.2, True)]


def test_rows_tolerance_and_int_values():
    r = approval.rows([Measure("a", 10.0, "A"), Measure("b", 10.0, "B")], {"p": {"A": 10.01, "B": 10}})
    assert [x.mismatch for x in r] == [False, False]


def test_rows_qualified_names_with_two_parts():
    values = {"cap": {"ROD_D": 25.0}, "base": {"ROD_D": 30.0}}
    r = approval.rows([Measure("a", 25.0, "cap.ROD_D"), Measure("b", 31.0, "base.ROD_D")], values)
    assert r == [Row("a", 25.0, 25.0, False), Row("b", 31.0, 30.0, True)]


def test_rows_bare_name_with_two_parts_refused():
    values = {"cap": {"ROD_D": 25.0}, "base": {"ROD_D": 30.0}}
    with pytest.raises(ValueError, match=r"cap\.ROD_D"):
        approval.rows([Measure("Ø", 25.0, "ROD_D")], values)


@pytest.mark.parametrize("param", ["NOPE", "cap.NOPE", "other.ROD_D", "FLAG"])
def test_rows_bad_parameter_names_the_row(param):
    with pytest.raises(ValueError, match="Ø") as e:
        approval.rows([Measure("Ø", 25.0, param)], {"cap": {"ROD_D": 25.0, "FLAG": True}})
    assert param.split(".")[-1] in str(e.value)


def test_fmt_mm():
    assert [approval.fmt_mm(v) for v in (25, 25.4, 25.35, 0.05)] == ["25.0", "25.4", "25.35", "0.05"]


def test_draw_writes_a_png_with_two_parts(tmp_path):
    meshes = [("cap", trimesh.creation.box((60, 42, 18))), ("base", trimesh.creation.cylinder(15, 30))]
    sheet = Sheet(
        order_id="2026-12-10-hose-cap", day=date(2026, 12, 10), meshes=meshes,
        rows=[Row("Внутрішній Ø трубки", 25.0, 25.0, False), Row("Висота", 10.0, 10.2, True),
              Row("Довжина", 60.0, None, False)],
        material="PETG", colour="чорний", quantity=2, quote_uah=350, deadline=date(2026, 12, 15),
    )
    out = approval.draw(sheet, tmp_path / "sheet.png")
    assert out.exists()
    with Image.open(out) as im:
        assert im.width > 800


@pytest.mark.parametrize("customer,model,flagged", [(25.0, 25.01, False), (10.0, 10.01, False),
                                                    (25.0, 25.02, True), (10.01, 10.0, False)])
def test_rows_mismatch_boundary_does_not_depend_on_float_error(customer, model, flagged):
    assert approval.rows([Measure("a", customer, "A")], {"p": {"A": model}})[0].mismatch is flagged


@pytest.mark.parametrize("value", ["25", (25, 30), None])
def test_rows_parameter_not_a_number(value):
    with pytest.raises(ValueError, match=r"Ø: parameter ROD_D in cap is not a number"):
        approval.rows([Measure("Ø", 25.0, "ROD_D")], {"cap": {"ROD_D": value}})


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_rows_parameter_not_finite(value):
    with pytest.raises(ValueError, match=r"Ø: parameter ROD_D in cap is not a finite number"):
        approval.rows([Measure("Ø", 25.0, "ROD_D")], {"cap": {"ROD_D": value}})
