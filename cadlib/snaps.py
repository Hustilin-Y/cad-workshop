"""Snap-fit cantilevers: an arm with a hook, its catch, and the strain check per plastic.

The arm bends in the layer plane: it lies along +X from a root block at x = 0, its thickness along Y
(the hook stands proud on +Y), its width the extrusion along Z. Printed lying (-z down) the bending
strain runs along the layers and both root fillets are vertical edges.

The maths are the Bayer design formulas ("Snap-Fit Joints for Plastics", Bayer MaterialScience):

- deflection at the hook y = k · ε · l² / h, k = 0.67 for a constant thickness h, 1.09 for one
  tapering to h/2 at the hook (the default: it spreads the strain along the arm);
- deflection force P = (b · h² / 6) · E · ε / l;
- mating force W = P · (μ + tan α) / (1 − μ · tan α) for the lead-in angle α, the separation force
  the same with the retention angle (90°: it does not come apart).

The allowable strain is per plastic in printer.toml (`snap_strain_repeat`, opened and closed often,
the default; `snap_strain_once`), halved across the layers. The values are UNVERIFIED starting
points until the `snap` coupon (cadlib.coupon) measures them. E is the plastic's Young's modulus
along the strain (along the layers for an arm lying flat), μ = FRICTION plastic on plastic
(unverified). Coordinates are the arm's own: `print_down` in check_snap is the side of the arm's
frame that goes on the bed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from build123d import Circle, Part, Polygon, Pos, Rectangle, extrude

from .checks import Report, down_vector
from .config import PRINTER_TOML, Profile
from .config import material as plastic_table
from .config import material_names

FRICTION = 0.3          # plastic on plastic when printer.toml has no friction_mu for it (the friction coupon measures it)
K_CONSTANT = 0.67
K_TAPERED = 1.09
WARN_SHARE = 0.8        # a strain above this share of the allowable warns


@dataclass(frozen=True)
class Arm:
    length: float           # from the root to the load point, where the hook's crest starts (Bayer's l), mm
    width: float            # along Z, the extrusion, mm
    thickness: float        # at the root, along Y, mm
    undercut: float         # how far the hook stands proud: the deflection to snap in, mm
    taper: bool = True      # thickness down to half at the load point
    lead_deg: float = 30.0  # the hook's lead-in slope, from the arm's axis
    retain_deg: float = 90.0  # the retention face, from the arm's axis (90: it does not come apart)

    @property
    def k(self) -> float:
        return K_TAPERED if self.taper else K_CONSTANT

    @property
    def tip_thickness(self) -> float:
        return self.thickness / 2 if self.taper else self.thickness

    def tip_side(self, x: float) -> float:
        """The arm's +Y side at x (its -Y side is y = 0), tapering to the load point at x = length."""
        x = min(max(x, 0.0), self.length)                # the hook beyond the load point keeps the tip's
        return self.thickness - (self.thickness - self.tip_thickness) * x / self.length


@dataclass(frozen=True)
class Forces:
    deflection: float       # N, to bend the arm by the undercut
    mating: float           # N, to push it in over the lead-in
    separation: float       # N, to pull it out over the retention face (inf: it does not come apart)


def strain(arm: Arm) -> float:
    """The root strain when the hook is deflected by the undercut."""
    return arm.undercut * arm.thickness / (arm.k * arm.length ** 2)


def thickest(*, undercut: float, length: float, strain: float, taper: bool = True) -> float:
    """The root thickness whose strain at this undercut is exactly `strain`."""
    return strain * (K_TAPERED if taper else K_CONSTANT) * length ** 2 / undercut


def friction(material: str, path: Path = PRINTER_TOML) -> float:
    """μ of the plastic on itself, wall on wall: printer.toml's friction_mu (the friction coupon), else FRICTION."""
    mat = plastic_table(material, path)
    return float(mat["friction_mu"]) if "friction_mu" in mat else FRICTION


