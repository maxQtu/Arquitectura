# SPDX-License-Identifier: GPL-3.0-or-later
"""Use two plan picks and show the current ramp grade beside the cursor."""
from .textos import _t
from tools.base import Tool

from .actions import _check_modelspace
from .cursor_counter import CursorCounter
from .geometry import point2
from .rampcurved import AddCurvedRamp, MIN_INNER_RADIUS_M, RampArc, curved_plan, resize_reference
from .ramprun import (
    AddRampRoute, AddRampRun, DEFAULT_RISE_M, DEFAULT_THICKNESS_M, DEFAULT_WIDTH_M,
    ramp_geometry, route_geometry,
)
from .structure_catalog import take_dimensions
from .ramp_plan_display import straight_strokes, route_strokes, curved_strokes, preview_strokes
from .stair_railings import sides
from .tools import _default_scale, _document, _report
from .tools_lines import _install_wall_axis_tab

ALIGNMENTS={0:'Eje',1:'Izquierda',-1:'Derecha'}


class RampRunTool(CursorCounter,Tool):
    command_name='ARCHRAMPRUN'

    def start(self):
        self.name=self.command_name
        self._stage='done'
        self._counter=self._counter_timer=None
        self._alignment=0
        self.last_point=None
        try:
            self._doc=_document(self.ctx)
            _check_modelspace(self._doc)
            self._drawing=self._doc.doc
            values=take_dimensions(self.ctx,self.name,self._doc)
            if values is None:
                values=(DEFAULT_WIDTH_M,DEFAULT_RISE_M,DEFAULT_THICKNESS_M,'none',1.,True,_default_scale(self.ctx,self._doc),'none')
            self._apply_dimensions(values)
            if self._factor is None:
                self.ctx.finish()
                return
            self._stage='start'
            _install_wall_axis_tab(getattr(self.ctx.services,'window',None))
            self._prompt()
        except ValueError as exc:
            _report(self.ctx,exc)
            self.ctx.finish()

    def _apply_dimensions(self,values):
        (self._width_m,self._rise_m,self._thickness_m,self._rail_side,
         self._rail_height_m,self._linked,self._factor,self._handrail_side)=values[:8]
        self._railing_kind=values[8] if len(values)>8 else 'tipo'
        self._variant=values[9] if len(values)>9 else 'start'

    def on_point(self,point):
        try:
            if _document(self.ctx) is not self._doc or self._doc.doc is not self._drawing:
                raise ValueError('Continúa en el dibujo de origen.')
            _check_modelspace(self._doc)
            if self._stage=='start':
                self._start=point2(point)
                self.last_point=self._start
                self._stage='end'
                self._prompt()
                self._start_counter()
            elif self._stage=='end':
                command=AddRampRun(self._doc,self._start,point,self._width_m,self._rise_m,self._factor,
                                   thickness_m=self._thickness_m,alignment=self._alignment,
                                   railing_side=self._rail_side,railing_height_m=self._rail_height_m,
                                   linked=self._linked,handrail_side=self._handrail_side,
                                   railing_kind=self._railing_kind,variant=self._variant)
                self.ctx.execute(command)
                if command.applied:
                    self.ctx.echo(_t('Rampa creada · {a0}', a0=command.ramp.label))
                    self._finish()
        except (ValueError,ArithmeticError) as exc:
            _report(self.ctx,exc)

    def _prompt(self):
        point='inicio' if self._stage=='start' else 'final'
        self.prompt(f'Rampa recta. Indica el {point} [Tab: {ALIGNMENTS[self._alignment]}].')

    def cycle_wall_axis(self):
        if self._stage not in ('start','end'):
            return False
        self._alignment={0:1,1:-1,-1:0}[self._alignment]
        self._prompt()
        self._update_counter()
        return True

    def preview_segments(self,cursor):
        if self._stage!='end':
            return ()
        try:
            ramp=ramp_geometry(self._start,cursor,self._width_m,self._rise_m,self._factor,
                                 alignment=self._alignment,railing_side=self._rail_side,
                                 handrail_side=self._handrail_side)
            return tuple((a,b) for a,b,_,_ in straight_strokes(ramp,self._factor,len(sides(self._rail_side)),self._variant))
        except (ValueError,ArithmeticError):
            return ()

    def _counter_text(self,cursor):
        try:
            ramp=ramp_geometry(self._start,cursor,self._width_m,self._rise_m,self._factor)
        except (ValueError,ArithmeticError):
            return 'Marca el final de la rampa.'
        length=f'{ramp.run_m:.2f}'.replace('.',',')
        return (f'<b style="font-size: 13px">{ramp.label}</b><br>Longitud: {length} m'
                f'<br>Alineación: {ALIGNMENTS[self._alignment]}')

    def _finish(self):
        self._stage='done'
        self._stop_counter()
        self.ctx.finish()

    on_enter=on_cancel=_finish


