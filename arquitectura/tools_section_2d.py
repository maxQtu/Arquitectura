# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive assistants for manually drafted sections, reusing facade input."""
from __future__ import annotations
from .textos import _t

from .tools import _report
from .tools_elevation_2d import _ElevationTool
from .dimensions import _point
from . import annotations, section_2d as geo

# Small per-command session memory; no settings callbacks or drawing watchers.
_RECENT={}


def _numbers(answer,count=None):
    try:
        fields=answer.split(';')
        if count is not None and len(fields)!=count:raise ValueError
        return tuple(float(s.strip().replace(',','.')) for s in fields)
    except (ValueError,TypeError,AttributeError):
        raise ValueError('Introduce las medidas solicitadas separadas por punto y coma (;).') from None


class _SectionTool(_ElevationTool):
    modes=('izquierda','eje','derecha')
    drawing_class=geo.SectionDrawing
    material_layers=False
    hatch=True
    layer=geo.CUT_LAYER
    one_point=False
    default=''
    initial_mode=0
    input_prompt=''
    first_prompt=''
    second_prompt=''

    def start(self):
        self.stage='inactive';self.first=None;self.mode=self.initial_mode;self.materials=None
        if not self._prepare():return
        self.hatched=self.hatch and self.drawing.dxfversion>='AC1015'
        if self.material_layers:
            from .detail_materials import CATALOG_TEXT
            self.ctx.echo(_t('Materiales: ')+CATALOG_TEXT)
        answer=self.ctx.ask_text(self.input_prompt,_RECENT.get(self.command,self.default))
        if answer is None:self.ctx.finish();return
        try:
            self._read(answer)
            self.stage='first';self._show()
            self.answer=answer
        except (ValueError,TypeError,ArithmeticError) as exc:
            _report(self.ctx,exc);self.ctx.finish()

    def _show(self):
        prompt=self.first_prompt if self.stage=='first' else self.second_prompt
        options=f'Tab: {self.modes[self.mode]}'
        if self.hatch:options+=f'; Rayado(R): {"si" if self.hatched else "no"}'
        self.prompt(f'{prompt} [{options}; Intro: terminar]:')

    def cycle_elevation_option(self):
        # Inherits the already tested facade Tab guard, including focus scope.
        if self.stage not in ('first','second'):return False
        self.mode=(self.mode+1)%len(self.modes);self._show();return True

    def on_option(self,text):
        if (self.hatch and self.stage in ('first','second')
                and text.strip().casefold() in ('r','rayado')):
            if self.drawing.dxfversion<'AC1015':
                _report(self.ctx,'El formato DXF no admite HATCH.');return True
            self.hatched=not self.hatched;self._show();return True
        return False

    def on_point(self,point):
        if self.stage not in ('first','second'):return
        try:
            self._check();point=_point(point)
            if self.stage=='first' and not self.one_point:
                self.first=point;self.stage='second';self.last_point=point;self._show();return
            shape=self._shape(point)
            self.ctx.execute(self.drawing_class(self.doc,shape,self.factor,self.layer,self.hatched,materials=self.materials))
            _RECENT[self.command]=self.answer
            self._after(point)
            self.revision=self.doc.revision;self.stage='first';self.first=None;self.last_point=None;self._show()
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)

    def _after(self,point):pass

    def preview_segments(self,cursor):
        if self.stage!='second' and not (self.one_point and self.stage=='first'):return []
        try:return list(self._shape(_point(cursor)).segments)
        except (ValueError,TypeError,ArithmeticError):return []

    def on_enter(self):self.stage='inactive';self.ctx.finish()

    def on_cancel(self):self.stage='inactive';self.ctx.finish()


class SectionWallTool(_SectionTool):
    command='ARCHSECWALL'
    material_layers=True
    default='0,15'
    input_prompt='Espesores del muro o material:espesor, de izquierda a derecha (metros; separa con ;):'
    first_prompt='Indica la referencia del muro a nivel inferior o superior'
    second_prompt='Indica el otro nivel del muro (altura vertical)'

    def _read(self,answer):
        from .detail_materials import parse_layers
        self.values,mats=parse_layers(answer);geo._lengths(self.values,self.factor)
        self.materials=mats if any(m is not None for m in mats) else None

    def _shape(self,point):
        return geo.wall(self.first,point,self.values,self.factor,('left','center','right')[self.mode])


class SectionSlabTool(SectionWallTool):
    command='ARCHSECSLAB'
    modes=('hacia abajo','hacia arriba')
    default='0,05; 0,25'
    input_prompt='Capas de forjado: espesor o material:espesor desde la referencia (metros; separa con ;):'
    first_prompt='Indica el primer extremo de la referencia horizontal'
    second_prompt='Indica el segundo extremo (anchura horizontal)'

    def _shape(self,point):return geo.slab(self.first,point,self.values,self.factor,bool(self.mode))


class SectionFoundationTool(_SectionTool):
    command='ARCHSECFOUNDATION'
    one_point=True;initial_mode=1
    default='0,80; 0,40'
    input_prompt='Ancho; canto de la zapata rectangular (metros):'
    first_prompt='Indica la referencia en la cara superior de la zapata'

    def _read(self,answer):
        self.values=_numbers(answer,2);geo._lengths(self.values,self.factor)

    def _shape(self,point):
        return geo.foundation(point,*self.values,self.factor,('left','center','right')[self.mode])


