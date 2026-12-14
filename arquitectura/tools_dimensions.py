# SPDX-License-Identifier: GPL-3.0-or-later
"""Always-aligned architectural dimensions with isolated native previews."""
from __future__ import annotations

import math

from core.i18n import tr
from tools.base import Tool

from . import actions
from .geometry import point2
from .tools import _default_scale, _document, _report


def _object_geometry(entity, point):
    """Native endpoints/references, including legacy simple 2D POLYLINE."""
    from tools.dimension import _entity_endpoints, _object_refs, _segment_distance

    if entity is None:
        return None, {}
    if entity.dxftype() != "POLYLINE":
        ends = _entity_endpoints(entity, point, quadrant_rule=False)
        return ends, _object_refs(entity, ends) if ends is not None else {}
    if (not entity.is_2d_polyline or entity.dxf.get("flags", 0) & (2 | 4)
            or entity.dxf.get("smooth_type", 0)
            or any(vertex.dxf.get("flags", 0) & (1 | 2 | 8 | 16 | 32 | 64 | 128)
                   for vertex in entity.vertices)):
        return None, {}
    points = tuple(point2(vertex) for vertex in entity.points_in_wcs())
    if len(points) < 2:
        return None, {}
    segments = list(zip(points, points[1:]))
    if entity.is_closed:
        segments.append((points[-1], points[0]))
    index, ends = min(enumerate(segments),
                      key=lambda entry: _segment_distance(point, *entry[1]))
    from core import dimassoc

    refs = {
        1: dimassoc.Reference(dimassoc.START, [entity.dxf.handle], gsmarker=index + 1),
        2: dimassoc.Reference(dimassoc.OSNAP["END"], [entity.dxf.handle],
                              gsmarker=index + 1, param=1.),
    }
    return ends, {bit: reference for bit, reference in refs.items()
                  if (resolved := dimassoc.resolve(entity, reference)) is not None
                  and math.dist(resolved, ends[bit - 1]) <= 1e-9}


class ArchitectureDimensionTool(Tool):
    command_name = "ARCHDIMENSION"
    text_type = "normal"

    def start(self):
        self.name = self.command_name
        self._p1 = self._p2 = None
        self._refs = {}
        self._rich_preview_ok = False
        self._select_mode = False
        self.entity_picker = False
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            if "ARQ-COTAS" in self._doc.doc.layers and self._doc.doc.layers.get("ARQ-COTAS").is_locked():
                raise ValueError("Layer ARQ-COTAS is locked.")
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
        self.prompt("Specify first dimension point or press Enter to select an object:")

    def ortho_applies(self):
        return False

    def _location_prompt(self):
        self.prompt("Specify aligned dimension line position:")

    def _tie(self, bit, point):
        finder = getattr(self.ctx.services, "dimassoc_reference", None)
        reference = finder(point, self.last_snap) if finder is not None else None
        if reference is not None:
            self._refs[bit] = reference
        else:
            self._refs.pop(bit, None)

    def on_enter(self):
        if self._p1 is None and not self._select_mode:
            self._select_mode = True
            self.entity_picker = True
            self.prompt("Select a line, arc, circle or polyline segment to dimension:")
        else:
            self.ctx.finish()

    def on_point(self, point):
        try:
            point = point2(point)
            if self._select_mode and self._p1 is None:
                picker = getattr(self.ctx.services, "pick_entity", None)
                entity = picker(point) if picker is not None else None
                ends, references = _object_geometry(entity, point)
                if ends is None:
                    raise ValueError("Select a line, arc, circle or polyline segment to dimension.")
                first, second = map(point2, ends)
                if math.dist(first, second) <= 1e-12:
                    raise ValueError("The two dimension points must be different.")
                self._p1, self._p2 = first, second
                self._refs = references
                self.last_point = second
                self.entity_picker = False
                self._location_prompt()
            elif self._p1 is None:
                self._p1 = point
                self._tie(1, point)
                self.last_point = point
                self.prompt("Specify second dimension point:")
            elif self._p2 is None:
                if math.dist(self._p1, point) <= 1e-12:
                    raise ValueError("The two dimension points must be different.")
                self._p2 = point
                self._tie(2, point)
                self.last_point = point
                self._location_prompt()
            else:
                command = self._command(point)
                self.ctx.execute(command)
                from core.dim_commands import measurement_text

                value = measurement_text(command.dim, command.dim.get_measurement())
                self.ctx.echo(tr("Architectural dimension created: {value}.", value=value))
                self.ctx.finish()
        except ValueError as exc:
            _report(self.ctx, exc)

    def _command(self, location):
        from .dimensions import add_arch_dimension

        return add_arch_dimension(self._doc, self._p1, self._p2, location,
                                  mode="aligned", metres_per_unit=self._factor,
                                  associate=dict(self._refs) or None,
                                  text_type=self.text_type)

    def preview_entities(self, cursor):
        self._rich_preview_ok = False
        if self._p2 is None:
            return []
        try:
            from .dimensions import preview_arch_dimension

            entities = preview_arch_dimension(self._command(point2(cursor)), self._doc)
            self._rich_preview_ok = bool(entities)
            return entities
        except (ValueError, ArithmeticError, TypeError, AttributeError):
            return []

    def preview_segments(self, cursor):
        if self._p1 is None:
            return []
        try:
            cursor = point2(cursor)
            if self._p2 is None:
                return [(self._p1, cursor)]
            if self._rich_preview_ok:
                return []
            from .dimensions import dimension_geometry, dimension_style_overrides

            geometry = dimension_geometry(self._p1, self._p2, cursor, mode="aligned")
            style = dimension_style_overrides(self._doc, self._factor,
                                              text_type=self.text_type)
            radians = math.radians(geometry.angle)
            axis = (math.cos(radians), math.sin(radians))
            normal = (-axis[1], axis[0])

            def offset(point, along=0, across=0):
                return (point[0] + along*axis[0] + across*normal[0],
                        point[1] + along*axis[1] + across*normal[1])

            # Read-only fallback if the isolated native preview is unavailable.
            start, end = geometry.start, geometry.end
            if sum((end[i] - start[i])*axis[i] for i in (0, 1)) < 0:
                start, end = end, start
            segments = [(offset(start, -style["dimdle"]),
                         offset(end, style["dimdle"]))]
            for point in (geometry.start, geometry.end):
                segments.append((offset(point, across=-style["dimfxl"]),
                                 offset(point, across=style["dimexe"])))
                tick = style["dimtsz"]
                segments.append((offset(point, -tick, -tick), offset(point, tick, tick)))
            return segments
        except (ValueError, ArithmeticError):
            return []


class ArchitectureTitleDimensionTool(ArchitectureDimensionTool):
    """The same aligned workflow with a fixed 5 mm paper text height."""

    command_name = "ARCHDIMENSIONTITLE"
    text_type = "title"
