# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent editable DXF with a schedule and scaled, embedded plans."""
from pathlib import Path

import ezdxf
from ezdxf import bbox, xref

from core import xrefs
from core.document import Document

from .actions import LAYERS
from .annotations import text_height, unit_factor, working_scale
from .carpentry_schedule import APPID, BODY, HEADING, Schedule, collect, moved_plan_code_positions, plan_codes, read_member, title_data
from .carpentry_sheet_labels import add_plan_codes
from .facade_setup import read_level_setup, reference_choices
from .linked_schedules import signature
from .xref_export import export_dxf


PLAN_SCALE=.4


def export_carpentry_sheet(master,handles,destination,*,title=None):
    """Create a new DXF using the selected references and the master code series."""
    handles=tuple(dict.fromkeys(handles))
    if not handles:
        raise ValueError('Selecciona al menos una planta.')
    names=dict((handle,name) for name,handle in reference_choices(master))
    if any(handle not in names for handle in handles):
        raise ValueError('Solo se pueden copiar plantas disponibles y visibles.')
    if master.path is None:
        raise ValueError('Guarda primero el plano maestro para resolver las referencias.')
    setup=read_level_setup(master)
    if setup:
        for i,handle in enumerate(setup.reference_handles):
            if handle in names:names[handle]=setup.level_name(i)
    stamps=signature(master,handles)
    revision=master.revision
    items,issues=collect(master,handles)
    if not items:
        raise ValueError('Las plantas seleccionadas no contienen carpinterías de Arquitectura reconocidas.')
    previous=None
    if title is not None:
        tags=read_member(title)
        data=title_data(tags)
        group=[e for e in master.doc.modelspace()
               if (member:=read_member(e)) and member[0].value==tags[0].value]
        previous=(group,{tuple(key):value for key,value in data['codes']})
    drawing=ezdxf.new('R2018',units=master.doc.units)
    drawing.header['$DIMSCALE']=working_scale(master)
    output=Document(drawing,path=Path(master.path).resolve())
    schedule=Schedule(output,handles,(0.,0.),items,issues,labels=False,
                      previous=([],previous[1]) if previous else None,source_document=master)
    schedule.do(output)
    for entity in schedule.created:
        entity.discard_xdata(APPID)
    body=text_height(output,text_type=BODY)
    heading=text_height(output,text_type=HEADING)
    style=schedule.created[0].dxf.style
    label_layer=LAYERS['label'][0]
    positions=moved_plan_code_positions(previous[0]) if previous else {}

    space=drawing.modelspace()
    loader=xref.Loader(master.doc,drawing,conflict_policy=xref.ConflictPolicy.XREF_PREFIX)
    plans=[]
    for index,handle in enumerate(handles,1):
        block=drawing.blocks.new(f'ARQ_PLANTA_{index:02d}')
        loader.load_modelspace(block,filter_fn=lambda entity,h=handle:entity.dxf.handle==h)
        outer=space.add_blockref(block.name,(0.,0.),dxfattribs={
            'xscale':PLAN_SCALE,'yscale':PLAN_SCALE,'zscale':PLAN_SCALE})
        plans.append((outer.dxf.handle,handle,block))
    loader.execute(xref_prefix='ARQ_MAESTRO')
    for _,handle,block in plans:
        if len(block.query('INSERT'))!=1:
            raise ValueError(f'No se pudo copiar la planta {names[handle]}.')

    def arrange(copy):
        if master.revision!=revision or signature(master,handles)!=stamps:
            raise ValueError('El maestro o sus plantas cambiaron durante la exportación. Vuelve a generar.')
        space=copy.modelspace()
        plan_handles={handle for handle,_,_ in plans}
        table=bbox.extents(e for e in space if e.dxf.handle not in plan_handles)
        gap=max(1./unit_factor(output),5*heading)
        left=table.extmax.x+gap
        top=table.extmax.y
        for insert_handle,reference,_ in plans:
            insert=copy.entitydb[insert_handle]
            source_insert=master.doc.entitydb[reference]
            source=xrefs.referenced_for_insert(master,source_insert)
            if source is None:
                raise ValueError(f'No se pudo leer la planta {names[reference]}.')
            add_plan_codes(insert.block(),source,source_insert.matrix44(),
                           plan_codes(items,schedule.codes,handle=reference),positions,
                           height=2*body,style=style,layer=label_layer)
            bounds=bbox.extents((insert,))
            if not bounds.has_data:
                raise ValueError(f'No se pudo encuadrar la planta {names[reference]}.')
            caption=space.add_text(f'{names[reference]} · ×0,4',dxfattribs={
                'height':heading,'style':style,'layer':LAYERS['label'][0]})
            caption.set_placement((left,top-heading))
            top-=2*heading
            insert.translate(left-bounds.extmin.x,top-bounds.extmax.y,0.)
            top-=bounds.size.y+gap
        bounds=bbox.extents(space)
        if bounds.has_data:
            copy.set_modelspace_vport(max(bounds.size.y,bounds.size.x*.65)*1.12,center=bounds.center.vec2)
        if copy.audit().errors:
            raise ValueError('La memoria exportada contiene errores de auditoría DXF.')

    return export_dxf(output,destination,prepare_copy=arrange,overwrite=False)[0]
