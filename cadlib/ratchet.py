"""A ratchet wheel and its pawl (Sclater, Mechanisms and Mechanical Devices Sourcebook, ch. 13).

    g = layout(teeth=12, r=20, depth=3, p=p)
    wheel = ratchet_wheel(g, thickness=6)            # turns freely clockwise, locks counter-clockwise (seen from +Z)
    pawl_part = pawl(g, p, arm=18, width=6, thickness=6, pin="M3")
    check_ratchet(g)                                 # raises when the pawl would not pull itself in

Layout rules from the book:

- The pawl must be pulled into the tooth by the tooth's own face, not by its spring: the locking
  face leans over the tooth gap by an undercut angle α with tan α > μ (r/R > μ in the book). Steel
  wants r/R 0.20-0.25 for μ 0.15; plastic on plastic has a higher μ (`snaps.friction(p.material)`: printer.toml's friction_mu from the friction coupon, else 0.3),
  so the default undercut is atan(1.5 μ).
- Wheel centre, contact point and pawl pivot are placed so the pawl's arm is square to the radius
  at the contact: the pivot lies on the tangent there. The spring only has to beat inertia.
- Plastic teeth must be big to survive; for finer steps use several pawls offset by a fraction of
  a pitch rather than finer teeth.

The wheel is a flat disc of `thickness` along Z from z = 0, centred on the origin; print it lying so
every tooth face is drawn by perimeters. The pawl's tip is the wheel's outline grown by the slide
fit, so it bears flat on the locking face; its pivot gets a clearance hole for a screw or pin.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from build123d import Circle, Part, Polygon, Pos, Rectangle, Rot, Sketch, extrude, offset

from .config import Profile
from .fasteners import clearance_d
from .snaps import friction

MIN_TEETH = 6
UNDERCUT_MARGIN = 1.5    # the default undercut: tan α = this × μ


@dataclass(frozen=True)
class Layout:
    teeth: int
    r: float            # tip radius
    depth: float        # tooth depth (tip to root)
    undercut: float     # degrees the locking face leans over the gap
    contact_angle: float = 0.0   # where the pawl sits round the wheel, degrees from +X
    mu: float = 0.3              # the plastic's friction the undercut was chosen for

    @property
    def pitch(self) -> float:
        return 360.0 / self.teeth

    @property
    def root_r(self) -> float:
        return self.r - self.depth


def _pt(r: float, deg: float) -> tuple[float, float]:
    a = math.radians(deg)
    return (r * math.cos(a), r * math.sin(a))


def _root_point(g: Layout, tip_deg: float) -> tuple[float, float]:
    """From the tip at `tip_deg`, inward along the locking face (tilted α clockwise off the radius)
    to the root circle."""
    a = math.radians(tip_deg)
    tx, ty = g.r * math.cos(a), g.r * math.sin(a)
    ux, uy = -math.cos(a), -math.sin(a)                   # inward radial
    vx, vy = -math.sin(a), math.cos(a)                    # counter-clockwise tangent
    al = math.radians(g.undercut)
    dx, dy = math.cos(al) * ux - math.sin(al) * vx, math.cos(al) * uy - math.sin(al) * vy
    # |T + s d| = root_r: s² + 2 s (T·d) + |T|² - root_r² = 0, the smaller positive root
    b = tx * dx + ty * dy
    c = g.r ** 2 - g.root_r ** 2
    s = -b - math.sqrt(b * b - c)
    return (tx + s * dx, ty + s * dy)


def layout(teeth: int, r: float, depth: float, p: Profile, undercut: float | None = None,
           contact_angle: float = 0.0) -> Layout:
    """A wheel of `teeth` sawtooth teeth, tips on radius `r`, `depth` deep. `undercut` in degrees,
    default atan(1.5 μ). `contact_angle`: where the pawl bears, degrees from +X."""
    if teeth < MIN_TEETH:
        raise ValueError(f"teeth: at least {MIN_TEETH}")
    if not 0 < depth < r / 2:
        raise ValueError(f"depth {depth:g}: positive and under half of r")
    if depth < 2 * p.nozzle_mm * 2:
        raise ValueError(f"depth {depth:g}: under {4 * p.nozzle_mm:g} mm, too small a tooth to print and to hold")
    mu = friction(p.material)
    und = math.degrees(math.atan(UNDERCUT_MARGIN * mu)) if undercut is None else undercut
    g = Layout(teeth, r, depth, und, contact_angle, mu)
    tip_gap = 2 * math.pi * r / teeth
    if tip_gap < 2 * depth:
        raise ValueError(f"{teeth} teeth on r {r:g} leave {tip_gap:.1f} mm a tooth, under twice the depth: fewer teeth")
    return g


def outline(g: Layout) -> Sketch:
    """The wheel's outline: per tooth the tip, then down the locking face to the root, then up the
    back slope to the next tip."""
    pts = []
    for k in range(g.teeth):
        tip = g.contact_angle + k * g.pitch
        pts.append(_pt(g.r, tip))
        pts.append(_root_point(g, tip))
    return Sketch() + Polygon(*pts, align=None)


def ratchet_wheel(g: Layout, thickness: float, bore: float = 0.0) -> Part:
    """The wheel, `thickness` along Z from z = 0, with an optional centre bore Ø`bore`."""
    s = outline(g)
    if bore > 0:
        s -= Circle(bore / 2)
    return extrude(s, amount=thickness)


def contact(g: Layout) -> tuple[float, float]:
    """Where the pawl's tip bears: the middle of the locking face at contact_angle."""
    t = _pt(g.r, g.contact_angle)
    rt = _root_point(g, g.contact_angle)
    return ((t[0] + rt[0]) / 2, (t[1] + rt[1]) / 2)


