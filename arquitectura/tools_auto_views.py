# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand dialog and finite cut picking; no idle or cursor-time model work."""
from pathlib import Path
from tools.base import Tool

TITLE='Vistas automáticas 2D — Arquitectura'


def _master(host, document):
    from .actions import _check_modelspace
    if document is None:raise ValueError('Abre el dibujo maestro con las plantas emplazadas.')
    _check_modelspace(document)
    if document.path is None or document.dirty:
        raise ValueError('Guarda primero el dibujo maestro y las plantas modificadas. Se leen exclusivamente los DXF guardados.')
    path=Path(document.path).resolve()
    if path.suffix.casefold()!='.dxf' or not path.is_file():raise ValueError('Guarda primero el maestro como DXF.')
    return path


def _sessions(host):
    fn=getattr(host,'document_sessions',None)
    return tuple(s.document for s in fn()) if callable(fn) else ()


def _check_open_sources(host,prepared):
    from .automatic_views_2d import _same_path
    for doc in _sessions(host):
        if doc.path is not None and doc.dirty and any(_same_path(doc.path,p) for p in prepared.stamps):
            raise ValueError(f'Guarda primero los cambios pendientes de {Path(doc.path).name}.')


def _check_destination(host,path):
    from .automatic_views_2d import _same_path
    if any(d.path is not None and _same_path(d.path,path) for d in _sessions(host)):
        raise ValueError('Cierra el DXF de vistas en IngeCAD antes de generarlo o actualizarlo.')


def _prepare(host,document):
    from .automatic_views_2d import prepare
    path=_master(host,document)
    result=prepare(path);_check_open_sources(host,result);return result


def _dialog(parent,prepared,mode='all',preset=None):
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QGroupBox,
        QCheckBox,QTableWidget,QTableWidgetItem,QComboBox,QDialogButtonBox,QPushButton,QHeaderView,QMessageBox)
    from PySide6.QtCore import Qt
    from .automatic_views_2d import ELEVATIONS,ISOMETRICS,ViewOptions,SectionSpec,suggested_sections
    dialog=QDialog(parent);dialog.setWindowTitle(TITLE);dialog.resize(970,630)
    layout=QVBoxLayout(dialog)
    info=QLabel('Genera un DXF independiente y editable a partir de las plantas guardadas del Gestor de niveles. '
                'Sin visor 3D ni actualizaciones mientras dibujas. Norte y terreno: los definidos en el maestro. '
                'Los cortes se expresan en metros, en las coordenadas comunes de los DXF de origen (no en las posiciones de presentación).')
    info.setWordWrap(True);layout.addWidget(info)
    orientations={};isos={}
    for title,items,controls,defaults in (
        ('Alzados',ELEVATIONS,orientations,ELEVATIONS if mode in ('all','elevations') else ()),
        ('Isométricas',ISOMETRICS,isos,('SE',) if mode in ('all','isometrics') else ())):
        group=QGroupBox(title);row=QHBoxLayout(group)
        for name in items:
            pick=QCheckBox(name,group);pick.setObjectName(('autoElev_' if controls is orientations else 'autoIso_')+name)
            pick.setChecked(name in defaults);controls[name]=pick;row.addWidget(pick)
        layout.addWidget(group)
    group=QGroupBox('Secciones (izquierda o derecha según A → B)');area=QVBoxLayout(group)
    table=QTableWidget(0,8,group);table.setObjectName('autoSections')
    table.setHorizontalHeaderLabels(('Nombre','Ax (m)','Ay (m)','Bx (m)','By (m)','Mirada','Fondo','Masa'))
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.verticalHeader().hide();area.addWidget(table)
    defaults=suggested_sections(prepared)
    def add(spec=None):
        if table.rowCount()>=20:return
        i=table.rowCount();table.insertRow(i)
        if spec is None:
            base=defaults[i%2];label=f'S-{i+1}'
            spec=SectionSpec(label,base.a,base.b)
        for j,value in enumerate((spec.label,*spec.a,*spec.b)):
            item=QTableWidgetItem(str(value) if j==0 else f'{value:.9f}'.rstrip('0').rstrip('.'))
            table.setItem(i,j,item)
        side=QComboBox(table);side.addItem('Izquierda',1);side.addItem('Derecha',-1);side.setCurrentIndex(side.findData(spec.side));table.setCellWidget(i,5,side)
        for j,value in ((6,spec.background),(7,spec.mass)):
            item=QTableWidgetItem();item.setFlags(Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if value else Qt.CheckState.Unchecked);table.setItem(i,j,item)
    for spec in (preset.sections if preset else defaults if mode=='all' else ()):add(spec)
    if preset:
        for name,pick in orientations.items():pick.setChecked(name in preset.elevations)
        for name,pick in isos.items():pick.setChecked(name in preset.isometrics)
    row=QHBoxLayout();plus=QPushButton('Añadir corte');minus=QPushButton('Quitar corte seleccionado')
    plus.clicked.connect(lambda _:add());minus.clicked.connect(lambda _:table.removeRow(table.currentRow()) if table.currentRow()>=0 else None)
    row.addWidget(plus);row.addWidget(minus);row.addStretch();area.addLayout(row);layout.addWidget(group)
    graphics=QGroupBox('Presentación del DXF');gr=QHBoxLayout(graphics)
    hierarchy=QCheckBox('Jerarquía de grosores y capas',graphics);hierarchy.setObjectName('autoGraphic');hierarchy.setChecked(preset.graphic if preset else True)
    levels=QCheckBox('Cotas de nivel en alzados y secciones',graphics);levels.setObjectName('autoLevels');levels.setChecked(preset.levels if preset else True)
    gr.addWidget(hierarchy);gr.addWidget(levels);gr.addStretch();layout.addWidget(graphics)
    note=QLabel('Los cortes propuestos son orientativos: edita sus puntos o utiliza Sección automática por dos puntos en planta. '
                'Al actualizar se conservan las entidades manuales independientes y se crea una copia de seguridad; las correcciones de la geometría generada permanecen en la copia anterior.')
    note.setWordWrap(True);layout.addWidget(note)
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Generar DXF…');layout.addWidget(buttons)
    answer=[]
    def accept():
        try:
            sections=[]
            for i in range(table.rowCount()):
                values=[float(table.item(i,j).text().strip().replace(',','.')) for j in range(1,5)]
                sections.append(SectionSpec(table.item(i,0).text().strip(),tuple(values[:2]),tuple(values[2:]),table.cellWidget(i,5).currentData(),
                    table.item(i,6).checkState()==Qt.CheckState.Checked,table.item(i,7).checkState()==Qt.CheckState.Checked))
            answer.append(ViewOptions(tuple(k for k,c in orientations.items() if c.isChecked()),tuple(sections),tuple(k for k,c in isos.items() if c.isChecked()),hierarchy.isChecked(),levels.isChecked()))
        except (ValueError,TypeError,AttributeError) as exc:
            QMessageBox.warning(dialog,TITLE,str(exc));return
        dialog.accept()
    buttons.accepted.connect(accept);buttons.rejected.connect(dialog.reject)
    return answer[0] if dialog.exec()==QDialog.DialogCode.Accepted else None