class SectionStairTool(_SectionTool):
    command='ARCHSECSTAIR'
    modes=('con losa esquematica','solo peldanos')
    default='16; 0,15'
    input_prompt='Numero de contrahuellas; espesor vertical de losa (metros):'
    first_prompt='Indica el punto inicial del tramo a nivel de suelo'
    second_prompt='Indica el extremo del tramo al otro nivel (desarrollo horizontal y desnivel)'

    def _read(self,answer):
        n,t=_numbers(answer,2)
        if not 2<=n<=geo.MAX_RISERS or not n.is_integer():
            raise ValueError('Indica entre 2 y 200 contrahuellas enteras.')
        self.risers=int(n);self.thickness=t;geo._lengths((t,),self.factor)

    def _shape(self,point):return geo.stair(self.first,point,self.risers,self.thickness,self.factor,self.mode==0)

    def _after(self,point):
        rise=abs(point[1]-self.first[1])*self.factor/self.risers
        run=abs(point[0]-self.first[0])*self.factor/(self.risers-1)
        self.ctx.echo(_t('{a0} contrahuellas de {a1:.4f} m; {a2} huellas de {a3:.4f} m.', a0=self.risers, a1=rise, a2=self.risers - 1, a3=run))


class SectionRoofTool(SectionWallTool):
    command='ARCHSECROOF'
    modes=('bajo la pendiente','sobre la pendiente')
    default='0,05; 0,20'
    input_prompt='Capas de cubierta: espesor o material:espesor perpendicular a la pendiente (metros; separa con ;):'
    first_prompt='Indica el primer extremo de la pendiente'
    second_prompt='Indica el segundo extremo de la pendiente'

    def _shape(self,point):return geo.roof(self.first,point,self.values,self.factor,bool(self.mode))


class SectionOpeningTool(_SectionTool):
    command='ARCHSECOPENING'
    modes=('ventana','puerta','hueco sin marco')
    layer=geo.OPEN_LAYER;one_point=True;hatch=False
    default='0,30; 0,90; 1,20; 0,07'
    input_prompt='Espesor de muro; antepecho; altura de hueco; profundidad de marco (metros). Para puerta desde suelo, antepecho 0:'
    first_prompt='Indica cara izquierda del muro a nivel de suelo'

    def _read(self,answer):
        self.values=_numbers(answer,4)
        geo.opening((0,0),*self.values,self.factor)

    def _shape(self,point):return geo.opening(point,*self.values,self.factor,('window','door','opening')[self.mode])


class SectionMarkerTool(_SectionTool):
    command='ARCHSECMARK'
    modes=('vista a la izquierda del recorrido','vista a la derecha del recorrido')
    layer=geo.MARK_LAYER;hatch=False
    default='A-A'
    input_prompt='Referencia del corte (ejemplo A-A):'
    first_prompt='Indica el primer extremo de la linea de corte'
    second_prompt='Indica el segundo extremo de la linea de corte'

    def _read(self,answer):
        self.label=answer.strip();self.paper_unit=annotations.working_scale(self.doc)/(1000*self.factor)
        if not 1<=len(self.label)<=24 or not self.label.isprintable():
            raise ValueError('Indica de 1 a 24 caracteres para la referencia de corte.')

    def _shape(self,point):
        return geo.cut_marker(self.first,point,self.label,self.paper_unit,self.factor,bool(self.mode))

    def _side_mode(self,cursor):
        # The mouse itself says which way the section looks: left of the
        # A -> B direction is mode 0, right is mode 1.
        ax,ay=self.first;bx,by=self.second
        cross=(bx-ax)*(cursor[1]-ay)-(by-ay)*(cursor[0]-ax)
        return 0 if cross>=0 else 1

    def _show(self):
        if self.stage=='side':
            self.prompt('Mueve el ratón al lado hacia el que mira la sección y haz clic para confirmar:')
        else:
            super()._show()

    def on_point(self,point):
        if self.stage=='second':
            try:
                self._check();point=_point(point)
                geo.cut_marker(self.first,point,self.label,self.paper_unit,self.factor)
            except (ValueError,TypeError,ArithmeticError) as exc:
                _report(self.ctx,exc);return
            self.second=point;self.stage='side';self.last_point=point;self._show();return
        if self.stage=='side':
            try:
                self._check();point=_point(point)
                self.mode=self._side_mode(point)
                shape=geo.cut_marker(self.first,self.second,self.label,self.paper_unit,self.factor,bool(self.mode))
                self.ctx.execute(self.drawing_class(self.doc,shape,self.factor,self.layer,self.hatched,materials=self.materials))
                _RECENT[self.command]=self.answer
                self.revision=self.doc.revision;self.stage='first';self.first=None;self.second=None;self.last_point=None;self._show()
            except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)
            return
        super().on_point(point)

    def preview_segments(self,cursor):
        if self.stage=='side':
            try:
                cursor=_point(cursor)
                shape=geo.cut_marker(self.first,self.second,self.label,self.paper_unit,self.factor,bool(self._side_mode(cursor)))
                return list(shape.segments)
            except (ValueError,TypeError,ArithmeticError):return []
        return super().preview_segments(cursor)
