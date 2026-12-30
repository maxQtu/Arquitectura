# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand dialog and finite cut picking; no idle or cursor-time model work."""
from dataclasses import dataclass, replace
from pathlib import Path
from tools.base import Tool

TITLE='Vistas automáticas 2D — Arquitectura'
MARK_CUT=2


@dataclass(frozen=True)
class _ViewDraft:
    elevations: tuple
    sections: tuple
    isometrics: tuple
    graphic: bool
    levels: bool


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
    from .progress_dialog import Progress
    path=_master(host,document)
    with Progress(host,TITLE) as progress:
        progress.phase('Leyendo el plano maestro y las plantas…')
        result=prepare(path);_check_open_sources(host,result);return result


def _dialog(parent,prepared,mode='all',preset=None,*,pick_on_plan=False,ok_text='Generar DXF…',in_master=False):
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QGroupBox,
        QCheckBox,QTableWidget,QTableWidgetItem,QComboBox,QDialogButtonBox,QPushButton,QHeaderView,QMessageBox)
    from PySide6.QtCore import Qt
    from .automatic_views_2d import ELEVATIONS,ISOMETRICS,ViewOptions,SectionSpec
    dialog=QDialog(parent);dialog.setWindowTitle(TITLE);dialog.resize(970,630)
    layout=QVBoxLayout(dialog)
    info=QLabel(('Dibuja las vistas en el propio plano maestro a partir de las plantas guardadas del Gestor de niveles. '
                 if in_master else
                 'Genera un DXF independiente y editable a partir de las plantas guardadas del Gestor de niveles. ')
                +'Sin visor 3D ni actualizaciones mientras dibujas. Norte y terreno: los definidos en el maestro. '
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
    def add(spec=None):
        if table.rowCount()>=20:return
        i=table.rowCount();table.insertRow(i)
        values=(spec.label,*spec.a,*spec.b) if spec else (f'S-{i+1}',None,None,None,None)
        for j,value in enumerate(values):
            item=QTableWidgetItem('' if value is None else str(value) if j==0 else f'{value:.9f}'.rstrip('0').rstrip('.'))
            if j==0 and spec:item.setData(Qt.ItemDataRole.UserRole,spec.reference_handle)
            table.setItem(i,j,item)
        side=QComboBox(table);side.addItem('Izquierda',1);side.addItem('Derecha',-1);side.setCurrentIndex(side.findData(spec.side if spec else 1));table.setCellWidget(i,5,side)
        for j,value in ((6,spec.background if spec else True),(7,spec.mass if spec else True)):
            item=QTableWidgetItem();item.setFlags(Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if value else Qt.CheckState.Unchecked);table.setItem(i,j,item)
    for spec in (preset.sections if preset else ()):add(spec)
    if preset:
        for name,pick in orientations.items():pick.setChecked(name in preset.elevations)
        for name,pick in isos.items():pick.setChecked(name in preset.isometrics)
    row=QHBoxLayout();plus=QPushButton('Añadir corte en planta' if pick_on_plan else 'Añadir corte por coordenadas')
    plus.setObjectName('autoAddSection')
    minus=QPushButton('Quitar corte seleccionado')
    minus.clicked.connect(lambda _:table.removeRow(table.currentRow()) if table.currentRow()>=0 else None)
    def update_add_button():
        plus.setEnabled(table.rowCount()<20)
    table.model().rowsInserted.connect(update_add_button)
    table.model().rowsRemoved.connect(update_add_button)
    update_add_button()
    row.addWidget(plus);row.addWidget(minus);row.addStretch();area.addLayout(row);layout.addWidget(group)
    graphics=QGroupBox('Presentación del DXF');gr=QHBoxLayout(graphics)
    hierarchy=QCheckBox('Jerarquía de grosores y capas',graphics);hierarchy.setObjectName('autoGraphic');hierarchy.setChecked(preset.graphic if preset else True)
    levels=QCheckBox('Cotas de nivel en alzados y secciones',graphics);levels.setObjectName('autoLevels');levels.setChecked(preset.levels if preset else True)
    gr.addWidget(hierarchy);gr.addWidget(levels);gr.addStretch();layout.addWidget(graphics)
    cut_help=('Pulsa Añadir corte en planta para elegir la planta y marcar los dos extremos en el dibujo. '
              if pick_on_plan else 'Introduce los dos extremos en metros para añadir un corte. ')
    note=QLabel(cut_help+
                'Al actualizar se conservan las entidades manuales independientes y se crea una copia de seguridad; las correcciones de la geometría generada permanecen en la copia anterior.')
    note.setWordWrap(True);layout.addWidget(note)
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text);layout.addWidget(buttons)
    answer=[]
    def accept(mark=False):
        try:
            sections=[]
            for i in range(table.rowCount()):
                values=[float(table.item(i,j).text().strip().replace(',','.')) for j in range(1,5)]
                sections.append(SectionSpec(table.item(i,0).text().strip(),tuple(values[:2]),tuple(values[2:]),table.cellWidget(i,5).currentData(),
                    table.item(i,6).checkState()==Qt.CheckState.Checked,table.item(i,7).checkState()==Qt.CheckState.Checked,
                    table.item(i,0).data(Qt.ItemDataRole.UserRole)))
            draft=_ViewDraft(tuple(k for k,c in orientations.items() if c.isChecked()),tuple(sections),
                             tuple(k for k,c in isos.items() if c.isChecked()),hierarchy.isChecked(),levels.isChecked())
            if mark:
                # The draft can be empty, for example after deleting the only cut.
                answer.append(draft)
            else:
                answer.append(ViewOptions(draft.elevations,draft.sections,draft.isometrics,draft.graphic,draft.levels))
        except (ValueError,TypeError,AttributeError) as exc:
            QMessageBox.warning(dialog,TITLE,str(exc));return
        dialog.done(MARK_CUT if mark else QDialog.DialogCode.Accepted)
    plus.clicked.connect((lambda _:accept(mark=True)) if pick_on_plan else (lambda _:add()))
    buttons.accepted.connect(accept);buttons.rejected.connect(dialog.reject)
    try:
        dialog.exec()
        return answer[0] if answer else None
    finally:
        dialog.deleteLater()


