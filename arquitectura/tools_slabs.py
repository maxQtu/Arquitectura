# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw an independent slab by vertices, rectangle or existing contour."""
from .textos import _t
import math
from dataclasses import replace
from tools.base import Tool
from .tools import _document,_report
from .actions import _check_modelspace
from .roofs import _point,roof_polyline_points
from .slabs import Slab, AddSlab, EditSlab, DEFAULT_TYPES, checked_type, slab_from_entity, checked_pavement, DEFAULT_PAVEMENT_M
from .slab_grades import Grade


class SlabTool(Tool):
    command='ARCHSLAB'
    initial_stage='points'
    subject='forjado'
    point_options='Contorno/Rectángulo/Espesor/Pavimento'

    def start(self):
        self.name=self.command; self._points=[]; self.last_point=None; self._stage='done'
        self._bulges=[]
        self._arc_middle=None
        self._grade=Grade()
        self._pending_slab=None
        try:
            self._doc=_document(self.ctx); _check_modelspace(self._doc)
            self._drawing=self._doc.doc
            self._configure()
            self._ask(self.initial_stage)
        except ValueError as exc: _report(self.ctx,exc); self.ctx.finish()

    def _check(self):
        if _document(self.ctx) is not self._doc or self._doc.doc is not self._drawing:
            raise ValueError('Continúa en el dibujo original.')
        _check_modelspace(self._doc)

    def _configure(self):
        from .structure_catalog import take_dimensions
        values=take_dimensions(self.ctx,self.command,self._doc) or DEFAULT_TYPES[0]
        self._type,self._depth=checked_type(*values[:2])
        self._pavement=checked_pavement(values[2] if len(values)>2 else 0.)
        if len(values)>3:
            self._grade=values[3].checked()

    def _ask_thickness(self):
        value=self.ctx.ask_text('Espesor del forjado (m)',str(self._depth))
        if value is not None:
            self._type,self._depth=checked_type(self._type,float(value.replace(',','.')))
        self._ask('points')
        return True

    def _ask(self,stage):
        self._stage=stage
        self.entity_picker=stage=='contour'
        self.last_point=self._points[-1] if self._points else None
        if stage=='contour':
            self.prompt('Selecciona una polilínea cerrada con rectas o arcos [Puntos/Rectángulo]:')
        elif stage=='rectangle':
            self.prompt('Indica la esquina opuesta:' if self._points else
                        'Indica la primera esquina [Polígono/Contorno]:')
        elif stage=='arc':
            self.prompt('Indica un punto por el que pasa el arco [Recta/Quitar]:')
        elif stage=='arc_end':
            self.last_point=self._arc_middle
            self.prompt('Indica el final del arco [Recta/Quitar/Cerrar]:')
        elif not self._points:
            self.prompt(f'Primer vértice del {self.subject} [{self.point_options}]:')
        else:
            self.prompt(f'Siguiente vértice del {self.subject} [Arco/Quitar/Cerrar] (Intro cierra):')

    def _finish(self,points,bulges=()):
        self._check()
        slab=Slab(tuple(points),self._type,self._depth,bulges=tuple(bulges),
                  pavement_m=self._pavement,grade=self._grade).checked()
        if self._grade.kind=='slope':
            self._pending_slab=slab
            self._stage='slope-first'
            self.entity_picker=False
            self.last_point=None
            self.prompt('Marca el primer punto del sentido de la pendiente, desde la cota inicial:')
            return
        self._place(slab)

    def _place(self,slab):
        cmd=AddSlab(self._doc,slab)
        self.ctx.execute(cmd)
        self.ctx.echo(_t('Forjado {a0}: {a1:.3f} m, en ARQ-FORJADOS.', a0=self._type, a1=self._depth))
        self.on_cancel()

    @staticmethod
    def _rect(a,b):
        return (a,(b[0],a[1]),b,(a[0],b[1]))

    def on_point(self,point):
        from .slab_openings import three_point_bulge

        if self._stage=='done':
            return
        try:
            self._check()
            if self._stage=='slope-first':
                self.last_point=_point(point)
                self._stage='slope-last'
                self.prompt('Marca el segundo punto del sentido de la pendiente, hacia la cota final:')
                return
            if self._stage=='slope-last':
                x,y=_point(point)
                a,b=self.last_point
                grade=replace(self._grade,direction=(x-a,y-b)).checked()
                self._place(replace(self._pending_slab,grade=grade))
                return
            if self._stage=='contour':
                pick=getattr(self.ctx.services,'pick_entity',None)
                entity=pick(point) if callable(pick) else None
                vertices=roof_polyline_points(self._doc,entity,with_bulges=True)
                points,bulges=zip(*vertices)
                self._finish(points,bulges)
                return
            p=_point(point)
            if self._stage=='rectangle':
                if self._points:
                    self._finish(self._rect(self._points[0],p))
                else:
                    self._points.append(p)
                    self._ask('rectangle')
                return
            if self._points and math.dist(p,self._points[-1])<=1e-9:
                raise ValueError('Indica otro punto del contorno.')
            if self._stage=='arc':
                self._arc_middle=p
                self._ask('arc_end')
                return
            closing=len(self._points)>=2 and math.dist(p,self._points[0])<=1e-9
            if closing:
                p=self._points[0]
            bulge=three_point_bulge(self._points[-1],self._arc_middle,p) if self._stage=='arc_end' else 0.
            if closing:
                self._finish(self._points,(*self._bulges,bulge))
                return
            if len(self._points)>=512:
                raise ValueError('Máximo 512 vértices por contorno.')
            if self._points:
                self._bulges.append(bulge)
            self._points.append(p)
            self._arc_middle=None
            self._ask('points')
        except (ValueError,TypeError,ArithmeticError) as exc:
            _report(self.ctx,exc)

    def on_option(self,text):
        option=str(text).strip().lstrip('_').upper()
        if self._stage=='done': return False
        if self._stage in ('slope-first','slope-last'):
            return False
        if not self._points and option in ('P','POLIGONO','POLÍGONO','PUNTOS','POLILINEA','POLILÍNEA'):
            self._ask('points'); return True
        if not self._points and option in ('C','CONTORNO'):
            self._ask('contour'); return True
        if not self._points and option in ('R','RECTANGULO','RECTÁNGULO'):
            self._ask('rectangle'); return True
        if not self._points and self._stage=='points' and option in ('E','ESPESOR'):
            try:
                self._check()
                return self._ask_thickness()
            except (ValueError,TypeError,ArithmeticError) as exc:
                _report(self.ctx,exc)
                return True
        if self._stage=='rectangle' and self._points and option in ('Q','QUITAR','U','UNDO'):
            self._points.clear()
            self._ask('rectangle')
            return True
        if self.command=='ARCHSLAB' and not self._points and self._stage=='points' and option in ('PAV','PAVIMENTO'):
            try:
                self._check()
                value=self.ctx.ask_text('Espesor de pavimento (cm; 0 desactiva)',str((self._pavement or DEFAULT_PAVEMENT_M)*100))
                if value is not None:self._pavement=checked_pavement(float(value.replace(',','.'))/100.)
                self._ask('points')
            except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)
            return True
        if self._points and self._stage in ('points','arc','arc_end'):
            if option in ('A','ARCO','ARC'):
                self._arc_middle=None
                self._ask('arc')
                return True
            if option in ('R','RECTA','LINEA','LÍNEA'):
                self._arc_middle=None
                self._ask('points')
                return True
            if option in ('Q','QUITAR','U','UNDO'):
                if self._stage=='arc_end':
                    self._arc_middle=None
                    self._ask('arc')
                elif self._stage=='arc':
                    self._ask('points')
                else:
                    self._points.pop()
                    if self._bulges:
                        self._bulges.pop()
                    self._ask('points')
                return True
            if option in ('C','CERRAR','CLOSE'):
                self.on_enter()
                return True
        return False

    def on_enter(self):
        if self._stage in ('slope-first','slope-last'):
            return
        if self._stage=='arc_end' and len(self._points)>=2:
            self.on_point(self._points[0])
        elif self._stage=='points' and self._points:
            try:
                self._finish(self._points,(*self._bulges,0.))
            except ValueError as exc:
                _report(self.ctx,exc)
        elif self._stage in ('arc','arc_end'):
            _report(self.ctx,ValueError('Completa el arco del contorno.'))
        elif self._stage=='points':
            self.on_cancel()
        elif self._stage=='contour':
            self._ask('points')
        elif self._stage!='done':
            _report(self.ctx,ValueError('Completa el contorno.'))

    def _drawn_edges(self):
        from .slab_openings import arc_points
        for a,b,bulge in zip(self._points,self._points[1:],self._bulges):
            pts=arc_points(a,b,bulge)
            yield from zip(pts,pts[1:])

    def drawn_segments(self):
        return [(*a,*b) for a,b in self._drawn_edges()]

    def preview_segments(self,cursor):
        from .slab_openings import arc_points, three_point_bulge
        if self._stage in ('slope-first','slope-last'):
            ring=self._pending_slab.footprint
            lines=list(zip(ring,ring[1:]+ring[:1]))
            if self._stage=='slope-last' and self.last_point!=tuple(cursor[:2]):
                lines.append((self.last_point,tuple(cursor[:2])))
            return lines
        if not self._points or self._stage not in ('points','arc','arc_end','rectangle'):
            return []
        if self._stage=='rectangle':
            pts=self._rect(self._points[0],_point(cursor))
            return [(a,b) for a,b in zip(pts,pts[1:]+pts[:1]) if math.dist(a,b)>1e-9]
        out=list(self._drawn_edges())
        try:
            p=_point(cursor)
            a=self._points[-1]
            if self._stage=='arc_end':
                pts=arc_points(a,p,three_point_bulge(a,self._arc_middle,p))
                out.extend(zip(pts,pts[1:]))
            elif p!=a:
                out.append((a,p))
            if self._stage!='arc' and len(self._points)>=2 and p!=self._points[0]:
                out.append((p,self._points[0]))
        except (ValueError,TypeError,ArithmeticError):
            pass
        return out


    def ortho_applies(self):
        return self._stage=='points'

    def on_cancel(self):
        self._stage='done'
        self._points=[]
        self._bulges=[]
        self._arc_middle=None
        self._pending_slab=None
        self.last_point=None
        self.entity_picker=False
        self.ctx.finish()


