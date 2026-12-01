# Print-aware fastener holes (short design)

From the book proposals (Smyth, Functional Design for 3D Printing, ch. II, III, VI; DFMA ch. 3.12).

## Why

A fastener tool in `cadlib.fasteners` is built along −Z and turned into place by the model, so it
does not know which way is up on the bed. Two common prints suffer from that:

- a hole lying along the bed sags at its top (a flat ceiling over a round hole) and comes out small;
- a counterbore or nut pocket that opens onto the bed leaves the slicer an annulus to bridge with a
  hole in the middle: stringy, sagging floor under the screw head.

## Goals, non-goals

- Goal: holes that print clean in the orientation the model already declares, opt-in per tool.
- Non-goal: changing any existing part's geometry. Every new parameter defaults to today's shape.
- Non-goal (later item, "new checks"): a build check that warns about horizontal round holes without
  a roof. Detecting them on a mesh without false alarms on filleted undersides needs its own design.
- Anti-goal: silent automatic edits of holes that must stay round (bearing seats, shaft bores).

## Approaches

- **A, explicit `up` on the tool (chosen by the owner).** The direction that is up on the bed, given
  in the tool's own axes before the model turns it. Visible in `model.py`, nothing changes silently.
- B, automatic pass after the build using `PRINT_DOWN`: convenient, but it would also deform holes
  that must stay round, and the change would be invisible in the model. Rejected.
- C, a separate `horizontal_hole()` built along X: only covers the plain hole, every other tool would
  need a twin. Rejected.

Bridge over a pocket: **stepped** (chosen by the owner, the default when a bridge is asked for):
the first layer above the pocket leaves a slot the width of the hole, the next layer a square, so
each layer bridges straight between solid edges and nothing needs drilling. `sacrificial` (a
2-layer membrane pierced after printing) stays available.

## Design

- `up: tuple[float, float, float] | None = None` on `clearance_hole`, `counterbore_hole`,
  `countersunk_hole`, `wood_screw_countersunk_hole`, `self_tap_hole`, `insert_hole`, `nut_pocket`.
  It must be perpendicular to the tool's axis (Z), else `ValueError`.
  - Round sections get a 45° roof prism pointing to `up` (a teardrop), over the same depth. A cone
    (countersink) gets a lofted roof from the head's roof to the hole's roof.
  - A nut pocket keeps a flat across `up` (its side flats are then 60° from horizontal) and that top
    flat is replaced by a 45° roof, as one outline. A corner up was tried first: its roof faces are
    only 30° from horizontal, worse than the 45° limit. The side slot is refused with `up` (it would
    be a flat ceiling).
- `bridge: str | None = None` on `counterbore_hole` and `nut_pocket`: `"stepped"` or
  `"sacrificial"`, for a pocket whose entry face lies on the bed. Thicknesses follow `p.layer_mm`.
  `nut_pocket` needs the screw size for the hole above, which it already has.
  `up` and `bridge` together are refused (a bridge is for a vertical hole).
- `chamfer_ring(d, size=None)`: default `max(0.6, 0.1 * d)`. Every current caller passes a size or
  has d ≤ 6, so no existing part changes.
- Docs: module docstring, README fastener paragraph, the cad skill's cheat sheet, changelog fragment.

## Left to the builder

Roof geometry detail (apex at `r·√2`, overlap with the circle so the union is clean), test shapes.