def _generate(host,prepared,options,echo,*,document,execute,suffix='VISTAS',destination=None,replace_existing=False):
    from PySide6.QtWidgets import QFileDialog,QMessageBox
    from .automatic_views_2d import export,merge_options,read_record,remember_view_options,_same_path
    from .progress_dialog import Progress
    from .section_traces import section_trace_command
    try:
        from core.i18n import tr as _tr
    except Exception:
        def _tr(text):return text
    if destination is None:
        p=prepared.document.path;default=p.with_name(p.stem+'_'+suffix+'.dxf')
        value,_=QFileDialog.getSaveFileName(host,TITLE,str(default),'Dibujo DXF (*.dxf)')
        if not value:return None
        destination=Path(value)
        if not destination.suffix:destination=destination.with_suffix('.dxf')
    destination=Path(destination)
    _check_destination(host,destination);_check_open_sources(host,prepared)
    if destination.exists():
        master,existing,_=read_record(destination)
        if not _same_path(master,prepared.document.path):raise ValueError('El DXF existente pertenece a otro proyecto.')
        merged=merge_options(existing,options)
        existing_labels={spec.label.strip().casefold() for spec in existing.sections}
        added=[spec.label for spec in options.sections if spec.label.strip().casefold() not in existing_labels]
        replaced=[spec.label for spec in options.sections if spec.label.strip().casefold() in existing_labels]
        kept=len(existing.elevations)+len(existing.sections)+len(existing.isometrics)
        detail=_tr('Se conservarán las {kept} vistas que ya tiene el DXF, en su posición y con lo añadido a mano.').format(kept=kept)
        if added:detail+=' '+_tr('Se añaden las secciones: {names}.').format(names=', '.join(added))
        if replaced:detail+=' '+_tr('Se sustituyen las secciones con el mismo nombre: {names}.').format(names=', '.join(replaced))
        detail+=' '+_tr('Para empezar de cero, guarda con otro nombre. ¿Continuar?')
        if QMessageBox.question(host,TITLE,detail,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)!=QMessageBox.StandardButton.Yes:return None
        options=merged
        replace_existing=True
    trace_command=section_trace_command(document,prepared,options.sections,destination)
    total=len(options.elevations)+len(options.sections)+len(options.isometrics)+1
    with Progress(host,TITLE,total=total) as progress:
        progress.report(0,_tr('Preparando vistas…'))
        result=export(prepared,options,destination,replace_existing=replace_existing,progress=progress.report)
        progress.report(total,_tr('DXF guardado.'))
    if trace_command is not None:execute(trace_command)
    # Remember the exact cuts in the master so «Generar» there can offer
    # them again without re-marking (the traces alone carry no coords).
    try:remember_view_options(document,options)
    except Exception:pass
    message=f'{len(result.counts)} vistas 2D · {sum(n for _,n in result.counts)} entidades.\n{result.path}'
    if result.backup:message+=f'\nEntidades manuales conservadas: {result.manual_entities}'+ '\nCopia anterior: '+str(result.backup)
    if trace_command is not None:message+='\nTrazas de sección actualizadas. Guarda el maestro para conservarlas y poder reutilizar los cortes en Generar.'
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
        if options is not None:_generate(ctx.host,prepared,options,ctx.echo,document=ctx.document,execute=ctx.execute,
            suffix={'all':'VISTAS','elevations':'ALZADOS','isometrics':'ISOMETRICAS'}[mode])
    except Exception as exc:
        ctx.echo(f'Vistas 2D: {exc}');QMessageBox.warning(ctx.host,TITLE,str(exc))


