# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit measurement dialog and native DXF report placement/refresh."""
from .textos import _t
from .lugares import start_path
from dataclasses import replace
from tools.base import Tool
from .tools import _document, _default_scale, _report
from . import actions


def choose_sources(ctx,doc):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QListWidget,QListWidgetItem,QLabel,
                                   QDialogButtonBox,QComboBox,QCheckBox)
    from .facade_setup import reference_choices
    from .measurement_drawing import report_data
    dialog=QDialog(getattr(ctx.services,'window',None));dialog.setWindowTitle(_t('Mediciones 2D · Orígenes'));dialog.resize(510,410)
    layout=QVBoxLayout(dialog)
    intro=QLabel(_t('Dimensiones físicas del DXF original, no de su escala de emplazamiento.'));intro.setWordWrap(True);layout.addWidget(intro)
    target=QComboBox(dialog);target.addItem(_t('Nuevo cuadro'),None)
    for e in doc.doc.modelspace().query('MTEXT'):
        if report_data(e):
            p=e.dxf.insert;target.addItem(_t('Actualizar cuadro en {a0:g}, {a1:g} [{a2}]', a0=p.x, a1=p.y, a2=e.dxf.handle),e.dxf.handle)
    layout.addWidget(target)
    placements=QCheckBox(_t('Contar cada emplazamiento (plantas tipo repetidas)'),dialog);layout.addWidget(placements)
    note=QLabel(_t('Sin marcar: cada archivo se mide una sola vez. Si el anfitrión contiene copias de recintos de una referencia, elige solo uno de los orígenes.'));note.setWordWrap(True);layout.addWidget(note)
    listing=QListWidget(dialog);layout.addWidget(listing)
    available=tuple(reference_choices(doc))
    def target_entity():
        handle=target.currentData()
        return doc.doc.entitydb.get(handle) if handle else None
    def populate(*_):
        data=report_data(target_entity())
        selected=set(data['sources']) if data else {h for _,h in available}
        known={h for _,h in available}
        placements.setChecked(data['placements'] if data else False)
        listing.clear()
        entries=[('Dibujo activo',None),*available,*[(f'{h} (no disponible)',h) for h in sorted(selected-known)]]
        for name,handle in entries:
            item=QListWidgetItem(name,listing);item.setData(Qt.UserRole,handle)
            active=(data['model'] if data else True) if handle is None else handle in selected
            item.setCheckState(Qt.Checked if active else Qt.Unchecked)
    target.currentIndexChanged.connect(populate);populate()
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,dialog);layout.addWidget(buttons)
    buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
    if dialog.exec()!=QDialog.Accepted:return None
    checked=[listing.item(i).data(Qt.UserRole) for i in range(listing.count()) if listing.item(i).checkState()==Qt.Checked]
    return None if not checked else (None in checked,tuple(h for h in checked if h is not None),placements.isChecked(),target_entity())