class RampRouteTool(RampRunTool):
    command_name='ARCHRAMPROUTE'
    add_route=AddRampRoute

    def start(self):
        self._points=[]
        super().start()

    def _parameters(self):
        return dict(alignment=self._alignment,railing_side=self._rail_side,handrail_side=self._handrail_side)

    def _geometry(self,points):
        return route_geometry(points,self._width_m,self._rise_m,self._factor,**self._parameters())

    def _next_point(self,point):
        self._geometry((*self._points,point))
        return point

    def _check_drawing(self):
        if _document(self.ctx) is not self._doc or self._doc.doc is not self._drawing:
            raise ValueError('Continúa en el dibujo de origen.')
        _check_modelspace(self._doc)

    def on_point(self,point):
        try:
            self._check_drawing()
            point=point2(point)
            if self._points:
                point=self._next_point(point)
            self._points.append(point)
            self.last_point=point
            if self._stage=='start':
                self._stage='end'
                self._start_counter()
            self._prompt()
        except (ValueError,ArithmeticError) as exc:
            _report(self.ctx,exc)

    def _prompt(self):
        count=len(self._points)
        if count==0:
            point='Indica el inicio del primer tramo inclinado'
        elif count%2:
            point='Indica el final del tramo inclinado'
        else:
            point='Indica el final del descanso y el inicio del siguiente tramo'
        finish=' · Esc para terminar' if count>=4 else ''
        self.prompt(f'Rampa con descanso. {point} [Tab: {ALIGNMENTS[self._alignment]}]{finish}.')

    def preview_segments(self,cursor):
        if not self._points:
            return ()
        points=(*self._points,cursor)
        try:
            center,outline,arrow,_,_=self._geometry(points)
        except (ValueError,ArithmeticError):
            if len(self._points)<2:
                return ()
            center,outline,arrow,_,_=self._geometry(self._points)
        return tuple((a,b) for a,b,_,_ in route_strokes(center,outline,arrow,self._factor,
                     self._width_m/self._factor,len(sides(self._rail_side)),self._variant))

    def _counter_text(self,cursor):
        try:
            _,_,_,samples,_=self._geometry((*self._points,cursor))
        except (ValueError,ArithmeticError):
            return 'Marca otro punto de la rampa.'
        sample=samples[-1]
        label=sample.label if len(self._points)%2 else 'Descanso plano'
        length=f'{sample.run_m:.2f}'.replace('.',',')
        return (f'<b style="font-size: 13px">{label}</b><br>Longitud: {length} m'
                f'<br>Alineación: {ALIGNMENTS[self._alignment]}')

    def cycle_wall_axis(self):
        previous=self._alignment
        self._alignment={0:1,1:-1,-1:0}[previous]
        try:
            if len(self._points)>1:
                self._realign(previous)
        except (ValueError,ArithmeticError) as exc:
            self._alignment=previous
            _report(self.ctx,exc)
        self._prompt()
        self._update_counter()
        return True

    def _realign(self,previous):
        self._geometry(self._points)

    def _completed_points(self):
        return self._points[:len(self._points)//2*2] if len(self._points)>=4 else ()

    def _commit(self):
        points=self._completed_points()
        if points:
            try:
                self._check_drawing()
                self.ctx.execute(self.add_route(self._doc,points,self._width_m,self._rise_m,self._factor,
                                                thickness_m=self._thickness_m,railing_height_m=self._rail_height_m,
                                                linked=self._linked,railing_kind=self._railing_kind,variant=self._variant,
                                                **self._parameters()))
            except (ValueError,ArithmeticError) as exc:
                _report(self.ctx,exc)
                return False
        return True

    def on_enter(self):
        if self._commit():
            self._finish()

    def on_cancel(self):
        # IngeCAD clears the active tool before Esc, but not when switching commands.
        if getattr(self.ctx.services,'tool',None) is not self:
            self._commit()
        self._finish()


class CurvedRampTool(RampRouteTool):
    command_name='ARCHRAMPCURVED'
    add_route=AddCurvedRamp

    def _apply_dimensions(self,values):
        super()._apply_dimensions(values[:8]+values[9:])
        self._radius_m=values[8] if len(values)>8 else MIN_INNER_RADIUS_M

    def _parameters(self):
        return dict(super()._parameters(),radius_m=self._radius_m)

    def _geometry(self,points):
        return curved_plan(points,self._width_m,self._rise_m,self._factor,**self._parameters())

    def _realign(self,previous):
        settings=dict(self._parameters(),alignment=previous)
        plan=curved_plan(self._points,self._width_m,self._rise_m,self._factor,**settings)
        points=resize_reference(self._points[0],plan.parts,self._width_m,self._factor,
                               self._alignment,self._radius_m)
        self._points=list(self._geometry(points).points)
        self.last_point=self._points[-1]

    def _completed_points(self):
        return self._points if len(self._points)>=3 else ()

    def _next_point(self,point):
        return self._geometry((*self._points,point)).points[-1]

    def _prompt(self):
        count=len(self._points)
        if count==0:
            point='Indica el inicio del primer tramo recto'
        elif count%2:
            point=('Indica el final del primer tramo recto' if count==1 else
                   'Indica el final del tramo recto sobre la tangente')
        else:
            radius=f'{self._radius_m:.2f}'.replace('.',',')
            point=f'Indica el final de la curva (radio interior {radius} m)'
        finish=' · Esc para terminar' if count>=3 else ''
        self.prompt(f'Rampa con tramo curvo. {point} [Tab: {ALIGNMENTS[self._alignment]}]{finish}.')

    def preview_segments(self,cursor):
        if not self._points:
            return ()
        try:
            plan=self._geometry((*self._points,cursor))
        except (ValueError,ArithmeticError):
            if len(self._points)<2:
                return ()
            plan=self._geometry(self._points)
        return tuple((a,b) for a,b,_,_ in preview_strokes(*curved_strokes(plan,self._factor,self._width_m/self._factor,self._variant)))

    def _counter_text(self,cursor):
        try:
            plan=self._geometry((*self._points,cursor))
        except (ValueError,ArithmeticError) as exc:
            return str(exc)
        label=plan.labels[-1][0]
        length=f'{plan.lengths[-1]:.2f}'.replace('.',',')
        radius=''
        if isinstance(plan.parts[-1],RampArc):
            inner=plan.parts[-1].radius*self._factor-self._width_m/2.
            radius=f'<br>Radio interior: {inner:.2f} m'.replace('.',',')
        return (f'<b style="font-size: 13px">{label}</b><br>Longitud: {length} m{radius}'
                f'<br>Alineación: {ALIGNMENTS[self._alignment]}')


class RampOutlineTool(Tool):
    """Pick the closed polyline a straight ramp adapts its outline to."""
    command_name='ARCHRAMPOUTLINE'
    entity_picker=True
    wants_selection=False
    modifies_selection=False

    def _window(self):
        # A tool's ctx is IngeCAD's ToolContext: no .host (that is the
        # PluginContext a command handler gets). The main window the
        # dialog stashed the pending ramp on is services.window, the
        # ToolController's window -- the same object as PluginContext.host.
        return getattr(self.ctx.services,'window',None)

    def _clear_pending(self):
        window=self._window()
        if window is not None:
            window._arquitectura_ramp_outline=None
        self._pending=None

    def start(self):
        self.name=self.command_name
        self._pending=None
        self._doc=None
        try:
            self._doc=_document(self.ctx)
            _check_modelspace(self._doc)
            pending=getattr(self._window(),'_arquitectura_ramp_outline',None)
            if not pending or pending.get('document') is not self._doc:
                raise ValueError(_t('Abre Modificar rampa y pulsa Adaptar a polilínea cerrada.'))
            self._pending=pending
            self.prompt(_t('Selecciona la polilínea cerrada con la forma de la rampa:'))
        except (ValueError,TypeError,AttributeError) as exc:
            _report(self.ctx,exc)
            self.ctx.finish()

    def on_point(self,point):
        try:
            if not self._pending:
                raise ValueError(_t('Abre Modificar rampa y pulsa Adaptar a polilínea cerrada.'))
            if _document(self.ctx) is not self._doc:
                raise ValueError(_t('Continúa en el dibujo de origen.'))
            picker=getattr(self.ctx.services,'pick_entity',None)
            entity=picker(point) if callable(picker) else None
            if entity is None or entity.doc is not self._doc.doc:
                raise ValueError(_t('Selecciona una polilínea cerrada existente.'))
            from .imageclip import polyline_vertices
            from dataclasses import replace
            from .edit_flights import EditFlight
            vertices=polyline_vertices(entity)
            ramp=self._pending['entity']
            if not ramp.is_alive or ramp.doc is not self._doc.doc:
                raise ValueError(_t('La rampa ya no está disponible.'))
            matrix=ramp.matrix44();inverse=matrix.copy();inverse.inverse()
            outline=tuple(tuple(inverse.transform((*p,0.)))[:2] for p in vertices)
            values=replace(self._pending['values'],outline=outline)
            self.ctx.execute(EditFlight(self._doc,ramp,self._pending['model'],values,
                                        stair=False,outline_exact=True,
                                        representation=self._pending['representation']))
            self._clear_pending()
            self.ctx.echo(_t('Rampa adaptada a la polilínea cerrada.'))
            self.ctx.finish()
        except (ValueError,TypeError,AttributeError) as exc:
            _report(self.ctx,exc)

    def on_enter(self):
        self._clear_pending()
        self.ctx.finish()

    def on_cancel(self):
        self._clear_pending()
        self.ctx.finish()
