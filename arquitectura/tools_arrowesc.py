# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive two-click outlined and filled scale arrows."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool

from .arrowesc import (AddScaleArrowCommand, AddFilledScaleArrowCommand,
                       arrow_geometry, filled_arrow_entities,
                       filled_arrow_polygons, SYMBOL_LAYER)
from .tools import _document, _report


class ScaleArrowTool(Tool):
    command_name = "ARCHSCALEARROW"
    command_class = AddScaleArrowCommand
    start_prompt = "Specify scale arrow start point:"
    done_message = "Scale arrow created."

    def start(self):
        self.name = self.command_name
        self._stage = "start"
        self._start = None
        self.last_point = None
        self.entity_picker = False
        try:
            self._doc = _document(self.ctx)
            if getattr(self._doc, "edit_block", None) is not None or getattr(self._doc, "active_layout", None) is not None:
                raise ValueError("Scale arrows must be created in Model space.")
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt(self.start_prompt)

    def on_cancel(self):
        self.ctx.finish()

    def on_point(self, point):
        if self._stage == "start":
            self._start = tuple(point[:2])
            self.last_point = self._start
            self._stage = "end"
            self.prompt("Specify scale arrow tip point:")
            return
        if self._stage != "end":
            return
        try:
            command = self.command_class(self._doc, self._start, point)
            self.ctx.execute(command)
            self.ctx.echo(tr(self.done_message))
            self._stage = "done"
            self.ctx.finish()
        except ValueError as exc:
            _report(self.ctx, exc)

    def preview_segments(self, cursor):
        if self._stage != "end" or self._start is None:
            return []
        try:
            _start, _end, _radius, segments = arrow_geometry(self._doc, self._start, cursor)
            return list(segments)
        except (ValueError, ArithmeticError):
            return []


class FilledScaleArrowTool(ScaleArrowTool):
    """Same two clicks, but the preview and the saved entities are filled."""
    command_name = "ARCHSCALEARROWFILLED"
    command_class = AddFilledScaleArrowCommand
    start_prompt = "Specify filled scale arrow start point:"
    done_message = "Filled scale arrow created."

    def preview_entities(self, cursor):
        if self._stage != "end" or self._start is None:
            return []
        try:
            entities = filled_arrow_entities(self._doc, self._start, cursor)
        except (ValueError, ArithmeticError):
            return []
        for entity in entities:
            entity.dxf.layer = SYMBOL_LAYER
            # The layer may not exist until the click: force red preview.
            entity.dxf.color = 1
        return list(entities)

    def preview_segments(self, cursor):
        # Fallback for renderers that only support rubber-band outlines.
        if self._stage != "end" or self._start is None:
            return []
        try:
            polygons = filled_arrow_polygons(self._doc, self._start, cursor)
        except (ValueError, ArithmeticError):
            return []
        return [(pts[a], pts[b]) for pts in polygons
                for a, b in ((0, 1), (1, 3), (3, 2), (2, 0))
                if pts[a] != pts[b]]
