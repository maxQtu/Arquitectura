# SPDX-License-Identifier: GPL-3.0-or-later
"""Visible outlines of a small orthogonal wall plan, without CAD dependencies.

``clean_outlines`` receives axes and openings in world drawing units. It
returns only the visible wall boundaries, assigned to their original walls.
The caller retains each wall's logical axis, dimensions and opening symbols.

All geometric calculations are shifted near the drawing before clipping, so
UTM coordinates do not consume the precision needed for thin wall details.
The calculation is a snapshot: it has no persistent neighbour references.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from .geometry import point2, positive, validate_openings


MAX_WALLS = 200
MAX_SOLIDS = 1024
MAX_SEGMENTS_PER_WALL = 256
_ANGLE_EPS = 1e-8


def _add(a, b):
    return a[0] + b[0], a[1] + b[1]


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def _mul(a, value):
    return a[0] * value, a[1] * value


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


@dataclass
class _Wall:
    key: str
    start: tuple
    u: tuple
    n: tuple
    length: float
    half: float
    gaps: list
    low: float = 0.0
    high: float = 0.0

    def point(self, x, y):
        return _add(self.start, _add(_mul(self.u, x), _mul(self.n, y)))

    def local(self, point):
        delta = _sub(point, self.start)
        return _dot(delta, self.u), _dot(delta, self.n)


@dataclass
class _Rect:
    wall: _Wall
    low: float
    high: float
    order: int = 0

    def __post_init__(self):
        self.half_x = (self.high - self.low) / 2
        self.center = self.wall.point(self.low + self.half_x, 0)
        half = self.wall.half
        self.corners = [self.wall.point(self.low, -half),
                        self.wall.point(self.high, -half),
                        self.wall.point(self.high, half),
                        self.wall.point(self.low, half)]
        self.bbox = (min(p[0] for p in self.corners), min(p[1] for p in self.corners),
                     max(p[0] for p in self.corners), max(p[1] for p in self.corners))


def _boxes_touch(a, b, tolerance):
    return not (a[2] < b[0] - tolerance or b[2] < a[0] - tolerance
                or a[3] < b[1] - tolerance or b[3] < a[1] - tolerance)


def _rects_overlap(a, b, tolerance, *, positive_area=False):
    if not _boxes_touch(a.bbox, b.bbox, tolerance):
        return False
    delta = _sub(b.center, a.center)
    for axis in (a.wall.u, a.wall.n, b.wall.u, b.wall.n):
        reach = (a.half_x * abs(_dot(axis, a.wall.u))
                 + a.wall.half * abs(_dot(axis, a.wall.n))
                 + b.half_x * abs(_dot(axis, b.wall.u))
                 + b.wall.half * abs(_dot(axis, b.wall.n)))
        distance = abs(_dot(delta, axis))
        if positive_area:
            if distance >= reach - tolerance:
                return False
        elif distance > reach + tolerance:
            return False
    return True


def _prepare(entries):
    entries = list(entries)
    if len(entries) > MAX_WALLS:
        raise ValueError("Wall cleanup supports at most 200 walls at once.")
    if not entries:
        return [], (0.0, 0.0), 0.0
    try:
        origin = point2(entries[0]["start"])
        walls, keys = [], set()
        coordinate_size = max(abs(origin[0]), abs(origin[1]))
        extent = 0.0
        for entry in entries:
            key = entry["key"]
            if not isinstance(key, str) or not key or key in keys:
                raise ValueError("Wall cleanup needs distinct nonempty wall identifiers.")
            keys.add(key)
            raw_start, raw_end = point2(entry["start"]), point2(entry["end"])
            coordinate_size = max(coordinate_size, *(abs(c) for p in (raw_start, raw_end) for c in p))
            start, end = _sub(raw_start, origin), _sub(raw_end, origin)
            length = positive(math.dist(start, end), "Wall length")
            thickness = positive(entry["thickness"], "Wall thickness")
            u = _mul(_sub(end, start), 1 / length)
            openings = [dict(opening) for opening in entry.get("openings", [])]
            for opening in openings:
                opening.setdefault("kind", "window")
            gaps = validate_openings(length, openings)
            walls.append(_Wall(key, start, u, (-u[1], u[0]), length,
                               thickness / 2, gaps, high=length))
            extent = max(extent, length, thickness, *(abs(c) for p in (start, end) for c in p))
    except (KeyError, TypeError, OverflowError) as exc:
        raise ValueError("Wall cleanup received invalid wall data.") from exc
    if not math.isfinite(extent * extent):
        raise ValueError("Wall coordinates exceed the cleanup numeric range.")
    tolerance = max(extent * 1e-10, coordinate_size * 2e-15, 1e-14)
    if any(min(w.length, w.half) <= tolerance * 100 for w in walls):
        raise ValueError("Wall coordinates do not have enough precision for cleanup.")
    if sum(len(w.gaps) + 1 for w in walls) > MAX_SOLIDS:
        raise ValueError("Wall cleanup supports at most 1024 solid wall portions.")
    # Stable ownership of coincident visible edges when the caller's selection
    # order changes. A duplicate boundary belongs to one original wall only.
    return sorted(walls, key=lambda wall: wall.key), origin, tolerance


def _extend_endpoint(wall, crossing, other_half, tolerance):
    if crossing <= other_half + tolerance:
        wall.low = min(wall.low, crossing - other_half)
    if crossing >= wall.length - other_half - tolerance:
        wall.high = max(wall.high, crossing + other_half)


def _extend_orthogonal_ends(walls, tolerance):
    base = [_Rect(w, 0, w.length) for w in walls]
    for i, a in enumerate(base):
        for b in base[i + 1:]:
            if not _rects_overlap(a, b, tolerance):
                continue
            dot = _dot(a.wall.u, b.wall.u)
            cross = _cross(a.wall.u, b.wall.u)
            if abs(cross) <= _ANGLE_EPS:
                continue
            if abs(dot) > _ANGLE_EPS:
                raise ValueError("Wall cleanup only supports parallel or perpendicular contacts.")
            between = _sub(b.wall.start, a.wall.start)
            ta = _cross(between, b.wall.u) / cross
            tb = _cross(between, a.wall.u) / cross
            # A touching butt end reaches the far face of the intersecting
            # wall. At an L this fills the exterior corner; at a T it stays
            # inside the through wall and only removes the internal seam.
            if (-b.wall.half - tolerance <= ta <= a.wall.length + b.wall.half + tolerance
                    and -a.wall.half - tolerance <= tb <= b.wall.length + a.wall.half + tolerance):
                _extend_endpoint(a.wall, ta, b.wall.half, tolerance)
                _extend_endpoint(b.wall, tb, a.wall.half, tolerance)
    # The small corner fill can itself meet another wall. Do not silently
    # make an unsupported oblique join in that newly occupied area.
    expanded = [_Rect(w, w.low, w.high) for w in walls]
    for i, a in enumerate(expanded):
        for b in expanded[i + 1:]:
            if (abs(_cross(a.wall.u, b.wall.u)) > _ANGLE_EPS
                    and abs(_dot(a.wall.u, b.wall.u)) > _ANGLE_EPS
                    and _rects_overlap(a, b, tolerance)):
                raise ValueError("Wall cleanup only supports parallel or perpendicular contacts.")


def _solid_rectangles(walls):
    result = []
    for wall in walls:
        cursor = wall.low
        for low, high in wall.gaps:
            result.append(_Rect(wall, cursor, low, len(result)))
            cursor = high
        result.append(_Rect(wall, cursor, wall.high, len(result)))
    return result


def _reject_blocked_openings(walls, solids, tolerance):
    for wall in walls:
        for low, high in wall.gaps:
            opening = _Rect(wall, low, high)
            if any(other.wall is not wall
                   and _rects_overlap(opening, other, tolerance, positive_area=True)
                   for other in solids):
                raise ValueError("A wall intersects an opening in another wall; move the opening or the wall.")


def _clip_interval(rect, a, b, tolerance):
    """Closed segment/rectangle intersection as two parameters in [0, 1]."""
    x, y = rect.wall.local(a)
    dx, dy = _dot(_sub(b, a), rect.wall.u), _dot(_sub(b, a), rect.wall.n)
    enter, leave = 0.0, 1.0
    for position, direction, low, high in ((x, dx, rect.low, rect.high),
                                           (y, dy, -rect.wall.half, rect.wall.half)):
        if abs(direction) <= tolerance:
            if position < low - tolerance or position > high + tolerance:
                return None
        else:
            first, last = (low - position) / direction, (high - position) / direction
            if first > last:
                first, last = last, first
            enter, leave = max(enter, first), min(leave, last)
            if leave < enter:
                return None
    return max(0.0, enter), min(1.0, leave)


def _is_hidden(point, normal, source, other, tolerance):
    x, y = other.wall.local(point)
    half = other.wall.half
    if x < other.low - tolerance or x > other.high + tolerance or abs(y) > half + tolerance:
        return False
    if other.low + tolerance < x < other.high - tolerance and abs(y) < half - tolerance:
        return True
    # Coincident boundaries with opposite interiors are internal seams.
    # With the same interior, keep only the earliest source rectangle.
    boundaries = (
        (abs(x - other.low), other.wall.u),
        (abs(x - other.high), _mul(other.wall.u, -1)),
        (abs(y + half), other.wall.n),
        (abs(y - half), _mul(other.wall.n, -1)),
    )
    for distance, other_normal in boundaries:
        if distance <= tolerance:
            alignment = _dot(normal, other_normal)
            if alignment < -1 + _ANGLE_EPS:
                return True
            if alignment > 1 - _ANGLE_EPS and other.order < source.order:
                return True
    return False


def _visible_segments(source, candidates, tolerance):
    segments = []
    corners = source.corners
    for a, b in zip(corners, corners[1:] + corners[:1]):
        delta = _sub(b, a)
        length = math.hypot(*delta)
        parameter_tolerance = tolerance / length
        normal = (-delta[1] / length, delta[0] / length)
        cuts, crossing = [0.0, 1.0], []
        for other in candidates:
            interval = _clip_interval(other, a, b, tolerance)
            if interval is not None:
                cuts.extend(interval)
                crossing.append(other)
        cuts.sort()
        distinct = []
        for value in cuts:
            if not distinct or value - distinct[-1] > parameter_tolerance:
                distinct.append(value)
        if distinct[-1] < 1 - parameter_tolerance:
            distinct.append(1.0)
        else:
            distinct[-1] = 1.0
        for low, high in zip(distinct, distinct[1:]):
            if high - low <= parameter_tolerance:
                continue
            middle = _add(a, _mul(delta, (low + high) / 2))
            if not any(_is_hidden(middle, normal, source, other, tolerance) for other in crossing):
                segments.append((_add(a, _mul(delta, low)), _add(a, _mul(delta, high))))
    return segments


def _merge_segments(wall, segments, tolerance):
    """Merge collinear fragments belonging to the same original wall."""
    horizontal, vertical = [], []
    for a, b in segments:
        p, q = wall.local(a), wall.local(b)
        if abs(p[1] - q[1]) <= tolerance:
            horizontal.append(((p[1] + q[1]) / 2, min(p[0], q[0]), max(p[0], q[0])))
        else:
            vertical.append(((p[0] + q[0]) / 2, min(p[1], q[1]), max(p[1], q[1])))
    merged = []
    for is_horizontal, rows in ((True, horizontal), (False, vertical)):
        rows.sort()
        groups = []
        for constant, low, high in rows:
            if groups and abs(constant - groups[-1][0]) <= tolerance:
                groups[-1][1].append((low, high))
            else:
                groups.append((constant, [(low, high)]))
        for constant, intervals in groups:
            runs = []
            for low, high in sorted(intervals):
                if runs and low <= runs[-1][1] + tolerance:
                    runs[-1][1] = max(runs[-1][1], high)
                else:
                    runs.append([low, high])
            for low, high in runs:
                if is_horizontal:
                    merged.append((wall.point(low, constant), wall.point(high, constant)))
                else:
                    merged.append((wall.point(constant, low), wall.point(constant, high)))
    return merged


def clean_outlines(walls):
    """Return visible wall boundary segments in world drawing coordinates.

    Each input dictionary contains ``key`` (a distinct string), ``start``,
    ``end``, ``thickness`` and optional ``openings``. Opening ``center`` and
    ``width`` use world drawing units along the wall's start-to-end axis.
    Symbols, room boundaries and other CAD entities are outside this function.

    Contacts must be parallel or perpendicular. Isolated walls may have any
    direction. An unsupported contact or a solid wall crossing another wall's
    opening raises ``ValueError``; no partial result is returned.
    """
    prepared, origin, tolerance = _prepare(walls)
    if not prepared:
        return {}
    _extend_orthogonal_ends(prepared, tolerance)
    solids = _solid_rectangles(prepared)
    _reject_blocked_openings(prepared, solids, tolerance)
    visible = {wall.key: [] for wall in prepared}
    for source in solids:
        candidates = [other for other in solids if other is not source
                      and _boxes_touch(source.bbox, other.bbox, tolerance)]
        visible[source.wall.key].extend(_visible_segments(source, candidates, tolerance))
    result = {}
    for wall in prepared:
        segments = _merge_segments(wall, visible[wall.key], tolerance)
        if len(segments) > MAX_SEGMENTS_PER_WALL:
            raise ValueError("A cleaned wall supports at most 256 boundary segments.")
        result[wall.key] = [(_add(a, origin), _add(b, origin)) for a, b in segments]
    return result
