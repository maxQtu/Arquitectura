# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit project/plant membership and saved-source revision review."""
from .textos import _t
from dataclasses import replace
from pathlib import Path

from .project_files import (MASTER, MEMBER, Alignment, PlantFile, FileProject,
    ChangeFileRecord, active_path, resolve, relative_path, known_factor, insunits,
    read_files, read_member, validate_registry, membership_for, locate_member,
    import_candidates, review_files, acknowledge, saved_coordinator, _disk)
from .project_levels import new_id, read_project
from .actions import _check_modelspace


def _level_label(project, lid):
    level = next((l for l in project.levels if l.id == lid), None)
    if level is None:
        return 'Nivel ausente: '+lid
    blocks = ', '.join(b.name for b in project.blocks if b.id in level.blocks)
    group = '' if level.blocks == ('managed',) else f' ({blocks})'
    return f'{level.name}{group} [{level.elevation_m:+.3f} m]'


def files_command(ctx, *args):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox,
        QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
        QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTableWidget,
        QTableWidgetItem, QVBoxLayout)
    try:
        d = ctx.document; _check_modelspace(d); owner = active_path(d)
        if read_member(d) is not None:
            raise ValueError('Este DXF es una planta vinculada. Abre el coordinador para gestionar los archivos; usa ARCHPROJECTSYNC para consultar el estado.')
        levels = read_project(d)
        if levels is None or not levels.levels:
            raise ValueError('Define los niveles en el Gestor de niveles del DXF coordinador.')
        before = read_files(d)
        registry = before or FileProject(new_id())
        dlg = QDialog(ctx.host); dlg.setWindowTitle(_t('Archivos del proyecto — Arquitectura')); dlg.resize(1100, 570)
        layout = QVBoxLayout(dlg)
        intro = QLabel(_t('Coordinador: ')+str(owner)+_t('\nRegistra los DXF de planta y sus niveles. La correspondencia XY es independiente del emplazamiento de las XREF. '
                       'Solo se modifica el DXF activo; guarda el coordinador antes de vincular cada planta. Este gestor registra y revisa fuentes; las proyecciones se generan en cada planta vinculada.'), dlg)
        intro.setWordWrap(True); layout.addWidget(intro)
        table = QTableWidget(0, 6, dlg)
        table.setHorizontalHeaderLabels((_t('Archivo DXF'), _t('Niveles asignados'), _t('m/unidad'), _t('Origen X (m)'), _t('Origen Y (m)'), _t('Giro (°)')))
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(table, 1)
        info = QLabel('', dlg); info.setWordWrap(True); layout.addWidget(info)
        controls = QHBoxLayout()
        import_btn = QPushButton(_t('Importar referencias de niveles…'), dlg)
        add = QPushButton(_t('Añadir DXF…'), dlg); edit = QPushButton(_t('Editar correspondencia…'), dlg)
        remove = QPushButton(_t('Quitar del proyecto'), dlg)
        for b in (import_btn, add, edit, remove): controls.addWidget(b)
        controls.addStretch(); layout.addLayout(controls)
        footer = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dlg)
        footer.button(QDialogButtonBox.StandardButton.Ok).setText(_t('Guardar registro en dibujo')); layout.addWidget(footer)

        def fail(exc): QMessageBox.warning(dlg, _t('Archivos del proyecto'), _t(str(exc)))
        def refresh():
            table.setRowCount(len(registry.files))
            for i, f in enumerate(registry.files):
                a = f.alignment
                row = (f.path, '\n'.join(_level_label(levels, lid) for lid in f.levels), f'{a.metres_per_unit:g}',
                       f'{a.x_m:.4f}', f'{a.y_m:.4f}', f'{a.angle_deg:.4f}')
                for j, value in enumerate(row):
                    cell = QTableWidgetItem(value); cell.setToolTip(value); table.setItem(i,j,cell)
            table.resizeRowsToContents()
            covered = {lid for f in registry.files for lid in f.levels}
            missing = [_level_label(levels,l.id) for l in levels.levels if l.id not in covered]
            info.setText(_t('{a0} archivos; {a1}/{a2} niveles registrados. ', a0=len(registry.files), a1=len(covered), a2=len(levels.levels))
                         + (_t('Sin DXF registrado: ')+ '; '.join(missing) if missing else _t('Todos los niveles registrados.')))

        def edit_file(old=None):
            nonlocal registry
            try:
                current = resolve(owner, old.path) if old else owner.parent
                name, _ = QFileDialog.getOpenFileName(dlg, _t('Selecciona DXF de planta (para editar, confirma el mismo archivo)'), str(current), 'DXF (*.dxf *.DXF)')
                if not name: return
                path = Path(name).resolve()
                if path == owner or any(resolve(owner,f.path)==path for f in registry.files if f is not old):
                    raise ValueError('El coordinador o una planta ya registrada no puede añadirse dos veces.')
                drawing, _ = _disk(path)
                if read_files(drawing) is not None: raise ValueError('Este archivo es un coordinador, no una planta.')
                member = read_member(drawing)
                if member and (not old or member.project_id != registry.id or member.file_id != old.id or resolve(path,member.master_path) != owner):
                    raise ValueError('El archivo tiene otro vínculo. Revísalo o desvincúlalo explícitamente en la propia planta.')
                sub = QDialog(dlg); sub.setWindowTitle(_t('Correspondencia de planta: ')+path.name); sub.resize(590, 510)
                sl = QVBoxLayout(sub)
                n = QLabel(_t('Selecciona los niveles de este DXF para las referencias auxiliares. '
                           'La correspondencia convierte las coordenadas locales en metros comunes; si las plantas ya comparten origen y orientación, deja X=Y=giro=0. '
                           'Las vistas automáticas usan los dibujos asignados en el Gestor de niveles.'), sub)
                n.setWordWrap(True); sl.addWidget(n)
                choices = QListWidget(sub); sl.addWidget(choices, 1)
                occupied = {lid for f in registry.files if f is not old for lid in f.levels}
                for level in sorted(levels.levels, key=lambda l:(l.elevation_m,l.id)):
                    if level.id in occupied: continue
                    item = QListWidgetItem(_level_label(levels, level.id), choices)
                    item.setData(Qt.ItemDataRole.UserRole, level.id)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked if old and level.id in old.levels else Qt.CheckState.Unchecked)
                form = QFormLayout(); sl.addLayout(form)
                code = insunits(drawing); factor = known_factor(drawing)
                unit = QComboBox(sub)
                if factor is None:
                    if code: raise ValueError('Unidad DXF no compatible; revisa UNITS.')
                    unit.addItem(_t('Selecciona unidad de dibujo…'), None)
                    for label, f in [('Metros',1.),('Centímetros',.01),('Milímetros',.001)]: unit.addItem(label,f)
                    if old and old.unit_code==0:
                        i=unit.findData(old.alignment.metres_per_unit)
                        if i>=0: unit.setCurrentIndex(i)
                    form.addRow(_t('DXF sin unidades: confirma'),unit)
                else:
                    form.addRow(_t('Unidades DXF'), QLabel(_t('{a0:g} m por unidad', a0=factor),sub))
                a = old.alignment if old else Alignment()
                def spin(value, limit):
                    w = QDoubleSpinBox(sub); w.setDecimals(6); w.setRange(-limit,limit); w.setValue(value); w.setKeyboardTracking(False); return w
                xx=spin(a.x_m,1e9); yy=spin(a.y_m,1e9); angle=spin(a.angle_deg,360.)
                form.addRow(_t('Origen local X=0 en proyecto X (m)'),xx); form.addRow(_t('Origen local Y=0 en proyecto Y (m)'),yy); form.addRow(_t('Giro antihorario (°)'),angle)
                buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel,sub); sl.addWidget(buttons)
                result=[]
                def accept():
                    try:
                        ids=tuple(choices.item(i).data(Qt.ItemDataRole.UserRole) for i in range(choices.count()) if choices.item(i).checkState()==Qt.CheckState.Checked)
                        f=known_factor(drawing) if code else unit.currentData()
                        if f is None: raise ValueError('Confirma las unidades del DXF.')
                        entry=PlantFile(old.id if old else new_id(),relative_path(owner,path),ids,Alignment(f,xx.value(),yy.value(),angle.value()),unit_code=code)
                        if old and replace(old,reviewed='')==entry: entry=old
                        result.append(entry); sub.accept()
                    except Exception as exc: QMessageBox.warning(sub,_t('Correspondencia de planta'),_t(str(exc)))
                buttons.accepted.connect(accept); buttons.rejected.connect(sub.reject)
                if sub.exec()!=QDialog.DialogCode.Accepted: return
                candidate=replace(registry,files=tuple(result[0] if f is old else f for f in registry.files) if old else (*registry.files,result[0]))
                validate_registry(d,candidate); registry=candidate; refresh()
            except Exception as exc: fail(exc)

        def import_refs():
            nonlocal registry
            try:
                rows,issues=import_candidates(d)
                paths={resolve(owner,f.path) for f in registry.files}; used={lid for f in registry.files for lid in f.levels}
                new=[]; skipped=[]
                for f in rows:
                    if resolve(owner,f.path) in paths or used.intersection(f.levels): skipped.append(f.path); continue
                    new.append(f); used.update(f.levels)
                text=f'{len(new)} nuevos archivos con sus niveles. Se propone origen común y giro 0, sin utilizar la posición de las XREF en papel. '
                text+='Confirma solo si las plantas están dibujadas con el mismo origen y orientación; puedes editar cada correspondencia después.'
                if skipped: text+='\nYa registrados o con niveles ocupados: '+', '.join(skipped)
                if issues: text+='\nIncidencias:\n'+'\n'.join(issues)
                if not new: QMessageBox.information(dlg,_t('Importar referencias'),_t(text)); return
                if QMessageBox.question(dlg,_t('Importar referencias'),_t(text),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes: return
                candidate=replace(registry,files=(*registry.files,*new)); validate_registry(d,candidate);registry=candidate;refresh()
            except Exception as exc: fail(exc)
        def selected():
            i=table.currentRow();return registry.files[i] if 0<=i<len(registry.files) else None
        def delete():
            nonlocal registry
            old=selected()
            if old and QMessageBox.question(dlg,_t('Quitar planta'),_t('Se elimina la asignación del coordinador, sin borrar ni modificar el DXF. Si estaba vinculado, desvincúlalo desde la planta. ¿Continuar?'),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes:
                registry=replace(registry,files=tuple(f for f in registry.files if f is not old));refresh()
        def save():
            try:
                if ctx.document is not d or read_files(d)!=before or read_project(d)!=levels: raise ValueError('El dibujo o los niveles han cambiado. Reabre el gestor.')
                validate_registry(d,registry)
                if before!=registry:ctx.execute(ChangeFileRecord(d,MASTER,registry))
                dlg.accept();ctx.echo(_t('Registro de archivos actualizado en memoria. Guarda el coordinador (Ctrl+S) antes de vincular las plantas.'))
            except Exception as exc: fail(exc)
        import_btn.clicked.connect(import_refs); add.clicked.connect(lambda:edit_file());edit.clicked.connect(lambda:edit_file(selected()) if selected() else None)
        remove.clicked.connect(delete);table.cellDoubleClicked.connect(lambda *_:edit_file(selected()) if selected() else None)
        footer.accepted.connect(save); footer.rejected.connect(dlg.reject);refresh();dlg.exec()
    except Exception as exc:ctx.echo(_t('Archivos del proyecto: ')+_t(str(exc)))


def link_command(ctx, *args):
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    try:
        d=ctx.document; _check_modelspace(d); path=active_path(d)
        if read_files(d) is not None:raise ValueError('El coordinador no puede ser también una planta.')
        old=read_member(d)
        if old is not None:
            box=QMessageBox(ctx.host);box.setWindowTitle(_t('Vínculo de planta'))
            try:
                master,_,entry,project=locate_member(d)
                text='Coordinador: '+str(master)+'\n'+'\n'.join(_level_label(project,lid) for lid in entry.levels)
            except Exception as exc:text='Vínculo pendiente de revisión: '+str(exc)
            box.setText(_t(text));box.setInformativeText(_t('Puedes revisar la ruta del mismo proyecto o desvincular esta planta. No se modifican otros DXF.'))
            relink=box.addButton(_t('Revisar ruta…'),QMessageBox.ButtonRole.ActionRole)
            unlink=box.addButton(_t('Desvincular planta'),QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QMessageBox.StandardButton.Cancel);box.exec()
            if box.clickedButton() is unlink:
                if QMessageBox.question(ctx.host,_t('Desvincular planta'),_t('¿Eliminar el vínculo de esta planta? El coordinador conservará su asignación hasta que la quites allí.'),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes:
                    ctx.execute(ChangeFileRecord(d,MEMBER,None));ctx.echo(_t('Planta desvinculada en memoria. Guarda el DXF.'))
                return
            if box.clickedButton() is not relink:return
        filename,_=QFileDialog.getOpenFileName(ctx.host,_t('Selecciona el DXF coordinador guardado'),str(path.parent),'DXF (*.dxf *.DXF)')
        if not filename:return
        member=membership_for(d,filename)
        if old!=member:
            if ctx.document is not d or read_member(d)!=old:raise ValueError('El dibujo ha cambiado.')
            ctx.execute(ChangeFileRecord(d,MEMBER,member))
        ctx.echo(_t('Planta vinculada al proyecto. Guarda este DXF (Ctrl+S). ARCHPROJECTSYNC consulta las fuentes guardadas.'))
    except Exception as exc:ctx.echo(_t('Vincular planta: ')+_t(str(exc)))


def sync_command(ctx, *args):
    from PySide6.QtWidgets import (QDialog,QDialogButtonBox,QHeaderView,QLabel,QMessageBox,QTableWidget,QTableWidgetItem,QAbstractItemView,QVBoxLayout)
    try:
        d=ctx.document; _check_modelspace(d); active_path(d);registry=read_files(d);is_master=registry is not None
        if is_master: master_doc=d
        else:
            path,registry,_,_=locate_member(d);master_doc=saved_coordinator(path)
            if read_files(master_doc)!=registry:raise ValueError('El coordinador cambió durante la lectura. Repite el comando.')
        project=read_project(master_doc);rows=review_files(master_doc,registry)
        dlg=QDialog(ctx.host);dlg.setWindowTitle(_t('Sincronización de fuentes — Arquitectura'));dlg.resize(1050,560);layout=QVBoxLayout(dlg)
        note=QLabel(_t('Coordinador: ')+str(master_doc.path)+_t('\nComprobación de DXF guardados, identidades, cotas y correspondencias. '
                    'No se escriben archivos cerrados. Registrar revisión solo fija la firma de las fuentes consultadas. En una planta puedes actualizar las llegadas y las proyecciones de forjados, cubiertas y huecos.')
                    + (_t('\nEl dibujo activo tiene cambios sin guardar; guarda antes de compartirlos.') if d.dirty else '')
                    + (_t('\nPara registrar revisión abre el coordinador; para generar proyecciones utiliza el botón de actualización.') if not is_master else ''),dlg)
        note.setWordWrap(True);layout.addWidget(note)
        table=QTableWidget(len(rows),4,dlg);table.setHorizontalHeaderLabels((_t('Archivo'),_t('Niveles'),_t('Estado'),_t('Detalle')))
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents);table.horizontalHeader().setSectionResizeMode(3,QHeaderView.ResizeMode.Stretch)
        for i,r in enumerate(rows):
            for j,text in enumerate((r.file.path,'\n'.join(_level_label(project,lid) for lid in r.file.levels),r.state,r.detail)):
                item=QTableWidgetItem(text);item.setToolTip(_t(text));table.setItem(i,j,item)
        table.resizeRowsToContents();layout.addWidget(table,1)
        missing={l.id for l in project.levels}-{lid for f in registry.files for lid in f.levels}
        counts={}
        for r in rows:counts[r.state]=counts.get(r.state,0)+1
        summary=QLabel(' · '.join(f'{k}: {v}' for k,v in sorted(counts.items()))+_t(' · Niveles sin registrar: {a0}', a0=len(missing)),dlg);summary.setWordWrap(True);layout.addWidget(summary)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close,dlg);layout.addWidget(buttons);buttons.rejected.connect(dlg.reject)
        if is_master:
            save=buttons.addButton(_t('Registrar revisión de fuentes válidas'),QDialogButtonBox.ButtonRole.ActionRole)
            save.setEnabled(any(r.signature and r.state!='Revisado' for r in rows))
            def apply():
                try:
                    if ctx.document is not d:raise ValueError('El dibujo ha cambiado.')
                    updated=acknowledge(d,registry,rows)
                    if updated!=registry:ctx.execute(ChangeFileRecord(d,MASTER,updated))
                    dlg.accept();ctx.echo(_t('Revisión registrada en el coordinador. Guarda el DXF. No se ha generado geometría.'))
                except Exception as exc:QMessageBox.warning(dlg,_t('Sincronización'),_t(str(exc)))
            save.clicked.connect(apply)
        else:
            projections=buttons.addButton(_t('Actualizar proyecciones en esta planta'),QDialogButtonBox.ButtonRole.ActionRole)
            def apply_projections():
                dlg.accept()
                from .plant_projections_ui import projections_command
                if ctx.document is d:projections_command(ctx)
            projections.clicked.connect(apply_projections)
        dlg.exec()
    except Exception as exc:ctx.echo(_t('Sincronización de fuentes: ')+_t(str(exc)))
