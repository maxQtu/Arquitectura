# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw, edit and inspect spatial level zones in the active project DXF."""
from .textos import _t
from dataclasses import replace
import math
from tools.base import Tool
from .tools import _document, _report
from .actions import _check_modelspace
from .project_levels import read_project
from .level_zones import (APPID, COLORS, Scope, Zone, ChangeZone, ChangeOverride,
    read_zone, read_zones, read_overrides, scope_for, scope_status, level_for,
    Resolver, objects_for_scope, object_signature, area, overlaps)
from .facade_setup import reference_choices
from .roofs import roof_polyline_points, _edges, _point
from .rectanglewalls import rectangle_geometry
from .annotations import unit_factor


def level_label(project,level):
    if level is None:return 'Nivel ausente'
    names={b.id:b.name for b in project.blocks}
    blocks=' / '.join(names[b] for b in level.blocks)
    return f'{blocks} · {level.name} · {level.elevation_m:+.3f} m'


def scopes(document):
    out=[('Modelo local (este DXF)',Scope())]
    for name,handle in reference_choices(document):
        try:out.append((f'{name} [{handle}]',scope_for(document,handle)))
        except (ValueError,TypeError,ArithmeticError):continue
    return tuple(out)


def edit_parameters(parent,document,ring,before=None):
    from PySide6.QtWidgets import (QDialog,QFormLayout,QVBoxLayout,QLabel,QLineEdit,
        QComboBox,QDialogButtonBox,QMessageBox)
    from .level_zones import validate_zone
    project=read_project(document)
    if not project or not project.levels:raise ValueError('Define primero los niveles con ARCHBLOCKLEVELS.')
    dlg=QDialog(parent);dlg.setWindowTitle(_t('Zona de nivel — Arquitectura'));dlg.resize(550,250)
    layout=QVBoxLayout(dlg);form=QFormLayout();layout.addLayout(form)
    name=QLineEdit(dlg);name.setMaxLength(80);name.setText(before.name if before else f'Zona {len(read_zones(document))+1}');form.addRow(_t('Nombre'),name)
    source=QComboBox(dlg)
    for label,scope in scopes(document):source.addItem(label,scope)
    if before:
        idx=next((i for i in range(source.count()) if source.itemData(i).key==before.scope.key),-1)
        if idx>=0:source.setCurrentIndex(idx)
        else:source.addItem(before.scope.label+' — no disponible',before.scope);source.setCurrentIndex(source.count()-1)
    form.addRow(_t('Origen de geometría'),source)
    levels=QComboBox(dlg)
    for l in sorted(project.levels,key=lambda x:(x.elevation_m,x.name.casefold(),x.id)):levels.addItem(level_label(project,l),l.id)
    if before:
        idx=levels.findData(before.level_id)
        if idx>=0:levels.setCurrentIndex(idx)
    else:
        def default_level(*_):
            ref=source.currentData().reference
            if ref:
                match=next((l for l in project.levels if l.reference==ref),None)
                if match is not None:levels.setCurrentIndex(levels.findData(match.id))
        source.currentIndexChanged.connect(default_level)
    form.addRow(_t('Bloque, planta y cota'),levels)
    colors=QComboBox(dlg)
    for label,c in zip(('Cian','Naranja','Verde','Magenta','Azul','Rojo','Verde claro','Violeta'),COLORS):colors.addItem(label,c)
    if before:
        if colors.findData(before.color)<0:colors.addItem(str(before.color),before.color)
        colors.setCurrentIndex(colors.findData(before.color))
    else:colors.setCurrentIndex(len(read_zones(document))%len(COLORS))
    form.addRow(_t('Color no imprimible'),colors)
    note=QLabel(_t('Dibuja sobre la geometría del origen seleccionado. Una XREF puede tener varias zonas con niveles diferentes. '
                'La cota se lee del gestor de bloques; para modificarla, edita allí el nivel. '
                'Si se mueve una XREF, revisa y vuelve a vincular sus zonas. Las vistas por bloques consultan estas asignaciones.'),dlg);note.setWordWrap(True);layout.addWidget(note)
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel,dlg);layout.addWidget(buttons)
    result=[]
    def apply():
        try:
            zone=Zone(name.text(),levels.currentData(),source.currentData(),ring,colors.currentData(),before.handle if before else '')
            validate_zone(document,zone,[z for z in read_zones(document) if before is None or z.handle!=before.handle])
            result.append(zone);dlg.accept()
        except (ValueError,TypeError,ArithmeticError,KeyError) as exc:QMessageBox.warning(dlg,_t('Zona de nivel'),_t(str(exc)))
    buttons.accepted.connect(apply);buttons.rejected.connect(dlg.reject)
    dlg.exec();dlg.deleteLater()
    return result[0] if result else None