def _generate(host,prepared,options,echo,*,suffix='VISTAS',destination=None,replace_existing=False):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox
    from .automatic_views_2d import export,read_record,_same_path
    if destination is None:
        p=prepared.document.path;default=p.with_name(p.stem+'_'+suffix+'.dxf')
        value,_=QFileDialog.getSaveFileName(host,TITLE,str(default),'Dibujo DXF (*.dxf)')
        if not value:return None
        destination=Path(value)
        if not destination.suffix:destination=destination.with_suffix('.dxf')
    destination=Path(destination)
    _check_destination(host,destination);_check_open_sources(host,prepared)
    if destination.exists():
        master,_,_=read_record(destination)
        if not _same_path(master,prepared.document.path):raise ValueError('El DXF existente pertenece a otro proyecto.')
        if QMessageBox.question(host,TITLE,'Se regenerará la geometría automática. Los objetos manuales independientes se conservan en su posición; '
            'las modificaciones de los objetos generados quedan en la copia de seguridad. Las anotaciones no se reasocian automáticamente. '
            'Al migrar un archivo dev20/21 la distribución puede cambiar. ¿Continuar?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return None
        replace_existing=True
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:result=export(prepared,options,destination,replace_existing=replace_existing)
    finally:QApplication.restoreOverrideCursor()
    message=f'{len(result.counts)} vistas 2D · {sum(n for _,n in result.counts)} entidades.\n{result.path}'
    if result.backup:message+=f'\nEntidades manuales conservadas: {result.manual_entities}'+ '\nCopia anterior: '+str(result.backup)
    if result.warnings:message+=f'\n{len(result.warnings)} avisos; consulta los detalles.'
    echo(message.replace('\n',' | '))
    box=QMessageBox(host);box.setWindowTitle(TITLE);box.setText(message)
    box.setIcon(QMessageBox.Icon.Warning if result.warnings else QMessageBox.Icon.Information)
    box.setDetailedText('\n'.join(f'{name}: {n} entidades' for name,n in result.counts)+'\n\n'+'\n'.join(result.warnings))
    box.exec();return result


def _run(ctx,mode):
    from PySide6.QtWidgets import QMessageBox
    try:
        prepared=_prepare(ctx.host,ctx.document)
        options=_dialog(ctx.host,prepared,mode)
        if options is not None:_generate(ctx.host,prepared,options,ctx.echo,suffix={'all':'VISTAS','elevations':'ALZADOS','isometrics':'ISOMETRICAS'}[mode])
    except Exception as exc:
        ctx.echo(f'Vistas 2D: {exc}');QMessageBox.warning(ctx.host,TITLE,str(exc))


def automatic_views_command(ctx,*args):_run(ctx,'all')
def automatic_elevations_command(ctx,*args):_run(ctx,'elevations')
def automatic_isometrics_command(ctx,*args):_run(ctx,'isometrics')


def update_views_command(ctx,*args):
    from PySide6.QtWidgets import QFileDialog,QMessageBox
    from .automatic_views_2d import read_record,_same_path
    try:
        master=_master(ctx.host,ctx.document)
        value,_=QFileDialog.getOpenFileName(ctx.host,'Actualizar vistas 2D',str(master.parent),'Dibujo DXF (*.dxf)')
        if not value:return
        destination=Path(value);_check_destination(ctx.host,destination)
        source,options,_=read_record(destination)
        if not _same_path(source,master):raise ValueError('El DXF de vistas pertenece a otro maestro. Abre el maestro correspondiente.')
        prepared=_prepare(ctx.host,ctx.document)
        _generate(ctx.host,prepared,options,ctx.echo,destination=destination,replace_existing=True)
    except Exception as exc:
        ctx.echo(f'Vistas 2D: {exc}');QMessageBox.warning(ctx.host,TITLE,str(exc))


class AutomaticSectionTool(Tool):
    """Two WCS picks on one explicitly chosen placed floor, plus look side."""
    def start(self):
        self.name='ARCHAUTOSECTION';self.stage='inactive';self.last_point=None
        try:
            from .tools import _document
            from .facade_setup import read_managed_setup
            self.doc=_document(self.ctx);self.host=self.ctx.services.window
            self.master=_master(self.host,self.doc);self.revision=self.doc.revision
            setup=read_managed_setup(self.doc)
            if setup is None:raise ValueError('Guarda las plantas en el Gestor de niveles.')
            names=[setup.level_name(i) for i in range(len(setup.reference_handles))]
            choice=self.ctx.ask_choice('Planta sobre la que se marcará el corte:',names,names[setup.ground_index])
            if choice is None:self.ctx.finish();return
            self.handle=setup.reference_handles[names.index(choice)]
            self.stage='first';self.prompt('Marca el primer punto del corte sobre '+choice+':')
        except Exception as exc:self.ctx.echo(str(exc));self.ctx.finish()

    def _check(self):
        from .tools import _document
        if _document(self.ctx) is not self.doc or self.doc.revision!=self.revision:
            raise ValueError('El dibujo ha cambiado. Repite el comando.')
        _master(self.host,self.doc)

    def ortho_applies(self):return False

    def on_point(self,point):
        from .dimensions import _point
        from .automatic_views_2d import ViewOptions,SectionSpec
        from .independent_views import source_point
        from PySide6.QtWidgets import QMessageBox
        try:
            self._check();point=_point(point)
            if self.stage=='first':
                self.a=point;self.stage='second';self.last_point=point;self.prompt('Marca el segundo punto del corte:');return
            if self.stage!='second':return
            import math
            if math.dist(self.a,point)<1e-10:raise ValueError('Marca dos puntos distintos.')
            side=self.ctx.ask_choice('Sentido de mirada desde el primer punto al segundo:', ['Izquierda','Derecha'],'Izquierda')
            if side is None:self.ctx.finish();return
            label=self.ctx.ask_text('Nombre de la sección:','A-A')
            if label is None:self.ctx.finish();return
            prepared=_prepare(self.host,self.doc)
            saved=prepared.document.doc.entitydb.get(self.handle);live=self.doc.doc.entitydb.get(self.handle)
            if saved is None or live is None or tuple(saved.matrix44())!=tuple(live.matrix44()):
                raise ValueError('La referencia guardada no coincide con la visible. Recarga el maestro y repite el corte.')
            a=source_point(prepared.document,prepared.building,self.handle,self.a)
            b=source_point(prepared.document,prepared.building,self.handle,point)
            # Reflection of the placed XREF reverses left/right. Correct in
            # original source coordinates, not by guessing from its rotation.
            matrix=prepared.document.doc.entitydb[self.handle].matrix44()
            u=matrix.transform_direction((1,0,0));v=matrix.transform_direction((0,1,0))
            direction=(1 if side=='Izquierda' else -1)*(1 if u.x*v.y-u.y*v.x>0 else -1)
            spec=SectionSpec(label.strip(),a,b,direction)
            options=_dialog(self.host,prepared,'section',ViewOptions((),(spec,),()))
            if options is not None:_generate(self.host,prepared,options,self.ctx.echo,suffix='SECCION')
        except Exception as exc:
            self.ctx.echo(f'Sección 2D: {exc}');QMessageBox.warning(self.host,TITLE,str(exc))
        self.stage='inactive';self.ctx.finish()

    def preview_segments(self,cursor):
        return [(self.a,cursor)] if self.stage=='second' else []
