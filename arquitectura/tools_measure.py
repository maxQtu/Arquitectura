# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only distance measurement between two drawing points."""
from __future__ import annotations

import math

from core.i18n import tr
from core.units import Units
from tools.base import Tool

from .geometry import point2
from .measurement_dialog import show_measurement_result
from .tools import _document, _report


class MeasureBetweenPointsTool(Tool):
    """Show the same length result as ARCHLENGTH, without selecting entities."""

    command = "ARCHMEASURE"
    wants_selection = False
    modifies_selection = False
    entity_picker = False

    def start(self):
        self.name = self.command
        self._first = None
        try:
            self._document = _document(self.ctx)
            self._drawing = self._document.doc
            self._units = Units.from_doc(self._drawing)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt("Indica el primer punto de la medida:")

    def ortho_applies(self):
        return self._first is not None

    def on_point(self, point):
        try:
            if _document(self.ctx) is not self._document or self._document.doc is not self._drawing:
                raise ValueError("Continúa la medida en el dibujo original.")
            point = point2(point)
            if self._first is None:
                self._first = point
                self.prompt("Indica el segundo punto de la medida:")
                return
            distance = math.hypot(point[0] - self._first[0], point[1] - self._first[1])
            if not math.isfinite(distance):
                raise ValueError("La medida supera el rango numérico permitido.")
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self._first = None
        formatted = self._units.length(distance)
        self.ctx.echo(tr("Length: {length}", length=formatted))
        show_measurement_result(self.ctx, f"Longitud = {formatted}")
        self.prompt("Indica el primer punto para otra medida (Enter/Esc para terminar):")

    def preview_segments(self, cursor):
        if self._first is None:
            return []
        try:
            return [(self._first, point2(cursor))]
        except ValueError:
            return []

    def on_enter(self):
        self.ctx.finish()

    def on_cancel(self):
        self.ctx.finish()
