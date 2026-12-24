# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive 2D facade drafting: explicit picks and cheap previews."""
from __future__ import annotations
from .textos import _t

from tools.base import Tool
from .tools import _document, _default_scale, _report, _positive
from .actions import _check_modelspace
from .dimensions import _point
from .dimension_chains import Axis, sweep_points
from . import elevation_2d as geo, helplines
from .tools_helplines import _HelpBaseTool


class _ElevationTool(Tool):
    command=''

    def _prepare(self):
        self.name=self.command
        self.last_point=None
        try:
            self.doc=_document(self.ctx)
            self.drawing=self.doc.doc
            _check_modelspace(self.doc)
            self.factor=_default_scale(self.ctx,self.doc)
            if self.factor is None:
                self.ctx.finish();return False
            from .tools_lines import _install_wall_axis_tab
            _install_wall_axis_tab(getattr(self.ctx.services,'window',None))
            self.revision=self.doc.revision
            return True
        except ValueError as exc:
            _report(self.ctx,exc);self.ctx.finish();return False

    def _check(self):
        if (_document(self.ctx) is not self.doc or self.doc.doc is not self.drawing
                or self.doc.revision!=self.revision):
            raise ValueError('El dibujo ha cambiado. Cancela y repite el comando.')
        _check_modelspace(self.doc)

    def on_cancel(self):self.ctx.finish()

    def ortho_applies(self):return False

    def on_key(self,key):return self.cycle_elevation_option() if key=='Tab' else False

    def cycle_elevation_option(self):return False

    def _guide_preview(self,placements):
        # Same viewport clipping as the existing XLINE tools, not huge
        # proxies that inflate the redraw. No source geometry is read here.
        rect=_HelpBaseTool._preview_rect(self)
        if rect is None:
            # Headless/no viewport fallback uses the guide's legacy length.
            rect=None
        return [seg for p,v in placements
                if (seg:=helplines.visible_help_segment(self.doc,p,v,rect)) is not None]


class ProjectionTool(_ElevationTool):
    command='ARCHELEVPROJECT'
    sweep=False

    def start(self):
        self.stage='inactive';self.axis=None;self.points=[];self.stations=();self.developed=False
        if self._prepare():
            self.stage='first'
            self.prompt('Indica el inicio del barrido de fachada:' if self.sweep else 'Indica el primer punto del eje de fachada:')

    def _placing(self):
        self.stage='place';self.last_point=None
        self.prompt('Indica el origen horizontal del alzado [Tab: proyección directa]:' if self.developed else
                    'Clic o Intro para crear auxiliares perpendiculares [Tab: trasladar a horizontal]:')

    def cycle_elevation_option(self):
        if self.stage!='place':return False
        self.developed=not self.developed;self._placing();return True

    def on_point(self,point):
        try:
            self._check();point=_point(point)
            if self.stage=='first':
                self.points=[point];self.stage='second';self.last_point=point
                self.prompt('Indica el final del barrido de fachada:' if self.sweep else 'Indica el segundo punto del eje de fachada:')
            elif self.stage=='second':
                axis=Axis.from_points(self.points[0],point,self.factor)
                points=sweep_points(self.doc,axis) if self.sweep else (self.points[0],point)
                stations=geo.projection_stations(axis,points)
                if not stations:
                    raise ValueError('No se han encontrado cruces. Traza el barrido sobre la geometría de planta.')
                self.axis=axis;self.points=list(points);self.stations=stations;self.last_point=point
                if self.sweep:self._placing()
                else:
                    self.stage='points';self.prompt('Marca más puntos de planta. Intro para preparar las proyecciones:')
            elif self.stage=='points':
                stations=geo.projection_stations(self.axis,(*self.points,point))
                # Store only the deduplicated station points; bounded memory
                # even if the user repeatedly clicks the same witness.
                self.points=[self.axis.point(s) for s in stations];self.stations=stations
                self.last_point=point
            elif self.stage=='place':self._commit(point if self.developed else None)
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)

    def _commit(self,origin):
        self._check()
        cmd=geo.ProjectionGuides(self.doc,geo.projection_placements(self.axis,self.stations,origin))
        self.ctx.execute(cmd)
        self.ctx.echo(_t('Auxiliares de alzado creadas: {a0}.', a0=len(cmd.entities)))
        self.stage='inactive';self.ctx.finish()

    def on_enter(self):
        try:
            if self.stage=='points':self._check();self._placing()
            elif self.stage=='place' and not self.developed:self._commit(None)
            elif self.stage in ('first','second'):self.ctx.finish()
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)

    def preview_segments(self,cursor):
        try:
            if self.stage=='second':return [(self.points[0],_point(cursor))]
            if self.stage in ('points','place'):
                origin=_point(cursor) if self.stage=='place' and self.developed else None
                return self._guide_preview(geo.projection_placements(self.axis,self.stations,origin))
        except (ValueError,TypeError,ArithmeticError,AttributeError):pass
        return []


