# SPDX-License-Identifier: GPL-3.0-or-later
"""Two-point leader followed by the same multiline entry as ARCHTEXT."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool

from . import actions, textactions
from .textcallout import AddTextCalloutCommand, _point
from .tools import _default_scale, _document, _report
from .text_input import ask_arch_text


class TextCalloutTool(Tool):
    command_name = "ARCHTEXTCALLOUT"

    def start(self):
        self.name = self.command_name
        self._stage = "start"
        self._first = None
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            actions._check_layers(self._doc, ("label",))
            self._factor = _default_scale(self.ctx, self._doc)
            if self._factor is None:
                self.ctx.finish()
                return
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt("Indica el punto de origen de la llamada:")

    def on_point(self, point):
        try:
            p = _point(point)
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        if self._stage == "start":
            self._first = p
            self.last_point = p
            self._stage = "end"
            self.prompt("Indica la esquina inferior izquierda del texto:")
            return
        if self._stage != "end":
            return
        if p == self._first:
            _report(self.ctx, ValueError("Indica un segundo punto diferente."))
            return
        content = ask_arch_text(self.ctx, tr("Texto con llamada (2,25 mm, admite varias líneas):"), "")
        if content is None:
            self.ctx.finish()
            return
        try:
            text = textactions.validate_text(content)
            self.ctx.execute(AddTextCalloutCommand(self._doc, self._first, p, text,
                                                   metres_per_unit=self._factor))
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr("Texto con llamada creado. Doble clic en el texto para editarlo."))
        self.ctx.finish()

    def preview_segments(self, cursor):
        if self._stage != "end" or self._first is None:
            return []
        try:
            return [(self._first, _point(cursor))]
        except ValueError:
            return []

    def on_enter(self):
        self.ctx.finish()

    def on_cancel(self):
        self.ctx.finish()
