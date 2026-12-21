# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand tools for construction material outlines, bands and break marks."""
from .textos import _t
from .tools import _report
from .tools_elevation_2d import _ElevationTool
from .tools_section_2d import _SectionTool
from . import detail_2d as geo, detail_materials as mats, annotations, section_2d
from .dimension_chains import Axis
from .dimensions import _point

_RECENT={}


def _scale(value):
    v=float(value.strip().replace(',','.'))
    if not .1<=v<=100:raise ValueError('Escala de trama de 0,1 a 100.')
    return v


class _MaterialPathTool(_ElevationTool):
    area=False
    preset=None
    modes=('izquierda','eje','derecha')
    default='ladrillo; 0,12; 1'
    min_points=2

    def start(self):
        self.stage='inactive';self.points=[];self.mode=0;self.last_point=None
        if not self._prepare():return
        self.hatched=self.drawing.dxfversion>='AC1015'
        if self.preset is None:self.ctx.echo(_t('Materiales: ')+mats.CATALOG_TEXT)
        prompt=('Material; escala de trama opcional (1 por defecto):' if self.area else
                'Espesor en metros; escala de trama opcional (1 por defecto):' if self.preset else
                'Material; espesor en metros; escala de trama opcional (1 por defecto):')
        answer=self.ctx.ask_text(prompt,_RECENT.get(self.command,self.default))
        if answer is None:self.ctx.finish();return
        try:
            fields=answer.split(';')
            if not self.preset:
                self.material=mats.material(fields.pop(0))
            else:self.material=mats.material(self.preset)
            if not self.area:
                self.thickness=float(fields.pop(0).strip().replace(',','.'))
                section_2d._lengths((self.thickness,),self.factor)
            if len(fields)>1:raise ValueError('Demasiados parametros.')
            self.scale=_scale(fields[0]) if fields else 1.
            self.answer=answer;self.stage='points';self._show()
        except (ValueError,TypeError,ArithmeticError,IndexError) as exc:
            _report(self.ctx,exc);self.ctx.finish()

    def _show(self):
        rayado='si' if self.hatched else 'no'
        self.prompt(f'{self.material.label}: {len(self.points)} puntos. Indica otro punto '
                    f'[Tab: {self.modes[self.mode]}; U: retirar ultimo; R: rayado {rayado}; Intro: confirmar/terminar]:')

    def cycle_elevation_option(self):
        if self.stage!='points':return False
        self.mode=(self.mode+1)%len(self.modes);self._show();return True

    def on_option(self,text):
        if self.stage!='points':return False
        option=text.strip().casefold()
        if option in ('u','deshacer'):
            if self.points:self.points.pop()
            self.last_point=self.points[-1] if self.points else None
        elif option in ('r','rayado'):
            if self.drawing.dxfversion<'AC1015':
                _report(self.ctx,'El formato DXF no admite HATCH.');return True
            self.hatched=not self.hatched
        else:return False
        self._show();return True

    def on_point(self,point):
        if self.stage!='points':return
        try:
            self._check();point=_point(point)
            if len(self.points)>=geo.MAX_POINTS:raise ValueError('Maximo 128 puntos. Confirma el elemento.')
            if self.points:Axis.from_points(self.points[-1],point,self.factor)
            # Area users may close by clicking the original point (no doubled
            # last vertex). Otherwise Enter closes it without an extra click.
            if self.area and len(self.points)>=3 and point==self.points[0]:
                self.on_enter();return
            self.points.append(point);self.last_point=point;self._show()
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)

    def _shape(self,points,validate=True):
        if self.area:return geo.area(points,self.factor,validate)
        return geo.band(points,self.thickness,self.factor,('left','center','right')[self.mode],validate)

    def preview_segments(self,cursor):
        if self.stage!='points' or not self.points:return []
        try:
            p=_point(cursor);points=tuple(self.points)
            if p!=points[-1] and (not self.area or p!=points[0]) and len(points)<geo.MAX_POINTS:
                points=(*points,p)
            if len(points)<self.min_points:return list(zip(points,points[1:]))
            return list(self._shape(points,False).segments)
        except (ValueError,TypeError,ArithmeticError):return list(zip(self.points,self.points[1:]))

    def on_enter(self):
        if self.stage!='points':return
        if not self.points:self.on_cancel();return
        try:
            self._check()
            shape=self._shape(self.points)
            angle=(0.,90.,45.,135.)[self.mode] if self.area else Axis.from_points(*self.points[:2],self.factor).angle
            cmd=geo.DetailDrawing(self.doc,shape,self.factor,geo.DETAIL_LAYER,self.hatched,
                                  materials=(self.material,),material_scale=self.scale,material_angle=angle)
            self.ctx.execute(cmd)
            _RECENT[self.command]=self.answer
            self.revision=self.doc.revision;self.points=[];self.last_point=None;self._show()
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)

    def on_cancel(self):
        self.stage='inactive';self.points=[];self.last_point=None;self.ctx.finish()


class MaterialBandTool(_MaterialPathTool):
    command='ARCHDETAILBAND'


class InsulationBandTool(_MaterialPathTool):
    command='ARCHDETAILINSULATION';preset='lana mineral';default='0,08; 1'


class MembraneBandTool(_MaterialPathTool):
    command='ARCHDETAILMEMBRANE';preset='impermeabilizacion';default='0,004; 1'


class MaterialAreaTool(_MaterialPathTool):
    command='ARCHDETAILAREA';area=True;min_points=3;default='hormigon; 1'
    modes=('trama 0 grados','trama 90 grados','trama 45 grados','trama 135 grados')


class DetailBreakTool(_SectionTool):
    command='ARCHDETAILBREAK';layer=geo.BREAK_LAYER;hatch=False
    drawing_class=geo.DetailDrawing
    modes=('zigzag normal','zigzag invertido')
    first_prompt='Indica el primer extremo de la rotura'
    second_prompt='Indica el segundo extremo de la rotura'

    def start(self):
        self.stage='inactive';self.first=None;self.mode=0;self.materials=None;self.hatched=False;self.answer=''
        if not self._prepare():return
        try:
            self.paper_unit=annotations.working_scale(self.doc)/(1000*self.factor)
            self.stage='first';self._show()
        except (ValueError,TypeError,ArithmeticError) as exc:
            _report(self.ctx,exc);self.ctx.finish()

    def _shape(self,point):
        return geo.break_symbol(self.first,point,self.paper_unit,self.factor,bool(self.mode))