class LevelZoneTool(Tool):
    """Point-first polygon, rectangle or read-only native closed polyline."""
    def start(self):
        self.name='ARCHLEVELZONE';self.vertices=[];self.last_point=None;self.stage='points';self.entity_picker=False
        try:
            self.document=_document(self.ctx);_check_modelspace(self.document);self.drawing=self.document.doc
            project=read_project(self.document)
            if not project or not project.levels:raise ValueError('Define primero los niveles con ARCHBLOCKLEVELS.')
            self.axis=tuple(self.ucs().vector_to_world(1.,0.));self._ask()
        except (ValueError,TypeError,ArithmeticError) as exc:_report(self.ctx,exc);self.ctx.finish()

    def _check(self):
        if _document(self.ctx) is not self.document or self.document.doc is not self.drawing:raise ValueError('Continúa en el dibujo de origen.')
        _check_modelspace(self.document)

    def _ask(self):
        self.last_point=self.vertices[-1] if self.vertices else None
        self.prompt('Primer vértice de zona [Rectángulo/Contorno]:' if not self.vertices else 'Siguiente vértice [Quitar/Cerrar] (Intro cierra):')

    def on_option(self,text):
        key=str(text).strip().lower().lstrip('_')
        if self.stage=='points' and not self.vertices:
            if key in ('r','rectangulo','rectángulo','rectangle'):
                self.stage='first';self.prompt('Primera esquina del rectángulo de zona:');return True
            if key in ('c','contorno','contour'):
                self.stage='select';self.entity_picker=True;self.prompt('Selecciona una polilínea cerrada de lados rectos:');return True
        if self.stage=='points':
            if key in ('q','quitar','undo','deshacer','u'):
                if self.vertices:self.vertices.pop()
                self._ask();return True
            if key in ('c','cerrar','close'):
                self.on_enter();return True
        return False

    def _commit(self,ring):
        self._check()
        from .slabs import polygon
        ring=polygon(ring)
        zone=edit_parameters(getattr(self.ctx.services,'window',None),self.document,ring)
        if zone is None:self.ctx.finish();return
        self._check();self.ctx.execute(ChangeZone(self.document,zone));self.ctx.echo(_t('Zona de nivel creada. Doble clic en su perímetro para editar.'));self.ctx.finish()

    def on_point(self,point):
        try:
            self._check();p=_point(point)
            if self.stage=='select':
                e=self.ctx.services.pick_entity(point)
                if e is None or e.has_xdata(APPID):raise ValueError('Selecciona una polilínea de origen, no otra zona.')
                self._commit(roof_polyline_points(self.document,e));return
            if self.stage=='first':
                self.first=p;self.stage='opposite';self.last_point=p;self.prompt('Esquina opuesta:');return
            if self.stage=='opposite':
                self._commit(rectangle_geometry(self.first,p,axis=self.axis).points);return
            if self.stage!='points':return
            tol=max(1e-10,8*max(math.ulp(v) for v in p))
            if self.vertices and math.dist(p,self.vertices[0])<=tol:
                self.on_enter();return
            if any(math.dist(p,q)<=tol for q in self.vertices):raise ValueError('Vértice repetido.')
            if len(self.vertices)>=256:raise ValueError('Máximo 256 vértices.')
            self.vertices.append(p);self._ask()
        except (ValueError,TypeError,ArithmeticError,KeyError) as exc:_report(self.ctx,exc)

    def on_enter(self):
        if self.stage=='select':self.stage='points';self.entity_picker=False;self._ask();return
        if self.stage!='points':return
        try:self._commit(self.vertices)
        except (ValueError,TypeError,ArithmeticError,KeyError) as exc:_report(self.ctx,exc)

    def ortho_applies(self):return self.stage=='points'
    def drawn_segments(self):return [(*a,*b) for a,b in zip(self.vertices,self.vertices[1:])] if self.stage=='points' else []
    def overlay(self,cursor):
        if self.stage=='points':
            fixed=list(zip(self.vertices,self.vertices[1:]));preview=[];ghost=[]
            if self.vertices:
                p=_point(cursor);preview=[(self.vertices[-1],p)]
                if len(self.vertices)>1:ghost=[(p,self.vertices[0])]
            return {'chosen':fixed,'preview':preview,'ghost':ghost,'points':list(self.vertices)}
        if self.stage=='opposite':
            try:return {'preview':list(_edges(rectangle_geometry(self.first,cursor,axis=self.axis).points))}
            except (ValueError,ArithmeticError):return {}
        return {}


