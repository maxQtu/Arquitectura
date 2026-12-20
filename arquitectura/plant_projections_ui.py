# SPDX-License-Identifier: GPL-3.0-or-later
"""Arrival projections for the active linked plant; no automatic disk writes."""
from .textos import _t
from .plant_projections import prepare, ChangeProjections
from .project_files import read_member


def sync_plant(ctx, document=None, *, automatic=False):
    d=ctx.document if document is None else document
    try:
        if ctx.document is not d:return
        if read_member(d) is None:
            if not automatic:ctx.echo(_t('Abre una planta vinculada con ARCHPROJECTLINK, no el coordinador.'))
            return
        if automatic and (getattr(d,'active_layout',None) is not None or getattr(d,'edit_block',None) is not None):
            ctx.echo(_t('Proyecciones: entra en Modelo y ejecuta ARCHPLANTPROJECTIONS.'))
            return
        plan=prepare(d);cmd=ChangeProjections(d,plan)
        if cmd.changed:
            ctx.execute(cmd)
            ctx.echo(_t('Proyecciones de planta: {a0} grupo(s) generado(s) o actualizado(s). Guarda este DXF (Ctrl+S).', a0=len(plan.groups)))
        elif not automatic:ctx.echo(_t('Proyecciones de planta: {a0} grupo(s), sin cambios.', a0=len(plan.groups)))
        for note in plan.notes:
            if not automatic or note.startswith('Proyección superior'):ctx.echo(note)
    except Exception as exc:
        ctx.echo(_t('Proyecciones de planta: ')+_t(str(exc))+_t(' Se conserva la última representación; revisa las fuentes.'))


def projections_command(ctx,*args):
    sync_plant(ctx)
    from .plant_references_ui import sync_references
    sync_references(ctx)


def on_plant_open(ctx,document):
    sync_plant(ctx,document,automatic=True)
    from .plant_references_ui import sync_references
    sync_references(ctx,document,automatic=True)


def clear_command(ctx,*args):
    from PySide6.QtWidgets import QMessageBox
    try:
        d=ctx.document;cmd=ChangeProjections(d)
        if not cmd.changed:ctx.echo(_t('No hay proyecciones de planta que eliminar.'));return
        if QMessageBox.question(ctx.host,_t('Eliminar proyecciones'),_t('Se eliminan únicamente las representaciones derivadas del dibujo activo. Los originales y los demás DXF no se modifican. Si la planta sigue vinculada, se regenerarán al abrirla o sincronizarla. ¿Continuar?'),QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        if ctx.document is not d:raise ValueError('El dibujo activo ha cambiado.')
        ctx.execute(cmd);ctx.echo(_t('Proyecciones eliminadas. Guarda el dibujo para conservar el cambio.'))
    except Exception as exc:ctx.echo(_t('Eliminar proyecciones: ')+_t(str(exc)))