class EditSlabTool(Tool):
    command='ARCHSLABEDIT'; entity_picker=True

    def start(self):
        self.name=self.command
        try: self._doc=_document(self.ctx); _check_modelspace(self._doc); self.prompt('Selecciona el forjado inteligente que deseas modificar:')
        except ValueError as exc: _report(self.ctx,exc); self.ctx.finish()

    def on_point(self,point):
        try:
            if _document(self.ctx) is not self._doc: raise ValueError('Continua en el dibujo original.')
            e=self.ctx.services.pick_entity(point); slab=slab_from_entity(self._doc,e)
            self.ctx.finish()
            edit_slab_dialog(self.ctx,self._doc,e)
        except (ValueError,TypeError,ArithmeticError) as exc: _report(self.ctx,ValueError(str(exc)))


def edit_slab_dialog(ctx,document,entity,*,edge_only=False):
    from PySide6.QtWidgets import (QDialog,QFormLayout,QSpinBox,QDoubleSpinBox,
                                   QDialogButtonBox,QMessageBox,QPushButton,QWidget,QCheckBox)
    from .slabs import EditSlabEdge, _unlocked

    _check_modelspace(document)
    slab=slab_from_entity(document,entity)
    _unlocked(document.doc,entity.dxf.layer)
    parent=getattr(ctx,'host',None) or getattr(getattr(ctx,'services',None),'window',None)
    dialog=QDialog(parent if isinstance(parent,QWidget) else None)
    dialog.setWindowTitle(_t('Borde de forjado') if edge_only else _t('Modificar forjado inteligente'))
    form=QFormLayout(dialog)

    thickness=QDoubleSpinBox(dialog)
    thickness.setRange(.01,2.)
    thickness.setDecimals(3)
    thickness.setSingleStep(.01)
    thickness.setSuffix(' m')
    thickness.setValue(slab.thickness_m)
    if not edge_only:
        form.addRow(_t('Espesor estructural'),thickness)
        enabled=QCheckBox(_t('Activar pavimento'),dialog); enabled.setChecked(bool(slab.pavement_m))
        finish=QDoubleSpinBox(dialog); finish.setRange(.5,100.); finish.setDecimals(1); finish.setSuffix(' cm'); finish.setValue((slab.pavement_m or DEFAULT_PAVEMENT_M)*100); finish.setEnabled(enabled.isChecked())
        enabled.toggled.connect(finish.setEnabled); form.addRow(enabled); form.addRow(_t('Espesor de pavimento'),finish)
        shown_finish=finish.value()
        # Preserve existing grade metadata; no spatial editing in the 2D dialog.
    steps=QSpinBox(dialog)
    steps.setRange(1,6)
    steps.setValue(3 if edge_only and slab.edge_steps==1 else slab.edge_steps)
    form.addRow(_t('Escalones del borde general'),steps)
    setback=QDoubleSpinBox(dialog)
    setback.setRange(.005,1.)
    setback.setDecimals(3)
    setback.setSingleStep(.01)
    setback.setSuffix(' m')
    setback.setValue(slab.edge_setback_m or .10)
    form.addRow(_t('Retranqueo general por escalón'),setback)
    setback.setEnabled(steps.value()>1)
    steps.valueChanged.connect(lambda count:setback.setEnabled(count>1))
    shown_depth,shown_setback=thickness.value(),setback.value()
    if not edge_only:
        opening=QPushButton(_t('Dibujar hueco de forjado…'),dialog)
        opening.setToolTip(_t('Aplica los cambios del forjado y permite dibujar el hueco en planta.'))
        form.addRow(opening)
        cross=QPushButton(_t('Activar / desactivar cruces de hueco seleccionado…'),dialog)
        form.addRow(cross)
        segment=QPushButton(_t('Tipo de borde por tramo…'),dialog)
        segment.setEnabled(not slab.bulges)
        segment.setToolTip(_t('Selecciona el tramo en planta. No modifica los otros bordes.') if not slab.bulges else _t('Disponible para contornos rectos.'))
        form.addRow(segment)
        if slab.edge_profiles:
            from PySide6.QtWidgets import QLabel
            form.addRow(QLabel(_t('Hay bordes particulares. Los demás heredan el borde general.'),dialog))
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,dialog)
    buttons.button(QDialogButtonBox.Ok).setText(_t('Aceptar'))
    buttons.button(QDialogButtonBox.Cancel).setText(_t('Cancelar'))
    form.addRow(buttons)

    command=None
    next_tool=None
    def accept(*,action=None):
        nonlocal command,next_tool
        current=ctx.document if hasattr(ctx,'document') else _document(ctx)
        if current is not document:
            dialog.reject()
            return
        depth=slab.thickness_m if edge_only or thickness.value()==shown_depth else thickness.value()
        count=steps.value()
        inset=0.
        if count>1:
            inset=slab.edge_setback_m if slab.edge_steps>1 and setback.value()==shown_setback else setback.value()
        pavement=slab.pavement_m
        if not edge_only:
            pavement=(slab.pavement_m if slab.pavement_m and finish.value()==shown_finish else finish.value()/100.) if enabled.isChecked() else 0.
        try:
            grade=slab.grade
            if (depth,count,inset,pavement,grade)!=(slab.thickness_m,slab.edge_steps,slab.edge_setback_m,slab.pavement_m,slab.grade):
                command=(EditSlabEdge(document,entity,count,inset) if edge_only else
                         EditSlab(document,entity,depth,steps=count,setback=inset,pavement=pavement,grade=grade))
        except ValueError as exc:
            QMessageBox.warning(dialog,_t('Forjado inteligente'),_t(str(exc)))
            return
        next_tool=action
        dialog.accept()

    buttons.accepted.connect(accept)
    buttons.rejected.connect(dialog.reject)
    if not edge_only:
        opening.clicked.connect(lambda:accept(action='ARCHSLABOPENING'))
        cross.clicked.connect(lambda:accept(action='ARCHSLABOPENINGCROSS'))
        segment.clicked.connect(lambda:accept(action='ARCHSLABEDGESEGMENT'))
    if dialog.exec()==QDialog.Accepted:
        if command is not None:
            ctx.execute(command)
        if next_tool:
            # Both PluginContext (double-click) and native ToolContext (command).
            start=getattr(ctx,'start_tool',None) or ctx.services.start_tool
            start(next_tool)


