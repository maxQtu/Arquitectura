# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only length query for LINE and 2D polyline entities."""
from __future__ import annotations

import math

from core.i18n import tr
from core.units import Units
from ezdxf.math import bulge_to_arc
from tools.base import Tool

from .tools import _document, _report
from .measurement_dialog import show_measurement_result


class LengthTool(Tool):
    """Report and temporarily highlight the length of one line/polyline."""

    command = "ARCHLENGTH"
    wants_selection = False
    modifies_selection = False
    entity_picker = True

    def start(self):
        self.name = self.command
        self._highlight = []
        try:
            self._doc = _document(self.ctx)
            self._drawing = self._doc.doc
            self._units = Units.from_doc(self._drawing)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt("Select a line or polyline to measure:")

    def ortho_applies(self):
        return False

    @staticmethod
    def _segments_from_vertices(vertices, closed):
        result = []
        count = len(vertices)
        if count < 2:
            return result
        last = count if closed else count - 1
        for index in range(last):
            x1, y1, bulge = vertices[index]
            x2, y2, _ = vertices[(index + 1) % count]
            a = (float(x1), float(y1))
            b = (float(x2), float(y2))
            bulge = float(bulge or 0.0)
            if abs(bulge) <= 1e-12:
                result.append((a, b, 0.0, None))
                continue
            center, start_angle, end_angle, radius = bulge_to_arc(a, b, bulge)
            sweep = end_angle - start_angle
            if sweep <= 0:
                sweep += math.tau
            result.append((a, b, bulge, (center, start_angle, sweep, radius)))
        return result

    @classmethod
    def _entity_segments(cls, entity):
        kind = entity.dxftype()
        if kind == "LINE":
            a = (float(entity.dxf.start.x), float(entity.dxf.start.y))
            b = (float(entity.dxf.end.x), float(entity.dxf.end.y))
            return [(a, b, 0.0, None)]
        if kind == "LWPOLYLINE":
            vertices = [(float(x), float(y), float(bulge or 0.0))
                        for x, y, bulge in entity.get_points("xyb")]
            return cls._segments_from_vertices(vertices, bool(entity.closed))
        if kind == "POLYLINE":
            if not getattr(entity, "is_2d_polyline", True):
                raise ValueError("Only 2D polylines can be measured with this tool.")
            vertices = []
            for vertex in entity.vertices:
                location = vertex.dxf.location
                vertices.append((float(location.x), float(location.y),
                                 float(vertex.dxf.get("bulge", 0.0) or 0.0)))
            return cls._segments_from_vertices(vertices, bool(entity.is_closed))
        raise ValueError("Select a LINE or 2D polyline.")

    @staticmethod
    def _length_and_highlight(segments):
        total = 0.0
        highlight = []
        for a, b, bulge, arc in segments:
            if arc is None:
                value = math.hypot(b[0] - a[0], b[1] - a[1])
                total += value
                highlight.append((a, b))
                continue
            center, start_angle, sweep, radius = arc
            total += abs(radius * sweep)
            steps = max(8, min(96, int(math.ceil(sweep / math.radians(7.5)))))
            samples = [
                (center.x + radius * math.cos(start_angle + sweep * i / steps),
                 center.y + radius * math.sin(start_angle + sweep * i / steps))
                for i in range(steps + 1)
            ]
            if bulge < 0:
                samples.reverse()
            highlight.extend(zip(samples, samples[1:]))
        if not math.isfinite(total):
            raise ValueError("Length measurement exceeds the supported numeric range.")
        return total, list(highlight)

    def on_point(self, point):
        picker = getattr(self.ctx.services, "pick_entity", None)
        entity = picker(point) if picker is not None else None
        if entity is None:
            _report(self.ctx, ValueError("Select a line or polyline to measure."))
            self.prompt("Select a line or polyline to measure:")
            return
        try:
            segments = self._entity_segments(entity)
            if not segments:
                raise ValueError("The selected polyline has no measurable length.")
            length, highlight = self._length_and_highlight(segments)
        except (ValueError, TypeError, AttributeError) as exc:
            _report(self.ctx, exc)
            self.prompt("Select a line or polyline to measure:")
            return

        self._highlight = highlight
        formatted_length = self._units.length(length)
        self.ctx.echo(tr("Length: {length}", length=formatted_length))
        show_measurement_result(self.ctx, f"Longitud = {formatted_length}")
        self.prompt("Select another line or polyline, or press Enter/Esc to finish:")

    def overlay(self, cursor):
        return {"chosen": self._highlight} if self._highlight else {}

    def on_enter(self):
        self.ctx.finish()

    def on_cancel(self):
        self.ctx.finish()
