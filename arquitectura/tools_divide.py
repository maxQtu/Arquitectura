# SPDX-License-Identifier: GPL-3.0-or-later
"""Place a row of equal-division points between two existing straight lines."""
from __future__ import annotations

import math

from core.i18n import tr
from tools.base import Tool
from . import divide
from .actions import _check_modelspace
from .tools import _document, _report


_PROMPTS = {
    "first": "Select the first LINE for the division:",
    "second": "Select the second LINE for the division:",
    "position": "Pick the division position between the lines (Enter to reselect):",
}


class DivideBetweenLinesTool(Tool):
    modifies_selection = False

    def start(self):
        self.name = "ARCHDIVIDEBETWEEN"
        self._stage = "parts"
        self._parts = 2
        self._first = self._second = None
        self.last_point = None
        self.entity_picker = False
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
            divide.check_drawing_layer(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return
        self.prompt("Number of equal parts from 2 to 1000 <{value}>:", value=self._parts)

    def _finish(self):
        self._stage = "done"
        self.ctx.finish()

    def _ask(self, stage):
        self._stage = stage
        self.entity_picker = stage in ("first", "second")
        self.last_point = None
        self.prompt(_PROMPTS[stage])

    def on_cancel(self):
        self._finish()

    def ortho_applies(self):
        return False

    def on_enter(self):
        if self._stage == "parts":
            self._ask("first")
        elif self._stage == "position":
            self._first = self._second = None
            self._ask("first")
        elif self._stage in _PROMPTS:
            self._ask(self._stage)

    def on_option(self, text):
        if self._stage != "parts":
            return False
        try:
            self._parts = divide.number_of_parts(text)
            self._ask("first")
        except ValueError as exc:
            _report(self.ctx, exc)
        return True

    def on_point(self, point):
        if self._stage not in _PROMPTS:
            return
        try:
            if self._stage in ("first", "second"):
                pick = getattr(self.ctx.services, "pick_entity", None)
                entity = pick(point) if pick else None
                divide.reference_info(self._doc, entity)
                if self._stage == "first":
                    self._first = entity
                    self._ask("second")
                else:
                    divide.reference_pair(self._first, entity)
                    self._second = entity
                    self._ask("position")
                return
            command = divide.add_division(self._doc, self._first, self._second, point, self._parts)
            self.ctx.execute(command)
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr("{count} division point(s) created in {parts} equal parts.",
                         count=len(command.entities), parts=self._parts))
        self._finish()

    def preview_segments(self, cursor):
        if self._stage != "position":
            return []
        try:
            geometry = divide.division_geometry(self._first, self._second, cursor, self._parts)
            size = geometry.spacing * .10
            window = getattr(self.ctx.services, "window", None)
            view = getattr(getattr(window, "viewport", None), "view", None)
            scale = getattr(view, "scale", None)
            if isinstance(scale, (float, int)) and math.isfinite(scale) and scale > 0:
                size = min(size, 3. / scale)
            segments = [(geometry.start, geometry.end)]
            for x, y in geometry.points:
                segments.extend((((x - size, y), (x + size, y)),
                                 ((x, y - size), (x, y + size))))
            return segments
        except (ValueError, ArithmeticError):
            return []
