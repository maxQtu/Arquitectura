# SPDX-License-Identifier: GPL-3.0-or-later
"""Point chains and finite line sweeps, with cheap line-only previews."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool
from .tools import _default_scale, _document, _report


class DimensionChainTool(Tool):
    command_name = 'ARCHDIMCHAIN'
    sweep = False

    def start(self):
        from . import actions
        from .dimensions import _check_layer
        self.name = self.command_name
        self._points = []
        self._axis = None
        self._placing = False
        self._total = False
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            _check_layer(self._doc)
            self._factor = _default_scale(self.ctx,self._doc)
            if self._factor is None:
                self.ctx.finish(); return
            from .dimension_chains import total_gap
            self._gap = total_gap(self._doc,self._factor)
            from .tools_lines import _install_wall_axis_tab
            _install_wall_axis_tab(getattr(self.ctx.services, "window", None))
        except ValueError as exc:
            _report(self.ctx,exc); self.ctx.finish(); return
        self.prompt('Specify sweep start:' if self.sweep else 'Specify first chain point:')

    def _placement_prompt(self):
        self.prompt('Specify dimension line position [Tab: total on]:' if self._total else
                    'Specify dimension line position [Tab: total off]:')

    def on_key(self,key):
        return self.cycle_dimension_option() if key == 'Tab' else False

    def cycle_dimension_option(self):
        if self._placing:
            self._total = not self._total
            self._placement_prompt()
            return True
        return False

    def on_enter(self):
        if not self.sweep and self._axis is not None and not self._placing:
            self._placing = True
            self._placement_prompt()
        elif self._axis is None:
            self.ctx.finish()

    def on_cancel(self):
        self.ctx.finish()

    def ortho_applies(self):
        return self._axis is None and bool(self._points)

    def on_point(self,point):
        from .dimension_chains import Axis, MAX_POINTS, dimension_chain, ordered_points, sweep_points
        from .dimensions import _point
        try:
            point = _point(point)
            if self._placing:
                command,skipped = dimension_chain(self._doc,self._axis,self._points,point,
                                                  self._factor,total=self._total)
                if command.commands:
                    self.ctx.execute(command)
                self.ctx.echo(tr('Dimensions created: {count}; existing skipped: {skipped}.',
                                 count=len(command.commands),skipped=skipped))
                self.ctx.finish()
                return
            if not self._points:
                self._points=[point]
                self.last_point=point
                self.prompt('Specify sweep end:' if self.sweep else 'Specify second point to define chain direction:')
                return
            if self._axis is None:
                axis=Axis.from_points(self._points[0],point,self._factor)
                if self.sweep:
                    points=sweep_points(self._doc,axis)
                    if len(points)<2:
                        raise ValueError('Sweep needs at least two intersections with visible curves in the drawing or its placed references.')
                    self._axis,self._points=axis,list(points)
                    self._placing=True
                    self._placement_prompt()
                else:
                    self._axis=axis
                    self._points.append(point)
                    self.prompt('Specify another chain point or press Enter to place:')
            else:
                if len(self._points)>=MAX_POINTS:
                    raise ValueError('Too many dimension points. Use a shorter sweep or chain.')
                self._points=list(ordered_points(self._axis,(*self._points,point)))
            self.last_point=point
        except ValueError as exc:
            _report(self.ctx,exc)

    def preview_segments(self,cursor):
        from .dimension_chains import chain_pairs
        from .dimensions import _point
        try:
            cursor=_point(cursor)
            if not self._points:
                return []
            if not self._placing:
                return list(zip(self._points,self._points[1:]))+[(self.last_point,cursor)]
            axis=self._axis
            points=self._points  # sorted at input; no drawing scan on mouse move
            segments=[]
            for a,b,loc in chain_pairs(axis,points,cursor,self._gap,self._total):
                sa,_=axis.coordinates(a); sb,_=axis.coordinates(b); _,t=axis.coordinates(loc)
                pa,pb=axis.point(sa,t),axis.point(sb,t)
                segments.extend(((a,pa),(b,pb),(pa,pb)))
            return segments
        except (ValueError, ArithmeticError):
            return []


class DimensionSweepTool(DimensionChainTool):
    command_name = 'ARCHDIMSWEEP'
    sweep = True
