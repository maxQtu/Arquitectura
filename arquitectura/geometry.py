# SPDX-License-Identifier: GPL-3.0-or-later
"""Small, dependency-free plan geometry; all lengths use drawing units."""
from __future__ import annotations
from .textos import _t

import math


def point2(value):
    try:
        point = (float(value[0]), float(value[1]))
    except (TypeError, ValueError, IndexError, OverflowError) as exc:
        raise ValueError("A point needs two finite coordinates.") from exc
    if not all(math.isfinite(v) for v in point):
        raise ValueError("A point needs two finite coordinates.")
    return point


def positive(value, name="Length"):
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(_t('{a0} must be finite and greater than zero.', a0=name)) from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(_t('{a0} must be finite and greater than zero.', a0=name))
    return number


def wall_parameters(start, end, thickness):
    start, end = point2(start), point2(end)
    thickness = positive(thickness, "Wall thickness")
    length = math.dist(start, end)
    positive(length, "Wall length")
    angle = math.degrees(math.atan2(end[1] - start[1], end[0] - start[0]))
    return start, end, length, thickness, angle


def validate_openings(length, openings):
    """Reject overlapping/touching apertures and apertures crossing an end."""
    length = positive(length, "Wall length")
    if len(openings) > 64:
        raise ValueError("A wall supports at most 64 openings in this version.")
    intervals = []
    for opening in openings:
        width = positive(opening["width"], "Opening width")
        center = float(opening["center"])
        if not math.isfinite(center):
            raise ValueError("Opening position must be finite.")
        if opening["kind"] not in ("door", "window"):
            raise ValueError("Opening kind must be door or window.")
        if opening.get("hinge", "left") not in ("left", "right"):
            raise ValueError("Door hinge must be left or right.")
        if opening.get("side", 1) not in (-1, 1):
            raise ValueError("Door side must be 1 or -1.")
        low, high = center - width / 2, center + width / 2
        tolerance = max(length * 1e-10, 1e-12)
        if low <= tolerance or high >= length - tolerance:
            raise ValueError("The opening must fit strictly between the wall ends.")
        intervals.append((low, high))
    intervals.sort()
    if any(right >= following_left - max(length * 1e-10, 1e-12)
           for (_, right), (following_left, _) in zip(intervals, intervals[1:])):
        raise ValueError("The opening overlaps or touches another opening.")
    return intervals


def wall_solids(length, openings):
    intervals = validate_openings(length, openings)
    solids, previous = [], 0.0
    for low, high in intervals:
        solids.append((previous, low))
        previous = high
    solids.append((previous, length))
    return solids


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_intersect(a, b, c, d, tolerance):
    if (max(a[0], b[0]) < min(c[0], d[0]) - tolerance
            or max(c[0], d[0]) < min(a[0], b[0]) - tolerance
            or max(a[1], b[1]) < min(c[1], d[1]) - tolerance
            or max(c[1], d[1]) < min(a[1], b[1]) - tolerance):
        return False
    scale = max(math.dist(a, b), math.dist(c, d), tolerance)
    epsilon = tolerance * scale
    def sign(x):
        return 1 if x > epsilon else -1 if x < -epsilon else 0
    return (sign(_cross(a, b, c)) * sign(_cross(a, b, d)) <= 0
            and sign(_cross(c, d, a)) * sign(_cross(c, d, b)) <= 0)


def room_polygon(points):
    polygon = [point2(p) for p in points]
    if len(polygon) > 1 and polygon[-1] == polygon[0]:
        polygon.pop()
    if len(polygon) < 3:
        raise ValueError("A room needs at least three different vertices.")
    if len(polygon) > 1000:
        raise ValueError("A room supports at most 1000 vertices in this version.")
    span = max(max(p[0] for p in polygon) - min(p[0] for p in polygon),
               max(p[1] for p in polygon) - min(p[1] for p in polygon))
    if not math.isfinite(span * span):
        raise ValueError("Room coordinates exceed the supported numeric range.")
    tolerance = max(span * 1e-10, 1e-12)
    n = len(polygon)
    for i in range(n):
        if math.dist(polygon[i], polygon[(i + 1) % n]) <= tolerance:
            raise ValueError("Room edges cannot have zero length.")
        # Adjacent edges may be collinear but may not reverse over each other.
        a, b, c = polygon[i - 1], polygon[i], polygon[(i + 1) % n]
        if abs(_cross(a, b, c)) <= tolerance * max(math.dist(a, b), math.dist(b, c)):
            if ((a[0] - b[0]) * (c[0] - b[0])
                    + (a[1] - b[1]) * (c[1] - b[1])) > tolerance * tolerance:
                raise ValueError("Room edges cannot overlap.")
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            if _segments_intersect(polygon[i], polygon[(i + 1) % n],
                                   polygon[j], polygon[(j + 1) % n], tolerance):
                raise ValueError("Room boundaries cannot cross or touch themselves.")
    return polygon


def room_metrics(points):
    """Area, perimeter and area centroid of a simple closed polygon.

    Shifting before the shoelace calculation preserves precision in survey
    coordinates, where eastings can dwarf the room itself.
    """
    polygon = room_polygon(points)
    origin = polygon[0]
    shifted = [(x - origin[0], y - origin[1]) for x, y in polygon]
    edges = list(zip(shifted, shifted[1:] + shifted[:1]))
    crosses = [a[0] * b[1] - b[0] * a[1] for a, b in edges]
    try:
        twice_area = math.fsum(crosses)
        perimeter = math.fsum(math.dist(a, b) for a, b in edges)
    except (OverflowError, ValueError) as exc:
        raise ValueError("Room coordinates exceed the supported numeric range.") from exc
    if not math.isfinite(twice_area) or not math.isfinite(perimeter):
        raise ValueError("Room coordinates exceed the supported numeric range.")
    if abs(twice_area) <= (perimeter * 1e-6) * (perimeter * 1e-6):
        raise ValueError("The room must have a nonzero area.")
    # Divide each cross first: forming x * area could overflow for a valid
    # finite polygon even when its centroid itself is representable.
    weights = [c / twice_area / 3 for c in crosses]
    try:
        center = (origin[0] + math.fsum((a[0] + b[0]) * weight for (a, b), weight in zip(edges, weights)),
                  origin[1] + math.fsum((a[1] + b[1]) * weight for (a, b), weight in zip(edges, weights)))
    except (OverflowError, ValueError) as exc:
        raise ValueError("Room coordinates exceed the supported numeric range.") from exc
    if not all(math.isfinite(value) for value in center):
        raise ValueError("Room coordinates exceed the supported numeric range.")
    return abs(twice_area) / 2, perimeter, center


def interior_label_point(points, preferred):
    """Keep the label anchor inside a concave room when its centroid is outside."""
    polygon = list(points)
    y = preferred[1]
    intersections = []
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        if (a[1] <= y < b[1]) or (b[1] <= y < a[1]):
            intersections.append(a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]))
    intersections.sort()
    intervals = list(zip(intersections[::2], intersections[1::2]))
    for low, high in intervals:
        if low < preferred[0] < high:
            return preferred
    if intervals:
        low, high = max(intervals, key=lambda pair: pair[1] - pair[0])
        return ((low + high) / 2, y)
    return preferred
