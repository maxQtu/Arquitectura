# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent editable DXF with a schedule and scaled, embedded plans."""
import json
from pathlib import Path

import ezdxf
from ezdxf import bbox, xref

from core import xrefs
from core.document import Document

from .actions import LAYERS
from .annotations import text_height, unit_factor, working_scale
from .carpentry_schedule import APPID, BODY, HEADING, Schedule, add_reduced_plan_frame, collect, moved_plan_code_positions, plan_codes, plan_display_names, read_member, title_data
from .carpentry_sheet_labels import add_plan_codes
from .facade_setup import read_level_setup, reference_choices
from .linked_schedules import signature
from .xref_export import export_dxf


PLAN_SCALE=.4
RECORD='INGECAD_ARCH_CARPENTRY_SHEET_V1'
SHEET_APPID='INGECAD_ARCH_CARPENTRY_SHEET'


def _write_recipe(drawing,recipe):
    raw=json.dumps(recipe,ensure_ascii=True,separators=(',',':'))
    if RECORD in drawing.rootdict:
        drawing.rootdict.get(RECORD).reset([(1,raw[i:i+200]) for i in range(0,len(raw),200)])
    else:
        drawing.rootdict.add_xrecord(RECORD).reset([(1,raw[i:i+200]) for i in range(0,len(raw),200)])


def read_recipe(drawing):
    if RECORD not in drawing.rootdict:
        return None
    record=drawing.rootdict.get(RECORD)
    if record is None or record.dxftype()!='XRECORD':
        return None
    try:
        recipe=json.loads(''.join(t.value for t in record.tags))
    except (ValueError,TypeError,AttributeError):
        return None
    return recipe if isinstance(recipe,dict) and recipe.get('version')==1 else None


def _mark(entity,role,index=0):
    drawing=entity.doc
    if SHEET_APPID not in drawing.appids:
        drawing.appids.new(SHEET_APPID)
    entity.set_xdata(SHEET_APPID,[(1000,role),(1070,index)])


def is_generated(entity):
    return read_member(entity) is not None or entity.has_xdata(SHEET_APPID)


def resolve_handles(master,recipe):
    choices=reference_choices(master)
    by_handle={handle:name for name,handle in choices}
    by_name={}
    for name,handle in choices:
        by_name.setdefault(name.casefold(),[]).append(handle)
    handles=[]
    for plan in recipe.get('plans',()):
        handle=plan.get('handle')
        if handle not in by_handle:
            matches=by_name.get(str(plan.get('name','')).casefold(),[])
            if len(matches)!=1:
                raise ValueError(f"La planta {plan.get('name','?')} ya no está emplazada en el maestro.")
            handle=matches[0]
        handles.append(handle)
    if not handles:
        raise ValueError('La receta de la memoria no contiene plantas.')
    return tuple(handles)


def master_path(recipe,sheet_path):
    stored=Path(recipe.get('master',''))
    candidates=[stored]
    if sheet_path:
        candidates.append(Path(sheet_path).parent/stored.name)
        rel=recipe.get('master_rel')
        if rel:
            candidates.append(Path(sheet_path).parent/rel)
    for candidate in candidates:
        if str(candidate) and candidate.is_file():
            return candidate.resolve()
    raise ValueError(f"No se encuentra el plano maestro: {stored}. "
                     'Vuelve a generar el DXF con plantas desde el maestro.')


