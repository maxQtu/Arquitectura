# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive: select a horizontal zero datum, then click successive levels."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool

from . import actions
from .geometry import point2
from .levelmarkers import AddLevelMarkerCommand, horizontal_datum, symbol_geometry
from .tools import _default_scale, _document, _report


class LevelMarkerTool(Tool):
    command_name = "ARCHLEVEL"
    entity_picker = True
    wants_selection = False

    def start(self):
        self.name = self.command_name
        self._stage = "reference"
        self._datum_y = None
        self.last_point = None
        self.entity_picker = True
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            self._drawing = self._doc.doc
            self._factor = _default_scale(self.ctx, self._doc)
            if self._factor is None:
                self.ctx.finish()
                return
            AddLevelMarkerCommand._check_layer(self._doc)
            host = getattr(self.ctx.services,"window",None)
            if host is not None:
                from .roomwatch import ensure_room_watch
                ensure_room_watch(host)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt("Selecciona la linea horizontal que representa la cota ±0.00:")

    def ortho_applies(self):
        return False

    def _check_document(self):
        if self._doc is not _document(self.ctx) or self._doc.doc is not self._drawing:
            raise ValueError("Continua en el dibujo de origen.")
        actions._check_modelspace(self._doc)

    def on_point(self, point):
        try:
            self._check_document()
            if self._stage == "reference":
                picker = getattr(self.ctx.services, "pick_entity", None)
                entity = picker(point) if callable(picker) else None
                self._datum_y = horizontal_datum(self._doc, entity)
                self._stage = "levels"
                self.entity_picker = False
                self.last_point = None
                self.prompt("Indica niveles sucesivos [Referencia]. Intro/Esc para terminar:")
                return
            if self._stage != "levels":
                return
            position = point2(point)
            command = AddLevelMarkerCommand(self._doc, position, self._datum_y, self._factor)
            self.ctx.execute(command)
            self.ctx.echo(tr("Cota de nivel insertada: {value} m.", value=command.label))
            self.prompt("Indica el siguiente nivel [Referencia]. Intro/Esc para terminar:")
        except ValueError as exc:
            _report(self.ctx, exc)

    def on_option(self, text):
        if self._stage == "levels" and self.option(text) == "R":
            self._stage = "reference"
            self.entity_picker = True
            self.prompt("Selecciona la nueva linea horizontal ±0.00:")
            return True
        return False

    def preview_segments(self, cursor):
        if self._stage != "levels":
            return []
        try:
            self._check_document()
            x, y = point2(cursor)
            rule, sides, _text, _height = symbol_geometry(self._doc, self._factor)
            segments = [rule, *sides]
            return [((x + a[0], y + a[1]), (x + b[0], y + b[1]))
                    for a, b in segments]
        except ValueError:
            return []

    def on_enter(self):
        self.ctx.finish()

    def on_cancel(self):
        self.ctx.finish()
