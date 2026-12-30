# SPDX-License-Identifier: GPL-3.0-or-later
"""Pick plan references and place or refresh their carpentry schedule."""
from tools.base import Tool

from . import actions
from .carpentry_schedule import PLAN_LABEL_MARK, Schedule, collect, read_member, title_data as _title_data
from .facade_setup import read_level_setup, reference_choices
from .linked_schedules import plan_labels, prepare_update, records, signature
from .tools import _document, _report


def choose_references(ctx, document):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QLabel, QListWidget,
                                   QListWidgetItem, QVBoxLayout)

    choices=reference_choices(document)
    memories=records(document)
    if not choices and not memories:
        raise ValueError('Emplaza al menos una planta DXF para generar la memoria.')
    setup=read_level_setup(document)
    defaults=set(setup.reference_handles) if setup else set()
    if not defaults.intersection(handle for _,handle in choices):
        defaults={handle for _,handle in choices}
    dialog=QDialog(getattr(ctx,'host',None) or getattr(getattr(ctx,'services',None),'window',None))
    dialog.setWindowTitle('Memoria de Carpintería')
    dialog.resize(450,310)
    layout=QVBoxLayout(dialog)
    target=None
    if len(memories)>1:
        target=QComboBox(dialog)
        for title,_ in memories:
            x,y,_=title.dxf.insert
            target.addItem(f'Memoria en {x:g}, {y:g} [{title.dxf.handle}]')
        layout.addWidget(QLabel('Memoria que se actualizará:'))
        layout.addWidget(target)
    if not memories:
        note=QLabel('En este dibujo aún no hay memoria de carpintería: «Generar» la crea aquí. '
                    '«Actualizar» se activa en el dibujo donde esté la memoria (o con doble clic en su título).')
        note.setWordWrap(True); layout.addWidget(note)
    layout.addWidget(QLabel('Selecciona las plantas que se medirán.'))
    plans=QListWidget(dialog)
    layout.addWidget(plans)
    labels=QCheckBox('Añadir los códigos junto a los elementos en planta',dialog)
    labels.setChecked(True)
    layout.addWidget(labels)
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,dialog)
    generate=buttons.button(QDialogButtonBox.Ok)
    generate.setText('Generar')
    update=buttons.addButton('Actualizar',QDialogButtonBox.ActionRole)
    update.setToolTip('Actualiza la memoria existente en su posición.' if memories else 'No hay memoria de carpintería en este dibujo.')
    export=buttons.addButton('Generar DXF con plantas…',QDialogButtonBox.ActionRole)
    export.setToolTip('Crea un DXF nuevo con la memoria, los códigos y las plantas como bloques a escala 0,4.')
    buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
    layout.addWidget(buttons)
    def checked():
        return tuple(plans.item(i).data(Qt.UserRole) for i in range(plans.count())
                     if plans.item(i).checkState()==Qt.Checked)
    def refresh(*_):
        generate.setEnabled(bool(checked()))
        update.setEnabled(bool(memories and checked()))
        export.setEnabled(bool(checked()))

    def selected_memory():
        return memories[target.currentIndex() if target is not None else 0]

    def show_sources(*_):
        data=selected_memory()[1] if memories else None
        handles=tuple(data['sources']) if data else ()
        selected=set(handles) if data else defaults
        names=dict((handle,name) for name,handle in choices)
        rows=(*handles,*(handle for _,handle in choices if handle not in handles))
        plans.clear()
        for handle in rows:
            entity=document.doc.entitydb.get(handle)
            name=names.get(handle)
            if name is None:
                unavailable=entity.dxf.name if entity is not None and entity.is_alive and entity.dxftype()=='INSERT' else handle
                name=f'{unavailable} (no disponible)'
            item=QListWidgetItem(name,plans)
            item.setData(Qt.UserRole,handle)
            item.setCheckState(Qt.Checked if handle in selected else Qt.Unchecked)
        labels.setChecked(plan_labels(data) if data else True)
        refresh()

    plans.itemChanged.connect(refresh)
    if target is not None:
        target.currentIndexChanged.connect(show_sources)
    show_sources()
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    update_result=2
    export_result=3
    update.clicked.connect(lambda:dialog.done(update_result))
    export.clicked.connect(lambda:dialog.done(export_result))
    result=dialog.exec()
    if result in (QDialog.Accepted,update_result,export_result):
        title=selected_memory()[0] if memories and result!=QDialog.Accepted else None
        return checked(),labels.isChecked(),title,result==export_result
    return None