class ProjectionSweepTool(ProjectionTool):
    command='ARCHELEVSWEEP';sweep=True


class ElevationLevelsTool(_ElevationTool):
    command='ARCHELEVLEVELS'

    def start(self):
        self.stage='inactive'
        if not self._prepare():return
        answer=self.ctx.ask_text('Cotas respecto al nivel 0,00 en metros (separa con ;):','0; 0,90; 2,10; 3,00')
        if answer is None:self.ctx.finish();return
        try:
            self.values=tuple(float(s.strip().replace(',','.')) for s in answer.split(';') if s.strip())
            geo.level_placements((0,0),self.values,self.factor)
            self.stage='place';self.prompt('Indica el punto de cota 0,00 del alzado:')
        except ValueError as exc:_report(self.ctx,exc);self.ctx.finish()

    def on_point(self,point):
        if self.stage!='place':return
        try:
            self._check();cmd=geo.ProjectionGuides(self.doc,geo.level_placements(point,self.values,self.factor))
            self.ctx.execute(cmd);self.ctx.echo(_t('Niveles auxiliares creados: {a0}.', a0=len(cmd.entities)))
            self.stage='inactive';self.ctx.finish()
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)

    def on_enter(self):self.ctx.finish()

    def preview_segments(self,cursor):
        if self.stage!='place':return []
        try:return self._guide_preview(geo.level_placements(cursor,self.values,self.factor))
        except (ValueError,TypeError,ArithmeticError,AttributeError):return []


class ElevationOpeningTool(_ElevationTool):
    command='ARCHELEVOPENING'
    modes=('window','door','opening')

    def start(self):
        self.stage='inactive';self.first=None;self.mode=0
        if not self._prepare():return
        # One small input for both vertical dimensions. Defaults are explicitly
        # shown/editable; no inference from the floor plan.
        answer=self.ctx.ask_text('Antepecho; altura de hueco (metros). Ej.: 0,90; 1,20','0,90; 1,20')
        if answer is None:self.ctx.finish();return
        try:
            parts=answer.split(';')
            if len(parts)!=2:raise ValueError('Introduce antepecho y altura separados por ;.')
            self.sill,self.height=geo.validate_levels(*(float(p.strip().replace(',','.')) for p in parts))
            self.stage='first';self._show()
        except ValueError as exc:_report(self.ctx,exc);self.ctx.finish()

    def _show(self):
        mode=('Ventana 2 hojas','Puerta 1 hoja','Hueco sin marco')[self.mode]
        # Door/window style changes only representation, not the explicitly
        # entered dimensions. This is shown in every prompt.
        prompt='Indica la primera jamba a nivel de suelo' if self.stage=='first' else 'Indica la segunda jamba (anchura horizontal)'
        self.prompt(f'{prompt} [{mode}; Tab: tipo; antepecho {self.sill:g} m; altura {self.height:g} m]:')

    def cycle_elevation_option(self):
        if self.stage not in ('first','second'):return False
        self.mode=(self.mode+1)%len(self.modes);self._show();return True

    def _segments(self,second):
        return geo.opening_segments(self.first,second,self.sill,self.height,self.factor,
                                    self.modes[self.mode],1 if self.mode==1 else 2)

    def on_point(self,point):
        try:
            self._check();point=_point(point)
            if self.stage=='first':self.first=point;self.stage='second';self.last_point=point;self._show()
            elif self.stage=='second':
                self.ctx.execute(geo.ElevationLines(self.doc,self._segments(point),geo.OPEN_LAYER))
                self.revision=self.doc.revision;self.stage='first';self.first=None;self.last_point=None;self._show()
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)

    def on_enter(self):self.ctx.finish()

    def preview_segments(self,cursor):
        if self.stage!='second':return []
        try:return list(self._segments(_point(cursor)))
        except (ValueError,TypeError,ArithmeticError):return []