class UpdateSheetCommand:
    """Replace generated schedule/plans in place; manual entities untouched."""
    name='Actualizar memoria de carpintería exportada'
    needs_regen=True
    touches_blocks=True

    def __init__(self,document,new_drawing,recipe):
        self.document=document
        self.new_drawing=new_drawing
        self.recipe=recipe
        self._removed=None
        self._added=()
        self._old_recipe=read_recipe(document.doc)

    def _swap(self,document,source,remove_generated):
        drawing=document.doc
        space=drawing.modelspace()
        removed=[e for e in space if is_generated(e)] if remove_generated else list(self._added)
        staging=ezdxf.new('R2018',units=drawing.units)
        if removed:
            loader=xref.Loader(drawing,staging,conflict_policy=xref.ConflictPolicy.XREF_PREFIX)
            handles={e.dxf.handle for e in removed}
            loader.load_modelspace(filter_fn=lambda e:e.dxf.handle in handles)
            loader.execute(xref_prefix='ARQ_ANTERIOR')
        for entity in removed:
            space.delete_entity(entity)
        before={e.dxf.handle for e in space}
        loader=xref.Loader(source,drawing,conflict_policy=xref.ConflictPolicy.XREF_PREFIX)
        loader.load_modelspace()
        loader.execute(xref_prefix='ARQ_MEMORIA')
        added=tuple(e for e in space if e.dxf.handle not in before)
        # Drop now-unused generated plan blocks from the previous sheet.
        used={e.dxf.name for e in space.query('INSERT')}
        for block in list(drawing.blocks):
            if block.name.startswith('ARQ_PLANTA_') and block.name not in used:
                try:drawing.blocks.delete_block(block.name,safe=True)
                except Exception:pass
        return staging,added

    def do(self,document):
        if document.doc is not self.document.doc:
            raise ValueError('La memoria pertenece a otro dibujo.')
        self._removed,self._added=self._swap(document,self.new_drawing,True)
        _write_recipe(document.doc,self.recipe)
        document.dirty=True

    def undo(self,document):
        if self._removed is None:
            return
        _,self._added=self._swap(document,self._removed,False)
        if self._old_recipe:
            _write_recipe(document.doc,self._old_recipe)
        document.dirty=True


def prepare_sheet_update(document,progress=None):
    """Build the update command for an exported sheet open in the host."""
    recipe=read_recipe(document.doc)
    if recipe is None:
        raise ValueError('Este DXF no guarda receta de memoria. '
                         'Genera una vez el DXF con plantas desde el maestro y ya se podrá actualizar.')
    if progress is not None:progress.phase('Leyendo el plano maestro…',0.05)
    path=master_path(recipe,document.path)
    master=Document(ezdxf.readfile(path),path=path)
    handles=resolve_handles(master,recipe)
    codes={tuple(key):value for key,value in recipe.get('codes',())}
    # Regenerate into a staging file, then import only generated entities.
    import tempfile,os
    fd,temp=tempfile.mkstemp(suffix='.dxf',prefix='.arq-memoria-')
    os.close(fd);os.unlink(temp)
    try:
        if progress is not None:progress.phase('Generando la memoria y las plantas…',0.25)
        export_carpentry_sheet(master,handles,temp,previous_codes=codes,plan_names={plan.get('handle'):plan.get('display_name') for plan in recipe.get('plans',()) if plan.get('display_name')})
        if progress is not None:progress.phase('Colocando memoria y plantas en su sitio…',0.85)
        new_drawing=ezdxf.readfile(temp)
    finally:
        if os.path.exists(temp):os.unlink(temp)
    # Keep the sheet where the user moved it: offset by the old title.
    title=next((e for e in document.doc.modelspace().query('MTEXT')
                if read_member(e) and len(read_member(e))>=3),None)
    if title is not None:
        dx,dy=title.dxf.insert.x,title.dxf.insert.y
        if dx or dy:
            for entity in new_drawing.modelspace():
                entity.translate(dx,dy,0.)
    # Each embedded plan and its caption keep the exact position the user
    # gave them, even if the schedule itself was moved as a whole.
    def marked(drawing):
        found={}
        for entity in drawing.modelspace():
            if entity.has_xdata(SHEET_APPID):
                tags=entity.get_xdata(SHEET_APPID)
                if len(tags)==2:
                    found[(tags[0].value,tags[1].value)]=entity
        return found
    old_marked=marked(document.doc);new_marked=marked(new_drawing)
    for key,old_entity in old_marked.items():
        new_entity=new_marked.get(key)
        if new_entity is not None:
            new_entity.translate(old_entity.dxf.insert.x-new_entity.dxf.insert.x,
                                 old_entity.dxf.insert.y-new_entity.dxf.insert.y,0.)
    # The recipe must describe the positions actually written.
    new_recipe=read_recipe(new_drawing) or recipe
    for index,plan in enumerate(new_recipe.get('plans',()),1):
        for role in ('plan','caption'):
            entity=new_marked.get((role,index))
            if entity is not None:
                plan['insert' if role=='plan' else 'caption']=[
                    entity.dxf.insert.x,entity.dxf.insert.y]
    _write_recipe(new_drawing,new_recipe)
    if progress is not None:progress.phase('Verificando el resultado…',0.97)
    return UpdateSheetCommand(document,new_drawing,new_recipe)



