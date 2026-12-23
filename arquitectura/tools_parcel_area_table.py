# SPDX-License-Identifier: GPL-3.0-or-later
"""Guía paso a paso del cuadro de superficies en parcela.

Reutiliza el flujo de selección de los cuadros de superficies: un paso por
apartado, Intro para terminar u omitir, y al final el punto de inserción.
Los apartados viven en ``parcel_area_table.STEPS`` para redefinirlos sin
tocar esta herramienta cuando Alfonso cierre el formato.
"""
from __future__ import annotations

from . import parcel_area_table
from .textos import _t
from .tools import _report
from .tools_quantities import _QuantityTool


class ParcelAreaTableTool(_QuantityTool):
    automatic_units = True
    command_name = "ARCHPARCELAREATABLE"
    insert_prompt = "Indica el punto superior izquierdo del cuadro de superficies en parcela:"
    success_message = "Cuadro de superficies en parcela creado (provisional)."

    def start(self):
        self._step_index = 0
        self._selections = {}
        super().start()
        if self._stage == "select":
            self.ctx.echo(_t(
                "Cuadro de superficies en parcela: te iré pidiendo los polígonos "
                "paso a paso. Intro termina cada paso."))

    @property
    def _step(self):
        return parcel_area_table.STEPS[self._step_index]

    def selection_prompt(self):
        return _t(self._step.prompt)

    def _request_next_selection(self):
        clear = getattr(self.ctx.services, "clear_selection", None)
        if clear is not None:
            clear()
        request = getattr(self.ctx.services, "request_selection", None)
        if request is not None:
            request()
        else:
            self.prompt(self.selection_prompt())

    def on_selection(self, entities):
        step = self._step
        try:
            # Validar ya en cada paso: polígonos cerrados y sin repetir.
            parcel_area_table.collect_entries(
                self._doc, {**self._selections, step.key: tuple(entities or ())},
                self._factor)
        except ValueError as exc:
            _report(self.ctx, exc)
            if getattr(self.ctx.services, "request_selection", None):
                self._request_next_selection()
            else:
                self.ctx.finish()
            return
        self._selections[step.key] = tuple(entities or ())
        self.ctx.echo(_t("{label}: {count} polígono(s).",
                         label=step.label, count=len(self._selections[step.key])))
        self._step_index += 1
        if self._step_index < len(parcel_area_table.STEPS):
            self._request_next_selection()
            return
        try:
            self._command((0, 0))  # Validar antes de pedir el punto.
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self._stage = "insert"
        self.prompt(_t(self.insert_prompt))

    def _command(self, point):
        return parcel_area_table.AddParcelAreaTableCommand(
            self._doc, self._selections, point, self._factor)