def handle_double_click(ctx,entity):
    if not entity.has_xdata(APPID):return False
    try:
        document=ctx.document;_check_modelspace(document)
        zone=read_zone(document,entity)
        result=edit_parameters(ctx.host,document,zone.ring,zone)
        if result is not None:ctx.execute(ChangeZone(document,result,entity))
    except (ValueError,TypeError,ArithmeticError,KeyError) as exc:ctx.echo(_t('Zona de nivel: ')+_t(str(exc)))
    return True


def zones_command(ctx,*args):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QTableWidget,
        QTableWidgetItem,QPushButton,QAbstractItemView,QHeaderView,QMessageBox,QInputDialog,QTabWidget,QWidget)
    document=ctx.document
    try:
        _check_modelspace(document);project=read_project(document)
        if not project or not project.levels:raise ValueError('Define primero los niveles con ARCHBLOCKLEVELS.')
        dlg=QDialog(ctx.host);dlg.setWindowTitle(_t('Zonas de nivel — Arquitectura'));dlg.resize(1120,650)
        outer=QVBoxLayout(dlg)
        note=QLabel(_t('Zonas y asignaciones espaciales de este DXF. Las cotas cambian al editar el nivel correspondiente. '
            'Las vistas por bloques usan estas cotas. Los cruces requieren revisión o resolución virtual mediante ARCHLEVELCONNECTIONS; no se modifican los DXF fuente.'),dlg);note.setWordWrap(True);outer.addWidget(note)
        tabs=QTabWidget(dlg);outer.addWidget(tabs,1)
        def table(headers,parent):
            t=QTableWidget(0,len(headers),parent);t.setHorizontalHeaderLabels(headers)
            t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);t.setAlternatingRowColors(True);t.verticalHeader().hide()
            t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents);t.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
            return t
        page=QWidget(dlg);v=QVBoxLayout(page);tabs.addTab(page,_t('Zonas'))
        ztable=table(('Zona','Origen','Nivel y cota','Superficie (m²)','Estado'),page);v.addWidget(ztable,1)
        actions=QHBoxLayout();v.addLayout(actions)
        create=QPushButton(_t('Crear zona…'));edit=QPushButton(_t('Editar…'));delete=QPushButton(_t('Eliminar zona'));select=QPushButton(_t('Seleccionar perímetro'))
        for b in (create,edit,delete,select):actions.addWidget(b)
        actions.addStretch()
        apage=QWidget(dlg);av=QVBoxLayout(apage);tabs.addTab(apage,_t('Asignación de elementos'))
        selector=QComboBox(apage);av.addWidget(selector)
        available=list(scopes(document))
        known={s.key for _,s in available}
        for s in [z.scope for z in read_zones(document)]+[o.scope for o in read_overrides(document)]:
            if s.key not in known:
                available.append((s.label+' — no disponible',s));known.add(s.key)
        for label,scope in available:selector.addItem(label,scope)
        atable=table(('Elemento inteligente','Nivel y cota','Asignación','Zonas'),apage);av.addWidget(atable,1)
        details=QLabel('',apage);details.setWordWrap(True);av.addWidget(details)
        aa=QHBoxLayout();av.addLayout(aa);reload=QPushButton(_t('Calcular / actualizar'));manual=QPushButton(_t('Asignar nivel…'));auto=QPushButton(_t('Volver a automático'));aa.addWidget(reload);aa.addWidget(manual);aa.addWidget(auto);aa.addStretch()
        close=QPushButton(_t('Cerrar'),dlg);outer.addWidget(close);close.clicked.connect(dlg.accept)
        zone_rows=[];object_rows=[];next_action=[]
        def warning(exc):QMessageBox.warning(dlg,_t('Zonas de nivel'),_t(str(exc)))
        def put(t,row,values):
            for i,value in enumerate(values):t.setItem(row,i,QTableWidgetItem(str(value)))
        def refresh_zones():
            zone_rows[:]=read_zones(document);ztable.setRowCount(len(zone_rows));factor=unit_factor(document)
            for row,z in enumerate(zone_rows):
                status=scope_status(document,z.scope)
                if level_for(project,z.level_id) is None:status='Nivel ausente'
                elif any(o.handle!=z.handle and overlaps(z,o,factor) for o in zone_rows):status='Solapamiento'
                put(ztable,row,(z.name,z.scope.label,level_label(project,level_for(project,z.level_id)),f'{area(z.ring)*factor**2:.2f}',status))
        def selected_zone():
            i=ztable.currentRow();return zone_rows[i] if 0<=i<len(zone_rows) else None
        def refresh_objects(*_):
            object_rows.clear();atable.setRowCount(0)
            try:
                scope=selector.currentData();r=Resolver(document,scope);objects=list(objects_for_scope(document,scope)) if scope_status(document,scope)=='Disponible' else [];keys={o.key for o in objects}
                for o in objects:object_rows.append((o.key,o.label,r.resolve(o),object_signature(o)))
                # Preserve a way to clear stale overrides, rather than silently
                # applying them to newly generated geometry.
                from .level_zones import Assignment
                for o in read_overrides(document):
                    if o.scope.key==scope.key and o.object_key not in keys:object_rows.append((o.object_key,o.object_key,Assignment('Excepción sin elemento',o.level_id),''))
                atable.setRowCount(len(object_rows))
                for i,(key,label,a,signature) in enumerate(object_rows):put(atable,i,(label,level_label(project,level_for(project,a.level_id)) if a.level_id else '—',a.status,', '.join(a.zones)))
                details.setText(_t('{a0} elementos reconocidos; {a1} sin asignar. Los contornos curvos se aproximan. Los límites de cubierta y forjado se evalúan por su perímetro exterior. Si cambia la geometría de un elemento con excepción, confirma de nuevo su asignación.', a0=len(objects), a1=sum((a.level_id is None for _, _, a, _ in object_rows))))
            except (ValueError,TypeError,ArithmeticError,KeyError,IndexError) as exc:details.setText(_t(str(exc)))
        def edit_zone():
            z=selected_zone()
            if z is None:return
            try:
                e=document.doc.entitydb[z.handle];result=edit_parameters(dlg,document,z.ring,z)
                if result is not None:ctx.execute(ChangeZone(document,result,e));refresh_zones();refresh_objects()
            except (ValueError,TypeError,ArithmeticError,KeyError) as exc:warning(exc)
        def delete_zone():
            z=selected_zone()
            if z is None:return
            if QMessageBox.question(dlg,_t('Eliminar zona'),_t('¿Eliminar «{a0}»? No se borra ningún elemento de arquitectura.', a0=z.name))!=QMessageBox.StandardButton.Yes:return
            try:ctx.execute(ChangeZone(document,None,document.doc.entitydb[z.handle]));refresh_zones();refresh_objects()
            except (ValueError,TypeError,ArithmeticError,KeyError) as exc:warning(exc)
        def assign(clear=False):
            row=atable.currentRow()
            if not 0<=row<len(object_rows):return
            key,label,a,signature=object_rows[row];scope=selector.currentData();level=None
            if not clear:
                if key.startswith('legacy-roof:') or a.status=='Excepción sin elemento':warning('Este elemento no tiene una identidad estable disponible.');return
                names={level_label(project,l)+f' [{l.id[:8]}]':l.id for l in project.levels}
                chosen,ok=QInputDialog.getItem(dlg,_t('Asignación individual'),_t(label),list(names),0,False)
                if not ok:return
                level=names[chosen]
            try:ctx.execute(ChangeOverride(document,scope,key,level,signature=signature));refresh_objects()
            except (ValueError,TypeError,ArithmeticError,KeyError) as exc:warning(exc)
        def begin():next_action.append('create');dlg.accept()
        def choose():
            z=selected_zone()
            if z:next_action.append(z.handle);dlg.accept()
        create.clicked.connect(begin);edit.clicked.connect(edit_zone);delete.clicked.connect(delete_zone);select.clicked.connect(choose)
        ztable.cellDoubleClicked.connect(lambda *_:edit_zone())
        reload.clicked.connect(refresh_objects);selector.currentIndexChanged.connect(refresh_objects)
        tabs.currentChanged.connect(lambda i:refresh_objects() if i==1 else None)
        manual.clicked.connect(lambda:assign(False));auto.clicked.connect(lambda:assign(True))
        refresh_zones();dlg.exec();dlg.deleteLater()
        if next_action:
            if next_action[0]=='create':ctx.start_tool('ARCHLEVELZONE')
            else:ctx.select([document.doc.entitydb[next_action[0]]])
    except (ValueError,TypeError,ArithmeticError,KeyError,AttributeError) as exc:ctx.echo(_t('Zonas de nivel: ')+_t(str(exc)))