class CarpentryScheduleTool(Tool):
    command_name='ARCHCARPENTRYMEMORY'

    def start(self):
        self.name=self.command_name
        self.ready=False
        try:
            self.document=_document(self.ctx)
            actions._check_modelspace(self.document)
            from .carpentry_sheet import read_recipe
            if read_recipe(self.document.doc) is not None:
                _update_sheet(self.ctx,self.document)
                self.ctx.finish()
                return
            selection=choose_references(self.ctx,self.document)
            if selection is not None:
                self.handles,self.labels,title,export=selection
                if export:
                    _export_sheet(self.ctx,self.document,self.handles,title)
                    self.ctx.finish()
                    return
                if title is not None:
                    _update_schedule(self.ctx,self.document,title,handles=self.handles,labels=self.labels)
                    self.ctx.finish()
                    return
                self.signature=signature(self.document,self.handles)
                self.items,self.issues=collect(self.document,self.handles)
                if not self.items:
                    raise ValueError('Las plantas seleccionadas no contienen carpinterías de Arquitectura reconocidas.')
                self.ready=True
                self.prompt('Indica la esquina superior izquierda de la memoria de carpintería:')
                return
        except (ValueError,TypeError,ArithmeticError,KeyError,IndexError,OSError) as exc:
            _report(self.ctx,exc)
        self.ctx.finish()

    def on_point(self,point):
        if not self.ready:
            return
        try:
            if self.document is not _document(self.ctx):
                raise ValueError('Continúa en el dibujo de origen.')
            self.ctx.execute(Schedule(self.document,self.handles,point,self.items,self.issues,labels=self.labels,
                                      source_signature=self.signature,reduced_plans=True))
        except (ValueError,TypeError,ArithmeticError) as exc:
            _report(self.ctx,exc)
            return
        self.ctx.echo('Memoria de Carpintería creada. Usa Actualizar o haz doble clic en el título.')
        self.ctx.finish()


def _update_schedule(ctx,document,entity,*,handles=None,labels=None):
    from .progress_dialog import Progress,parent_window
    with Progress(parent_window(ctx),'Memoria de Carpintería') as progress:
        progress.phase('Leyendo las plantas y generando la memoria…')
        command=prepare_update(document,entity,handles=handles,labels=labels)
        progress.phase('Aplicando la actualización…')
        ctx.execute(command)
    ctx.echo('Memoria de Carpintería actualizada.')


def _export_sheet(ctx,document,handles,title):
    from pathlib import Path
    from PySide6.QtWidgets import QFileDialog,QMessageBox
    from .carpentry_sheet import export_carpentry_sheet

    parent=getattr(ctx,'host',None) or getattr(getattr(ctx,'services',None),'window',None)
    try:
        if document.path is None:
            raise ValueError('Guarda primero el plano maestro para resolver las referencias.')
        source=Path(document.path)
        default=source.with_name(source.stem+'_MEMORIA_CARPINTERIA.dxf')
        value,_=QFileDialog.getSaveFileName(parent,'Guardar memoria con plantas',str(default),'Dibujo DXF (*.dxf)',
                                            options=QFileDialog.Option.DontConfirmOverwrite)
        if not value:
            return
        path=Path(value)
        if not path.suffix:path=path.with_suffix('.dxf')
        from .progress_dialog import Progress
        with Progress(parent,'Memoria de Carpintería') as progress:
            progress.phase('Generando la memoria y las plantas…')
            result=export_carpentry_sheet(document,handles,path,title=title)
            progress.phase('Memoria guardada.')
        ctx.echo(f'Memoria de carpintería guardada con {len(handles)} plantas a escala 0,4: {result}')
    except Exception as exc:
        _report(ctx,exc)
        QMessageBox.warning(parent,'Memoria de Carpintería',str(exc))


def _update_sheet(ctx,document,confirm=True):
    from PySide6.QtWidgets import QMessageBox
    from .carpentry_sheet import prepare_sheet_update
    if confirm:
        parent=getattr(ctx,'host',None) or getattr(getattr(ctx,'services',None),'window',None)
        answer=QMessageBox.question(parent,'Memoria de Carpintería',
            'Se regenerarán la memoria y las plantas desde el plano maestro. '
            'Lo que hayas añadido a mano (formato, bloques, textos) se conserva en su sitio; '
            'la memoria y las plantas vuelven a su disposición generada. ¿Actualizar?')
        if answer!=QMessageBox.StandardButton.Yes:
            return
    from .progress_dialog import Progress,parent_window
    with Progress(parent_window(ctx),'Memoria de Carpintería',total=100) as progress:
        command=prepare_sheet_update(document,progress=progress)
        progress.phase('Aplicando la actualización…',0.99)
        ctx.execute(command)
        progress.phase('Memoria actualizada.',1.0)
    ctx.echo('Memoria de carpintería actualizada desde el maestro. Guarda el DXF para conservarla.')


def handle_double_click(ctx, entity):
    tags=read_member(entity)
    if not tags or len(tags)<3 or tags[2]==(1000,PLAN_LABEL_MARK) or entity.dxftype()!='MTEXT':
        return False
    document=ctx.document
    model=document.doc.modelspace()
    if entity.doc is not document.doc or entity.dxf.owner!=model.block_record_handle:
        return False
    try:
        from .carpentry_sheet import read_recipe
        if read_recipe(document.doc) is not None:
            _update_sheet(ctx,document)
        else:
            _update_schedule(ctx,document,entity)
    except (ValueError,TypeError,ArithmeticError,KeyError,IndexError,OSError) as exc:
        _report(ctx,exc)
    return True