def pawl_pivot(g: Layout, arm: float) -> tuple[float, float]:
    """The pawl's pivot: `arm` from the contact point along the tangent there, counter-clockwise
    (the side the locking face pushes the pawl towards), so the arm is square to the radius."""
    cx, cy = contact(g)
    rr = math.hypot(cx, cy)
    tx, ty = -cy / rr, cx / rr
    return (cx + arm * tx, cy + arm * ty)


def pawl(g: Layout, p: Profile, arm: float, width: float, thickness: float, pin: str = "M3") -> Part:
    """A pawl from its pivot to the contact point, `width` wide, `thickness` along Z from z = 0, with a
    clearance hole for `pin` at the pivot. Its arm stays outside the tips' circle (r + slide fit), so
    the wheel turns freely under it; only its nose, within `depth` of the contact, reaches into the
    tooth gap, shaped by the wheel's outline grown by the slide fit so it bears flat on the locking
    face. Placed in the wheel's frame, ready to print beside it."""
    px, py = pawl_pivot(g, arm)
    cx, cy = contact(g)
    gap = p.slide_fit_mm
    hub_r = width / 2 + clearance_d(pin, p) / 2
    if math.hypot(px, py) - hub_r < g.r + gap:
        raise ValueError(f"pawl: arm {arm:g} puts the pivot's hub over the wheel: a longer arm")
    ang = math.degrees(math.atan2(cy - py, cx - px))
    reach = arm                                           # the bar ends at the contact: nothing past it, where the tip turns away
    bar = Pos(px, py) * Rot(0, 0, ang) * Pos(reach / 2, 0) * Rectangle(reach, width)
    clear = Circle(g.r + gap)
    body = Sketch() + (bar - clear) + Pos(px, py) * Circle(hub_r)
    nose = bar & clear & (Pos(cx, cy) * Circle(g.depth))
    body += nose - offset(outline(g), amount=gap)
    body -= Pos(px, py) * Circle(clearance_d(pin, p) / 2)
    return extrude(body, amount=thickness)


def check_ratchet(g: Layout, mu: float | None = None) -> None:
    """Raise when the locking face would push the pawl out: tan(undercut) must exceed μ."""
    mu = g.mu if mu is None else mu
    if math.tan(math.radians(g.undercut)) <= mu:
        need = math.degrees(math.atan(mu))
        raise ValueError(f"ratchet: undercut {g.undercut:.1f}° does not pull the pawl in at μ {mu:g}: "
                         f"over {need:.1f}° (the default is {math.degrees(math.atan(UNDERCUT_MARGIN * mu)):.1f}°)")
