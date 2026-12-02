"""Finishing: roundings and chamfers that don't spoil the print.

The printing rule: edges vertical in the print orientation can be rounded any way;
edges on the bed get only a 45° chamfer (a rounding there would be an overhang, and the chamfer
also hides the elephant's foot); top edges, any rounding.

On a complex body OCCT often refuses to round an edge. So edges
are done one by one: if the radius fails, half of it is tried, otherwise the edge
is skipped: the part doesn't break over cosmetics. The report names where the skipped edges are.

An edge that does a job (a lead-in chamfer on a fit, a rounding a mating part sits in) is not
cosmetics: pass `strict=True` and a skipped or halved edge stops the build instead.
"""

from __future__ import annotations

from build123d import Edge, Solid, chamfer, fillet

from cadlib.style.log import note


def _accept(body: Solid, result, edges, size: float) -> Solid | None:
    """The result if it's one valid solid whose volume moved no more than a rounding or a chamfer of `size`
    along these edges can move it (edge length × size², generous). OCCT sometimes returns a "valid" single solid
    that lost a whole lobe of the body (seen on a chamfer across a fused body): that is refused."""
    solids = result.solids()
    if len(solids) != 1 or not solids[0].is_valid:
        return None
    edges = edges if isinstance(edges, (list, tuple)) else [edges]
    limit = sum(e.length for e in edges) * size * size + 1e-6 * body.volume
    if abs(solids[0].volume - body.volume) > limit:
        return None
    return solids[0]


def _where(edges: list[Edge], limit: int = 3) -> str:
    """Edge midpoints, rounded to 0.1 mm, at most `limit` of them."""
    pts = [f"({e.center().X:.1f}, {e.center().Y:.1f}, {e.center().Z:.1f})" for e in edges[:limit]]
    more = f" and {len(edges) - limit} more" if len(edges) > limit else ""
    return ", ".join(pts) + more


def _apply(op, body: Solid, edges: list[Edge], size: float, label: str = "finish",
           strict: bool = False) -> tuple[Solid, int]:
    # First all edges in one operation: OCCT rounds a face's outline (a chain of tangent edges)
    # only as a whole; one by one, neighbouring edges change length and can no longer be found.
    for s in (size, size / 2):
        try:
            accepted = _accept(body, op(edges, s), edges, s)
            if accepted is not None:
                if s != size:
                    _report(label, size, len(edges), list(edges), [], strict)
                return accepted, len(edges)
        except Exception:  # noqa: BLE001
            pass
    done = 0
    halved: list[Edge] = []
    skipped: list[Edge] = []
    for edge in edges:
        ok = False
        for s in (size, size / 2):
            # After each operation the body's edges are recreated: find the current edge by position.
            current = _find_edge(body, edge)
            if current is None:
                break
            try:
                accepted = _accept(body, op(current, s), current, s)
                if accepted is not None:
                    body = accepted
                    done += 1
                    ok = True
                    if s != size:
                        halved.append(edge)
                    break
            except Exception:  # noqa: BLE001  OCCT raises various exceptions on a failed rounding
                continue
        if not ok:
            skipped.append(edge)
    if halved or skipped:
        _report(label, size, len(edges), halved, skipped, strict)
    return body, done


def _report(label: str, size: float, total: int, halved: list[Edge], skipped: list[Edge], strict: bool) -> None:
    msg = f"{label} {size:g} mm: {len(halved)} of {total} edges at half size, {len(skipped)} skipped"
    if skipped:
        msg += f" (at {_where(skipped)})"
    elif halved and len(halved) < total:
        msg += f" (halved at {_where(halved)})"
    if strict:
        raise ValueError(f"{msg}: strict=True, these edges do a job. Make room for them or use a smaller size")
    note("finish", msg)


def _find_edge(body: Solid, edge: Edge, tol: float = 1e-4):
    c, length = edge.center(), edge.length
    for e in body.edges():
        if (e.center() - c).length < tol and abs(e.length - length) < tol:
            return e
    return None


def soften(body: Solid, edges: list[Edge], radius: float, *, strict: bool = False) -> tuple[Solid, int]:
    """Round edges one by one; returns (body, how many edges were rounded). `strict`: raise instead
    of halving or skipping an edge."""
    return _apply(lambda e, r: fillet(e, r), body, edges, radius, "rounding", strict)


def bevel(body: Solid, edges: list[Edge], size: float, *, strict: bool = False) -> tuple[Solid, int]:
    """Chamfer edges one by one; returns (body, how many edges were done). `strict`: raise instead
    of halving or skipping an edge."""
    return _apply(lambda e, s: chamfer(e, s), body, edges, size, "chamfer", strict)
