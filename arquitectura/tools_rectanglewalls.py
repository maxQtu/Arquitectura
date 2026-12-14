# SPDX-License-Identifier: GPL-3.0-or-later
"""Four smart axis walls from two opposite rectangle corners."""
from __future__ import annotations

import math

from core.i18n import tr
from tools.base import Tool

from . import actions, rectanglewalls
from .tools import _default_scale, _document, _positive, _report
from .tools_lines import _install_wall_axis_tab


_PROMPTS = {
    "first": "Specify the first corner of the rectangular wall:",
    "opposite": "Specify the opposite corner of the rectangular wall (Tab changes insertion reference):",
}


class RectangularWallTool(Tool):
    """Use the last wall thickness; pick two corners and an insertion reference."""

    def start(self):
        self.name = "ARCHRECTWALL"
        self._stage = "first"
        self._first = self._opposite = None
        self._axis = (1.0, 0.0)
        self._axis_mode = 0  # 0=inside, 1=center axis, 2=outside
        self._mode = "inside"
        self._next_slab = False
        self.last_point = None
        self.entity_picker = False
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            actions._check_layers(self._doc, ("wall",))
            factor = _default_scale(self.ctx, self._doc)
            if factor is None:
                self._finish()
                return
            self._thickness = _positive(.30 / factor)
            host = getattr(self.ctx.services, "window", None)
            _install_wall_axis_tab(host)
            # Same thickness source as the continuous wall (ARCHCHAIN):
            # the last wall width in this IngeCAD session. The default is
            # 30 cm, converted to the drawing units, until a wall is used.
            if host is not None:
                try:
                    remembered = float(getattr(host, "_arquitectura_last_chain_thickness", 0.0))
                except (TypeError, ValueError, OverflowError):
                    remembered = 0.0
                if math.isfinite(remembered) and remembered > 0:
                    self._thickness = remembered
                # Also accept repeat-wall data from a double-click, without
                # consuming a pending repeat meant for another wall tool.
                pending = getattr(host, "_arquitectura_repeat_wall", None)
                if isinstance(pending, dict) and pending.get("command") == self.name:
                    try:
                        self._thickness = _positive(pending.get("thickness"))
                        self._next_slab = False
                    except (TypeError, ValueError, OverflowError):
                        pass
                    finally:
                        host._arquitectura_repeat_wall = None
                host._arquitectura_last_chain_thickness = self._thickness
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return
        self._ask("first")

    def _finish(self):
        self._stage = "done"
        self.ctx.finish()

    def _ask(self, stage=None):
        if stage is not None:
            self._stage = stage
        if self._stage == "first":
            self.prompt('Marca la primera esquina del muro:')
        else:
            self.prompt(_PROMPTS[self._stage])

    def on_cancel(self):
        self._finish()

    def ortho_applies(self):
        # Opposite corners need a free diagonal, including when ORTHO is on.
        return False

    def _axis_label(self):
        return ("Inside", "Center", "Outside")[self._axis_mode]

    def cycle_wall_axis(self):
        """Cycle rectangle insertion reference while choosing the opposite corner."""
        if self._stage != "opposite":
            return False
        self._axis_mode = (self._axis_mode + 1) % 3
        self._mode = ("inside", "center", "outside")[self._axis_mode]
        self.ctx.echo(tr("Rectangular wall insertion reference: {axis}.", axis=tr(self._axis_label())))
        self._ask("opposite")
        return True

    def on_enter(self):
        if self._stage in _PROMPTS:
            self._ask()

    def on_option(self, text):
        if self._stage == "opposite":
            mode = {"I": "inside", "O": "outside", "C": "center"}.get(self.option(text))
            if mode is not None:
                self._mode = mode
                self._axis_mode = {"inside": 0, "center": 1, "outside": 2}[mode]
                self._ask("opposite")
                return True
        return False

    def on_point(self, point):
        if self._stage not in _PROMPTS:
            return
        try:
            point = rectanglewalls._point(point)
            if self._stage == "first":
                self._first = point
                self._axis = tuple(self.ucs().vector_to_world(1.0, 0.0))
                self.last_point = point
                self._ask("opposite")
            elif self._stage == "opposite":
                # A narrow reference rectangle remains useful with outward
                # thickness, so only its dimensions are checked at this step.
                rectanglewalls.rectangle_geometry(self._first, point, axis=self._axis)
                self._opposite = point
                self.last_point = self._first
                self._commit(self._mode)
        except ValueError as exc:
            _report(self.ctx, exc)

    def _commit(self, mode):
        from .axis_commands import make_axis_wall_command

        self._mode = mode
        try:
            geometry = rectanglewalls.rectangle_geometry(
                self._first, self._opposite, axis=self._axis)
            # The reference rectangle is traversed counterclockwise. Its
            # interior lies to the left of every side. Convert the picked
            # inside/center/outside boundary to a persistent centreline.
            insertion = {'inside': 0, 'center': 1, 'outside': 2}[mode]
            command = make_axis_wall_command(
                self._doc, geometry.points, self._thickness,
                modes=(insertion,) * 4, closed=True,next_slab=self._next_slab)
            self.ctx.execute(command)
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr("Rectangular wall created as four smart axis walls."))
        self._finish()

    @staticmethod
    def _outline(geometry):
        points = geometry.points
        return list(zip(points, points[1:] + points[:1]))

    def preview_segments(self, cursor):
        if self._stage != "opposite":
            return []
        try:
            cursor = rectanglewalls._point(cursor)
            geometry = rectanglewalls.rectangle_geometry(self._first, cursor, axis=self._axis)
        except (ValueError, ArithmeticError):
            return []
        try:
            pairs = rectanglewalls.rectangle_wall_faces(
                self._first, cursor, self._thickness, mode=self._mode, axis=self._axis)
            return [segment for pair in pairs for segment in pair]
        except (ValueError, ArithmeticError):
            return self._outline(geometry)
