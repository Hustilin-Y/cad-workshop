# Locating features: `cadlib.locate` (short design)

From the book proposals (Blanding, Exact Constraint 1.12, 1.14, 2.2; DFMA 3.2, 3.21; Norman ch. 5).

## Why

Parts that sit on each other (lids, plates, kit pieces) are located by two pins in two round holes
today, each part in its own way (filament pins in `fish-ruler`, a printed split pin in
`paw-wax-box`). Two round holes overconstrain the pair: any pitch error between printed pins means
the parts bind or need force. A symmetric pin pattern also lets a lid go on turned 180°. A flat
face resting on a flat face rocks on bed warp.

## Goals, non-goals

- One round hole plus one slot along the pin line, for printed pins and for bought ones (filament,
  steel dowels, nails), chosen per pair.
- Keying on request: a second pin of another diameter or off the pin line, so the pair goes
  together one way only.
- Three seat bumps instead of a flat contact face.
- Non-goal now: Kelvin seats (cone, vee, flat) and a friction coupon. They share a coupon with the
  snap work and come later.
- Non-goal: changing any existing part.

## Approaches

- **Chosen: a `PinPair` spec and two builders per side.** The owner asked for both pin kinds.
  `kind="printed"` builds the pins (add them to part A) and the sockets (cut them from part B).
  `kind="bought"` cuts a press hole in A and the same sockets in B.
- Rejected: two round holes with a larger clearance. It trades the binding for play in every
  direction, which is the thing locating pins exist to remove.
- Rejected: one function per pin kind. The socket side is the same for both, only A differs.

## Design

- `PinPair(pitch, d, length, kind="printed", d2=None, offset=0.0)`: the first pin at (0, 0), the
  second at (pitch, offset), diameters d and d2 (default d), length above the mating face.
- Frames: part A's mating face at Z = 0 facing +Z. `pins()` stands from Z = 0 up, `press_holes()`
  goes down from Z = 0. Part B is turned over about X onto A: `sockets()` is drawn for B lying face
  up with its mating face at Z = 0 (Y mirrored for the offset), a cutter going down, like the
  `cadlib.fasteners` tools.
- Fits from the profile. Printed pin in a printed socket: socket `d + slide_fit_mm`. Bought pin:
  A's press hole `d + press_fit_mm`, B's socket `d + hole_clearance_mm`. The slot is as wide as the
  round socket and longer along the pin line by `pitch_slack` (default `2 × hole_clearance_mm`, a
  starting guess for the pitch error between two printed features).
- Printed pin: tip chamfer 0.5 mm, diameter at least `2 × min_wall_mm`. Sockets: depth
  `length + 2 × layer_mm`, entry chamfer from `fasteners.chamfer_ring`.
- `PinPair.keyed`: true when the pair cannot go on turned 180° (|d2 − d| ≥ 1 mm, or an offset of at
  least one socket diameter). `pins`/`sockets` take `require_key=True` to refuse an unkeyed pair.
- Checks with clear errors: pitch leaves a min wall between the sockets, pin length > tip chamfer.
- `seat_bumps(points, p, d=3.0, h=None)`: three dome-topped bumps standing on Z = 0, height
  default `2 × layer_mm` rounded up to a whole layer, refused for anything but three points that
  span a triangle (collinear points would rock).
- Follow-up once the shaft-fit keys land: a bought metal pin's press hole moves to
  `shaft_press_mm`.

## Left to the builder

Dome profile of the bumps, test shapes.
