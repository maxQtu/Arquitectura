# SPDX-License-Identifier: GPL-3.0-or-later
"""Conservative update of explicit view DXFs; retain user-authored geometry.

Use the previous drawing as destination, so arbitrary native manual entities,
styles, blocks, layouts, dictionaries and handles are retained. The generated
geometry alone is replaced. Never save the input drawing in this module.
"""
import re
from uuid import uuid4
from ezdxf import xref
from .automatic_views_2d import RECORD,VIEW_APPID
from .section_plans import PLAN_APPID
from .sections import NOTE_APPID, moved_stair_notes


def section_note_positions(drawing):
    by_view={}
    for entity in drawing.modelspace().query('INSERT'):
        if entity.has_xdata(NOTE_APPID) and entity.has_xdata(VIEW_APPID):
            tags=entity.get_xdata(VIEW_APPID)
            if len(tags)==1 and tags[0].code==1000:
                by_view.setdefault(tags[0].value,[]).append(entity)
    return {name:moved_stair_notes(notes) for name,notes in by_view.items()}


def _delete_unused_blocks(drawing, names):
    names = {name for name in names if name in drawing.blocks}
    while names:
        # ezdxf.blkrefs does not exist in the ezdxf bundled with IngeCAD;
        # count INSERT references ourselves across layouts and blocks.
        counts = {}
        for layout in drawing.layouts:
            for entity in layout.query('INSERT'):
                counts[entity.dxf.name] = counts.get(entity.dxf.name, 0) + 1
        for block in drawing.blocks:
            for entity in block.query('INSERT'):
                counts[entity.dxf.name] = counts.get(entity.dxf.name, 0) + 1
        unused = {name for name in names if counts.get(name, 0) == 0}
        if not unused:
            break
        for name in unused:
            drawing.blocks.delete_block(name, safe=True)
        names.difference_update(unused)


# Layers renamed by the xref loader on a previous update, e.g.
# ARQ_VISTAS$5$ARQ-BARANDILLAS.  Nobody authors on those by hand: an
# unmarked entity sitting on one is a remnant of an earlier generation
# that lost its ownership tag, not manual work to preserve.
_STALE_LAYER=re.compile(r'^ARQ_VISTAS\$\d+\$',re.IGNORECASE)


def _delete_unused_generated_layers(drawing, fresh_names):
    """Drop generated layers nothing uses any more.

    Without this the layer table grows one prefixed copy of every
    generated layer per update, and the loader renames the incoming
    layers again because the clean names are still taken.
    """
    used=set()
    for layout in drawing.layouts:
        used.update(e.dxf.layer for e in layout)
    for block in drawing.blocks:
        used.update(e.dxf.layer for e in block)
    for layer in list(drawing.layers):
        name=layer.dxf.name
        if name in used or name in ('0','Defpoints'):
            continue
        if _STALE_LAYER.match(name) or name in fresh_names:
            drawing.layers.remove(name)


