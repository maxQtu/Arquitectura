# SPDX-License-Identifier: GPL-3.0-or-later
"""Small daily-work entry points; advanced commands retain their semantics."""
from .textos import _t
from pathlib import Path
from .project_activity import _busy, _in_model
from .plant_references import read_preferences
from .project_files import read_member, locate_member
from .project_coordination import read_link, locate_document
from .plant_references_ui import configure_command, toggle_command


def linked_coordinator(document):
    """Use explicit, verified membership only, never guess from a filename."""
    if read_member(document) is not None:
        return locate_member(document)[0]
    if read_link(document) is not None:
        return locate_document(document)[0]
    return None


def open_coordinator(ctx, document, master):
    """Use native navigation, which reuses an existing tab and its history."""
    if (ctx.document is not document or _busy(ctx.host)
            or getattr(document,'edit_block',None) is not None
            or getattr(ctx.host,'_block_session',None) is not None):
        raise ValueError('Termina el comando activo o la edición de bloque antes de cambiar de dibujo.')
    target=Path(master).resolve()
    if not target.is_file():
        raise ValueError(_t('No se encuentra el coordinador: ')+str(target))
    opener=getattr(ctx.host,'open_path',None)
    if callable(opener):
        ctx.echo(_t('Proyecto: ')+target.name)
        opener(target)
        return True
    ctx.echo(_t('Abre el coordinador del proyecto: ')+str(target))
    return False


def references_command(ctx,*args):
    """First click configures; subsequent clicks toggle only auxiliary layers."""
    try:
        document=ctx.document
        if document is None or not _in_model(ctx,document) or _busy(ctx.host):
            raise ValueError('Termina el comando activo y vuelve a Modelo.')
        member=read_member(document)
        if member is None:
            raise ValueError('Abre una planta vinculada. Si es un proyecto nuevo, pulsa Proyecto en su coordinador.')
        pref=read_preferences(document)
        if pref is not None and (pref.project_id,pref.target_id)!=(member.project_id,member.file_id):
            raise ValueError('Las referencias pertenecen a otro proyecto. Revísalas en Opciones avanzadas.')
        if pref is None or not pref.sources or not pref.families:
            configure_command(ctx,*args)
        else:
            # Hide/show the last valid references even if the source is offline.
            # The existing toggle handles history and snap invalidation.
            toggle_command(ctx,*args)
    except Exception as exc:
        ctx.echo(_t('Referencias: ')+_t(str(exc)))
