# SPDX-License-Identifier: GPL-3.0-or-later
"""Ángulo: one line at an angle in degrees; its horizontal reference is temporary."""
from __future__ import annotations

import math
import re

from core.i18n import tr
from tools.base import Tool

from . import actions, anglelines
from .tools import _document, _report


_DISTANCE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_PROMPTS = {
    "start": "Specify the angle line start point:",
    "baseline": "Specify the temporary horizontal reference endpoint or enter its signed length:",
    "length": "Specify the inclined line's horizontal reach or enter its length <same as reference>:",
}


def _degrees(text):
    message = "Enter a finite angle in degrees greater than -90 and less than 90."
    token = str(text).strip()
    if token.endswith(("°", "º")):
        token = token[:-1].strip()
    # A single optional degree sign is a unit suffix, not a percentage.
    # The decimal comma is accepted only at this scalar angle stage.
    normalized = token.replace(",", ".")
    if _DISTANCE.fullmatch(normalized) is None:
        raise ValueError(message)
    return anglelines.validate_angle(normalized)


class AngleLinesTool(Tool):
    """Degrees, origin, reference, then independent horizontal inclined reach."""

    def start(self):
        self.name = "ARCHANGLELINES"
        self._stage = "angle"
        self._angle_degrees = 10.0
        self._start = None
        self._baseline_run = None
        self._axis = (1.0, 0.0)
        self.last_point = None
        self.entity_picker = False
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            name = self._doc.doc.header.get("$CLAYER", "0")
            if name not in self._doc.doc.layers:
                raise ValueError("The current layer does not exist.")
            if self._doc.doc.layers.get(name).is_locked():
                raise ValueError("The current layer is locked.")
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return
        self.prompt("Angle in degrees; positive rises, negative falls <{value:g}°>:",
                    value=self._angle_degrees)

    def _finish(self):
        self._stage = "done"
        self.ctx.finish()

    def _ask(self, stage=None):
        if stage is not None:
            self._stage = stage
        self.prompt(_PROMPTS[self._stage])

    def ortho_applies(self):
        # Project onto the reference axis ourselves; ORTHO must not change
        # the picked reach or interfere with the imposed angle.
        return False

    def on_cancel(self):
        self._finish()

    def on_enter(self):
        if self._stage == "angle":
            self._ask("start")
        elif self._stage == "length":
            try:
                self._commit(abs(self._baseline_run))
            except ValueError as exc:
                _report(self.ctx, exc)
        elif self._stage in _PROMPTS:
            self._ask()

    def on_option(self, text):
        if self._stage == "angle":
            try:
                self._angle_degrees = _degrees(text)
            except ValueError as exc:
                _report(self.ctx, exc)
                return True
            self._ask("start")
            return True
        if self._stage not in ("baseline", "length"):
            return False
        # A comma in a point-stage token belongs to the host's coordinate
        # parser. Only unambiguous scalar lengths are handled here.
        token = str(text).strip()
        if _DISTANCE.fullmatch(token) is None:
            return False
        try:
            length = float(token)
            if self._stage == "baseline":
                self._accept_baseline(length)
            else:
                self._commit(length)
        except ValueError as exc:
            _report(self.ctx, exc)
        return True

    def _run(self, point):
        point = anglelines._point(point)
        try:
            run = math.fsum((
                (point[0] - self._start[0]) * self._axis[0],
                (point[1] - self._start[1]) * self._axis[1],
            ))
        except (ValueError, ArithmeticError) as exc:
            raise ValueError("Angle line geometry exceeds the supported numeric range.") from exc
        if not math.isfinite(run):
            raise ValueError("Angle line geometry exceeds the supported numeric range.")
        return run

    def _accept_baseline(self, run):
        anglelines.angle_geometry(self._start, run, self._angle_degrees, axis=self._axis)
        self._baseline_run = run
        self.last_point = self._start
        self._ask("length")

    def _inclined_run(self, point):
        run = self._run(point)
        if run == 0 or (run > 0) != (self._baseline_run > 0):
            raise ValueError("Choose the inclined line's reach on the same side as the horizontal reference.")
        return abs(run)

    def on_point(self, point):
        if self._stage not in _PROMPTS:
            return
        try:
            if self._stage == "start":
                self._start = anglelines._point(point)
                self._axis = tuple(self.ucs().vector_to_world(1.0, 0.0))
                self.last_point = self._start
                self._ask("baseline")
            elif self._stage == "baseline":
                self._accept_baseline(self._run(point))
            else:
                self._commit(self._inclined_run(point))
        except ValueError as exc:
            _report(self.ctx, exc)

    def _commit(self, inclined_run):
        command = anglelines.add_angle_lines(self._doc, self._start, self._baseline_run,
                                  self._angle_degrees, inclined_run=inclined_run,
                                  axis=self._axis)
        self.ctx.execute(command)
        self.ctx.echo(tr("Line created at an angle of {value:g}°.", value=self._angle_degrees))
        self._finish()

    def preview_segments(self, cursor):
        if self._stage not in ("baseline", "length"):
            return []
        try:
            if self._stage == "baseline":
                geometry = anglelines.angle_geometry(self._start, self._run(cursor),
                                                self._angle_degrees, axis=self._axis)
            else:
                geometry = anglelines.angle_geometry(self._start, self._baseline_run,
                                                self._angle_degrees,
                                                inclined_run=self._inclined_run(cursor),
                                                axis=self._axis)
            return list(geometry.segments)
        except (ValueError, ArithmeticError):
            return []
