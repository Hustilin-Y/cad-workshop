"""Loads printer.toml and works out the tolerances in effect for a nozzle and a plastic."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRINTER_TOML = ROOT / "printer.toml"


@dataclass(frozen=True)
class Profile:
    printer: str
    build_volume_mm: tuple[float, float, float]
    bed_margin_mm: float
    nozzle_mm: float
    material: str
    min_wall_mm: float
    layer_mm: float
    hole_clearance_mm: float
    press_fit_mm: float
    slide_fit_mm: float
    material_note: str
    thread_clearance_mm: float = 0.35  # added to the major diameter of a printed internal thread
    density_g_cm3: float = 1.24      # filament density, for the weight estimate
    price_per_kg: float | None = None  # spool price; None — the report shows no cost
    currency: str = "UAH"
    infill_share: float = 0.15       # infill the weight estimate assumes
    magnet_fit_mm: float = 0.1       # added to a disc magnet's measured diameter for its pocket
    gridfinity_joint_mm: float = 0.1  # per joint between Gridfinity plate pieces in a drawer
    print_in_place_gap_mm: float = 0.2  # between parts printed together that must move
    detent_depth_mm: float = 0.75       # a swivel detent's notch depth
    bayonet_lock_gap_mm: float = 0.2    # a bayonet's model clearance over the lug at the end of its turn
    shaft_press_mm: float = 0.05     # a real shaft pressed into a printed bore (cadlib.shafts)
    shaft_slide_mm: float = 0.3      # a real shaft sliding in a printed bore
    clearance_add_mm: float = 0.0    # the plastic's addition, already inside the fits it did not measure
    max_bridge_mm: float = 10.0      # longest bridge the style tools rely on
    watertight_lines: int = 4        # wall perimeters (even) a vessel needs to hold water (leak coupon)
    outer_wall_line_mm: float = 0.42  # the slicer's outer wall line width for this nozzle
    inner_wall_line_mm: float = 0.45  # the slicer's inner wall line width
    zone_margin_mm: float = 3.0      # a mating or thread face group's reinforce zone: its box grown by this
    bed_chamfer_mm: float = 0.4      # the bed_chamfer rule: the chamfer on a bed face's edges (cadlib.rules)
    teardrop_max_d_mm: float = 20.0  # the teardrop rule roofs horizontal holes up to this diameter

    @property
    def usable_volume_mm(self) -> tuple[float, float, float]:
        """Build volume minus bed_margin_mm in XY (on each side) and at the top."""
        x, y, z = self.build_volume_mm
        m = self.bed_margin_mm
        return (x - 2 * m, y - 2 * m, z - m)


def printer_data(path: Path = PRINTER_TOML) -> dict:
    """printer.toml as a dict: the one place it is read (load_profile and the per-plastic tables)."""
    return tomllib.loads(path.read_text(encoding="utf-8"))


def materials(path: Path = PRINTER_TOML) -> dict[str, dict]:
    """printer.toml's [materials.*] tables by name (PLA, PETG, ...)."""
    return printer_data(path).get("materials", {})


def material_names(path: Path = PRINTER_TOML) -> list[str]:
    """The plastics printer.toml describes, in its order."""
    return list(materials(path))


def material(name: str, path: Path = PRINTER_TOML) -> dict:
    """One plastic's table ({} when printer.toml has none): any case, "pla" is PLA."""
    return materials(path).get(name.upper(), {})


def _nozzle_key(nozzle: float) -> str:
    return f"{nozzle:g}"


# Clearances a plastic may measure for itself: a key in its [materials.X] table replaces
# [tolerances] plus its clearance_add_mm (the value was measured in that plastic, the addition is a guess).
FIT_KEYS = (
    "hole_clearance_mm", "press_fit_mm", "slide_fit_mm", "thread_clearance_mm", "magnet_fit_mm",
    "gridfinity_joint_mm", "print_in_place_gap_mm", "bayonet_lock_gap_mm", "shaft_press_mm",
    "shaft_slide_mm",
)


