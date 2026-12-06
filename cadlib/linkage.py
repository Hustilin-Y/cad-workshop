"""Four-bar linkages: checks for a model's `_validate` (Sclater, ch. 13).

    fb = FourBar(ground=60, crank=15, coupler=55, rocker=40)
    check_crank_rocker(fb)          # raises with what to change; returns the rocker's swing in degrees
    kind(fb)                        # "crank-rocker", "double-crank", "double-rocker", "change-point", "triple-rocker"

Lengths are pivot to pivot, mm. Grashof: with s the shortest link, l the longest and p, q the other
two, some link turns fully when s + l ≤ p + q. Which one depends on where s sits: the crank gives a
crank-rocker, the ground a double-crank (drag link), the coupler a double-rocker. s + l = p + q is a
change point (the links can fold flat and the motion becomes ambiguous); s + l > p + q turns nothing
fully (a triple rocker).

The transmission angle (between the coupler and the rocker) tells how well the coupler drives the
rocker: near 90° is best, near 0° or 180° it binds. MIN_TRANSMISSION = 40° is common engineering
practice, not from the book; with printed pins (play, friction) keep well clear of it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

MIN_TRANSMISSION = 40.0     # degrees; common practice for a crank-rocker that runs smoothly


@dataclass(frozen=True)
class FourBar:
    ground: float    # the fixed link, between the two ground pivots
    crank: float     # the input link, on the first ground pivot
    coupler: float   # crank pin to rocker pin
    rocker: float    # the output link, on the second ground pivot

    def links(self) -> dict[str, float]:
        return {"ground": self.ground, "crank": self.crank, "coupler": self.coupler, "rocker": self.rocker}


def kind(fb: FourBar, tol: float = 1e-6) -> str:
    """Grashof's class of the linkage."""
    links = fb.links()
    if min(links.values()) <= 0:
        raise ValueError("four-bar: every link must be longer than zero")
    lengths = sorted(links.values())
    s, p, q, l = lengths
    if s + l > p + q + tol:
        return "triple-rocker"
    if abs(s + l - (p + q)) <= tol:
        return "change-point"
    shortest = min(links, key=links.get)
    return {"crank": "crank-rocker", "rocker": "crank-rocker", "ground": "double-crank",
            "coupler": "double-rocker"}[shortest]


def _angle(a: float, b: float, opposite: float) -> float:
    """The angle (degrees) between sides a and b of a triangle whose third side is `opposite`."""
    c = (a * a + b * b - opposite * opposite) / (2 * a * b)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def transmission_angles(fb: FourBar) -> tuple[float, float]:
    """The transmission angle at its two extremes (crank along the ground, inward and outward),
    degrees between the coupler and the rocker."""
    near, far = fb.ground - fb.crank, fb.ground + fb.crank     # crank pin to rocker pivot
    return _angle(fb.coupler, fb.rocker, abs(near)), _angle(fb.coupler, fb.rocker, far)


def worst_transmission(fb: FourBar) -> float:
    """How close the transmission angle comes to 0° or 180°: the smallest of μ and 180° − μ."""
    return min(min(m, 180 - m) for m in transmission_angles(fb))


def rocker_swing(fb: FourBar) -> float:
    """The rocker's swing (degrees) while the crank turns once: between the two positions where the
    crank and the coupler line up (extended and folded)."""
    def at(reach: float) -> float:
        return _angle(fb.rocker, fb.ground, reach)
    return abs(at(fb.coupler + fb.crank) - at(fb.coupler - fb.crank))


def check_crank_rocker(fb: FourBar, min_transmission: float = MIN_TRANSMISSION) -> float:
    """Raise unless the crank turns fully and drives the rocker well; return the rocker's swing."""
    k = kind(fb)
    links = fb.links()
    if k != "crank-rocker" or min(links, key=links.get) != "crank":
        shortest = min(links, key=links.get)
        raise ValueError(f"four-bar is a {k} (shortest link: {shortest} {links[shortest]:g}): for a crank that "
                         "turns fully the crank must be the shortest and shortest + longest ≤ the other two")
    worst = worst_transmission(fb)
    if worst < min_transmission:
        raise ValueError(f"four-bar: the transmission angle falls to {worst:.0f}°, under {min_transmission:g}°: "
                         "it binds there. A shorter crank or a coupler and rocker closer in length")
    return rocker_swing(fb)
