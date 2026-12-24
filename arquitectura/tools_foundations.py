# SPDX-License-Identifier: GPL-3.0-or-later
from .textos import _t
from .tools_slabs import SlabTool
from .tools import _document,_report
from .actions import _check_modelspace
from .structure_catalog import take_dimensions
from .foundations import Foundation,AddFoundation,TYPES,DEFAULTS,strip
from .annotations import unit_factor
from .roofs import _point

class FoundationTool(SlabTool):
    command='ARCHFOUNDATION'
    def start(self):
        self.name=self.command;self._points=[];self.last_point=None;self._stage='done'
        try:
            self._doc=_document(self.ctx);_check_modelspace(self._doc);self._drawing=self._doc.doc
            values=take_dimensions(self.ctx,self.command,self._doc)
            if values is None:
                self.ctx.finish();self.ctx.echo(_t('Utiliza ARCHFOUNDATIONCATALOG para seleccionar el tipo y las dimensiones.'));return
            self._kind,self._depth,self._offset,self._width=values
            self._ask('strip' if self._kind==TYPES[1] else 'rectangle' if self._kind==TYPES[2] else 'points')
        except ValueError as exc:_report(self.ctx,exc);self.ctx.finish()
    def _ask(self,stage):
        super()._ask(stage)
        if stage=='strip':self.prompt('Zapata corrida: indica inicio del eje:' if not self._points else 'Indica el final del eje:')
        elif stage=='points':self.prompt('Cimentacion: primer vertice [Contorno/Rectangulo]:' if not self._points else 'Siguiente vertice [Quitar/Cerrar] (Intro cierra):')
    def _finish(self,points):
        self._check();self.ctx.execute(AddFoundation(self._doc,Foundation(tuple(points),self._kind,self._depth,self._offset)))
        self.ctx.echo(_t('Cimentacion inteligente creada en ARQ-CIMENTACIONES.'));self.on_cancel()
    def on_point(self,point):
        if self._stage!='strip':return super().on_point(point)
        try:
            self._check();p=_point(point)
            if self._points:self._finish(strip(self._points[0],p,self._width/unit_factor(self._doc)))
            else:self._points.append(p);self._ask('strip')
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)
    def on_option(self,text):
        if str(text).strip().upper() in ('E','ESPESOR'):return False
        return super().on_option(text)
    def preview_segments(self,cursor):
        if self._stage!='strip':return super().preview_segments(cursor)
        if not self._points:return []
        try:
            p=strip(self._points[0],_point(cursor),self._width/unit_factor(self._doc));return list(zip(p,p[1:]+p[:1]))
        except ValueError:return []
    def ortho_applies(self):return self._stage in ('strip','points')