def load_profile(
    nozzle: float | None = None,
    material: str | None = None,
    path: Path = PRINTER_TOML,
) -> Profile:
    """The profile from printer.toml; nozzle/material override the defaults."""
    data = printer_data(path)
    printer = data["printer"]
    tol = data["tolerances"]

    nozzle = nozzle if nozzle is not None else float(printer["nozzle_mm"])
    material = (material or printer["material"]).upper()

    nozzles = data.get("nozzles", {})
    if _nozzle_key(nozzle) not in nozzles:
        raise ValueError(f"nozzle {nozzle} mm isn't described in printer.toml, there are: {', '.join(nozzles)}")
    nz = nozzles[_nozzle_key(nozzle)]

    materials = data.get("materials", {})
    if material not in materials:
        raise ValueError(f"plastic {material} isn't described in printer.toml, there are: {', '.join(materials)}")
    mat = materials[material]
    add = float(mat.get("clearance_add_mm", 0.0))

    def fit(key: str, default: float) -> float:
        if key in mat:
            return float(mat[key])
        return float(tol.get(key, default)) + add

    press = fit("press_fit_mm", tol["press_fit_mm"])
    slide = fit("slide_fit_mm", tol["slide_fit_mm"])

    def shaft_fit(key: str, pin_fit: float) -> float:
        # A shaft key missing everywhere falls back to this plastic's own pin fit.
        return fit(key, 0.0) if key in mat or key in tol else pin_fit

    return Profile(
        printer=printer["model"],
        build_volume_mm=tuple(float(v) for v in printer["build_volume_mm"]),
        bed_margin_mm=float(printer.get("bed_margin_mm", 5)),
        nozzle_mm=nozzle,
        material=material,
        min_wall_mm=float(nz["min_wall_mm"]),
        layer_mm=float(nz["layer_mm"]),
        hole_clearance_mm=fit("hole_clearance_mm", tol["hole_clearance_mm"]),
        press_fit_mm=press,
        slide_fit_mm=slide,
        material_note=mat.get("note", ""),
        thread_clearance_mm=fit("thread_clearance_mm", tol["slide_fit_mm"]) if "thread_clearance_mm" in mat or "thread_clearance_mm" in tol else slide,
        density_g_cm3=float(mat.get("density_g_cm3", 1.24)),
        price_per_kg=float(mat["price_per_kg"]) if "price_per_kg" in mat else None,
        currency=str(data.get("estimate", {}).get("currency", "UAH")),
        infill_share=float(data.get("estimate", {}).get("infill_share", 0.15)),
        magnet_fit_mm=fit("magnet_fit_mm", 0.1),
        gridfinity_joint_mm=fit("gridfinity_joint_mm", 0.1),
        print_in_place_gap_mm=fit("print_in_place_gap_mm", 0.2),
        detent_depth_mm=float(tol.get("detent_depth_mm", 0.75)),
        bayonet_lock_gap_mm=fit("bayonet_lock_gap_mm", 0.2),
        shaft_press_mm=shaft_fit("shaft_press_mm", press),
        shaft_slide_mm=shaft_fit("shaft_slide_mm", slide),
        clearance_add_mm=add,
        max_bridge_mm=float(printer.get("max_bridge_mm", 10)),
        watertight_lines=int(tol.get("watertight_lines", 4)),
        outer_wall_line_mm=float(nz.get("outer_wall_line_mm", nozzle * 1.05)),
        inner_wall_line_mm=float(nz.get("inner_wall_line_mm", nozzle * 1.05)),
        zone_margin_mm=float(data.get("rules", {}).get("zone_margin_mm", 3.0)),
        bed_chamfer_mm=float(data.get("rules", {}).get("bed_chamfer_mm", 0.4)),
        teardrop_max_d_mm=float(data.get("rules", {}).get("teardrop_max_d_mm", 20.0)),
    )
