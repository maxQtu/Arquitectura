# SPDX-License-Identifier: GPL-3.0-or-later
"""Mitered flat-roof and parapet outlines at fixed physical offsets.

The offset wavefront is only accepted before its first collision. This keeps
one simple closed contour at each distance, including L and U outlines,
without inventing a boundary after an edge disappears or an inlet closes.
All calculations are read-only and normalized around the source polygon.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from .annotations import unit_factor
from .roofs import (_area2, _at, _clean, _contains, _cross, _dot, _edges,
                    _point, _simple, _sub)


FLAT_ROOF_OFFSETS_METRES = (.20, .25)
MAX_FLAT_ROOF_VERTICES = 128
_CONTOUR = "A flat roof needs a simple polygon with at least three effective straight sides."
_LIMIT = "A flat roof supports at most 128 effective sides."
_OFFSET = "The flat roof needs room for inward offsets of 0.20 m and 0.25 m without collapsed or crossing contours."
_RANGE = "Roof geometry exceeds the supported numeric range."


@dataclass(frozen=True)
class FlatRoofGeometry:
    points: tuple
    middle: tuple
    inner: tuple
    offsets: tuple
    metres_per_unit: float
    holes: tuple = ()
    hole_peto_contours: tuple = ()

    @property
    def outer(self):
        return self.points

    @property
    def contours(self):
        return self.points, self.middle, self.inner

    @property
    def parapets(self):
        return ((self.outer,self.inner),)+tuple((outer,hole) for hole,_,outer in self.hole_peto_contours)

    @property
    def segments(self):
        returns=tuple(ring for _,middle,outer in self.hole_peto_contours for ring in (middle,outer))
        return tuple(segment for ring in self.contours+self.holes+returns for segment in _edges(ring))


def _moving_vertices(points, epsilon):
    """Each vertex moves linearly with offset until the first event."""
    normals = []
    for first, last in _edges(points):
        dx, dy = _sub(last, first)
        length = math.hypot(dx, dy)
        normals.append((-dy / length, dx / length))
    directions = []
    for index, normal in enumerate(normals):
        previous = normals[index - 1]
        denominator = _cross(previous, normal)
        if abs(denominator) <= epsilon:
            raise ValueError(_CONTOUR)
        # Both supporting lines advance inward by one unit.
        directions.append(((normal[1] - previous[1]) / denominator,
                           (previous[0] - normal[0]) / denominator))
    return tuple(normals), tuple(directions)


def _check_events(points, normals, directions, distance, epsilon):
    """Reject vertex/edge or vertex/vertex contact before the final offset.

    Testing only the final polygon misses a contour which crosses and then
    becomes simple again. A first wavefront topology change must contain a
    moving vertex touching a nonincident moving edge (or edge collapse).
    Adjacent edge collapse is checked separately by its signed length.
    """
    count = len(points)
    tolerance = epsilon * 16
    for index, point in enumerate(points):
        direction = directions[index]
        for edge_index, (first, last) in enumerate(_edges(points)):
            if index in (edge_index, (edge_index + 1) % count):
                continue
            normal = normals[edge_index]
            initial = _dot(normal, _sub(point, first))
            rate = _dot(normal, direction) - 1.
            if abs(rate) <= epsilon:
                continue
            event = -initial / rate
            if not epsilon < event <= distance + tolerance:
                continue
            vertex = _at(point, direction, event)
            a = _at(first, directions[edge_index], event)
            b = _at(last, directions[(edge_index + 1) % count], event)
            segment = _sub(b, a)
            length = math.hypot(*segment)
            if length <= tolerance:
                if math.dist(vertex, a) <= tolerance:
                    raise ValueError(_OFFSET)
                continue
            along = _dot(_sub(vertex, a), segment) / length
            if -tolerance <= along <= length + tolerance:
                raise ValueError(_OFFSET)
        # This also covers nonincident vertices which remain on one
        # supporting line throughout the motion (the rate above is zero).
        for other in range(index + 1, count):
            delta = _sub(points[other], point)
            velocity = _sub(direction, directions[other])
            component = max((0, 1), key=lambda k: abs(velocity[k]))
            if abs(velocity[component]) <= epsilon:
                continue
            event = delta[component] / velocity[component]
            if epsilon < event <= distance + tolerance:
                residual = _sub(delta, (velocity[0] * event, velocity[1] * event))
                if math.hypot(*residual) <= tolerance:
                    raise ValueError(_OFFSET)


def _offset_rings(points, offsets, *, outward=False):
    try:
        points = tuple(_point(point) for point in points)
    except TypeError as exc:
        raise ValueError(_CONTOUR) from exc
    if len(points) > 1 and points[0] == points[-1]:
        points = points[:-1]
    if len(points) < 3:
        raise ValueError(_CONTOUR)
    try:
        origin = points[0]
        scale = max(max(point[k] for point in points) - min(point[k] for point in points)
                    for k in (0, 1))
        if not math.isfinite(scale * scale) or scale <= 0:
            raise ValueError(_CONTOUR)
        epsilon = max(1e-10, max(math.ulp(value) for point in points for value in point) * 8 / scale)
        if epsilon > 1e-4:
            raise ValueError(_RANGE)
        local = tuple(tuple((point[k] - origin[k]) / scale for k in (0, 1)) for point in points)
        if any(math.dist(a, b) <= epsilon * 8 for a, b in _edges(local)):
            raise ValueError(_CONTOUR)
        if _area2(local) < 0:
            local = (local[0],) + tuple(reversed(local[1:]))
        local = _clean(local, epsilon * 2)
        if len(local) > MAX_FLAT_ROOF_VERTICES:
            raise ValueError(_LIMIT)
        _simple(local, epsilon, _CONTOUR)
        distances = tuple(value / scale for value in offsets)
        if not all(math.isfinite(value) and value > epsilon * 32 for value in distances):
            raise ValueError(_RANGE)
        normals, directions = _moving_vertices(local, epsilon)
        if outward:
            normals=tuple((-x,-y) for x,y in normals)
            directions=tuple((-x,-y) for x,y in directions)
        _check_events(local, normals, directions, distances[-1], epsilon)
        rings = [local]
        for distance in distances:
            ring = tuple(_at(point, direction, distance) for point, direction in zip(local, directions))
            if not all(math.isfinite(value) for point in ring for value in point):
                raise ValueError(_RANGE)
            for source, shifted in zip(_edges(local), _edges(ring)):
                edge, offset_edge = _sub(source[1], source[0]), _sub(shifted[1], shifted[0])
                if _dot(edge, offset_edge) <= epsilon * math.hypot(*edge) * 8:
                    raise ValueError(_OFFSET)
            _simple(ring, epsilon, _OFFSET)
            outside,inside=(ring,rings[-1]) if outward else (rings[-1],ring)
            if _area2(outside)-_area2(inside)<=epsilon*epsilon*16:
                raise ValueError(_OFFSET)
            if any(not _contains(outside, point, epsilon * 8, strict=True) for point in inside):
                raise ValueError(_OFFSET)
            rings.append(ring)

        def world(ring):
            result = tuple(tuple(math.fsum((origin[k], point[k] * scale)) for k in (0, 1))
                           for point in ring)
            if not all(math.isfinite(value) for point in result for value in point):
                raise ValueError(_RANGE)
            return result

        return tuple(world(ring) for ring in rings)
    except (ArithmeticError, OverflowError) as exc:
        raise ValueError(_RANGE) from exc


def flat_roof_geometry(points, *, metres_per_unit=1., holes=(), hole_petos=False):
    """Offset the perimeter inward and any opening parapets onto the slab."""
    from .roof_openings import validate_holes

    factor=unit_factor(None,metres_per_unit)
    offsets=tuple(value/factor for value in FLAT_ROOF_OFFSETS_METRES)
    outer,middle,inner=_offset_rings(points,offsets)
    holes=validate_holes(outer,holes)
    hole_contours=()
    try:
        if hole_petos:
            hole_contours=tuple(_offset_rings(hole,offsets,outward=True) for hole in holes)
        validate_holes(inner,(rings[-1] for rings in hole_contours) if hole_petos else holes)
    except ValueError as exc:
        raise ValueError("No hay espacio para el peto del hueco. Separa los huecos entre sí y del peto exterior.") from exc
    return FlatRoofGeometry(outer,middle,inner,offsets,factor,holes,hole_contours)


def flat_roof_from_polyline(document, entity, *, metres_per_unit=None, hole_petos=False):
    """Read a native Model outline without altering its geometry or flags."""
    from .roofs import roof_polyline_points

    points = roof_polyline_points(document, entity, require_closed=False)
    from .roof_openings import document_holes
    return flat_roof_geometry(points, metres_per_unit=unit_factor(document, metres_per_unit),holes=document_holes(document,points),hole_petos=hole_petos)
