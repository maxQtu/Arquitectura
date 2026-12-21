# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only project preflight and explicitly acknowledged document revisions.

The saved coordinator is authoritative. Coordination metadata is independent of
plant geometry and of the existing source-review and view registries. A manual
review never creates geometry, and no function writes a source DXF to disk.
"""
from .textos import _t
from dataclasses import asdict, dataclass, replace
from pathlib import Path
import hashlib
import math
import json
import re
from collections import Counter

from core.commands import Command
from core.document import Document
from core import xrefs
from ezdxf.lldxf.tagwriter import TagCollector
from .annotations import _remove_created_entry, insunits
from .actions import _check_modelspace
from .project_files import (MASTER, MEMBER, active_path, resolve, relative_path,
    read_files, read_member, validate_registry, known_factor, _disk, _tags, _json)
from .project_levels import _text, read_project
from .plant_projections import _stamp

RECORD='INGECAD_ARCH_COORDINATION_V1'
LINK='INGECAD_ARCH_COORD_DOCUMENT_V1'
ROLES={'views':'Alzados, secciones e isométricas', 'installations':'Instalaciones',
       'areas':'Superficies', 'carpentry':'Memoria de carpintería',
       'print':'Composición e impresión', 'other':'Otra documentación'}
BLOCKING=frozenset(('Pendiente','Incidencia','Sin vincular','Sin guardar'))


def _digest(value):
    return hashlib.sha256(_json(value).encode('ascii')).hexdigest()


def _path(s):
    s=_text(s,'Ruta DXF',2048).replace('\\','/')
    if Path(s).suffix.lower()!='.dxf':raise ValueError('Solo se admiten documentos DXF.')
    return s


@dataclass(frozen=True)
class Entry:
    id:str
    path:str
    role:str
    reviewed:str=''
    def __post_init__(self):
        object.__setattr__(self,'id',_text(self.id,'Identificador de documento',80))
        object.__setattr__(self,'path',_path(self.path))
        if self.role not in ROLES:raise ValueError('Tipo de documento no válido.')
        if not isinstance(self.reviewed,str) or self.reviewed and not re.fullmatch('[a-f0-9]{64}',self.reviewed):raise ValueError('Firma de revisión no válida.')


@dataclass(frozen=True)
class Coordination:
    project_id:str
    entries:tuple=()
    def __post_init__(self):
        object.__setattr__(self,'project_id',_text(self.project_id,'Identificador de proyecto',80))
        rows=tuple(self.entries)
        if len(rows)>500 or not all(isinstance(e,Entry) for e in rows) or len({e.id for e in rows})!=len(rows):raise ValueError('Registro de documentos no válido.')
        object.__setattr__(self,'entries',rows)


@dataclass(frozen=True)
class DocLink:
    project_id:str
    entry_id:str
    master_path:str
    def __post_init__(self):
        for k in ('project_id','entry_id'):object.__setattr__(self,k,_text(getattr(self,k),'Identificador',80))
        object.__setattr__(self,'master_path',_path(self.master_path))


def _read(document,key):
    tags=_tags(document,key)
    if tags is None:return None
    try:
        data=json.loads(''.join(t.value for t in tags))
        schema=data.pop('schema')
        if type(schema) is not int or schema!=1:raise ValueError('Versión de coordinación no compatible.')
        if key==LINK:return DocLink(**data)
        return Coordination(data.pop('project_id'),tuple(Entry(**e) for e in data.pop('entries'))) if set(data)=={'project_id','entries'} else _invalid()
    except (ValueError,TypeError,KeyError,AttributeError) as exc:raise ValueError(_t('Registro de coordinación no válido: ')+_t(str(exc))) from exc


def _invalid():raise ValueError('Campos de coordinación desconocidos.')


def read_coordination(document):return _read(document,RECORD)
def read_link(document):return _read(document,LINK)


def config(document):
    reg=read_files(document)
    if reg is None:raise ValueError('Registra primero las plantas en ARCHPROJECTFILES.')
    value=read_coordination(document) or Coordination(reg.id)
    validate(document,value)
    return value


def validate(document,value):
    reg=read_files(document)
    if reg is None or value.project_id!=reg.id or read_member(document) is not None or read_link(document) is not None:raise ValueError('El coordinador no corresponde al proyecto.')
    validate_registry(document,reg);owner=active_path(document)
    paths=[resolve(owner,e.path) for e in value.entries]
    reserved={owner,*[resolve(owner,f.path) for f in reg.files]}
    if reserved.intersection(paths) or len(set(paths))!=len(paths):raise ValueError('No dupliques el coordinador, las plantas ni los documentos.')
    return reg


def _loaded(path):
    d,h=_disk(path)
    return Document(d,path=Path(path).resolve()),h


def locate_document(document,link=None):
    path=active_path(document);link=link if link is not None else read_link(document)
    if link is None:raise ValueError('El documento no está vinculado al coordinador.')
    if read_files(document) is not None or read_member(document) is not None:raise ValueError('Una planta o coordinador no es un documento adicional.')
    master=resolve(path,link.master_path);d,_=_loaded(master);cfg=config(d)
    entry=next((e for e in cfg.entries if e.id==link.entry_id),None)
    if link.project_id!=cfg.project_id or entry is None or resolve(master,entry.path)!=path:raise ValueError('Ruta o identidad del documento no coincide con el coordinador.')
    return master,entry


def link_for(document,master):
    path=active_path(document);master=Path(master).resolve();d,_=_loaded(master);cfg=config(d)
    entries=[e for e in cfg.entries if resolve(master,e.path)==path]
    if len(entries)!=1:raise ValueError('Registra antes este documento en el coordinador y guárdalo.')
    value=DocLink(cfg.project_id,entries[0].id,relative_path(path,master))
    locate_document(document,value)
    return value


class ChangeCoordination(Command):
    name='Coordinación del proyecto'
    def __init__(self,document,key,value):
        _check_modelspace(document);self.path=active_path(document);self.drawing=document.doc
        if key not in (RECORD,LINK):raise ValueError('Registro desconocido.')
        self.key=key;self.value=value;self.before=_tags(document,key);old=_read(document,key)
        if key==RECORD:
            if not isinstance(value,Coordination):raise ValueError('Configuración no válida.')
            validate(document,value)
        elif value is not None:
            if not isinstance(value,DocLink):raise ValueError('Vínculo no válido.')
            if old and (old.project_id,old.entry_id)!=(value.project_id,value.entry_id):raise ValueError('Desvincula primero el documento anterior.')
            locate_document(document,value)
        raw=_json({'schema':1,**asdict(value)}) if value is not None else None
        self.after=None if raw is None else [(1,raw[i:i+240]) for i in range(0,len(raw),240)]
        self.applied=False
    def _set(self,tags):
        root=self.drawing.rootdict
        if tags is None:
            if self.key in root:_remove_created_entry(self.drawing,root,self.key)
        else:
            rec=root.get(self.key)
            if rec is None:rec=root.add_xrecord(self.key)
            rec.reset(tags)
    def do(self,document):
        if self.applied or document.doc is not self.drawing or active_path(document)!=self.path or _tags(document,self.key)!=self.before:raise ValueError('El documento o registro cambió; repite la operación.')
        if self.key==RECORD:validate(document,self.value)
        elif self.value is not None:locate_document(document,self.value)
        self._set(self.after);self.result=_tags(document,self.key);self.applied=True;document.mark_dirty_no_revision()
    def undo(self,document):
        if not self.applied or document.doc is not self.drawing or _tags(document,self.key)!=self.result:raise ValueError('El registro de coordinación ha cambiado.')
        self._set(self.before);self.applied=False;document.mark_dirty_no_revision()


class Snapshot:
    """One read-only audit; exact saved paths, no basename/extension fallback."""
    def __init__(self):self.files={};self.stamps={};self.errors={}
    def get(self,path):
        path=Path(path).resolve()
        if path in self.errors:raise ValueError(self.errors[path])
        if path not in self.files:
            if len(self.files)>=1000:raise ValueError('Demasiadas referencias para la comprobación.')
            try:
                before=_stamp(path);d,h=_loaded(path)
                if _stamp(path)!=before:raise ValueError('Archivo cambiado durante la lectura.')
                self.files[path]=(d,h);self.stamps[path]=before
            except Exception as exc:
                self.errors[path]=str(exc);raise ValueError(str(exc)) from exc
        return self.files[path]
    def verify(self):
        for p,s in self.stamps.items():
            try:
                if _stamp(p)==s:continue
            except OSError:pass
            raise ValueError(_t('{a0}: cambió durante la comprobación. Repite el diagnóstico.', a0=p.name))


def _children(document):
    counts=xrefs._insert_counts(document.doc)
    for b in xrefs.xref_blocks(document.doc):
        if counts.get(b.name):yield b


def xref_graph(document,snapshot,*,open_docs=()):
    """Return exact transitive DXF dependencies and issues (all used definitions).

    Conservatively includes nested/overlay definitions even when not visible on
    a particular sheet. Native fallback paths are diagnosed, never accepted.
    """
    found={};issues=[];visited=set();active={Path(d.path).resolve():d for d in open_docs if getattr(d,'path',None)}
    def visit(d,stack):
        owner=Path(d.path).resolve()
        if len(stack)>40:issues.append(f'{owner.name}: profundidad de XREF excesiva.');return
        if owner in visited:return
        visited.add(owner)
        for b in _children(d):
            label=f'{owner.name} / {b.name}'
            try:
                raw=xrefs.xref_path_of(b)
                if not raw:raise ValueError('Ruta de XREF vacía.')
                p=resolve(owner,raw)
                if p in (*stack,owner):raise ValueError('Referencia circular.')
                live=active.get(owner)
                if live is not None and b.name in xrefs.unloaded(live):raise ValueError('Referencia descargada en la sesión.')
                if p.suffix.lower()!='.dxf':raise ValueError(_t('Formato no comprobable como DXF exacto: ')+raw)
                if not p.is_file():raise ValueError(_t('Ruta exacta no encontrada: ')+raw)
                child,h=snapshot.get(p);found[p]=h;visit(child,(*stack,owner))
            except Exception as exc:issues.append(label+': '+str(exc))
    visit(document,())
    return found,tuple(dict.fromkeys(issues))


def master_for(document,snapshot=None,*,infer=True):
    """Opt-in project only. Recognize standalone compositions via XREFs."""
    if getattr(document,'path',None) is None:
        if read_files(document) or read_member(document) or read_link(document):raise ValueError('Guarda el DXF vinculado.')
        return None
    owner=Path(document.path).resolve()
    if read_files(document) is not None:return active_path(document)
    if read_member(document) is not None:
        from .project_files import locate_member
        return locate_member(document)[0]
    if read_link(document) is not None:return locate_document(document)[0]
    if not infer:return None
    snap=snapshot or Snapshot();deps,_=xref_graph(document,snap);masters=set()
    for p in deps:
        child,_=snap.get(p)
        if read_files(child) is not None:masters.add(p)
        elif (m:=read_member(child)) is not None:masters.add(resolve(p,m.master_path))
        elif (l:=read_link(child)) is not None:masters.add(resolve(p,l.master_path))
    if len(masters)>1:raise ValueError('Las XREF pertenecen a varios proyectos. Revisa la composición.')
    return next(iter(masters),None)


def _master_content(d,reg):
    """Stable semantic revision, excluding review bookkeeping itself."""
    h=hashlib.sha256();dwg=d.doc
    def add(v):h.update(_json(v).encode('ascii'));h.update(b'\n')
    def tags(entity):
        c=TagCollector(dxfversion=dwg.dxfversion,optional=False);entity.export_dxf(c)
        return [(t.code,str(t.value)) for t in c.tags]
    add([reg.id,[asdict(replace(f,reviewed='')) for f in reg.files]])
    for name in sorted(dwg.rootdict.keys()):
        if name.startswith('INGECAD_ARCH') and name not in (RECORD,LINK,MASTER,MEMBER):
            rec=dwg.rootdict[name]
            if rec.dxftype()=='XRECORD':add([name,[(t.code,str(t.value)) for t in rec.tags]])
    for key in ('$INSUNITS','$INSBASE','$LTSCALE','$PSLTSCALE','$MSLTSCALE'):
        add([key,str(dwg.header.get(key))])
    for table in (dwg.layers,dwg.linetypes,dwg.styles,dwg.dimstyles):
        for entity in sorted(table,key=lambda e:e.dxf.name):add(tags(entity))
    for layout in sorted(dwg.layouts,key=lambda l:l.name):
        add([layout.name,tags(layout.dxf_layout)])
    for block in sorted(dwg.blocks,key=lambda b:b.name):
        add([block.name,tags(block.block_record),tags(block.block)])
        for entity in block:add(tags(entity))
    return h.hexdigest()


@dataclass(frozen=True)
class Row:
    file:str
    task:str
    state:str
    detail:str=''
    entry_id:str=''
    signature:str=''


@dataclass(frozen=True)
class Report:
    master:Path
    config:Coordination
    rows:tuple
    @property
    def outstanding(self):return tuple(r for r in self.rows if r.state in BLOCKING or r.state=='Aviso')
    @property
    def ready(self):return not self.outstanding
    def text(self):
        counts=Counter(r.state for r in self.rows)
        lines=['INGECAD ARQUITECTURA — COORDINACIÓN DEL PROYECTO',str(self.master),
               'Fuentes guardadas; revisión documental, no certificación técnica ni normativa.',
               ' · '.join(f'{k}: {v}' for k,v in sorted(counts.items())), '']
        for r in self.rows:lines.append(f'[{r.state}] {r.file} — {r.task}'+('\n  '+r.detail if r.detail else ''))
        return '\n'.join(lines)+'\n'


def _projection_rows(path,doc):
    from . import plant_projections as p, plant_references as r
    rows=[]
    try:
        plan=p.prepare(doc);cmd=p.ChangeProjections(doc,plan)
        rows.append(Row(path,'Escaleras, rampas, vuelos y huecos','Pendiente' if cmd.changed else 'Actualizado',
                        'Abre Modelo, ejecuta ARCHPLANTPROJECTIONS y guarda.' if cmd.changed else f'{len(plan.groups)} grupos comprobados por geometría.'))
        if plan.notes or plan.keep:rows.append(Row(path,'Avisos de proyección','Aviso','\n'.join(plan.notes) or 'Se conserva geometría anterior. Revisa la fuente.'))
    except Exception as exc:rows.append(Row(path,'Proyecciones imprimibles','Incidencia',str(exc)))
    try:
        pref=r.read_preferences(doc)
        if pref is not None:
            plan=r.prepare(doc,pref);cmd=r.ChangeReferences(doc,plan)
            rows.append(Row(path,'Referencias auxiliares','Pendiente' if cmd.changed else 'Actualizado',
                            'Sincroniza y guarda la planta.' if cmd.changed else f'{len(plan.groups)} referencias comprobadas.'))
        elif any(e.has_xdata(r.APPID) for e in doc.doc.modelspace()):rows.append(Row(path,'Referencias auxiliares','Incidencia','Geometría auxiliar sin configuración. Revisa ARCHPLANTREFERENCES.'))
        else:rows.append(Row(path,'Referencias auxiliares','No configurado','Opcional; no se han solicitado referencias.'))
    except Exception as exc:rows.append(Row(path,'Referencias auxiliares','Incidencia',str(exc)))
    return rows


def _view_rows(path,doc):
    from .linked_elevations import read_links,members
    out=[]
    try:
        for rec in read_links(doc.doc).values():
            label=', '.join(v['orientation'] for v in rec['views'])
            try:
                es=members(doc,rec)
                if rec['mode']=='off':state,detail='Aviso','Conjunto desvinculado; revisión manual.'
                elif not rec['members']:state,detail='Omitido','Registro vacío; no se genera geometría.'
                elif not es:state,detail='Incidencia','No queda geometría del conjunto. Revisa el dibujo manualmente.'
                elif len(es)!=len(rec['members']):state,detail='Pendiente','Faltan entidades de la vista. Revisa el dibujo manualmente.'
                else:
                    state,detail='Aviso','Vista antigua estática; revisión manual en 2D.'
                out.append(Row(path,label,state,detail))
            except Exception as exc:out.append(Row(path,label,'Incidencia',str(exc)))
    except Exception as exc:out.append(Row(path,'Vistas vinculadas','Incidencia',str(exc)))
    return out


def _documentation_rows(path,doc):
    """Use existing read-only room/table planners; never refresh during audit."""
    from . import actions,roomassoc,quantities as q
    from .carpentry_schedule import APPID as MEMORY,read_member as memory_member,collect
    rows=[];model=doc.doc.modelspace()
    try:
        plans=[]
        if any(e.has_xdata(actions.APPID) and (actions._data(e) or {}).get('type') in ('room','room-label') for e in model):
            plans.append(('Rótulos de superficies',roomassoc.room_update_plan(doc)))
        if any(e.has_xdata(q.APPID) for e in model):
            plans.append(('Cuadros y cantidades vinculados',q.quantity_update_plan(doc)))
        for label,plan in plans:
            bad=[(h,s) for h,s in plan.statuses.items() if s not in ('valid','static')]
            state='Incidencia' if bad else ('Pendiente' if plan.changes else 'Actualizado')
            detail=(', '.join(f'{h}: {s}' for h,s in bad) if bad else
                    f'{len(plan.changes)} cambios previstos. Actualiza el dibujo activo con ARCHROOMREFRESH.' if plan.changes else
                    f'{len(plan.statuses)} asociaciones comprobadas con sus orígenes.')
            rows.append(Row(path,label,state,detail))
    except Exception as exc:rows.append(Row(path,'Superficies vinculadas','Incidencia',str(exc)))
    try:
        groups={};headers={}
        for e in model:
            if not e.has_xdata(MEMORY):continue
            tags=memory_member(e)
            if not tags:continue  # copied, unowned geometry is not a new schedule
            ident=tags[0].value;groups[ident]=groups.get(ident,0)+1
            if len(tags)>2:
                if ident in headers:raise ValueError('Cabecera de memoria duplicada.')
                headers[ident]=json.loads(''.join(t.value for t in tags[2:]))
        for ident,count in groups.items():
            if ident not in headers:
                rows.append(Row(path,'Memoria de carpintería','Aviso','Memoria sin cabecera vinculada; revisa o vuelve a generar.'));continue
            data=headers[ident];handles=tuple(data['sources'])
            if not handles or len(handles)!=len(set(handles)):raise ValueError('Selección de orígenes de memoria no válida.')
            items,issues=collect(doc,handles)
            rows.append(Row(path,'Orígenes de memoria de carpintería','Aviso' if issues else 'Comprobado',
                ( '\n'.join(issues)+'\n' if issues else '')+f'{len(handles)} referencias, {len(items)} tipos medidos; revisa la memoria y usa Actualizar en su herramienta o haz doble clic en el título.'))
    except Exception as exc:rows.append(Row(path,'Orígenes de memoria de carpintería','Incidencia',str(exc)))
    return rows


def _layer_rows(path,doc):
    from .plant_references import FAMILIES,APPID as AUX
    from .plant_projections import LAYERS,APPID as PRINT
    from .overhead_projections import BOUNDARY_LAYER
    problems=[]
    for name in (*[v[0] for v in FAMILIES.values()],BOUNDARY_LAYER,*LAYERS.values()):
        if name not in doc.doc.layers:continue
        layer=doc.doc.layers.get(name);expected=0 if name==BOUNDARY_LAYER or name in {v[0] for v in FAMILIES.values()} else 1
        if bool(layer.dxf.get('plot',1))!=bool(expected):problems.append(name+(' debe ser imprimible.' if expected else ' no debe imprimirse.'))
        if expected and (layer.is_off() or layer.is_frozen()):problems.append(name+': proyección imprimible oculta o congelada.')
    return [Row(path,'Capas de proyección','Aviso' if problems else 'Comprobado','\n'.join(problems) if problems else 'Indicadores Plot de capas reservadas comprobados.')]


def audit(master_path,*,open_docs=(),snapshot=None):
    """Audit only saved drawings; no command is executed on any of them."""
    snap=snapshot or Snapshot();master=Path(master_path).resolve();d,_=snap.get(master);cfg=config(d);reg=read_files(d);project=read_project(d)
    rows=[];live=tuple(open_docs);dirty={Path(x.path).resolve() for x in live if getattr(x,'path',None) and getattr(x,'dirty',False)}
    relevant={master};plant_hashes={};plant_deps={};upstream_bad=False
    plant_paths={f.id:resolve(master,f.path) for f in reg.files};entry_paths={e.id:resolve(master,e.path) for e in cfg.entries}
    def add_graph(label,doc):
        deps,issues=xref_graph(doc,snap,open_docs=live);relevant.update(deps);issues=list(issues)
        for p in deps:
            try:
                child,_=snap.get(p);m=read_member(child);l=read_link(child);r=read_files(child)
                if m is not None and (m.project_id!=reg.id or plant_paths.get(m.file_id)!=p or resolve(p,m.master_path)!=master):
                    issues.append(f'{p.name}: vínculo de planta ajeno o ruta no registrada.')
                if l is not None and (l.project_id!=reg.id or entry_paths.get(l.entry_id)!=p or resolve(p,l.master_path)!=master):
                    issues.append(f'{p.name}: vínculo documental ajeno o ruta no registrada.')
                if r is not None and (p!=master or r.id!=reg.id):issues.append(f'{p.name}: coordinador de otro proyecto.')
            except Exception as exc:issues.append(f'{p.name}: {exc}')
        rows.append(Row(label,'Referencias externas','Incidencia' if issues else 'Comprobado','\n'.join(issues) if issues else f'{len(deps)} DXF de referencia comprobados.'))
        return deps,bool(issues)
    def graph_data(deps):return sorted((relative_path(master,p),master_sig if p==master else h) for p,h in deps.items())
    master_sig=_master_content(d,reg)
    for f in reg.files:
        try:snap.get(resolve(master,f.path))
        except Exception:pass  # reported by the per-file checks below
    covered={lid for f in reg.files for lid in f.levels};missing=[l.name for l in project.levels if l.id not in covered]
    if missing:rows.append(Row(master.name,'Niveles sin archivo','Incidencia',', '.join(missing)))
    elif not reg.files:rows.append(Row(master.name,'Registro de plantas','Incidencia','No hay plantas registradas.'))
    deps,_=add_graph(master.name,d);plant_deps.update(deps);rows.extend(_view_rows(master.name,d));rows.extend(_layer_rows(master.name,d));rows.extend(_documentation_rows(master.name,d))
    for f in reg.files:
        p=resolve(master,f.path);relevant.add(p)
        try:
            child,h=snap.get(p);m=read_member(child);factor=known_factor(child)
            if read_files(child) is not None or read_link(child) is not None:raise ValueError('Archivo de planta con registro incompatible.')
            if m is None:
                rows.append(Row(f.path,'Identidad, unidades y cotas','Sin vincular','Abre la planta y ejecuta ARCHPROJECTLINK; guarda el DXF.'));continue
            if (m.project_id,m.file_id)!=(reg.id,f.id) or resolve(p,m.master_path)!=master:raise ValueError('Identidad o coordinador incorrectos.')
            if insunits(child.doc)!=f.unit_code or factor is not None and not math.isclose(factor,f.alignment.metres_per_unit,rel_tol=1e-10):raise ValueError('Las unidades de la planta no coinciden con el registro.')
            rows.append(Row(f.path,'Identidad, unidades y cotas','Comprobado','DXF guardado, vínculo y niveles registrados.'))
            plant_hashes[f.id]=h
            deps,_=add_graph(f.path,child);plant_deps.update(deps)
            rows.extend(_projection_rows(f.path,child));rows.extend(_view_rows(f.path,child));rows.extend(_layer_rows(f.path,child));rows.extend(_documentation_rows(f.path,child))
        except Exception as exc:rows.append(Row(f.path,'Identidad y lectura de planta','Incidencia',str(exc)))
    upstream_bad=any(r.state in BLOCKING for r in rows) or bool(dirty&relevant)
    source_signature=_digest([master_sig,sorted(plant_hashes.items()),graph_data(plant_deps)])
    for e in cfg.entries:
        p=resolve(master,e.path);relevant.add(p)
        try:
            child,h=snap.get(p)
            link=read_link(child)
            if read_files(child) is not None or read_member(child) is not None:raise ValueError('El archivo es una planta o coordinador, no documentación adicional.')
            if link is None:
                rows.append(Row(e.path,ROLES[e.role],'Sin vincular','Abre el archivo y ejecuta ARCHCOORDLINK; guarda el DXF.',e.id));continue
            if (link.project_id,link.entry_id)!=(cfg.project_id,e.id) or resolve(p,link.master_path)!=master:raise ValueError('Identidad o coordinador incorrectos.')
            deps,bad=add_graph(e.path,child);specific=_view_rows(e.path,child)+_layer_rows(e.path,child)+_documentation_rows(e.path,child);rows.extend(specific)
            sig=_digest([e.id,e.path,e.role,h,source_signature,graph_data(deps)])
            if upstream_bad or bad or any(r.state in BLOCKING for r in specific) or bool(dirty&({p}|set(deps))):
                rows.append(Row(e.path,ROLES[e.role],'Pendiente','Resuelve primero las incidencias, sincronizaciones o cambios sin guardar.',e.id));continue
            state='Revisado manualmente' if sig==e.reviewed else 'Pendiente'
            detail='Revisión explícita de esta versión y sus fuentes.' if sig==e.reviewed else 'Comprueba el documento, regenera lo necesario, guarda y registra su revisión.'
            rows.append(Row(e.path,ROLES[e.role],state,detail,e.id,sig))
        except Exception as exc:rows.append(Row(e.path,ROLES[e.role],'Incidencia',str(exc),e.id))
    if not cfg.entries:rows.append(Row(master.name,'Documentación adicional','No configurado','No hay DXF de documentación registrados. Solo se comprueban las plantas y sus referencias y vistas.'))
    for p in sorted(dirty&relevant):rows.append(Row(relative_path(master,p),'Cambios en otra pestaña o dibujo activo','Sin guardar','La comprobación utiliza el DXF guardado. Guarda y vuelve a comprobar.'))
    try:snap.verify()
    except Exception as exc:rows.append(Row(master.name,'Consistencia de la lectura','Incidencia',str(exc)))
    return Report(master,cfg,tuple(rows))


def acknowledge(document,report,entry_id,*,open_docs=()):
    """Only a fresh, explicit manual acknowledgement; never a bulk green flag."""
    if active_path(document)!=report.master or getattr(document,'dirty',False):raise ValueError('Guarda el coordinador antes de registrar la revisión.')
    cfg=config(document)
    if cfg!=report.config:raise ValueError('El registro ha cambiado. Repite la comprobación.')
    wanted=next((r for r in report.rows if r.entry_id==entry_id and r.signature),None)
    if wanted is None:raise ValueError('Este documento no puede revisarse hasta resolver las incidencias.')
    latest=audit(report.master,open_docs=open_docs)
    current=next((r for r in latest.rows if r.entry_id==entry_id and r.signature),None)
    if latest.config!=cfg or current is None or current.signature!=wanted.signature or any(r.task=='Consistencia de la lectura' for r in latest.rows):raise ValueError('Las fuentes o el documento cambiaron. Repite la comprobación.')
    return replace(cfg,entries=tuple(replace(e,reviewed=current.signature) if e.id==entry_id else e for e in cfg.entries))
