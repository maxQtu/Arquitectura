# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive selection tool for converting LINE chains to a closed polyline."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool
from .actions import _check_modelspace
from .linepolygon import lines_to_polygon
from .tools import _document, _report


class LinesToPolygonTool(Tool):
    wants_selection = True
    modifies_selection = True

    def start(self):
        self.name = "ARCHLINESTOPOLYGON"
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()

    def selection_prompt(self):
        return tr("Select connected LINE entities forming one closed polygon (Enter when done):")

    def on_selection(self, entities):
        try:
            lines = [entity for entity in entities if entity.dxftype() == "LINE"]
            if len(lines) != len(entities):
                raise ValueError("Select only LINE entities that form one closed polygon.")
            command = lines_to_polygon(self._doc, lines)
            self.ctx.execute(command)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.ctx.echo(tr("Selected lines converted into one closed polyline."))
        self.ctx.finish()
