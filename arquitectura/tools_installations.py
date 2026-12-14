# SPDX-License-Identifier: GPL-3.0-or-later
"""Plumbing from a face guide and drainage from a centered route."""
from __future__ import annotations

import math

from core.i18n import tr
from tools.base import Tool

from . import installations
from .actions import _check_modelspace
from .tools import _document, _default_scale, _positive, _report
from .tools_lines import _install_wall_axis_tab


class _InstallationTool(Tool):
    kind = "plumbing"

    def start(self):
        self.name = "ARCHPLUMBING" if self.kind == "plumbing" else "ARCHDRAINAGE"
        self._stage = "spacing" if self.kind == "drainage" else "points"
        self._points = []
        self._closed = False
        self._side = 1
        self._drain_axis_mode = 1  # 0=right, 1=center (old default), 2=left
        self.last_point = None
        self.entity_picker = False
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
            installations.check_installation_layer(self._doc, self.kind)
            if self.kind == "drainage":
                _install_wall_axis_tab(getattr(self.ctx.services, "window", None))
            self._meters_per_unit = _default_scale(self.ctx, self._doc)
            if self._meters_per_unit is None:
                self._finish()
                return
            self._spacing = _positive((.05 if self.kind == "plumbing" else .15) / self._meters_per_unit)
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return
        if self._stage == "spacing":
            self.prompt("Drainage line spacing in drawing units <{value:g}>:", value=self._spacing)
        else:
            self._point_prompt()

    def _finish(self):
        self._stage = "done"
        self.ctx.finish()

    def cycle_wall_axis(self):
        """Use the same global Tab handler as regular walls while drawing drainage."""
        if self.kind != "drainage" or self._stage != "points":
            return False
        self._drain_axis_mode = (self._drain_axis_mode + 1) % 3
        self._side = -1 if self._drain_axis_mode == 0 else 1
        self.ctx.echo(tr("Drainage insertion reference: {side}.",
                         side=tr(self._drain_axis_label())))
        self._point_prompt()
        return True

    def _drain_axis_label(self):
        return ("Right", "Center", "Left")[self._drain_axis_mode]

    def _drain_centered(self):
        return self._drain_axis_mode == 1

    def _point_prompt(self):
        self._stage = "points"
        self._closed = False
        if self._points:
            if self.kind == "drainage":
                self.prompt("Specify next drainage point or [Close/Undo] (Tab: Right/Center/Left; current: {side}; Enter to finish):",
                            side=tr(self._drain_axis_label()))
            else:
                self.prompt("Specify next installation guide point or [Close/Undo] (Enter to finish):")
        else:
            if self.kind == "drainage":
                self.prompt("Specify first drainage point (Tab: Right/Center/Left; current: {side}):",
                            side=tr(self._drain_axis_label()))
            else:
                self.prompt("Specify first installation guide point:")

    def _finish_path(self, closed=False):
        if len(self._points) < (3 if closed else 2):
            self.ctx.echo(tr("Choose more path points before finishing the chain."))
            return
        self._closed = closed
        if self.kind == "drainage":
            self._commit()
            return
        self._stage = "side"
        self.prompt("Pick the installation side of the first segment or [Left/Right] <Left>:")

    def ortho_applies(self):
        return self._stage == "points"

    def on_cancel(self):
        self._finish()

    def on_enter(self):
        if self._stage == "spacing":
            self._point_prompt()
        elif self._stage == "points":
            if self._points:
                self._finish_path()
            else:
                self._finish()
        elif self._stage == "side":
            self._commit()

    def on_option(self, text):
        if self._stage == "spacing":
            try:
                self._spacing = _positive(text)
            except ValueError as exc:
                _report(self.ctx, exc)
                return True
            self._point_prompt()
            return True
        option = self.option(text)
        if self._stage == "points":
            if option == "C":
                self._finish_path(closed=True)
                return True
            if option == "U":
                if self._points:
                    self._points.pop()
                self.last_point = self._points[-1] if self._points else None
                self._point_prompt()
                return True
        elif self._stage == "side" and option in ("L", "R"):
            self._side = 1 if option == "L" else -1
            self._commit()
            return True
        return False

    def on_point(self, point):
        if self._stage not in ("points", "side"):
            return
        try:
            point = installations._point(point)
            if self._stage == "side":
                self._side = installations.installation_side(self._points, point)
                self._commit()
                return
            if self._points and math.dist(point, self._points[-1]) <= 1e-10:
                raise ValueError("Installation path segments must have nonzero length.")
            if len(self._points) >= 3 and math.dist(point, self._points[0]) <= 1e-10:
                self._finish_path(closed=True)
                return
            if len(self._points) >= 100:
                raise ValueError("A chain supports at most 100 path points in this version.")
            self._points.append(point)
            self.last_point = point
            self._point_prompt()
        except ValueError as exc:
            _report(self.ctx, exc)

    def _commit(self):
        try:
            if self.kind == "plumbing":
                command = installations.add_plumbing(
                    self._doc, self._points, meters_per_unit=self._meters_per_unit,
                    side=self._side, closed=self._closed)
            else:
                command = installations.add_drainage(
                    self._doc, self._points, self._spacing, side=self._side,
                    centered=self._drain_centered(), closed=self._closed)
            self.ctx.execute(command)
        except ValueError as exc:
            _report(self.ctx, exc)
            self._point_prompt()
            return
        self.ctx.echo(tr("Plumbing created: three lines, 5 cm apart." if self.kind == "plumbing"
                         else "Drainage created: two dashed lines using the chosen insertion reference and layer color."))
        self._finish()

    def preview_segments(self, cursor):
        if self._stage not in ("points", "side") or not self._points:
            return []
        try:
            cursor = installations._point(cursor)
            points = list(self._points)
            closed, side = self._closed, self._side
            if self._stage == "points":
                if len(points) >= 3 and math.dist(cursor, points[0]) <= 1e-10:
                    closed = True
                else:
                    points.append(cursor)
            else:
                side = installations.installation_side(points, cursor)
            return list(installations.installation_geometry(
                points, self._spacing, kind=self.kind, side=side, closed=closed,
                centered=self._drain_centered()).segments)
        except (ValueError, ArithmeticError):
            return []

    def drawn_segments(self):
        if self.kind == "drainage":
            # The route is an input axis, not a drawn third line. Offer only
            # the two already-decided physical faces to the snap machinery.
            try:
                segments = installations.installation_geometry(
                    self._points, self._spacing, kind="drainage", side=self._side,
                    centered=self._drain_centered(), closed=self._closed).segments
            except (ValueError, ArithmeticError):
                return []
            return [(a[0], a[1], b[0], b[1]) for a, b in segments]
        points = self._points + self._points[:1] if self._closed else self._points
        return [(a[0], a[1], b[0], b[1]) for a, b in zip(points, points[1:])]


class PlumbingTool(_InstallationTool):
    kind = "plumbing"


class DrainageTool(_InstallationTool):
    kind = "drainage"
