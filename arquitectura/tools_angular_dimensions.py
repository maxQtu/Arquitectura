# SPDX-License-Identifier: GPL-3.0-or-later
"""Architectural angular dimensions from two straight edges or three points."""
from __future__ import annotations

import math

from core import actions as cad_actions, dimassoc
from core.i18n import tr
from tools.base import Tool

from . import actions, dimensions
from .tools import _default_scale, _document, _report


def _straight_segment(entity, point):
    """The picked straight segment, retaining its native association index."""
    message = "Select a line or straight polyline segment for the angular dimension."
    if entity is None or not entity.is_alive:
        raise ValueError(message)
    kind = entity.dxftype()
    if kind == "LINE":
        points = (dimensions._point(entity.dxf.start), dimensions._point(entity.dxf.end))
        index, bulge = 0, 0.
    elif kind in ("LWPOLYLINE", "POLYLINE"):
        if kind == "LWPOLYLINE":
            vertices = tuple(dimensions._point(p) for p in entity.vertices_in_wcs())
            bulges = tuple(row[2] for row in entity.get_points("xyb"))
            closed = entity.closed
        else:
            if (not entity.is_2d_polyline or entity.dxf.get("flags", 0) & (2 | 4)
                    or entity.dxf.get("smooth_type", 0)
                    or any(vertex.dxf.get("flags", 0) & (1 | 2 | 8 | 16 | 32 | 64 | 128)
                           for vertex in entity.vertices)):
                raise ValueError(message)
            vertices = tuple(dimensions._point(p) for p in entity.points_in_wcs())
            bulges = tuple(vertex.dxf.get("bulge", 0.) for vertex in entity.vertices)
            closed = entity.is_closed
        if len(vertices) < 2:
            raise ValueError(message)
        segments = list(zip(vertices, vertices[1:]))
        if closed:
            segments.append((vertices[-1], vertices[0]))
        if not all(math.isfinite(value) for value in bulges):
            raise ValueError(message)
        # Distance to the real arc matters even though only straight spans
        # are accepted. A chord-based picker could select a neighbouring
        # straight span while the mouse was actually on a bulged segment.
        from core.modify import _polyline_position

        sign = -1. if entity.dxf.get("extrusion", (0, 0, 1))[2] < 0 else 1.
        spans = [(start, end, bulges[index] * sign)
                 for index, (start, end) in enumerate(segments)]
        _, index, _, _ = _polyline_position(spans, point)
        points = segments[index]
        bulge = bulges[index]
        index += 1
    else:
        raise ValueError(message)
    if abs(bulge) > 1e-12 or math.dist(*points) <= 1e-12:
        raise ValueError(message)
    return entity, index, points


def _line_references(document, segments, geometry):
    """Tie the selected rays and their intersection to native source geometry."""
    refs = {}
    for bit, point in ((1, geometry.p1), (2, geometry.p2)):
        for entity, index, (start, end) in segments:
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = math.hypot(dx, dy)
            px, py = point[0] - start[0], point[1] - start[1]
            error = abs(px * (dy / length) - py * (dx / length))
            tolerance = max(length, math.hypot(px, py), geometry.radius, 1.) * 1e-9
            if error > tolerance:
                continue
            parameter = math.fsum((px * (dx / length), py * (dy / length))) / length
            ref = dimassoc.Reference(dimassoc.OSNAP["NEA"], [entity.dxf.handle],
                                     gsmarker=index, param=parameter)
            resolved = dimassoc.where(document.doc, ref, point)
            if resolved is not None and math.dist(resolved, point) <= tolerance:
                refs[bit] = ref
                break
    ref = dimassoc.intersection_reference(segments[0][0], segments[1][0])
    resolved = dimassoc.where(document.doc, ref, geometry.vertex)
    if resolved is not None and math.dist(resolved, geometry.vertex) <= max(geometry.radius, 1.) * 1e-9:
        refs[4] = ref
    return refs


