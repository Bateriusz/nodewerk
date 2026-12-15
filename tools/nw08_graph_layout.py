"""Dormant NW-58 graph geometry shared by future drawing and hit testing.

The model is expressed in canvas/world coordinates, not widget pixels. It
does not edit a graph, convert scroll events, resize a widget or impose a
canvas backend's numeric limits. Coordinates and computed edges are exact
rationals: finite saved floats retain their value, even when adding a node
width would round to the same float or overflow a renderer. A future Tk
adapter must handle its own representation limits explicitly.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from math import ceil, floor, isfinite
from types import MappingProxyType


Coordinate = int | float | Fraction
Point = tuple[Coordinate, Coordinate] | list[Coordinate]


@dataclass(frozen=True)
class LayoutGeometry:
    """Stock rectangle/grid geometry, adjustable by a caller in world units."""

    width: Coordinate = 170
    height: Coordinate = 52
    column_gap: Coordinate = 50
    row_gap: Coordinate = 68
    columns: int = 4
    origin: Point = (40, 40)
    scroll_padding: Coordinate = 40


@dataclass(frozen=True)
class Rectangle:
    left: Fraction
    top: Fraction
    right: Fraction
    bottom: Fraction

    def contains(self, x: Coordinate, y: Coordinate) -> bool:
        """Inside the half-open rectangle; the right and bottom edges are excluded."""
        return self.left <= x < self.right and self.top <= y < self.bottom


@dataclass(frozen=True)
class GraphLayout:
    """One immutable snapshot for drawing, hit testing and the scroll region."""

    draw_order: tuple[str, ...]
    rectangles: Mapping[str, Rectangle]
    scroll_region: Rectangle

    def hit_test(self, x: Coordinate, y: Coordinate) -> str | None:
        """Return the last-painted hit where explicit rectangles overlap."""
        point = (_exact(x), _exact(y))
        return next((node for node in reversed(self.draw_order)
                     if self.rectangles[node].contains(*point)), None)


def _exact(value: Coordinate) -> Fraction:
    if type(value) not in (int, float, Fraction) or (type(value) is float and not isfinite(value)):
        raise ValueError("layout coordinates and dimensions must be finite numbers")
    return Fraction(value)


def _point(point: Point) -> tuple[Fraction, Fraction]:
    if not isinstance(point, (tuple, list)) or len(point) != 2:
        raise ValueError("layout position must have exactly two coordinates")
    return _exact(point[0]), _exact(point[1])


def _neighbor_cells(position: Fraction, origin: Fraction, stride: Fraction) -> range:
    # A same-size rectangle plus separation conflicts exactly within one grid
    # stride of this saved coordinate. Boundary contact at full gap is allowed.
    relative = (position - origin) / stride
    return range(floor(relative - 1) + 1, ceil(relative + 1))


def resolve_layout(
    node_ids: Iterable[str],
    saved_positions: Mapping[str, Point],
    *,
    geometry: LayoutGeometry = LayoutGeometry(),
) -> GraphLayout:
    """Preserve saved positions; place all other nodes in the first free cells.

    Lexically sorted node IDs match the stock session order. Manual rectangles
    reserve cells before any auto placement (including manual nodes drawn
    later), but are never relocated, even if they overlap one another. Each
    manual obstacle can block at most two rows and two columns; track only
    those cells, not every cell between it and the origin. Auto placement uses
    each remaining cell once in row-major order. Saved keys outside the active
    graph are ignored without changing the saved mapping.
    """
    if type(geometry.columns) is not int or geometry.columns < 1:
        raise ValueError("layout columns must be a positive integer")
    width, height = _exact(geometry.width), _exact(geometry.height)
    gap_x, gap_y = _exact(geometry.column_gap), _exact(geometry.row_gap)
    padding = _exact(geometry.scroll_padding)
    ox, oy = _point(geometry.origin)
    if min(width, height) <= 0 or min(gap_x, gap_y, padding) < 0:
        raise ValueError("rectangle dimensions must be positive; gaps and padding cannot be negative")
    sx, sy = width + gap_x, height + gap_y

    nodes = tuple(node_ids)
    if any(type(node) is not str or not node for node in nodes) or len(set(nodes)) != len(nodes):
        raise ValueError("layout requires unique nonempty node IDs")
    order = tuple(sorted(nodes))

    placed = {}
    blocked = set()
    for node in order:
        if node not in saved_positions:
            continue
        x, y = _point(saved_positions[node])
        placed[node] = (x, y)
        for row in _neighbor_cells(y, oy, sy):
            if row >= 0:
                for column in _neighbor_cells(x, ox, sx):
                    if 0 <= column < geometry.columns:
                        blocked.add(row * geometry.columns + column)

    cell = 0
    for node in order:
        if node in placed:
            continue
        while cell in blocked:
            cell += 1
        row, column = divmod(cell, geometry.columns)
        placed[node] = (ox + column * sx, oy + row * sy)
        cell += 1

    rectangles = {}
    for node in order:
        x, y = placed[node]
        rectangles[node] = Rectangle(x, y, x + width, y + height)
    if rectangles:
        left = min(rect.left for rect in rectangles.values())
        top = min(rect.top for rect in rectangles.values())
        right = max(rect.right for rect in rectangles.values())
        bottom = max(rect.bottom for rect in rectangles.values())
    else:
        # A nondegenerate starting viewport even before the first graph node.
        left, top, right, bottom = ox, oy, ox + width, oy + height
    scroll = Rectangle(left - padding, top - padding, right + padding, bottom + padding)
    return GraphLayout(order, MappingProxyType(rectangles), scroll)