def merge_manual(old,new,meta,counts):
    from core.document import Document
    from .view_graphics_2d import STYLES
    source=new.doc;space=old.modelspace();warnings=[]
    existing_names={name for name,_ in meta['counts']}
    generated=set();obsolete=[]
    # V2: ownership tags survive ungrouping. A user must explicitly remove
    # the tag to detach a generated entity; edits to it are never merged.
    if meta['version']==2:
        for e in space:
            if e.has_xdata(VIEW_APPID):
                tags=e.get_xdata(VIEW_APPID)
                if len(tags)!=1 or tags[0].code!=1000 or tags[0].value not in existing_names:
                    raise ValueError('Hay marcas de vistas inválidas. No se ha actualizado el archivo.')
                generated.add(e.dxf.handle)
            elif _STALE_LAYER.match(e.dxf.layer):
                generated.add(e.dxf.handle)
    else:
        warnings.append('Migración dev20/21: se conservan las entidades ajenas a los grupos originales, pero las vistas se remaquetan. Revisa la posición de las anotaciones.')
    for i,(name,_) in enumerate(meta['counts'],1):
        group_name=f'ARQ_VISTA_{i:03d}';group=old.groups.get(group_name)
        if group is None:
            if meta['version']==1:raise ValueError('Falta un grupo antiguo de vistas. Genera un DXF nuevo; no es seguro distinguir sus entidades manuales.')
            continue
        if group.dxf.description!=name:raise ValueError('Un grupo de vistas cambió de identidad. Genera un DXF nuevo.')
        if meta['version']==1:generated.update(e.dxf.handle for e in group if e.is_alive)
        obsolete.append(group_name)
    manual_count=sum(e.dxf.handle not in generated for e in space)
    # A paper-space or independent block may contain copies of generated
    # geometry. Do not remove those; only the marked modelspace is managed.
    old_generated_blocks={e.dxf.name for e in space if e.dxf.handle in generated and e.dxftype()=='INSERT'
                          and e.dxf.name.startswith(('ARQ_NOTA_ESCALERA_', 'ARQ_V'))}
    from .xref_export import _inserted_blocks
    for entity in space.query('INSERT'):
        if entity.dxf.handle in generated and entity.has_xdata(PLAN_APPID) and entity.block() is not None:
            old_generated_blocks.add(entity.dxf.name)
            old_generated_blocks.update(block.name for block in _inserted_blocks(old, (entity.block(),)).values()
                                        if block.name.startswith(('ARQ_REF_CORTE', 'ARQ_V')))
    for name in obsolete:old.groups.delete(name)
    # Save the user's existing order before removing generated entities.
    from ezdxf import reorder
    manual_order=[e.dxf.handle for e in reorder.ascending(space,list(space.get_redraw_order())) if e.dxf.handle not in generated]
    for e in list(space):
        if e.dxf.handle in generated:space.delete_entity(e)
    _delete_unused_blocks(old, old_generated_blocks)
    _delete_unused_generated_layers(
        old, {layer.dxf.name for layer in source.layers})
    for name,group in list(old.groups):
        # Manual groups may contain some generated members. Keep surviving
        # entities; remove empty groups (DXF group requires live members).
        group.purge(old)
        if not len(group):old.groups.delete(name)
    # New names for generated block definitions prevent collisions with old
    # or manually customized definitions. Keep existing manual layer styles.
    token=uuid4().hex[:12];renamed={}
    for block in list(source.blocks):
        if not block.name.startswith('*'):
            name=block.name;fresh=f'ARQ_V{token}_{name}'
            source.blocks.rename_block(name,fresh);renamed[name]=fresh
    for block in source.blocks:
        for e in block.query('INSERT'):
            if e.dxf.name in renamed:e.dxf.name=renamed[e.dxf.name]
    # On a legacy migration, upgrade only known generated layers, not a
    # layer shared with manually added entities. V2 custom weights persist.
    used_manually={e.dxf.layer.casefold() for e in space}
    if meta['version']==1:
        for name,(color,weight) in STYLES.items():
            if name in old.layers and name in source.layers and name.casefold() not in used_manually:
                entry=old.layers.get(name);entry.color=color;entry.dxf.lineweight=weight
    before={e.dxf.handle for e in space}
    loader=xref.Loader(source,old,conflict_policy=xref.ConflictPolicy.KEEP)
    loader.load_modelspace();loader.execute()
    added=[e for e in space if e.dxf.handle not in before]
    if len(added)!=sum(n for _,n in counts):raise ValueError('La importación de las nuevas vistas no conservó todas las entidades.')
    by_name={name:[] for name,_ in counts}
    for e in added:
        if not e.has_xdata(VIEW_APPID):raise ValueError('Falta identificación de una vista regenerada.')
        name=e.get_xdata(VIEW_APPID)[0].value
        if name not in by_name:raise ValueError('Identificación de vista inesperada.')
        by_name[name].append(e)
    for name,n in counts:
        if len(by_name[name])!=n:raise ValueError('Número de entidades de vista incoherente.')
    # Preserve the previous drawing's layouts, user settings and manual
    # geometry. Copy only the generated recipe from the staging drawing.
    old.rootdict.get(RECORD).reset(list(source.rootdict.get(RECORD).tags))
    old.header['$DIMSCALE']=source.header['$DIMSCALE']
    if meta['version']==1:old.header['$LWDISPLAY']=source.header['$LWDISPLAY']
    # Plot and regeneration order: the original annotations remain above
    # the fresh cut fills, preserving the previous relative manual order.
    if manual_order:
        order=[e.dxf.handle for e in added]+manual_order
        space.set_redraw_order([(handle,format(i+1,'X')) for i,handle in enumerate(order)])
        old.header['$SORTENTS']=old.header.get('$SORTENTS',0)|16
    else:space.set_redraw_order([])
    if manual_count:warnings.append(f'{manual_count} entidades manuales conservadas en sus coordenadas anteriores; comprueba sus referencias y cotas tras cambios geométricos.')
    if old.audit().errors:raise ValueError('La combinación con anotaciones manuales no superó la auditoría DXF.')
    return Document(old,path=new.path),manual_count,len(old.groups),warnings