class ArchitectureAngularDimensionTool(Tool):
    """Two entity picks, or Enter for vertex and side points, then arc placement."""

    command_name = "ARCHANGLEDIMENSION"
    first_prompt = "Select first line or straight polyline segment, or press Enter to specify the angle vertex:"
    arc_prompt = "Specify angular dimension arc position:"
    created_message = "Architectural angular dimension created: {value}."

    def start(self):
        self.name = self.command_name
        self._stage = "first_line"
        self._vertex = self._p1 = self._p2 = None
        self._segments = []
        self._refs = {}
        self.entity_picker = True
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            dimensions._check_layer(self._doc)
            self._factor = _default_scale(self.ctx, self._doc)
            if self._factor is None:
                self.ctx.finish()
                return
            from .roomwatch import ensure_room_watch

            ensure_room_watch(getattr(self.ctx.services, "window", None), refresh=False)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt(self.first_prompt)

    def ortho_applies(self):
        return False

    def on_enter(self):
        if self._stage == "first_line":
            self._stage = "vertex"
            self.entity_picker = False
            self.prompt("Specify angle vertex:")
        else:
            self.ctx.finish()

    def _tie(self, bit, point):
        finder = getattr(self.ctx.services, "dimassoc_reference", None)
        ref = finder(point, self.last_snap) if finder is not None else None
        if ref is not None:
            self._refs[bit] = ref
        else:
            self._refs.pop(bit, None)

    def _locate(self):
        self._stage = "location"
        self.entity_picker = False
        self.last_point = self._vertex
        self.prompt(self.arc_prompt)

    def on_point(self, point):
        try:
            point = dimensions._point(point)
            if self._stage in ("first_line", "second_line"):
                picker = getattr(self.ctx.services, "pick_entity", None)
                entity = picker(point) if picker is not None else None
                segment = _straight_segment(entity, point)
                if self._stage == "first_line":
                    self._segments = [segment]
                    self._stage = "second_line"
                    self.prompt("Select second line or straight polyline segment:")
                else:
                    intersection = cad_actions.line_intersection(self._segments[0][2], segment[2])
                    if intersection is None:
                        raise ValueError("The selected lines are parallel or coincident.")
                    self._vertex = dimensions._point(intersection)
                    self._segments.append(segment)
                    self._locate()
            elif self._stage == "vertex":
                self._vertex = point
                self._tie(4, point)
                self.last_point = point
                self._stage = "first_side"
                self.prompt("Specify first angle endpoint:")
            elif self._stage == "first_side":
                if math.dist(point, self._vertex) <= 1e-12:
                    raise ValueError("The angle side must differ from its vertex.")
                self._p1 = point
                self._tie(1, point)
                self.last_point = self._vertex
                self._stage = "second_side"
                self.prompt("Specify second angle endpoint:")
            elif self._stage == "second_side":
                dimensions.angular_dimension_geometry(self._vertex, self._p1, point,
                                                      self._p1, region_free=False)
                self._p2 = point
                self._tie(2, point)
                self._locate()
            elif self._stage == "location":
                command = self._command(point)
                self.ctx.execute(command)
                self.ctx.echo(tr(self.created_message, value=self._measurement_text(command.dim)))
                self.ctx.finish()
        except ValueError as exc:
            _report(self.ctx, exc)

    def _geometry(self, location):
        if self._segments:
            result = cad_actions.angular_from_lines(self._segments[0][2], self._segments[1][2], location)
            if result is None:
                raise ValueError("The selected lines are parallel or coincident.")
            return dimensions.angular_dimension_geometry(*result, location, region_free=False)
        return dimensions.angular_dimension_geometry(self._vertex, self._p1, self._p2, location)

    def _command(self, location):
        if self._segments:
            geometry = self._geometry(location)
            references = _line_references(self._doc, self._segments, geometry)
            return self._build_dimension(
                self._doc, geometry.vertex, geometry.p1, geometry.p2, location,
                region_free=False, metres_per_unit=self._factor, associate=references or None)
        return self._build_dimension(
            self._doc, self._vertex, self._p1, self._p2, location,
            metres_per_unit=self._factor, associate=dict(self._refs) or None)

    def _build_dimension(self, *args, **kwargs):
        return dimensions.add_arch_angular_dimension(*args, **kwargs)

    def _measurement_text(self, dimension):
        from core.dim_commands import measurement_text

        return measurement_text(dimension, dimension.get_measurement()) + "°"

    def preview_entities(self, cursor):
        self._rich_preview_ok = False
        if self._stage != "location":
            return []
        try:
            entities = dimensions.preview_arch_dimension(self._command(cursor), self._doc)
            self._rich_preview_ok = bool(entities)
            return entities
        except (ValueError, ArithmeticError, TypeError, AttributeError):
            return []

    def preview_segments(self, cursor):
        try:
            cursor = dimensions._point(cursor)
            if self._stage == "location":
                if getattr(self, "_rich_preview_ok", False):
                    return []
                return dimensions.angular_preview_segments(self._geometry(cursor))
            if self._stage == "first_side":
                return [(self._vertex, cursor)]
            if self._stage == "second_side":
                return [(self._vertex, self._p1), (self._vertex, cursor)]
            if self._stage == "second_line":
                return [self._segments[0][2]]
        except (ValueError, ArithmeticError):
            pass
        return []