class LevelAssignmentTool(Tool):
    """Identify a physical object in a chosen local / XREF source by its plan."""
    def start(self):
        self.name='ARCHLEVELZONEASSIGN';self.ready=False
        try:
            self.document=_document(self.ctx);_check_modelspace(self.document);self.project=read_project(self.document)
            if not self.project or not self.project.levels:raise ValueError('Define primero los niveles con ARCHBLOCKLEVELS.')
            choices=dict(scopes(self.document));label=self.ctx.ask_choice('Origen de geometría:',list(choices),next(iter(choices)))
            if label is None:self.ctx.finish();return
            self.scope=choices[label];self.ready=True;self.prompt('Pulsa sobre el elemento inteligente que quieres consultar o asignar:')
        except (ValueError,TypeError,ArithmeticError,KeyError) as exc:_report(self.ctx,exc);self.ctx.finish()

    def ortho_applies(self):return False
    def on_point(self,point):
        if not self.ready:return
        from .roofs import _contains
        try:
            if self.document is not _document(self.ctx) or self.project!=read_project(self.document):raise ValueError('El proyecto ha cambiado; vuelve a iniciar la herramienta.')
            p=_point(point);tol=1e-7/unit_factor(self.document)
            objects=[o for o in objects_for_scope(self.document,self.scope) if any(len(ring)>=3 and _contains(ring,p,tol) for ring in o.rings)]
            if not objects:raise ValueError('No se encuentra un elemento inteligente en ese punto. Pulsa dentro de su huella o usa el gestor de zonas.')
            names={f'{o.label} [{o.key}]':o for o in objects}
            chosen=next(iter(names)) if len(names)==1 else self.ctx.ask_choice('Hay varios elementos en el punto. Elige uno:',list(names),next(iter(names)))
            if chosen is None:return
            obj=names[chosen];result=Resolver(self.document,self.scope).resolve(obj)
            label=level_label(self.project,level_for(self.project,result.level_id)) if result.level_id else 'Sin nivel asignado'
            self.ctx.echo(f'{obj.label}: {result.status} — {label}.')
            if obj.key.startswith('legacy-roof:'):self.ctx.finish();return
            choices={'Consultar sin cambios':None,'Volver a automático':''}
            choices.update({level_label(self.project,l)+f' [{l.id[:8]}]':l.id for l in self.project.levels})
            choice=self.ctx.ask_choice(f'{obj.label}: {result.status} — {label}',list(choices),next(iter(choices)))
            if choice is not None and choices[choice] is not None:
                self.ctx.execute(ChangeOverride(self.document,self.scope,obj.key,choices[choice] or None,signature=object_signature(obj)))
            self.ctx.finish()
        except (ValueError,TypeError,ArithmeticError,KeyError,IndexError) as exc:_report(self.ctx,exc)
