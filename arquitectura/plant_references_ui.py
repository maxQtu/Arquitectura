# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in auxiliary source selection, visibility and refresh in active Model."""
from .textos import _t
from .plant_references import Preferences, FAMILIES, read_preferences, prepare, ChangeReferences
from .project_files import read_member, locate_member
from .help_controls import install_guide_snap_policy, _clear_active_snap


def _execute(ctx,document,command):
    if ctx.document is not document:raise ValueError('El dibujo activo ha cambiado.')
    if command.changed:
        install_guide_snap_policy(document)
        ctx.execute(command)
        _clear_active_snap(ctx)
        return True
    return False


def sync_references(ctx,document=None,*,automatic=False):
    d=ctx.document if document is None else document
    try:
        if ctx.document is not d or read_member(d) is None:return
        pref=read_preferences(d)
        if pref is None:return  # opt-in: no additional reads or geometry in legacy projects
        if automatic and (getattr(d,'active_layout',None) is not None or getattr(d,'edit_block',None) is not None):return
        plan=prepare(d,pref);cmd=ChangeReferences(d,plan)
        changed=_execute(ctx,d,cmd)
        if changed:ctx.echo(_t('Referencias auxiliares: {a0} contorno(s) actualizados. Guarda este DXF (Ctrl+S).', a0=len(plan.groups)))
        elif not automatic:ctx.echo(_t('Referencias auxiliares: {a0} contorno(s), sin cambios.', a0=len(plan.groups)))
    except Exception as exc:ctx.echo(_t('Referencias auxiliares: ')+_t(str(exc))+_t(' Se conserva la última referencia válida.'))


def configure_command(ctx,*args):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QListWidget,QListWidgetItem,
                                   QCheckBox,QDialogButtonBox,QMessageBox,QGroupBox)
    try:
        d=ctx.document;_,registry,target,project=locate_member(d)
        old=read_preferences(d) or Preferences(registry.id,target.id)
        if (old.project_id,old.target_id)!=(registry.id,target.id):raise ValueError('Retira las referencias del proyecto anterior antes de configurar otras.')
        dlg=QDialog(ctx.host);dlg.setWindowTitle(_t('Referencias auxiliares entre plantas'));dlg.resize(620,520)
        layout=QVBoxLayout(dlg)
        label=QLabel(_t('Selecciona uno o varios DXF guardados. Las referencias se alinean por el origen de proyecto, son capturables y no imprimibles. Para un DXF con varias zonas puedes seleccionar el archivo completo o niveles concretos, no ambos.'),dlg);label.setWordWrap(True);layout.addWidget(label)
        choices=QListWidget(dlg);layout.addWidget(choices,1);levels={l.id:l for l in project.levels};valid=set()
        def add(text,key):
            item=QListWidgetItem(text,choices);item.setData(Qt.ItemDataRole.UserRole,list(key));item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if key in old.sources else Qt.CheckState.Unchecked);valid.add(key)
        for source in registry.files:
            if source.id==target.id:continue
            names=' / '.join(f'{levels[l].name} ({levels[l].elevation_m:+.2f} m)' for l in source.levels)
            add(source.path+' — '+names,(source.id,''))
            if len(source.levels)>1:
                for lid in source.levels:
                    l=levels[lid];add(f'    Zona / nivel: {l.name} ({l.elevation_m:+.2f} m) — '+source.path,(source.id,lid))
        if set(old.sources)-valid:
            warn=QLabel(_t('Hay fuentes anteriores retiradas del registro. Revisa la selección antes de aceptar.'),dlg);warn.setWordWrap(True);layout.addWidget(warn)
        group=QGroupBox(_t('Familias de elementos'),dlg);row=QHBoxLayout(group);checks={}
        for key,(_,_,text) in FAMILIES.items():
            check=QCheckBox(_t(text),group);check.setChecked(key in old.families);row.addWidget(check);checks[key]=check
        layout.addWidget(group)
        vis=QCheckBox(_t('Mostrar las referencias en la planta activa'),dlg);vis.setChecked(old.visible);layout.addWidget(vis)
        label=QLabel(_t('Colores y tipos de línea: editar las capas ARQ-REF-PLANTA-* desde el gestor de capas. Guarda las fuentes antes de actualizar.'),dlg);label.setWordWrap(True);layout.addWidget(label)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel,dlg);layout.addWidget(buttons);buttons.rejected.connect(dlg.reject)
        def apply():
            try:
                if ctx.document is not d:raise ValueError('El dibujo activo ha cambiado.')
                sources=tuple(tuple(choices.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(choices.count()) if choices.item(i).checkState()==Qt.CheckState.Checked)
                pref=Preferences(registry.id,target.id,sources,tuple(k for k,c in checks.items() if c.isChecked()),vis.isChecked())
                plan=prepare(d,pref);cmd=ChangeReferences(d,plan);_execute(ctx,d,cmd)
                ctx.echo(_t('Referencias auxiliares: {a0} contorno(s). Guarda este DXF (Ctrl+S).', a0=len(plan.groups)));dlg.accept()
            except Exception as exc:QMessageBox.warning(dlg,_t('Referencias auxiliares'),_t(str(exc)))
        buttons.accepted.connect(apply);dlg.exec()
    except Exception as exc:ctx.echo(_t('Referencias auxiliares: ')+_t(str(exc)))


def toggle_command(ctx,*args):
    try:
        d=ctx.document;pref=read_preferences(d)
        if pref is None:ctx.echo(_t('Configura primero las referencias con ARCHPLANTREFERENCES.'));return
        cmd=ChangeReferences(d,visible=not pref.visible);_execute(ctx,d,cmd)
        ctx.echo(_t('Referencias auxiliares ')+(_t('mostradas') if not pref.visible else _t('ocultas'))+_t('. Las proyecciones imprimibles no cambian.'))
    except Exception as exc:ctx.echo(_t('Referencias auxiliares: ')+_t(str(exc)))


def clear_references_command(ctx,*args):
    from PySide6.QtWidgets import QMessageBox
    try:
        d=ctx.document;cmd=ChangeReferences(d,clear=True)
        if not cmd.changed:ctx.echo(_t('No hay referencias auxiliares que retirar.'));return
        if QMessageBox.question(ctx.host,_t('Retirar referencias auxiliares'),_t('Se retiran la configuración y las referencias auxiliares del DXF activo. No se eliminan proyecciones imprimibles ni originales. ¿Continuar?'),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        _execute(ctx,d,cmd);ctx.echo(_t('Referencias auxiliares retiradas. Guarda el dibujo.'))
    except Exception as exc:ctx.echo(_t('Referencias auxiliares: ')+_t(str(exc)))