def review(ctx,original,warnings,choice,config):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QLabel,QTableWidget,QTableWidgetItem,
                                   QDialogButtonBox,QFileDialog,QMessageBox,QPlainTextEdit)
    from . import measurement_report as report, measurement_drawing as drawing
    from .textactions import validate_text
    model,handles,placements,target=choice
    rows=report.apply_preferences(original,config.get('preferences',{}))
    dlg=QDialog(getattr(ctx.services,'window',None));dlg.setWindowTitle(_t('Mediciones 2D'));dlg.resize(1050,600)
    layout=QVBoxLayout(dlg)
    hint=QLabel(_t('Edita grupo, clasificación de recintos y coeficiente (0–1). El cuadro se actualiza únicamente por este comando.'));hint.setWordWrap(True);layout.addWidget(hint)
    if warnings:
        warning=QPlainTextEdit(dlg);warning.setReadOnly(True);warning.setPlainText('\n'.join(warnings));warning.setMaximumHeight(100);layout.addWidget(warning)
    table=QTableWidget(len(rows),8,dlg);table.setHorizontalHeaderLabels([_t('Origen'),_t('Grupo'),_t('Tipo'),_t('Concepto'),_t('Unidad'),_t('Cantidad'),_t('Coef.'),_t('Computable')]);layout.addWidget(table)
    for i,r in enumerate(rows):
        room=r.kind in ('Útil','Construida','Sin clasificar')
        for j,value in enumerate((r.source,r.group,r.kind,r.label,r.unit,f'{r.amount:.9g}',f'{r.coefficient:g}',f'{r.computed:.9g}')):
            item=QTableWidgetItem(str(value));table.setItem(i,j,item)
            if j not in (1,6) and not (j==2 and room):item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            if j==6 and not room:item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    for j,width in enumerate((170,120,145,230,60,90,70,100)):table.setColumnWidth(j,width)
    def read():
        result=[]
        for i,r in enumerate(rows):
            group=table.item(i,1).text().strip();kind=table.item(i,2).text().strip()
            if r.kind in ('Útil','Construida','Sin clasificar') and kind not in ('Útil','Construida','Sin clasificar'):
                raise ValueError('Clasificación: Útil, Construida o Sin clasificar.')
            if len(group)>160 or any(ord(c)<32 for c in group):raise ValueError('Grupo no válido.')
            result.append(report.coefficient(replace(r,group=group,kind=kind),table.item(i,6).text()))
        return tuple(result)
    def changed(item):
        if item.column()!=6:return
        try:
            r=report.coefficient(rows[item.row()],item.text());table.item(item.row(),7).setText(f'{r.computed:.9g}')
        except (ValueError,TypeError):table.item(item.row(),7).setText('—')
    table.itemChanged.connect(changed)
    buttons=QDialogButtonBox(QDialogButtonBox.Cancel,dlg);layout.addWidget(buttons)
    insert=buttons.addButton(_t('Actualizar cuadro') if target is not None else _t('Insertar cuadro'),QDialogButtonBox.AcceptRole)
    export=buttons.addButton(_t('Exportar CSV'),QDialogButtonBox.ActionRole)
    selected=[]
    def accept():
        try:
            result=read();text=validate_text(report.report_text(result,warnings))
            prefs=report.preferences(original,result)
            data=drawing.record(model,handles,placements,prefs)
            selected.extend((text,data));dlg.accept()
        except ValueError as exc:QMessageBox.warning(dlg,_t('Mediciones'),_t(str(exc)))
    def save():
        try:
            result=read();path,_=QFileDialog.getSaveFileName(dlg,_t('Exportar mediciones'),start_path(ctx.host,'mediciones.csv'),'CSV (*.csv)')
            if path:report.export_csv(path,result,warnings)
        except (ValueError,OSError) as exc:QMessageBox.warning(dlg,_t('Mediciones'),_t(str(exc)))
    insert.clicked.connect(accept);export.clicked.connect(save);buttons.rejected.connect(dlg.reject)
    return tuple(selected) if dlg.exec()==QDialog.Accepted else None


class MeasurementReportTool(Tool):
    command_name='ARCHMEASUREMENTREPORT'
    def start(self):
        self.name=self.command_name;self.ready=False
        try:
            self.doc=_document(self.ctx);actions._check_modelspace(self.doc)
            self.factor=_default_scale(self.ctx,self.doc)
            if self.factor is None:self.ctx.finish();return
            self.revision=self.doc.revision
            choice=choose_sources(self.ctx,self.doc)
            if choice is None:self.ctx.finish();return
            model,handles,placements,target=choice
            from . import measurement_report as report, measurement_drawing as drawing
            rows,warnings=report.collect(self.doc,model,handles,fallback=self.factor,count_placements=placements)
            if not rows:
                for w in warnings:self.ctx.echo(w)
                raise ValueError('No se han encontrado mediciones.')
            result=review(self.ctx,rows,warnings,choice,drawing.report_data(target) or {})
            if result is None:self.ctx.finish();return
            self.text,self.config=result
            self._check()
            if target is not None:
                self.ctx.execute(drawing.EditMeasurementReportCommand(self.doc,target,self.text,self.config));self.ctx.finish();return
            self.ready=True;self.prompt('Indica el punto de inserción del cuadro de mediciones:')
        except (ValueError,TypeError,OSError,ArithmeticError) as exc:
            _report(self.ctx,exc);self.ctx.finish()
    def _check(self):
        if _document(self.ctx) is not self.doc or self.doc.revision!=self.revision:raise ValueError('El dibujo ha cambiado. Repite el comando.')
        actions._check_modelspace(self.doc)
    def on_point(self,point):
        if not self.ready:return
        try:
            self._check()
            from .measurement_drawing import AddMeasurementReportCommand
            self.ctx.execute(AddMeasurementReportCommand(self.doc,point,self.text,self.config,self.factor))
        except ValueError as exc:_report(self.ctx,exc);return
        self.ready=False;self.ctx.finish()
    def ortho_applies(self):return False
    def on_cancel(self):self.ctx.finish()