class ElevationFromPlanTool(_ElevationTool):
    command='ARCHELEVFROMPLAN'

    def start(self):
        self.stage='inactive';self.entity_picker=True;self.source=None;self.mode=0
        if self._prepare():
            self.stage='source';self.prompt('Selecciona un trazo de puerta o ventana de Arquitectura en planta (también emplazada):')

    def _show(self):
        r=self.source
        self.prompt(f'Coloca la jamba izquierda a nivel de suelo [Tab: {"solo hueco" if self.mode else "carpintería"}; antepecho {r.sill:g} m; altura {r.height:g} m]:')

    def cycle_elevation_option(self):
        if self.stage!='place':return False
        self.mode=1-self.mode;self._show();return True

    def _segments(self,point):
        x,y=_point(point);r=self.source
        return geo.opening_segments((x,y),(x+r.width,y),r.sill,r.height,self.factor,
                                    'opening' if self.mode else r.kind,1 if r.kind=='door' else 2)

    def on_point(self,point):
        try:
            self._check();point=_point(point)
            if self.stage=='source':
                pick=getattr(self.ctx.services,'pick_tolerance',None)
                if not callable(pick):raise ValueError('No está disponible la tolerancia de selección del visor.')
                self.source=geo.pick_opening(self.doc,point,pick(),self.factor)
                self.stage='place';self.entity_picker=False;self._show()
            elif self.stage=='place':
                self.ctx.execute(geo.ElevationLines(self.doc,self._segments(point),geo.OPEN_LAYER))
                self.revision=self.doc.revision;self._show()
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)

    def on_enter(self):self.ctx.finish()

    def preview_segments(self,cursor):
        if self.stage!='place':return []
        try:return list(self._segments(cursor))
        except (ValueError,TypeError,ArithmeticError):return []


class ElevationSlabTool(_ElevationTool):
    command='ARCHELEVSLAB'

    def start(self):
        self.stage='inactive';self.above=False;self.first=None
        if not self._prepare():return
        answer=self.ctx.ask_text('Canto del forjado en metros:','0,30')
        if answer is None:self.ctx.finish();return
        try:self.thickness=_positive(answer);self.stage='first';self._show()
        except ValueError as exc:_report(self.ctx,exc);self.ctx.finish()

    def _show(self):
        message='Indica el primer extremo de la línea de forjado' if self.stage=='first' else 'Indica el segundo extremo horizontal'
        self.prompt(f'{message} [Tab: canto {"hacia arriba" if self.above else "hacia abajo"}]:')

    def cycle_elevation_option(self):
        if self.stage not in ('first','second'):return False
        self.above=not self.above;self._show();return True

    def _segments(self,point):return geo.slab_segments(self.first,point,self.thickness,self.factor,self.above)

    def on_point(self,point):
        try:
            self._check();point=_point(point)
            if self.stage=='first':self.first=point;self.stage='second';self.last_point=point;self._show()
            elif self.stage=='second':
                self.ctx.execute(geo.ElevationLines(self.doc,self._segments(point)))
                self.revision=self.doc.revision;self.stage='first';self.first=None;self.last_point=None;self._show()
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)

    def on_enter(self):self.ctx.finish()

    def preview_segments(self,cursor):
        if self.stage!='second':return []
        try:return list(self._segments(cursor))
        except (ValueError,TypeError,ArithmeticError):return []


class ElevationClearTool(_ElevationTool):
    command='ARCHELEVCLEAR'

    def start(self):
        # No units needed for removal. Clear only explicitly tagged guides;
        # ordinary help lines, native elevation geometry and source DXFs stay.
        self.name=self.command
        try:
            doc=_document(self.ctx);cmd=geo.clear_guides(doc)
            if cmd is not None:self.ctx.execute(cmd)
            self.ctx.echo(_t('Auxiliares de alzado eliminadas: {a0}.', a0=len(cmd.entities) if cmd else 0))
        except ValueError as exc:_report(self.ctx,exc)
        self.ctx.finish()