class SlabOpeningTool(SlabTool):
    command='ARCHSLABOPENING'
    initial_stage='rectangle'
    subject='hueco'
    point_options='Rectángulo/Contorno'

    def _configure(self):
        pass

    def _ask_thickness(self):
        return False

    def _finish(self,points,bulges=()):
        from .slab_openings import AddSlabOpening
        self._check(); self.ctx.execute(AddSlabOpening(self._doc,points,bulges=bulges))
        self.ctx.echo(_t('Hueco en forjado creado en ARQ-FORJADOS.')); self.on_cancel()


class SlabEdgeTool(EditSlabTool):
    command='ARCHSLABEDGE'
    def start(self):
        self.name=self.command
        try:self._doc=_document(self.ctx);_check_modelspace(self._doc);self.prompt('Selecciona un forjado inteligente para configurar su borde:')
        except ValueError as exc:_report(self.ctx,exc);self.ctx.finish()
    def on_point(self,point):
        try:
            if _document(self.ctx) is not self._doc:raise ValueError('Continua en el dibujo original.')
            entity=self.ctx.services.pick_entity(point)
            edit_slab_dialog(self.ctx,self._doc,entity,edge_only=True)
            self.ctx.finish()
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)


class SlabCrossTool(Tool):
    command='ARCHSLABOPENINGCROSS';entity_picker=True
    def start(self):
        self.name=self.command
        try:self._doc=_document(self.ctx);_check_modelspace(self._doc);self.prompt('Selecciona el contorno del hueco para alternar sus cruces [Esc: terminar]:')
        except ValueError as exc:_report(self.ctx,exc);self.ctx.finish()
    def on_point(self,point):
        from .slab_openings import SetOpeningCrosses
        try:
            if _document(self.ctx) is not self._doc:raise ValueError('Continúa en el dibujo original.')
            entity=self.ctx.services.pick_entity(point)
            cmd=SetOpeningCrosses(self._doc,entity)
            if cmd.changed:self.ctx.execute(cmd)
            self.ctx.echo(_t('Cruces activadas.') if cmd.enabled else _t('Cruces desactivadas.'))
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)


