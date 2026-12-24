# SPDX-License-Identifier: GPL-3.0-or-later
"""Coordination dashboard, manual review and print preflight for API 2."""
from .textos import _t
from dataclasses import replace
from pathlib import Path
from collections import Counter
import os
import tempfile
from .project_coordination import (RECORD,LINK,ROLES,Entry,ChangeCoordination,Snapshot,config,
    read_link,link_for,locate_document,master_for,audit,acknowledge,xref_graph)
from .project_files import active_path,read_files,read_member,relative_path,resolve
from .project_levels import new_id
from .actions import _check_modelspace
from .print_preflight import confirm_print, install_print_preflight


def open_documents(host):
    docs=[]
    sessions=getattr(host,'document_sessions',None)
    if callable(sessions):docs.extend(s.document for s in sessions() if s.document is not None)
    d=getattr(host,'document',None)
    if d is not None and d not in docs:docs.append(d)
    return tuple(docs)


def link_command(ctx,*args):
    from PySide6.QtWidgets import QFileDialog,QMessageBox
    try:
        d=ctx.document;_check_modelspace(d);path=active_path(d)
        if read_files(d) is not None or read_member(d) is not None:raise ValueError('Este DXF ya es una planta o coordinador.')
        old=read_link(d)
        if old is not None:
            box=QMessageBox(ctx.host);box.setWindowTitle(_t('Vínculo de documentación'))
            try:
                master,e=locate_document(d);box.setText(f'{master}\n{ROLES[e.role]}')
            except Exception as exc:box.setText(_t('Vínculo pendiente: ')+_t(str(exc)))
            repair=box.addButton(_t('Revisar ruta…'),QMessageBox.ButtonRole.ActionRole)
            unlink=box.addButton(_t('Desvincular'),QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QMessageBox.StandardButton.Cancel);box.exec()
            if box.clickedButton() is unlink:
                if ctx.document is d and read_link(d)==old:
                    ctx.execute(ChangeCoordination(d,LINK,None));ctx.echo(_t('Documento desvinculado. Guarda el DXF; el coordinador conserva su registro.'))
                return
            if box.clickedButton() is not repair:return
        filename,_=QFileDialog.getOpenFileName(ctx.host,_t('Selecciona el coordinador guardado'),str(path.parent),'DXF (*.dxf *.DXF)')
        if not filename:return
        value=link_for(d,filename)
        if ctx.document is not d or read_link(d)!=old:raise ValueError('El dibujo ha cambiado.')
        if value!=old:ctx.execute(ChangeCoordination(d,LINK,value))
        ctx.echo(_t('Documento vinculado. Guarda el DXF (Ctrl+S).'))
    except Exception as exc:ctx.echo(_t('Vincular documentación: ')+_t(str(exc)))


def update_active(ctx,*args):
    """Use established update commands on the active drawing only."""
    try:
        d=ctx.document;_check_modelspace(d)
        if master_for(d) is None:raise ValueError('Este dibujo no pertenece a un proyecto distribuido.')
        if read_member(d) is not None:
            from .plant_projections_ui import projections_command
            projections_command(ctx)
        from .linked_elevations import read_links
        if read_links(d.doc):ctx.echo(_t('Las vistas antiguas son estáticas; revísalas manualmente.'))
        if getattr(ctx,'host',None) is not None:
            from .roomwatch import refresh_room_watch
            refresh_room_watch(ctx.host,force=True)
        ctx.echo(_t('Actualización del dibujo activo terminada. Guarda y vuelve a comprobar. Superficies vinculadas se revisan con el observador habitual. Instalaciones, memorias y composición requieren revisión según sus herramientas habituales; no se registran automáticamente.'))
    except Exception as exc:ctx.echo(_t('Actualizar dibujo activo: ')+_t(str(exc)))