def automatic_views_command(ctx,*args):ctx.start_tool('ARCHAUTOVIEWSCUTS')
def generate_in_master_command(ctx,*args):ctx.start_tool('ARCHGENERATEINMASTER')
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
        _generate(ctx.host,prepared,options,ctx.echo,document=ctx.document,execute=ctx.execute,
                  destination=destination,replace_existing=True)
    except Exception as exc:
        ctx.echo(f'Vistas 2D: {exc}');QMessageBox.warning(ctx.host,TITLE,str(exc))


class AutomaticSectionTool(Tool):
    """Two WCS picks on one explicitly chosen placed floor, plus look side."""
    batch=False
    in_master=False

    def start(self):
        self.name='ARCHGENERATEINMASTER' if self.in_master else 'ARCHAUTOVIEWSCUTS' if self.batch else 'ARCHAUTOSECTION'
        self.stage='inactive';self.last_point=None;self.sections=[];self.prepared=None;self.draft=None;self.preset=None
        try:
            from .tools import _document
            from .facade_setup import read_managed_setup
            self.doc=_document(self.ctx);self.host=self.ctx.services.window
            self.master=_master(self.host,self.doc);self.revision=self.doc.revision
            self.setup=read_managed_setup(self.doc)
            if self.setup is None:raise ValueError('Guarda las plantas en el Gestor de niveles.')
            if self.batch and self.in_master:
                from .automatic_views_2d import previous_view_options
                try:previous,sources=previous_view_options(self.master,self.doc.doc)
                except Exception:previous,sources=None,()
                if previous is not None and previous.sections:
                    names=', '.join(spec.label for spec in previous.sections)
                    self.ctx.echo('Cortes anteriores reconocidos ('+', '.join(sources)+'): '+names+'.')
                    modes=[f'Usar los cortes anteriores ({names})','Marcar cortes nuevos','Solo alzados e isométricas']
                    choice=self.ctx.ask_choice('¿Qué cortes quieres generar en el maestro?',modes,modes[0])
                    if choice is None:self.ctx.finish();return
                    self.preset=previous
                    if choice==modes[0]:
                        self.sections=list(previous.sections)
                        self._generate_chosen();return
                    if choice==modes[2]:self._generate_chosen();return
                    # Marcar cortes nuevos: straight to picking the floor.
                    if not self._pick_level():self.ctx.finish()
                    return
                elif previous is not None:
                    self.preset=previous
            if self.batch:
                modes=['Marcar cortes en planta','Solo alzados e isométricas']
                choice=self.ctx.ask_choice('¿Quieres incluir secciones?',modes,modes[0])
                if choice is None:self.ctx.finish();return
                if choice==modes[1]:self._generate_chosen();return
            if not self._pick_level():self.ctx.finish()
        except Exception as exc:
            from PySide6.QtWidgets import QMessageBox
            self.ctx.echo(str(exc))
            QMessageBox.warning(getattr(self,'host',None),TITLE,str(exc))
            self.ctx.finish()

    def _pick_level(self):
        names=[self.setup.level_name(i) for i in range(len(self.setup.reference_handles))]
        choice=self.ctx.ask_choice('Planta sobre la que se marcará el corte:',names,names[self.setup.ground_index])
        if choice is None:return False
        self.handle=self.setup.reference_handles[names.index(choice)]
        self.stage='first';self.last_point=None
        self.prompt('Marca el primer punto del corte sobre '+choice+':')
        return True

    def _check(self):
        from .tools import _document
        if _document(self.ctx) is not self.doc or self.doc.revision!=self.revision:
            raise ValueError('El dibujo ha cambiado. Repite el comando.')
        _master(self.host,self.doc)

    def ortho_applies(self):return False

    def on_point(self,point):
        from .dimensions import _point
        from .automatic_views_2d import SectionSpec
        from .independent_views import source_point
        from PySide6.QtWidgets import QMessageBox
        try:
            self._check();point=_point(point)
            if self.stage=='first':
                self.a=point;self.stage='second';self.last_point=point;self.prompt('Marca el segundo punto del corte:');return
            if self.stage=='second':
                import math
                if math.dist(self.a,point)<1e-10:
                    self.prompt('Marca un segundo punto distinto del primero:')
                    return
                self.b=point;self.stage='side';self.last_point=point
                self.prompt('Mueve el ratón al lado hacia el que mira la sección y haz clic:')
                return
            if self.stage!='side':return
            point_b=self.b
            cross=(point_b[0]-self.a[0])*(point[1]-self.a[1])-(point_b[1]-self.a[1])*(point[0]-self.a[0])
            side='Izquierda' if cross>=0 else 'Derecha'
            point=point_b
            names={spec.label.casefold() for spec in self.sections}
            default=next(f'{letter}-{letter}' for letter in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
                         if f'{letter}-{letter}'.casefold() not in names)
            label=self.ctx.ask_text('Nombre de la sección:',default)
            if label is None:self._cancel_pick();return
            while label.strip().casefold() in names:
                label=self.ctx.ask_text('Usa un nombre distinto para cada sección:',default)
                if label is None:self._cancel_pick();return
            if self.prepared is None:self.prepared=_prepare(self.host,self.doc)
            prepared=self.prepared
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
            self.sections.append(SectionSpec(label.strip(),a,b,direction,reference_handle=self.handle))
            if self.draft is None and self.batch and len(self.sections)<20:
                modes=['Vistas en este dibujo' if self.in_master else 'Vistas en dibujos aparte','Marcar otro corte']
                choice=self.ctx.ask_choice('¿Quieres marcar otro corte?',modes,modes[0])
                if choice is None:self.ctx.finish();return
                if choice==modes[1] and self._pick_level():return
            self._generate_chosen()
            return
        except Exception as exc:
            self.ctx.echo(f'Sección 2D: {exc}');QMessageBox.warning(self.host,TITLE,str(exc))
        self.stage='inactive';self.ctx.finish()

    def _generate_chosen(self):
        from .automatic_views_2d import ELEVATIONS
        self._check()
        self.prepared=self.prepared or _prepare(self.host,self.doc)
        options=self.draft or _ViewDraft(ELEVATIONS if self.batch else (),(),('SE',) if self.batch else (),True,True)
        if self.draft is None and getattr(self,'preset',None) is not None:
            # Recognised previous views: same elevations/isometrics and
            # presentation; sections are whatever the flow collected
            # (the recognised cuts, newly marked ones, or none).
            preset=self.preset
            options=_ViewDraft(preset.elevations,(),preset.isometrics,
                               preset.graphic,preset.levels)
        self.stage='inactive';self.last_point=None
        while True:
            options=replace(options,sections=tuple(self.sections))
            accepted=_dialog(self.host,self.prepared,'all' if self.batch else 'section',options,pick_on_plan=True,
                             ok_text='Vistas en este dibujo' if self.in_master else 'Vistas en dibujos aparte…',in_master=self.in_master)
            if not isinstance(accepted,_ViewDraft):
                break
            self.draft=options=accepted
            self.sections=list(accepted.sections)
            if self._pick_level():
                return
        if accepted is not None:
            if self.in_master:
                self._generate_master(accepted)
            else:
                _generate(self.host,self.prepared,accepted,self.ctx.echo,document=self.doc,
                          execute=self.ctx.execute,suffix='VISTAS' if self.batch else 'SECCION')
        self.ctx.finish()

    def _generate_master(self,options):
        from .automatic_views_2d import GenerateInMasterCommand,ViewOptions
        from .progress_dialog import Progress
        from PySide6.QtWidgets import QMessageBox
        view_options=ViewOptions(options.elevations,options.sections,
                                 options.isometrics,options.graphic,options.levels)
        total=len(view_options.elevations)+len(view_options.sections)+len(view_options.isometrics)+1
        # Through ctx.execute (needs_regen): writing the views straight
        # into the drawing left them unselectable until reopening,
        # because the host pick/snap indexes never heard about them.
        command=GenerateInMasterCommand(self.doc,self.prepared,view_options)
        with Progress(self.host,TITLE,total=total) as progress:
            command.progress=progress.report
            self.ctx.execute(command)
        counts,warnings=command.counts,command.warnings
        message=(f'{len(counts)} vistas dibujadas en el plano maestro · '
                 f'{sum(n for _,n in counts)} entidades. Guarda el maestro para conservarlas.')
        if warnings:message+=f' {len(warnings)} avisos.'
        self.ctx.echo(message)
        box=QMessageBox(self.host);box.setWindowTitle(TITLE);box.setText(message)
        box.setIcon(QMessageBox.Icon.Warning if warnings else QMessageBox.Icon.Information)
        box.setDetailedText('\n'.join(f'{name}: {n} entidades' for name,n in counts)
                            +('\n\n'+'\n'.join(warnings) if warnings else ''))
        box.exec()

    def _cancel_pick(self):
        if self.draft is not None:
            self._generate_chosen()
        else:
            self.ctx.finish()

    def preview_segments(self,cursor):
        if self.stage=='second':return [(self.a,cursor)]
        if self.stage=='side':
            import math
            a,b=self.a,self.b
            length=math.dist(a,b)
            if length<=0:return [(a,b)]
            u=((b[0]-a[0])/length,(b[1]-a[1])/length)
            cross=(b[0]-a[0])*(cursor[1]-a[1])-(b[1]-a[1])*(cursor[0]-a[0])
            sign=1 if cross>=0 else -1
            normal=(-u[1]*sign,u[0]*sign)
            arrow=min(length/4,1.)
            segments=[(a,b)]
            for root in (a,b):
                tip=(root[0]+normal[0]*arrow,root[1]+normal[1]*arrow)
                segments.append((root,tip))
                for back in (-1,1):
                    segments.append((tip,(tip[0]-normal[0]*arrow*.35+u[0]*arrow*.25*back,
                                          tip[1]-normal[1]*arrow*.35+u[1]*arrow*.25*back)))
            return segments
        return []


class AutomaticViewsCutTool(AutomaticSectionTool):
    """Collect all requested cuts before opening the output options."""
    batch=True


class GenerateInMasterTool(AutomaticViewsCutTool):
    """Same cuts/options as Vistas en dibujos aparte, drawn in the master itself."""
    in_master=True