def pick_slab_segment(slab,point,tolerance):
    from .roofs import _edges,_point_segment_distance
    if slab.bulges:raise ValueError('Por ahora los bordes particulares requieren lados rectos.')
    distances=sorted((_point_segment_distance(point,a,b),i) for i,(a,b) in enumerate(_edges(slab.points)))
    if not distances or distances[0][0]>tolerance:raise ValueError('Pulsa sobre el tramo de borde que quieres modificar.')
    if len(distances)>1 and abs(distances[0][0]-distances[1][0])<max(1e-10,tolerance*.05):
        raise ValueError('Selecciona el interior del tramo, no una esquina.')
    return distances[0][1]


class SlabSegmentTool(Tool):
    command='ARCHSLABEDGESEGMENT';entity_picker=True
    def start(self):
        self.name=self.command
        try:self._doc=_document(self.ctx);_check_modelspace(self._doc);self.prompt('Selecciona un tramo de borde de forjado [Esc: terminar]:')
        except ValueError as exc:_report(self.ctx,exc);self.ctx.finish()
    def on_point(self,point):
        from .slabs import EditSlabSegment,edge_profile
        try:
            if _document(self.ctx) is not self._doc:raise ValueError('Continúa en el dibujo original.')
            e=self.ctx.services.pick_entity(point);slab=slab_from_entity(self._doc,e)
            index=pick_slab_segment(slab,point,self.ctx.services.pick_tolerance())
            steps,dist=edge_profile(slab,index)
            options=['Canto recto','Escalonado','Heredar borde general']
            choice=self.ctx.ask_choice('Remate del tramo seleccionado',options,options[0 if steps==1 else 1])
            if choice is None:return
            profile=None
            if choice==options[0]:profile=(1,0.)
            elif choice==options[1]:
                n=self.ctx.ask_text('Número de escalones (2 a 6)',str(max(2,steps)))
                if n is None:return
                n=int(n)
                if not 2<=n<=6:raise ValueError('Indica entre 2 y 6 escalones.')
                d=self.ctx.ask_text('Retranqueo por escalón (m)',str(dist or .10))
                if d is None:return
                profile=(n,float(d.replace(',','.')))
            elif choice!=options[2]:return
            self.ctx.execute(EditSlabSegment(self._doc,e,index,profile))
            self.ctx.echo(_t('Borde del tramo actualizado.'))
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc)