def coordination_command(ctx,*args):
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QTableWidget,QTableWidgetItem,
        QHeaderView,QAbstractItemView,QDialogButtonBox,QPushButton,QMessageBox,QFileDialog,QInputDialog)
    from PySide6.QtCore import Qt
    try:
        d=ctx.document;master=master_for(d)
        if master is None:raise ValueError('Registra las plantas con ARCHPROJECTFILES o vincula el documento con ARCHCOORDLINK.')
        is_master=active_path(d)==master and read_files(d) is not None
        report=audit(master,open_docs=open_documents(ctx.host))
        dlg=QDialog(ctx.host);dlg.setWindowTitle(_t('Centro de coordinación del proyecto'));dlg.resize(1150,660)
        layout=QVBoxLayout(dlg)
        note=QLabel(_t('Coordinador: ')+str(master)+_t('\nDiagnóstico avanzado de los DXF guardados. Usa Actualizar todo para regenerar lo posible. Las revisiones documentales son opcionales; no certifican el contenido ni la normativa.'),dlg)
        note.setWordWrap(True);layout.addWidget(note)
        table=QTableWidget(dlg);table.setColumnCount(4);table.setHorizontalHeaderLabels((_t('Archivo'),_t('Comprobación'),_t('Estado'),_t('Detalle')))
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents);table.horizontalHeader().setSectionResizeMode(3,QHeaderView.ResizeMode.Stretch)
        layout.addWidget(table,1);summary=QLabel(dlg);summary.setWordWrap(True);layout.addWidget(summary)
        def show():
            table.setRowCount(len(report.rows))
            for i,r in enumerate(report.rows):
                for j,v in enumerate((r.file,r.task,r.state,r.detail)):
                    item=QTableWidgetItem(v);item.setToolTip(v);table.setItem(i,j,item)
            table.resizeRowsToContents()
            counts=Counter(r.state for r in report.rows)
            summary.setText((_t('Sin avisos en las comprobaciones realizadas.') if report.ready else _t('Hay revisiones o incidencias pendientes.'))+' · '+' · '.join(f'{k}: {v}' for k,v in sorted(counts.items())))
        def selected():
            i=table.currentRow();return report.rows[i] if 0<=i<len(report.rows) else None
        def fail(exc):QMessageBox.warning(dlg,_t('Coordinación del proyecto'),_t(str(exc)))
        def refresh():
            nonlocal report
            try:
                if ctx.document is not d:raise ValueError('El dibujo activo cambió.')
                report=audit(master,open_docs=open_documents(ctx.host));show()
            except Exception as exc:fail(exc)
        def edit(remove=False,add=False):
            try:
                _check_modelspace(d)
                if not is_master or ctx.document is not d:raise ValueError('Abre el coordinador en Modelo.')
                old=config(d);row=selected();entry=next((e for e in old.entries if row and row.entry_id==e.id),None)
                if not add and entry is None:raise ValueError('Selecciona la fila de tipo documental que quieras editar.')
                if remove:
                    if QMessageBox.question(dlg,_t('Quitar documento'),_t('¿Quitar este documento del registro? No se borra ni modifica su DXF. Desvincúlalo allí si procede.'),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
                    new=replace(old,entries=tuple(e for e in old.entries if e!=entry))
                else:
                    filename,_=QFileDialog.getOpenFileName(dlg,_t('Selecciona el DXF de documentación'),str(master.parent if add else resolve(master,entry.path)),'DXF (*.dxf *.DXF)')
                    if not filename:return
                    path=Path(filename).resolve();snap=Snapshot();child,_=snap.get(path);back=read_link(child)
                    if read_files(child) is not None or read_member(child) is not None:raise ValueError('El DXF es una planta o coordinador.')
                    if back is not None and (entry is None or (back.project_id,back.entry_id)!=(old.project_id,entry.id) or resolve(path,back.master_path)!=master):raise ValueError('El DXF tiene otro vínculo. Revísalo primero.')
                    labels=list(ROLES.values());role,ok=QInputDialog.getItem(dlg,_t('Tipo de documento'),_t('Tipo:'),labels,list(ROLES).index(entry.role) if entry else 0,False)
                    if not ok:return
                    value=Entry(entry.id if entry else new_id(),relative_path(master,path),next(k for k,v in ROLES.items() if v==role))
                    if entry and replace(entry,reviewed='')==value:return
                    new=replace(old,entries=(*old.entries,value) if add else tuple(value if e==entry else e for e in old.entries))
                if config(d)!=old:raise ValueError('El registro cambió.')
                ctx.execute(ChangeCoordination(d,RECORD,new));dlg.accept();ctx.echo(_t('Registro de documentos modificado en memoria. Guarda el coordinador (Ctrl+S) y vincula los documentos nuevos con ARCHCOORDLINK.'))
            except Exception as exc:fail(exc)
        def record():
            try:
                _check_modelspace(d);row=selected()
                if not is_master or ctx.document is not d or row is None or not row.entry_id or not row.signature:raise ValueError('Selecciona una fila de revisión documental disponible en el coordinador guardado.')
                if QMessageBox.question(dlg,_t('Registrar revisión manual'),_t('¿Has comprobado personalmente este documento, actualizado lo necesario y guardado su DXF?\n\n')+row.file+_t('\nSe registra la versión revisada, no se genera geometría.'),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
                new=acknowledge(d,report,row.entry_id,open_docs=open_documents(ctx.host))
                if new!=config(d):ctx.execute(ChangeCoordination(d,RECORD,new))
                dlg.accept();ctx.echo(_t('Revisión documental registrada. Guarda el coordinador (Ctrl+S).'))
            except Exception as exc:fail(exc)
        def update():
            dlg.accept()
            if ctx.document is d:update_active(ctx)
        def export():
            try:
                filename,_=QFileDialog.getSaveFileName(dlg,_t('Guardar informe de coordinación'),str(master.parent/'Coordinacion.txt'),'Texto (*.txt)')
                if not filename:return
                path=Path(filename)
                if path.suffix.lower()!='.txt':path=path.with_suffix('.txt')
                # Explicit user-selected report output only. No DXF paths.
                with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as stream:
                    tmp=Path(stream.name);stream.write(report.text())
                try:os.replace(tmp,path)
                finally:tmp.unlink(missing_ok=True)
                ctx.echo(_t('Informe guardado: ')+str(path))
            except Exception as exc:fail(exc)
        def open_selected():
            try:
                row=selected()
                if row is None:raise ValueError('Selecciona una fila.')
                target=resolve(master,row.file)
                if not target.is_file():raise ValueError('El archivo no está disponible.')
                # Use the native tab/open workflow; no disk writes.
                for session in getattr(ctx.host,'document_sessions',lambda:[])():
                    doc=session.document
                    if getattr(doc,'path',None) and Path(doc.path).resolve()==target:
                        dlg.accept();ctx.host.switch_document(session);return
                if callable(getattr(ctx.host,'open_path',None)):
                    dlg.accept();ctx.host.open_path(target)
                else:QMessageBox.information(dlg,_t('Abrir archivo'),str(target)+_t('\nAbre este DXF mediante el comando Abrir de IngeCAD, actualiza y guarda.'))
            except Exception as exc:fail(exc)
        tools=QHBoxLayout();layout.addLayout(tools)
        def btn(text,fn):
            b=QPushButton(_t(text),dlg);b.clicked.connect(lambda _=False:fn());tools.addWidget(b);return b
        btn('Volver a comprobar',refresh);btn('Ir al archivo',open_selected);btn('Actualizar activo',update);btn('Informe TXT…',export)
        if is_master:
            editing=QHBoxLayout();layout.addLayout(editing)
            for text,fn in [('Añadir documento…',lambda:edit(add=True)),('Editar…',edit),('Quitar',lambda:edit(remove=True)),('Registrar revisión manual',record)]:
                b=QPushButton(_t(text),dlg);b.clicked.connect(lambda _=False,f=fn:f());editing.addWidget(b)
        footer=QDialogButtonBox(QDialogButtonBox.StandardButton.Close,dlg);footer.rejected.connect(dlg.reject);layout.addWidget(footer)
        show();dlg.exec()
    except Exception as exc:ctx.echo(_t('Centro de coordinación: ')+_t(str(exc)))


def print_issues(document,*,open_docs=()):
    """None means no distributed project; otherwise return concise warnings."""
    snap=Snapshot();master=master_for(document,snap)
    if master is None:return None
    docs=tuple(open_docs)
    if document not in docs:docs=(*docs,document)
    report=audit(master,open_docs=docs,snapshot=snap)
    messages=[f'{r.file} — {r.task}: {r.state}' for r in report.outstanding]
    path=active_path(document)
    registered={master,*[resolve(master,f.path) for f in read_files(snap.get(master)[0]).files],*[resolve(master,e.path) for e in report.config.entries]}
    if path not in registered:messages.append('El dibujo de composición activo no está registrado; su revisión documental no está comprobada.')
    _,issues=xref_graph(document,snap,open_docs=docs);messages.extend(issues)
    snap.verify()
    return tuple(dict.fromkeys(messages))