def _normalized_signature(stamps,names):
    """Signature with plan handles replaced by names, JSON-safe."""
    import copy
    result=copy.deepcopy(stamps)
    try:
        for ref in result[3]:
            ref[0]=names.get(ref[0],ref[0])
    except (TypeError,IndexError):
        pass
    return result


def sheet_changed(document):
    """True if master/plans changed since export, False if current,
    None when it cannot be told (no recipe/signature, master missing)."""
    recipe=read_recipe(document.doc)
    if recipe is None or not recipe.get('signature'):
        return None
    try:
        path=master_path(recipe,document.path)
        master=Document(ezdxf.readfile(path),path=path)
        handles=resolve_handles(master,recipe)
        names=dict((handle,name) for name,handle in reference_choices(master))
        current=_normalized_signature(signature(master,handles),names)
    except Exception:
        return None
    return current!=recipe['signature']


_warned=set()


def check_sheet_on_open(ctx,document):
    """Non-blocking notice when an exported sheet is out of date."""
    try:
        if read_recipe(document.doc) is None:
            return
        key=(str(document.path),id(document.doc))
        if key in _warned:
            return
        _warned.add(key)
        from PySide6.QtCore import QTimer
    except Exception:
        return
    def run():
        try:
            changed=sheet_changed(document)
        except Exception:
            changed=None
        if changed is None:
            echo=getattr(ctx,'echo',None)
            if callable(echo):
                echo('Memoria de carpintería: no se pudo comprobar si hay modificaciones '
                     '(maestro no encontrado o receta antigua).')
            return
        if not changed:
            return
        try:
            from PySide6.QtWidgets import QMessageBox
            from .progress_dialog import Progress,parent_window
            parent=parent_window(ctx)
            box=QMessageBox(parent)
            box.setWindowTitle('Memoria de Carpintería')
            box.setIcon(QMessageBox.Icon.Question)
            box.setText('La memoria de carpintería tiene modificaciones en el maestro o las plantas.')
            box.setInformativeText('Se regenerarán la memoria y las plantas. '
                                   'Lo añadido a mano (formato, bloques, textos) se conserva en su sitio.')
            update=box.addButton('Actualizar',QMessageBox.ButtonRole.AcceptRole)
            box.addButton('Ahora no',QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(update)
            box.exec()
            if box.clickedButton() is not update:
                return
            with Progress(parent,'Memoria de Carpintería',total=100) as progress:
                command=prepare_sheet_update(document,progress=progress)
                progress.phase('Aplicando la actualización…',0.99)
                ctx.execute(command)
                progress.phase('Memoria actualizada.',1.0)
            echo=getattr(ctx,'echo',None)
            if callable(echo):
                echo('Memoria de carpintería actualizada desde el maestro. Guarda el DXF para conservarla.')
        except Exception as exc:
            echo=getattr(ctx,'echo',None)
            if callable(echo):
                echo(f'Memoria de carpintería: no se pudo actualizar ({exc}).')
    QTimer.singleShot(0,run)


def export_carpentry_sheet(master,handles,destination,*,title=None,previous_codes=None,plan_names=None):
    """Create a new DXF using the selected references and the master code series."""
    handles=tuple(dict.fromkeys(handles))
    if not handles:
        raise ValueError('Selecciona al menos una planta.')
    names=dict((handle,name) for name,handle in reference_choices(master))
    if any(handle not in names for handle in handles):
        raise ValueError('Solo se pueden copiar plantas disponibles y visibles.')
    if master.path is None:
        raise ValueError('Guarda primero el plano maestro para resolver las referencias.')
    custom=dict(plan_names or {})
    if title is not None:
        custom={**title_data(read_member(title)).get('plan_names',{}),**custom}
    display=plan_display_names(master,handles,custom)
    stamps=signature(master,handles)
    revision=master.revision
    items,issues=collect(master,handles)
    if not items:
        raise ValueError('Las plantas seleccionadas no contienen carpinterías de Arquitectura reconocidas.')
    previous=(None,previous_codes) if previous_codes else None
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
                      previous=([],previous[1]) if previous else None,source_document=master,
                      plan_names=custom)
    schedule.do(output)
    body=text_height(output,text_type=BODY)
    heading=text_height(output,text_type=HEADING)
    style=schedule.created[0].dxf.style
    label_layer=LAYERS['label'][0]
    positions=moved_plan_code_positions(previous[0]) if previous and previous[0] else {}

    space=drawing.modelspace()
    loader=xref.Loader(master.doc,drawing,conflict_policy=xref.ConflictPolicy.XREF_PREFIX)
    plans=[]
    for index,handle in enumerate(handles,1):
        block=drawing.blocks.new(f'ARQ_PLANTA_{index:02d}')
        loader.load_modelspace(block,filter_fn=lambda entity,h=handle:entity.dxf.handle==h)
        outer=space.add_blockref(block.name,(0.,0.),dxfattribs={
            'xscale':PLAN_SCALE,'yscale':PLAN_SCALE,'zscale':PLAN_SCALE})
        _mark(outer,'plan',index)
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
        placed_plans=[]
        for plan_index,(insert_handle,reference,_) in enumerate(plans,1):
            insert=copy.entitydb[insert_handle]
            source_insert=master.doc.entitydb[reference]
            source=xrefs.referenced_for_insert(master,source_insert)
            if source is None:
                raise ValueError(f'No se pudo leer la planta {names[reference]}.')
            add_plan_codes(insert.block(),source,source_insert.matrix44(),
                           plan_codes(items,schedule.codes,handle=reference),positions,
                           height=2*body,style=style,layer=label_layer)
            # Marco real: sin códigos el bloque solo lleva la referencia
            # vacía y la reducida no se podría seleccionar ni borrar.
            rect=schedule._reduced_plan_rect(source,source_insert,insert)
            if rect is None:
                raise ValueError(f'No se pudo encuadrar la planta {names[reference]}.')
            add_reduced_plan_frame(insert.block(),rect,label_layer)
            bounds=bbox.extents((insert,))
            if not bounds.has_data:
                raise ValueError(f'No se pudo encuadrar la planta {names[reference]}.')
            caption=space.add_text(f'{display[reference]} · ×0,4',dxfattribs={
                'height':heading,'style':style,'layer':LAYERS['label'][0]})
            caption.set_placement((left,top-heading))
            _mark(caption,'caption',plan_index)
            top-=2*heading
            insert.translate(left-bounds.extmin.x,top-bounds.extmax.y,0.)
            placed_plans.append({'insert':[insert.dxf.insert.x,insert.dxf.insert.y],
                                 'caption':[caption.dxf.insert.x,caption.dxf.insert.y]})
            top-=bounds.size.y+gap
        bounds=bbox.extents(space)
        if bounds.has_data:
            copy.set_modelspace_vport(max(bounds.size.y,bounds.size.x*.65)*1.12,center=bounds.center.vec2)
        master_file=Path(master.path).resolve()
        try:rel=master_file.relative_to(Path(destination).resolve().parent).as_posix()
        except ValueError:rel=None
        _write_recipe(copy,{'version':1,'master':str(master_file),'master_rel':rel,
                            'plans':[{'handle':h,'name':names[h],'display_name':display[h],**placed} for h,placed in zip(handles,placed_plans)],
                            'codes':list(schedule.codes.items()),
                            'signature':_normalized_signature(stamps,names)})
        if copy.audit().errors:
            raise ValueError('La memoria exportada contiene errores de auditoría DXF.')

    return export_dxf(output,destination,prepare_copy=arrange,overwrite=False)[0]
