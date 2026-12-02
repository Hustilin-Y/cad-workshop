"""Mechanisms printed in place (Sclater, Mechanisms and Mechanical Devices Sourcebook).

    a, b = knuckle_hinge(p, length=40, d=10)    # two bodies that turn about one axis, printed together

A knuckle hinge lies with its axis along X at height d/2, so both halves stand on the bed. Knuckles
alternate A, B, A, ... along the axis with an axial gap between them. Every A knuckle carries a 45°
cone pin on each face that meets a B knuckle, and the B knuckle has a cone socket a gap larger all
round: the cones hold the halves together on the axis, and a 45° cone prints without support or
a bridge, lying sideways. Each half gets a flat tab on the bed (A towards -Y, B towards +Y) to fuse
its own leaf or arm to; keep a leaf more than d/2 + gap from the axis so the other half clears it.

The gap is `p.print_in_place_gap_mm` (printer.toml), never under one layer. Found by a hinge
series, 2026-12-02, PLA at 0.16 mm layers: 0.40 and 0.30 turned with a lot of play, 0.25 a little
loose, 0.20 ideal, 0.15 had to be pushed free first. The book's rule (at least `slide_fit_mm`) is
looser than these prints need. Work a new hinge a few times after printing.
"""

from __future__ import annotations

import math

from build123d import Box, Cone, Cylinder, Part, Pos, Rot

from .config import Profile

EPS = 0.01
PIN_SHARE = 0.5          # a cone pin's base radius as a share of the knuckle's radius
GAP_LAYERS = 1           # the gap is at least this many layers


def hinge_gap(p: Profile) -> float:
    """The print-in-place gap from the profile, never under one layer."""
    return max(p.print_in_place_gap_mm, GAP_LAYERS * p.layer_mm)


def _along_x(part: Part, x0: float, z: float) -> Part:
    """A part built along +Z from z = 0, laid along +X from x0 at height z."""
    return Pos(x0, 0, z) * Rot(0, 90, 0) * part


def knuckle_hinge(p: Profile, length: float, d: float, knuckles: int = 3, *, gap: float | None = None,
                  tab: float | None = None, tab_t: float | None = None) -> tuple[Part, Part]:
    """Two bodies, A and B, joined by a print-in-place knuckle hinge along X from x = 0 to `length`,
    axis at z = d/2. `knuckles` (odd, at least 3) alternate A, B, A: A has the two ends. `tab`: how
    far each half's tab reaches past the axis (default d), `tab_t` its thickness on the bed
    (default d/2). Raises when the walls round a socket would be under p.min_wall_mm."""
    if knuckles < 3 or knuckles % 2 == 0:
        raise ValueError("knuckles: an odd number, at least 3 (A at both ends holds B between)")
    g = hinge_gap(p) if gap is None else gap
    r = d / 2
    rc = PIN_SHARE * r                                   # pin base radius
    grow = g * math.sqrt(2)                              # the socket's cone: g off the pin's 45° flank
    kl = (length - (knuckles - 1) * g) / knuckles        # each knuckle's length
    socket_depth = rc + grow - g                         # how far a socket goes into a B knuckle
    if r - (rc + grow) < p.min_wall_mm:
        raise ValueError(f"knuckle_hinge: Ø{d:g} leaves {r - (rc + grow):.2f} mm round a socket, under "
                         f"{p.min_wall_mm:g}: a larger d")
    if kl < 2 * socket_depth + p.min_wall_mm:
        raise ValueError(f"knuckle_hinge: {knuckles} knuckles in {length:g} mm are {kl:.1f} long, a B knuckle "
                         f"needs {2 * socket_depth + p.min_wall_mm:.1f} for its two sockets: fewer knuckles or longer")
    tab = d if tab is None else tab
    tab_t = r if tab_t is None else tab_t
    a = b = None
    for i in range(knuckles):
        x0 = i * (kl + g)
        body = _along_x(Pos(0, 0, kl / 2) * Cylinder(r, kl), x0, r)
        side = -1 if i % 2 == 0 else 1
        body += Pos(x0 + kl / 2, side * (r + tab) / 2 - side * EPS, tab_t / 2) * Box(kl, r + tab, tab_t)
        if i % 2 == 0:
            a = body if a is None else a + body
        else:
            b = body if b is None else b + body
    # each half's knuckles joined by a bar on the bed along the whole hinge, clear of the other half's
    # knuckles (they turn within r of the axis): the two bars meet after about 180°
    if tab <= g:
        raise ValueError(f"knuckle_hinge: tab {tab:g} must reach past the gap {g:g}")
    for side in (-1, 1):
        bar = Pos(length / 2, side * (r + (g + tab) / 2), tab_t / 2) * Box(length, tab - g, tab_t)
        if side < 0:
            a += bar
        else:
            b += bar
    for i in range(knuckles - 1):                        # a pin from each A face into the next B
        face = i * (kl + g) + kl if i % 2 == 0 else (i + 1) * (kl + g)
        out = 1 if i % 2 == 0 else -1                     # the pin points from A towards B
        turn = Rot(0, 90 * out, 0)
        pin = Pos(face - out * EPS, 0, r) * turn * Pos(0, 0, (rc + EPS) / 2) * Cone(rc, 0, rc + EPS)
        socket = Pos(face, 0, r) * turn * Pos(0, 0, (rc + grow) / 2) * Cone(rc + grow, 0, rc + grow)
        a += pin
        b -= socket
    return a, b
