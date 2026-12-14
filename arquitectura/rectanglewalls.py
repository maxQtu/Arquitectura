# SPDX-License-Identifier: GPL-3.0-or-later
"""A two-corner rectangle built from four joined native parallel-line walls."""
from __future__ import annotations

from dataclasses import dataclass
import math

from .geometry import point2
from .linechains import chain_faces
from .linework import _epsilon, _length, add_wall_faces


_RANGE_ERROR = "Rectangular wall geometry exceeds the supported numeric range."


def _point(value):
    try:
        if isinstance(value[0], bool) or isinstance(value[1], bool):
            raise ValueError("A point needs two finite coordinates.")
        result = point2(value)
        if len(value) > 2:
            try:
                z = float(value[2])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("Rectangular wall points must lie in the XY plane (Z = 0).") from exc
            if isinstance(value[2], bool) or not math.isfinite(z) or abs(z) > 1e-9:
                raise ValueError("Rectangular wall points must lie in the XY plane (Z = 0).")
        return result
    except (TypeError, IndexError, KeyError, OverflowError) as exc:
        raise ValueError("A point needs two finite coordinates.") from exc


def _axis(value):
    message = "The rectangle reference axis needs a nonzero finite direction."
    try:
        if isinstance(value[0], bool) or isinstance(value[1], bool):
            raise ValueError(message)
        x, y = float(value[0]), float(value[1])
        length = math.hypot(x, y)
    except (TypeError, ValueError, IndexError, KeyError, OverflowError) as exc:
        raise ValueError(message) from exc
    if not math.isfinite(length) or length <= 0:
        raise ValueError(message)
    return x / length, y / length


def _local(origin, point, axis, normal):
    try:
        delta = point[0] - origin[0], point[1] - origin[1]
        local = tuple(math.fsum(delta[i] * direction[i] for i in (0, 1))
                      for direction in (axis, normal))
    except (ArithmeticError, ValueError) as exc:
        raise ValueError(_RANGE_ERROR) from exc
    if not all(math.isfinite(value) for value in local):
        raise ValueError(_RANGE_ERROR)
    return local


@dataclass(frozen=True)
class RectangleGeometry:
    origin: tuple
    opposite: tuple
    axis: tuple
    normal: tuple
    points: tuple
    bounds: tuple
    width: float
    height: float
    epsilon: float


def rectangle_geometry(first, opposite, *, axis=(1., 0.)):
    """The four reference corners in counterclockwise order, without writes.

    The supplied diagonal may point into any quadrant of the current UCS.
    Its normalized axis defines horizontal; the positive perpendicular is up.
    Both clicked corners are retained as exact input points.
    """
    first, opposite, axis = _point(first), _point(opposite), _axis(axis)
    normal = -axis[1], axis[0]
    dx, dy = _local(first, opposite, axis, normal)
    width, height = abs(dx), abs(dy)
    span = max(width, height)
    if not math.isfinite(span * span):
        raise ValueError(_RANGE_ERROR)
    epsilon = _epsilon((first, opposite), span)
    if min(width, height) <= epsilon:
        raise ValueError("Choose opposite rectangle corners with nonzero width and height.")
    xmin, xmax = min(0., dx), max(0., dx)
    ymin, ymax = min(0., dy), max(0., dy)

    def world(local):
        if local == (0., 0.):
            return first
        if local == (dx, dy):
            return opposite
        try:
            point = tuple(math.fsum((first[i], axis[i] * local[0], normal[i] * local[1]))
                          for i in (0, 1))
        except (ArithmeticError, ValueError) as exc:
            raise ValueError(_RANGE_ERROR) from exc
        if not all(math.isfinite(value) for value in point):
            raise ValueError(_RANGE_ERROR)
        return point

    points = tuple(world(local) for local in (
        (xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)))
    if min(math.dist(points[i], points[(i + 1) % 4]) for i in range(4)) <= epsilon:
        raise ValueError(_RANGE_ERROR)
    return RectangleGeometry(first, opposite, axis, normal, points,
                             (xmin, ymin, xmax, ymax), width, height, epsilon)


def rectangle_side(first, opposite, point, *, axis=(1., 0.)):
    """Select inward or outward thickness by a point away from the boundary."""
    geometry = rectangle_geometry(first, opposite, axis=axis)
    x, y = _local(geometry.origin, _point(point), geometry.axis, geometry.normal)
    xmin, ymin, xmax, ymax = geometry.bounds
    epsilon = geometry.epsilon
    near_x = xmin - epsilon <= x <= xmax + epsilon
    near_y = ymin - epsilon <= y <= ymax + epsilon
    if near_x and near_y and min(abs(x - xmin), abs(x - xmax),
                                abs(y - ymin), abs(y - ymax)) <= epsilon:
        raise ValueError("Choose a point away from the rectangle boundary to set the thickness side.")
    return "inside" if xmin < x < xmax and ymin < y < ymax else "outside"


def rectangle_wall_faces(first, opposite, thickness, *, mode="inside", axis=(1., 0.)):
    """Four pairs of joined face segments, shared by preview and creation."""
    if mode not in ("inside", "outside", "center"):
        raise ValueError("Choose Inside, Outside or Center for the rectangular wall.")
    geometry = rectangle_geometry(first, opposite, axis=axis)
    thickness = _length(thickness, "Wall thickness")
    if thickness <= geometry.epsilon:
        raise ValueError("The wall thickness is too small at this drawing scale.")
    return chain_faces(geometry.points, thickness,
                       side=-1 if mode == "outside" else 1,
                       centered=mode == "center", closed=True)


def add_rectangular_wall(document, first, opposite, thickness, *, mode="inside", axis=(1., 0.)):
    """Eight native faces, four recognized wall pairs and one undo operation."""
    faces = rectangle_wall_faces(first, opposite, thickness, mode=mode, axis=axis)
    command = add_wall_faces(document, faces)
    command.name = "Rectangular wall"
    command.touches_blocks = False
    return command
