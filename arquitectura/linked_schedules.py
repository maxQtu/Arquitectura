# SPDX-License-Identifier: GPL-3.0-or-later
"""Vinculación de memorias de carpintería guardada en su propio título."""
from .textos import _t
import json

from core import xrefs
from core.commands import Command

from .annotations import unit_factor
from .carpentry_schedule import APPID, Schedule, collect, read_member, summary_position, title_data
from .locking import is_locked_by_architecture


def records(document):
    if APPID not in document.doc.appids:
        return ()
    result=[]
    for entity in document.doc.modelspace().query('MTEXT'):
        tags=read_member(entity)
        if not tags or len(tags)<3:
            continue
        try:
            data=title_data(tags)
            if not isinstance(data.get('sources'),list) or not data['sources']:
                continue
            result.append((entity,data))
        except (ValueError,TypeError,AttributeError):
            continue
    return tuple(result)


def mode(data):
    return 'auto' if data.get('mode')=='auto' else 'manual'


def plan_labels(data):
    return bool(data['labels']) if data.get('labels_explicit') else True


def reference(document,handle):
    drawing=document.doc
    entity=drawing.entitydb.get(handle)
    if (entity is None or not entity.is_alive or entity.dxf.get('owner')!=drawing.modelspace().block_record_handle
            or not xrefs.is_xref_insert(entity)):
        raise ValueError(_t('La planta {a0} ya no está emplazada.', a0=handle))
    block=entity.block()
    return entity,xrefs.xref_path_of(block)


def signature(document,handles):
    from .facade_setup import read_level_setup
    from .elevation_carpentry import override_signature

    refs=[]
    for handle in handles:
        entity,raw=reference(document,handle)
        path=xrefs.resolve_path(document.path,raw)
        if path is None or entity.block().name in xrefs.unloaded(document):
            raise ValueError(_t('No se puede leer la planta {a0}.', a0=entity.dxf.name))
        # Content fingerprint, not size/mtime: re-saving a plan without
        # real changes must not mark the schedule as out of date.
        from .automatic_views_2d import _content_fingerprint
        try:
            fingerprint=_content_fingerprint(path)
        except OSError as exc:
            raise ValueError(_t('No se puede leer la planta {a0}.', a0=entity.dxf.name)) from exc
        refs.append([handle,entity.dxf.name,str(path.resolve()),fingerprint,
                     list(entity.matrix44())])
    stamp=['carpentry-v3',unit_factor(document),repr(read_level_setup(document)),refs]
    if overrides:=override_signature():
        stamp.append(overrides)
    return stamp


def status(document,data):
    try:
        current=signature(document,data['sources'])
    except (ValueError,TypeError,ArithmeticError,OSError):
        return 'Referencia no disponible'
    return 'Actualizada' if current==data.get('signature') else 'Pendiente de actualizar'


def _validate_title(document,entity):
    tags=read_member(entity)
    if (entity.doc is not document.doc or not entity.is_alive or entity.dxftype()!='MTEXT'
            or entity.dxf.owner!=document.doc.modelspace().block_record_handle or not tags or len(tags)<3):
        raise ValueError('La memoria de carpintería ha cambiado.')
    return tags


def _unlocked(document,entities):
    if any(is_locked_by_architecture(e) or document.doc.layers.get(e.dxf.layer).is_locked() for e in entities):
        raise ValueError('Desbloquea las entidades de la memoria para actualizarla.')


def prepare_update(document,entity,*,handles=None,labels=None,link_mode=None,plan_names=None):
    tags=_validate_title(document,entity)
    data=title_data(tags)
    ident=tags[0].value
    members=[item for item in document.doc.modelspace()
             if (member:=read_member(item)) and member[0].value==ident]
    _unlocked(document,members)
    handles=tuple(data['sources']) if handles is None else tuple(handles)
    stamp=signature(document,handles)
    items,issues=collect(document,handles)
    codes={tuple(key):value for key,value in data['codes']}
    return Schedule(document,handles,entity.dxf.insert,items,issues,
                    labels=plan_labels(data) if labels is None else labels,previous=(members,codes),ident=ident,
                    mode=link_mode or mode(data),source_signature=stamp,summary_position=summary_position(entity,members),
                    reduced_plans=True,
                    plan_names={**data.get('plan_names',{}),**(plan_names or {})})


class SetScheduleMode(Command):
    name='Cambiar vinculación de la memoria de carpintería'
    needs_regen=True

    def __init__(self,document,entity,value):
        self.entity=entity
        self.old=tuple(_validate_title(document,entity))
        data=title_data(self.old)
        data['mode']=value
        encoded=json.dumps(data,ensure_ascii=True,separators=(',',':'))
        self.new=(*self.old[:2],*((1000,encoded[i:i+240]) for i in range(0,len(encoded),240)))

    def do(self,document):
        if tuple(_validate_title(document,self.entity))!=self.old:
            raise ValueError('La memoria de carpintería ha cambiado.')
        _unlocked(document,(self.entity,))
        self.entity.set_xdata(APPID,self.new)
        document.dirty=True

    def undo(self,document):
        self.entity.set_xdata(APPID,self.old)
        document.dirty=True


def caption(entity):
    x,y,_=entity.dxf.insert
    return f'Memoria de carpintería · {x:g}, {y:g}'


def refresh(document,execute,report,*,auto_only=False,only_pending=False,limit=None):
    updated=failed=0
    for title,data in records(document):
        if auto_only and mode(data)!='auto':
            continue
        try:
            if only_pending and signature(document,data['sources'])==data.get('signature'):
                continue
            execute(prepare_update(document,title))
            updated+=1
            if limit is not None and updated>=limit:
                break
        except (ValueError,TypeError,ArithmeticError,KeyError,IndexError,OSError) as exc:
            failed+=1
            report(f'{caption(title)}: {exc} Se conserva la última memoria.')
    return updated,failed
