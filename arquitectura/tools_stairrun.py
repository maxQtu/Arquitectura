# SPDX-License-Identifier: GPL-3.0-or-later
from .textos import _t
from tools.base import Tool
from ezdxf.entities import Line
from .tools import _document, _report
from .annotations import unit_factor
from .actions import _check_modelspace
from .cursor_counter import CursorCounter
from .tools_lines import _install_wall_axis_tab
from .stairrun import AddStairRun, stair_geometry, LAYER
import math
from .building_defaults import DEFAULT_FLIGHT_RISE_M, DEFAULT_STAIR_THICKNESS_M


class StairRunTool(CursorCounter, Tool):
    command = 'ARCHSTAIRRUN'
    plan_only = False
    counter_stages = ('end', 'cut')

    def start(self):
        self.name = self.command
        self._start = None
        self._plan = None
        self.last_point = None
        self._stage = 'done'
        self._alignment = 0
        self._counter = None
        self._counter_timer = None
        self._counter_key = None
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
            factor = unit_factor(self._doc)
            self._factor = factor
            from .structure_catalog import take_dimensions
            values = list(take_dimensions(self.ctx,self.command,self._doc) or ())
            self._as_block = bool(values)
            self._variant = values[8] if len(values) > 8 else "arrival" if self.plan_only else None
            for prompt, default in ([] if values else [('Ancho total de la escalera (m):','1.00'),('Huella del peldaño (m):','0.30')]):
                while True:
                    text = self.ctx.ask_text(prompt, default)
                    if text is None:
                        self.ctx.finish(); return
                    try:
                        value = float(text.strip().replace(',','.')) / factor
                        if math.isfinite(value) and value > 0:
                            values.append(value); break
                    except (ValueError,TypeError):
                        pass
                    self.ctx.echo(_t('Introduce una dimensión positiva válida.'))
            self._width,self._tread = values[:2]
            self._thickness_m,self._rise_m = values[2:4] if len(values)>=4 else (DEFAULT_STAIR_THICKNESS_M,DEFAULT_FLIGHT_RISE_M)
            self._railing_side,self._railing_height_m=values[4:6] if len(values)>=6 else ("none",1.)
            self._handrail_side=values[6] if len(values)>6 else "none"
            self._railing_kind=values[7] if len(values)>7 else 'tipo'
            if not self._configure_catalogue(values):
                self.ctx.finish(); return
            _install_wall_axis_tab(getattr(self.ctx.services, "window", None))
        except ValueError as exc:
            _report(self.ctx,exc); self.ctx.finish(); return
        self._stage = 'start'
        self._alignment_prompt()

    def _configure_catalogue(self, values):
        return True

    def _alignment_prompt(self):
        label = {0: 'Eje', 1: 'Izquierda', -1: 'Derecha'}[self._alignment]
        text = 'Indica el inicio del tramo' if self._stage == 'start' else 'Indica la dirección y longitud del tramo'
        self.prompt(f'Escalera tramo: {text} [Tab: {label}]:')

    def cycle_wall_axis(self):
        # Reuse the existing application Tab guard and viewport refresh.
        if self._stage not in ('start', 'end'):
            return False
        self._alignment = {0: 1, 1: -1, -1: 0}[self._alignment]
        self._alignment_prompt()
        # IngeCAD caches virtual entities by cursor position, not alignment.
        # Refresh only this tool so Tab also works without moving the mouse.
        if self._stage == "end":
            refresh = getattr(self.ctx.services, "_preview_now", None)
            if callable(refresh):
                refresh()
            self._update_counter()
        return True

    def on_point(self, point):
        try:
            if _document(self.ctx) is not self._doc:
                raise ValueError('El dibujo activo ha cambiado.')
            if self._stage == 'start':
                self._start = tuple(point[:2]); self.last_point = self._start
                self._stage = 'end'
                self._alignment_prompt()
                self._start_counter()
            elif self._stage == 'end':
                self._complete(AddStairRun, point, self._start, point, self._width,
                               self._tread, self._alignment)
            elif self._stage == 'cut':
                self._place_plan(self._plan.cut_at(point, variant=self._variant, factor=self._factor))
        except (ValueError,ArithmeticError) as exc:
            _report(self.ctx,exc)

    def _dimensions(self):
        return dict(thickness_m=self._thickness_m, rise_m=self._rise_m,
                    railing_side=self._railing_side, railing_height_m=self._railing_height_m,
                    handrail_side=self._handrail_side, railing_kind=self._railing_kind)

    def _complete(self, command, cursor, *args):
        if self._variant is None:
            cmd = command(self._doc, *args, as_block=self._as_block, **self._dimensions())
            caption = 'Escalera' if command is AddStairRun else cmd.name
            self._finish_stair(cmd, cmd.count, caption)
            return
        self._plan = self._make_plan(cursor)
        if self._variant in ('arrival','complete'):
            self._place_plan(None)
            return
        self.last_point = tuple(cursor[:2])
        self._stage = 'cut'
        self.prompt('Marca el peldaño de corte o pulsa Intro para aceptar la posición automática:')
        refresh = getattr(self.ctx.services, '_preview_now', None)
        if callable(refresh):
            refresh()
        self._update_counter()

    def _make_plan(self, cursor):
        from .stair_plan import StairPlan
        counts,segments = self._plan_geometry(cursor)
        return StairPlan(segments,counts,self._width,self._tread)

    def _plan_geometry(self, cursor):
        count, lines = stair_geometry(self._start, cursor, self._width, self._tread,
                                      self._alignment)
        return (count,), lines

    def _place_plan(self, cut):
        from .stair_plan import add_stair_plan
        cmd = add_stair_plan(self._doc, self._plan, self._variant, cut,
                             factor=self._factor, projected=not self.plan_only, **self._dimensions())
        self._finish_stair(cmd,self._plan.riser_count,cmd.name)

    def _finish_stair(self, command, count, caption):
        self.ctx.execute(command)
        self.ctx.echo(_t('{a0} creada: {a1} peldaños.', a0=caption, a1=count))
        self._stage = 'done'
        self._stop_counter()
        self.ctx.finish()

    def on_enter(self):
        if self._stage != 'cut':
            return self.on_cancel()
        try:
            if _document(self.ctx) is not self._doc:
                raise ValueError('El dibujo activo ha cambiado.')
            self._place_plan(self._plan.cut_at())
        except (ValueError, ArithmeticError) as exc:
            _report(self.ctx, exc)

    def ortho_applies(self):
        return self._stage != 'cut'

    def _cut_entities(self, cursor):
        from .stair_plan import preview_entities
        cut = self._plan.cut_at(cursor, variant=self._variant, factor=self._factor)
        strokes = self._plan.strokes(self._variant, cut, factor=self._factor,
                                     railing_side=self._railing_side, handrail_side=self._handrail_side)
        return list(preview_entities(strokes, self._factor, projected=not self.plan_only))

    def _geometry(self, cursor):
        return self._plan_geometry(cursor)[1]

    def _with_railing(self,segments):
        from .stair_railings import plan_accessories
        return tuple(segments)+plan_accessories(segments,self._width,self._factor,
                                               self._railing_side,self._handrail_side)

    def preview_segments(self,cursor):
        if self._stage != 'end': return []
        try:
            return [(a,b) for a,b,c in self._with_railing(self._geometry(cursor))]
        except (ValueError,ArithmeticError): return []

    def preview_entities(self,cursor):
        try:
            if self._stage == 'cut': return self._cut_entities(cursor)
            if self._stage != 'end': return []
            from .stair_plan import LOWER_COLOR
            from .stairrun import COLOR
            return [Line.new(dxfattribs={'start':a,'end':b,'layer':LAYER,
                                         'color':LOWER_COLOR if self._variant == 'arrival' and c == COLOR else c})
                    for a,b,c in self._with_railing(self._geometry(cursor))]
        except (ValueError,ArithmeticError): return []

    def on_cancel(self):
        self._stage = 'done'; self._stop_counter(); self.ctx.finish()

    def _counter_text(self, cursor):
        if self._stage == 'cut':
            try:
                flight, index = self._plan.cut_at(cursor, variant=self._variant, factor=self._factor)
            except ValueError:
                return '<b>Indica un peldaño válido</b>'
            remaining = self._plan.counts[flight] - index
            remaining += sum(count + 1 for count in self._plan.counts[flight + 1:])
            remaining += sum(self._plan.landing_risers[flight:])
            label = 'peldaño' if remaining == 1 else 'peldaños'
            return (f'<b>{remaining} {label} hasta la llegada</b><br>'
                    f'Tramo {flight + 1} · corte tras el peldaño {index + 1}')
        return self._run_counter_text(cursor)

    def _run_counter_text(self, cursor):
        # Use exactly the same validation and quantisation as final insertion.
        key = (tuple(cursor[:2]), self._alignment)
        if key == self._counter_key:
            return self._counter_html
        try:
            count, _ = stair_geometry(self._start, cursor, self._width,
                                      self._tread, self._alignment)
            title = f'{count + 1} peldaños'
            length = count * self._tread * self._factor
        except (ValueError, ArithmeticError):
            distance = math.hypot(cursor[0]-self._start[0], cursor[1]-self._start[1])
            title = '0 peldaños' if distance < self._tread else 'Tramo no válido'
            length = 0.0
        label = {0: 'Eje', 1: 'Izquierda', -1: 'Derecha'}[self._alignment]
        def metres(value):
            return f'{value:.6f}'.rstrip('0').rstrip('.').replace('.', ',') + ' m'
        self._counter_html = (
            f'<b style="font-size: 13px">{title}</b><br>'
            f'Longitud: {metres(length)}<br>'
            f'Ancho: {metres(self._width*self._factor)} · '
            f'Huella: {metres(self._tread*self._factor)}<br>'
            f'Alineación: {label}')
        self._counter_key = key
        return self._counter_html


class StairPlanRunTool(StairRunTool):
    command = "ARCHSTAIR2DRUN"
    plan_only = True