def _over(p_def: float, deg: float, mu: float = FRICTION) -> float:
    if deg >= 90.0 - 1e-9:
        return math.inf
    t = math.tan(math.radians(deg))
    den = 1 - mu * t
    return math.inf if den <= 0 else p_def * (mu + t) / den


def forces(arm: Arm, young: float, mu: float = FRICTION) -> Forces:
    p_def = arm.width * arm.thickness ** 2 / 6 * young * strain(arm) / arm.length
    return Forces(p_def, _over(p_def, arm.lead_deg, mu), _over(p_def, arm.retain_deg, mu))


def allowable(material: str, *, repeat: bool = True, across: bool = False, path: Path = PRINTER_TOML) -> float | None:
    """The allowable snap strain of the plastic (a fraction), None without data (TPU)."""
    mat = plastic_table(material, path)
    key = "snap_strain_repeat" if repeat else "snap_strain_once"
    if key not in mat:
        return None
    return float(mat[key]) * (0.5 if across else 1.0)


def check_snap(report: Report, arm: Arm, material: str, *, repeat: bool = True, print_down=None,
               path: Path = PRINTER_TOML) -> None:
    """Adds "Snap" (strain against the allowable), "Snap force" (info) and "Layers" (an arm that
    strains across the layers)."""
    from .loads import plastic

    material = material.upper()
    up = -down_vector(print_down) if print_down is not None else np.array([0.0, 0.0, 1.0])
    across = abs(float(up[0])) > 0.5                     # the strain runs along X
    eps = strain(arm)
    allow = allowable(material, repeat=repeat, across=across, path=path)
    if allow is None:
        report.add("Snap", "warn", f"{material} has no snap strain in printer.toml (flexible?): not checked")
        return
    use = "opened and closed often" if repeat else "assembled once"
    way = ", across the layers" if across else ""
    level = "fail" if eps > allow else "warn" if eps > WARN_SHARE * allow else "ok"
    msg = f"strain {100 * eps:.2f}% against {100 * allow:.2f}% for {material} {use}{way}"
    if level != "ok":
        better = [m for m in material_names(path)
                  if (a := allowable(m, repeat=repeat, across=across, path=path)) is not None and eps <= WARN_SHARE * a]
        msg += (f": a longer or thinner arm, a smaller undercut" +
                (f", or {', '.join(better)}" if better else ""))
    report.add("Snap", level, msg)
    pl = plastic(material, path)
    young = None if pl is None else (pl.young_xy if not across else pl.young_z)
    if young is None:
        report.add("Snap force", "info", f"{material} has no Young's modulus in printer.toml: forces not estimated")
    else:
        f = forces(arm, young, friction(material, path))
        held = "does not come apart" if math.isinf(f.separation) else f"pulls out at ≈ {f.separation:.0f} N"
        report.add("Snap force", "info", f"≈ {f.mating:.0f} N to snap in ({f.deflection:.0f} N to bend the arm), {held}")
    if across:
        report.add("Layers", "warn", "the arm stands along the print's up: its strain pulls the layers apart; print "
                                     "it lying (PRINT_DOWN \"-z\" with the arm in the bed's plane)")


def hook_length(arm: Arm, p: Profile) -> float:
    """How far the hook runs on past the load point (x = length): a crest of two walls, then the
    lead-in down to the tip."""
    return 2 * p.min_wall_mm + arm.undercut / math.tan(math.radians(arm.lead_deg))


def retain_run(arm: Arm) -> float:
    """The retention face's run along X, before x = length (0 for a square face)."""
    return 0.0 if arm.retain_deg >= 90 - 1e-9 else arm.undercut / math.tan(math.radians(arm.retain_deg))


MIN_BITE = 0.3          # the least the hook may overlap its catch beyond the slide fit, mm


