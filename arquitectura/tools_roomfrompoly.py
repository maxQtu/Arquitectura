# SPDX-License-Identifier: GPL-3.0-or-later
"""Create an associated room label from an existing closed native polyline."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool

from .text_input import ask_arch_text

from . import actions, annotations, roomfrompoly
from .tools import _document, _report


class RoomFromPolylineTool(Tool):
    wants_selection = True
    modifies_selection = True

    def start(self):
        self.name = "ARCHROOMPOLYGON"
        self._stage = "select"
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            actions._check_layers(self._doc, ("label",))
            self._factor = annotations.metres_per_unit(self._doc)
            from .roomwatch import ensure_room_watch

            ensure_room_watch(getattr(self.ctx.services, "window", None), refresh=False)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()

    def selection_prompt(self):
        return tr("Select one existing closed polyline to create a room (Enter when done):")

    def on_selection(self, entities):
        selected = [entity for entity in entities if entity.dxftype() in ("LWPOLYLINE", "POLYLINE")]
        try:
            if len(selected) != 1:
                raise ValueError("Select exactly one closed polyline to create a room.")
            self._source = selected[0]
            roomfrompoly.polyline_room_info(
                self._doc, self._source, metres_per_unit=self._factor)
            answer = ask_arch_text(self.ctx, tr("Room name:"), tr("Room"))
            if answer is None:
                self.ctx.finish()
                return
            self._label = answer.strip() or tr("Room")
            proposal = roomfrompoly.add_room_from_polyline(
                self._doc, self._source, label=self._label, metres_per_unit=self._factor)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self._stage = "insert"
        self.ctx.echo(tr("Selected polygon area: {area} m².", area=f"{proposal.area:.2f}"))
        self.prompt("Specify room label position:")

    def ortho_applies(self):
        return False

    def on_point(self, point):
        if self._stage == "insert":
            self._commit(point)

    def on_enter(self):
        if self._stage == "insert":
            self.ctx.finish()

    def _commit(self, point=None):
        try:
            command = roomfrompoly.add_room_from_polyline(
                self._doc, self._source, label=self._label,
                metres_per_unit=self._factor, label_point=point)
            self.ctx.execute(command)
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr("Room created from the selected polygon; its area label follows boundary edits."))
        self.ctx.finish()
