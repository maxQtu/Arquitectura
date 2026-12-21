# SPDX-License-Identifier: GPL-3.0-or-later
"""Three-point curved walls, reusing thickness and selecting side with TAB."""
from __future__ import annotations
from .textos import _t

import math

from core.i18n import tr
from tools.base import Tool

from .actions import _check_layers, _check_modelspace
from .curvedwalls import _point as _wall_point
from .linework import _epsilon
from .tools import _default_scale, _document, _positive, _report


_PROMPTS = {
    "start": "Specify the start point of the curved wall face:",
    "end": "Specify the end point of the curved wall face:",
    "middle": "Specify a middle point on the curved wall face:",
    "side": "Pick the thickness side of the curved wall:",
}


class CurvedWallTool(Tool):
    """Start/end/arc point; TAB chooses a face or centreline reference."""

    def start(self):
        self.name = "ARCHCURVEDWALL"
        self._stage = "start"
        self._axis_mode = 0  # first face, center, opposite face (Tab)
        self._start = self._end = self._middle = self._arc = None
        self._side = 1
        self._next_slab = False
        self.last_point = None
        self.entity_picker = False
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
            _check_layers(self._doc, ("wall",))
            scale = _default_scale(self.ctx, self._doc)
            if scale is None:
                self._finish()
                return
            self._thickness = _positive(.30 / scale)
            host = getattr(self.ctx.services, "window", None)
            from .tools_lines import _install_wall_axis_tab
            _install_wall_axis_tab(host)
            if host is not None:
                try:
                    saved=float(getattr(host,'_arquitectura_last_chain_thickness',0.0))
                except (TypeError,ValueError,OverflowError):
                    saved=0.0
                if math.isfinite(saved) and saved>0:
                    self._thickness=_positive(saved)
            pending = getattr(host, "_arquitectura_repeat_wall", None) if host is not None else None
            if isinstance(pending, dict) and pending.get("command") == self.name:
                try:
                    value = float(pending.get("thickness", 0.0))
                    if value > 0:
                        self._thickness = _positive(value)
                        self._next_slab = False
                finally:
                    host._arquitectura_repeat_wall = None
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return
        if host is not None:
            host._arquitectura_last_chain_thickness=self._thickness
        self._ask("start")

    def _finish(self):
        self._stage = "done"
        self.ctx.finish()

    def _ask(self, stage=None):
        if stage is not None:
            self._stage = stage
        reference=('Primer lado','Centro','Lado contrario')[self._axis_mode]
        if self._stage == "start":
            self.prompt('Marca el inicio del muro curvo (Tab: {reference}):',reference=reference)
        else:
            self.prompt(_PROMPTS[self._stage]+" (Tab: Lado / Centro / Lado; {reference})",reference=reference)

    def cycle_wall_axis(self):
        if self._stage not in ('start','end','middle'):
            return False
        self._axis_mode=(self._axis_mode+1)%3
        self.ctx.echo(_t('Referencia del muro curvo: ')+
                      ('Primer lado','Centro','Lado contrario')[self._axis_mode])
        self._ask()
        return True

    def on_cancel(self):
        self._finish()

    def on_enter(self):
        if self._stage in ('start','end','middle'):
            # A hovered arc is provisional. Only a third point commits it.
            self._ask()

    def on_option(self, text):
        return False

    def ortho_applies(self):
        # The cursor must remain free when choosing the arc curvature.
        return self._stage in ("start", "end")

    def _point_side(self, point):
        distance = math.dist(point, self._arc["center"])
        if not math.isfinite(distance):
            raise ValueError("Curved wall geometry exceeds the supported numeric range.")
        delta = distance - self._arc["radius"]
        if abs(delta) <= self._arc["epsilon"]:
            raise ValueError("Choose a point away from the curved wall face to set its thickness side.")
        return 1 if delta > 0 else -1

    def on_point(self, point):
        if self._stage not in _PROMPTS:
            return
        from .curvedwalls import arc_geometry
        try:
            point = _wall_point(point)
            if self._stage == "start":
                self._start = point
                self.last_point = point
                self._ask("end")
            elif self._stage == "end":
                span = math.dist(self._start, point)
                if not math.isfinite(span):
                    raise ValueError("Curved wall geometry exceeds the supported numeric range.")
                if span <= _epsilon((self._start, point), span):
                    raise ValueError("Choose a different end point for the curved wall.")
                self._end = point
                self.last_point = point
                self._ask("middle")
            elif self._stage == "middle":
                # Validate before retaining the point, so a collinear pick can
                # be corrected without losing the accepted start/end points.
                arc = arc_geometry(self._start, self._end, point)
                self._middle, self._arc = point, arc
                self.last_point = point
                self._commit_mode()
        except ValueError as exc:
            _report(self.ctx, exc)

    def _commit_mode(self):
        # A centered curved reference is already the authoritative radius;
        # face references are converted by the command to the median radius.
        side=1 if self._axis_mode==0 else -1
        from .axis_commands import AxisCurvedWallEdit
        command = AxisCurvedWallEdit(self._doc, self._start, self._end,
                                     self._middle, self._thickness, side,
                                     centered=self._axis_mode==1,next_slab=self._next_slab)
        self.ctx.execute(command)
        self._side = side
        self.ctx.echo(tr("Curved wall created with a persistent circular axis."))
        self._finish()

    def _arc_segments(self, arc):
        radius, sweep = arc["radius"], math.radians(arc["sweep"])
        center = arc["center"]
        start = math.radians(arc["start_angle"])
        # Tessellation exists only in the lightweight cursor preview. The
        # committed objects are exact ARC entities, with bounded preview cost.
        error = max(self._thickness / 100, radius * 1e-6, arc["epsilon"])
        step = min(math.radians(3), 2 * math.acos(1 - min(error / radius, 1.0)))
        steps = min(512, max(4, math.ceil(sweep / max(step, 1e-6))))
        points = [(center[0] + radius * math.cos(start + sweep * i / steps),
                   center[1] + radius * math.sin(start + sweep * i / steps))
                  for i in range(steps + 1)]
        return list(zip(points, points[1:]))

    def preview_segments(self, cursor):
        if self._stage not in ("end", "middle"):
            return []
        from .curvedwalls import curved_wall_geometry
        try:
            cursor = _wall_point(cursor)
        except ValueError:
            return []
        if self._stage == "end":
            return [(self._start, cursor)] if cursor != self._start else []
        middle=cursor
        try:
            if self._axis_mode==1:
                from .curvedwalls import arc_geometry
                center=arc_geometry(self._start,self._end,middle)
                if center['radius']<=self._thickness/2:
                    return [(self._start,self._end)]
                arcs=({**center,'radius':center['radius']-self._thickness/2},
                      {**center,'radius':center['radius']+self._thickness/2})
            else:
                arcs=curved_wall_geometry(self._start,self._end,middle,
                    self._thickness,side=1 if self._axis_mode==0 else -1)
        except ValueError:
            return [(self._start, self._end)]
        return [segment for arc in arcs for segment in self._arc_segments(arc)]