def root_fillets(thickness: float, slope: float) -> list:
    """The concave fillets (r = thickness / 2) where an arm leaves the root block's face x = 0: on the
    -Y side (flat, y = 0) and on the +Y side, which runs from (0, thickness) down at `slope` (dy/dx;
    0 for a constant arm). Each is tangent to the face and to its side."""
    r = thickness / 2
    norm = math.hypot(1.0, slope)
    cy = thickness + slope * r + r * norm                  # the circle touches x = 0 and the sloped side
    n = (-slope / norm, 1 / norm)                           # the side's normal, out into the air
    t = (r - r * n[0], cy - r * n[1])                       # where the arc meets the side
    # counter-clockwise, so the faces point +Z like the rest of the outline
    top = Polygon((0.0, thickness), t, (0.0, cy), align=None) - Pos(r, cy) * Circle(r)
    bottom = Polygon((0.0, 0.0), (0.0, -r), (r, 0.0), align=None) - Pos(r, -r) * Circle(r)
    return [top, bottom]


def cantilever(p: Profile, *, undercut: float, length: float, width: float, thickness: float | None = None,
               repeat: bool = True, taper: bool = True, lead_deg: float = 30.0, retain_deg: float = 90.0,
               material: str | None = None, path: Path = PRINTER_TOML) -> tuple[Part, Arm]:
    """(the arm with its hook and root block, the Arm). `length` runs from the root to the load point,
    where the hook's crest starts (Bayer's l); the hook runs on beyond it (hook_length). Without
    `thickness` the arm is the thickest the plastic's allowable strain takes at this undercut. The root
    block spans x −thickness..0: fuse it into the part the arm grows from."""
    material = (material or p.material).upper()
    if undercut < p.slide_fit_mm + MIN_BITE:
        raise ValueError(f"undercut {undercut:g} mm: the catch keeps a slide fit of {p.slide_fit_mm:g}, so the hook "
                         f"needs at least {p.slide_fit_mm + MIN_BITE:g} to hold")
    if thickness is None:
        allow = allowable(material, repeat=repeat, path=path)
        if allow is None:
            raise ValueError(f"{material} has no snap strain in printer.toml: give the thickness")
        thickness = thickest(undercut=undercut, length=length, strain=allow, taper=taper)
    arm = Arm(length, width, thickness, undercut, taper, lead_deg, retain_deg)
    if arm.tip_thickness < p.min_wall_mm:
        raise ValueError(f"the arm would be {arm.tip_thickness:.2f} mm at the hook, under min_wall {p.min_wall_mm:g}: "
                         "make it longer or the undercut smaller")
    back = retain_run(arm)
    if back >= length / 2:
        raise ValueError(f"the retention face ({back:.1f} mm long) takes over half the {length:g} mm arm")
    h_tip = arm.tip_thickness
    crest = h_tip + undercut
    flat_end = length + 2 * p.min_wall_mm
    tip = flat_end + undercut / math.tan(math.radians(lead_deg))
    outline = [
        (0.0, 0.0), (tip, 0.0), (tip, h_tip), (flat_end, crest), (length, crest),
        (length - back, arm.tip_side(length - back)), (0.0, thickness),
    ]
    face = Polygon(*outline, align=None)
    wall = p.min_wall_mm
    r = thickness / 2
    face += Pos(-thickness / 2, thickness / 2) * Rectangle(thickness, thickness + 2 * (r + wall))
    slope = -(thickness - h_tip) / length
    for fillet in root_fillets(thickness, slope):
        face += fillet
    return extrude(face, amount=width), arm


def catch(arm: Arm, p: Profile) -> Part:
    """The lip the hook snaps behind, as the mating part's piece in the assembled pose: just behind the
    retention face, its underside a slide fit off the arm's side (parallel to it), reaching past the
    hook's crest."""
    gap = p.slide_fit_mm
    x1 = arm.length - retain_run(arm) - gap
    x0 = x1 - 2 * p.min_wall_mm
    y_top = arm.tip_thickness + arm.undercut + 2 * p.min_wall_mm
    lip = Polygon((x0, arm.tip_side(x0) + gap), (x1, arm.tip_side(x1) + gap), (x1, y_top), (x0, y_top), align=None)
    return extrude(lip, amount=arm.width)
