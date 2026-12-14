# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive start -> tip -> on-arc tool for filled curved arrows."""
from __future__ import annotations

from core.i18n import tr

from .arrowarc import (AddCurvedFilledScaleArrowCommand,
                       curved_filled_arrow_entities,
                       curved_filled_arrow_outline)
from .arrowesc import SYMBOL_LAYER, filled_arrow_entities, filled_arrow_polygons
from .tools import _report
from .tools_arrowesc import ScaleArrowTool


class CurvedFilledScaleArrowTool(ScaleArrowTool):
    command_name = "ARCHSCALEARROWCURVEDFILLED"
    command_class = AddCurvedFilledScaleArrowCommand
    start_prompt = "Specify curved arrow start point:"
    done_message = "Curved filled scale arrow created."

    def start(self):
        super().start()
        self._end = None

    def on_point(self, point):
        if self._stage == "start":
            self._start = tuple(point[:2])
            self.last_point = self._start
            self._stage = "end"
            self.prompt("Specify curved arrow end (tip) point:")
            return
        if self._stage == "end":
            self._end = tuple(point[:2])
            self.last_point = self._end
            self._stage = "middle"
            self.prompt("Specify a point on the curved arrow arc:")
            return
        if self._stage != "middle":
            return
        try:
            self.ctx.execute(self.command_class(self._doc, self._start, self._end, point))
            self.ctx.echo(tr(self.done_message))
            self._stage = "done"
            self.ctx.finish()
        except ValueError as exc:
            _report(self.ctx, exc)
            # Keep stage middle so the user can select another point.

    def preview_entities(self, cursor):
        """Straight filled preview until the tip is chosen; then a curved one.

        This does not create DXF entities in the document: all preview SOLIDs
        are detached, and the final command is still performed on click three.
        """
        if self._start is None or self._stage not in ("end", "middle"):
            return []
        try:
            if self._stage == "end":
                entities = filled_arrow_entities(self._doc, self._start, cursor)
            else:
                entities = curved_filled_arrow_entities(self._doc, self._start, self._end, cursor)
        except (ValueError, ArithmeticError, OverflowError):
            return []
        for entity in entities:
            entity.dxf.layer = SYMBOL_LAYER
            entity.dxf.color = 1
        return list(entities)

    def preview_segments(self, cursor):
        """Outline fallback for renderers without SOLID ghost support."""
        if self._start is None or self._stage not in ("end", "middle"):
            return []
        try:
            if self._stage == "end":
                polygons = filled_arrow_polygons(self._doc, self._start, cursor)
                return [(pts[a], pts[b]) for pts in polygons
                        for a, b in ((0, 1), (1, 3), (3, 2), (2, 0))
                        if pts[a] != pts[b]]
            return curved_filled_arrow_outline(self._doc, self._start, self._end, cursor)
        except (ValueError, ArithmeticError, OverflowError):
            return []
