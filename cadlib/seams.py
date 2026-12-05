"""The seam channel: a vertical groove where the slicer can hide the seam of every layer.

The slicer starts and ends each perimeter loop somewhere, and that seam shows as a line of zits. In
an inside corner it hides best, so a square groove down a wall gives it two corners to sit in, and
its faces are marked `seam` (`cadlib.roles`) for the slicer to aim at.

The tool, as `seam_channel` makes it, cuts into a wall whose outer face lies in the XZ plane at
Y = 0, facing -Y with the material on +Y: the groove runs from Z = 0 up to Z = `height`, `width` along
X centred on X = 0, `depth` into +Y; the tool sticks EPS out past Y = 0 so the cut leaves no skin.

Place it with `.at(loc)`: `body -= tool.at(Pos(x, y, z) * Rot(0, 0, a))`. The groove's walls are
planes, which no signature can match (a plane says nothing about where it is), so the mark goes by
position, and `.at` records the position it moves the tool to. A plain `Pos(...) * tool` moves the
tool but not its mark: the build then notes that the seam mark matched no face.
"""

from __future__ import annotations

from build123d import Align, Box, Face, Location, Part, Pos
from build123d.topology import downcast

from . import roles
from .config import Profile

EPS = 0.01           # the tool sticks out of the wall's face this much so the boolean leaves no skin
DEFAULT_LINES = 3    # width and depth by default: this many nozzle widths
MIN_LINES = 2        # narrower or shallower than this many nozzle widths gives the seam no corner to sit in
SOURCE = "seams.seam_channel"
HINT = "move the seam tool with tool.at(loc), not Pos(...) * tool, which leaves its mark at the origin"


class SeamTool(Part):
    """A seam channel tool at the origin; `.at(loc)` moves it and records where its walls went.

    Its pending mark (the walls at the origin) is shared by the copies `Pos(...) * tool` makes, and the
    first `.at` takes it back, so a tool that is placed leaves no stale mark behind.
    """

    def __init__(self, tool: Part, walls: tuple[int, ...]):
        super().__init__(tool.wrapped)
        self._walls = walls
        self._pending = roles.mark_at(self._groove_faces(self), "seam", source=SOURCE, hint=HINT)

    def __deepcopy__(self, memo):
        result = super().__deepcopy__(memo)
        result._pending = self._pending   # one pending mark, however many copies
        return result

    def at(self, loc: Location) -> Part:
        """The tool moved by `loc` (a `Pos`, a `Rot` or their product), as a plain Part; its walls
        are marked `seam` where they now are."""
        moved = Part(self.wrapped.Moved(loc.wrapped))
        roles.forget(self._pending)
        roles.mark_at(self._groove_faces(moved), "seam", source=SOURCE, hint=HINT)
        return moved

    def _groove_faces(self, tool: Part) -> list[Face]:
        """The walls the tool leaves in the part, facing into the groove (the tool's own face the other way)."""
        faces = tool.faces()
        return [Face(downcast(faces[i].wrapped.Reversed())) for i in self._walls]


def seam_channel(height: float, p: Profile, *, width: float | None = None, depth: float | None = None) -> SeamTool:
    """A square vertical groove tool, `height` tall, to subtract (see the module for where it cuts).

    width and depth default to DEFAULT_LINES nozzle widths (`p.nozzle_mm`); under MIN_LINES is refused.
    """
    width = DEFAULT_LINES * p.nozzle_mm if width is None else width
    depth = DEFAULT_LINES * p.nozzle_mm if depth is None else depth
    least = MIN_LINES * p.nozzle_mm
    for name, value in (("width", width), ("depth", depth)):
        if value < least:
            raise ValueError(f"seam channel {name} {value:g} mm: at least {MIN_LINES} nozzle widths "
                             f"({least:g} mm on a {p.nozzle_mm:g} mm nozzle)")
    if height <= 0:
        raise ValueError(f"seam channel height {height:g} mm: must be above zero")
    tool = Pos(0, -EPS, 0) * Box(width, depth + EPS, height, align=(Align.CENTER, Align.MIN, Align.MIN))
    walls = tuple(i for i, face in enumerate(tool.faces()) if _is_wall(face))
    return SeamTool(tool, walls)


def _is_wall(face: Face) -> bool:
    """A side wall (normal along X) or the back wall (normal +Y) of the box tool: not its mouth or its
    ends (the box's normals lie along the axes)."""
    n = face.normal_at()
    return abs(n.X) > 0.5 or n.Y > 0.5
