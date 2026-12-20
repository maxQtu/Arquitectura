# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in, non-plot, snappable reference outlines of other registered plants.

Separate from printable arrival/overhead projections. Read saved sources only;
never copy their architectural metadata or their derived entities. Settings and
reference geometry are one undoable mutation of the active drawing.
"""
from .textos import _t
from dataclasses import dataclass, asdict, replace
from pathlib import Path
from types import SimpleNamespace
from collections import defaultdict
import json
import math
from ezdxf.entities import Line, Circle, LWPolyline
from core.commands import Command
from .actions import _check_modelspace
from .annotations import _remove_created_entry, insunits
from .project_files import active_path, locate_member, resolve, read_files, read_member, validate_registry, _disk, _tags
from .plant_projections import _stamp, _scopes, _key
from .level_connections import read_settings
from .overhead_projections import LevelAssignment, elements
from .axis_scene_dxf import read_scene
from .axis_walls import AxisWall, CurvedAxisWall
from .pillar_elevations import read_pillars
from .slab_openings import APPID as HOLE, local_opening
from .slabs import polygon
from .special_walls import is_shunt
from .roomdetect import _visible
from .linework import _data

RECORD='INGECAD_ARCH_PLANT_REFERENCES_V1'
APPID='INGECAD_ARCH_PLANT_REFERENCE'
MARK='plant-reference-v1'
FAMILIES={'wall':('ARQ-REF-PLANTA-MUROS',153,'Muros'),
          'pillar':('ARQ-REF-PLANTA-PILARES',151,'Pilares'),
          'shunt':('ARQ-REF-PLANTA-SHUNTS',33,'Shunts / patinillos'),
          'hole':('ARQ-REF-PLANTA-HUECOS',33,'Patios / huecos')}
LAYERS=frozenset(v[0].casefold() for v in FAMILIES.values())


def protected(entity):
    return entity.has_xdata(APPID) or str(entity.dxf.get('layer','0')).casefold() in LAYERS


def _id(v,empty=False):
    if not isinstance(v,str) or (not v and not empty) or len(v)>80 or len(v.encode('utf8'))>240 or any(ord(c)<32 for c in v):raise ValueError('Identificador de referencia no válido.')
    return v


@dataclass(frozen=True)
class Preferences:
    project_id:str
    target_id:str
    sources:tuple=()  # (file id, level id or '' for complete source)
    families:tuple=tuple(FAMILIES)
    visible:bool=True

    def __post_init__(self):
        _id(self.project_id);_id(self.target_id)
        if type(self.visible) is not bool:raise ValueError('Visibilidad no válida.')
        rows=tuple(tuple(row) for row in self.sources)
        if any(len(r)!=2 for r in rows):raise ValueError('Fuentes auxiliares no válidas.')
        for f,l in rows:
            _id(f);_id(l,True)
            if f==self.target_id:raise ValueError('No se puede referenciar la propia planta.')
        if len(set(rows))!=len(rows) or any((f,'') in rows and l for f,l in rows):raise ValueError('No combines el archivo completo con sus zonas.')
        fs=tuple(self.families)
        if len(set(fs))!=len(fs) or any(f not in FAMILIES for f in fs):raise ValueError('Familia auxiliar no válida.')
        object.__setattr__(self,'sources',tuple(sorted(rows)))
        object.__setattr__(self,'families',tuple(f for f in FAMILIES if f in fs))


def read_preferences(document):
    tags=_tags(document,RECORD)
    if tags is None:return None
    try:
        data=json.loads(''.join(t.value for t in tags))
        if type(data.get('schema')) is not int or data.pop('schema')!=1 or data.pop('version',None)!=MARK:raise ValueError('Versión de referencia no admitida.')
        return Preferences(**data)
    except (ValueError,TypeError,KeyError,AttributeError) as exc:raise ValueError(_t('Configuración de referencias no válida: ')+_t(str(exc))) from exc


def _pref_tags(pref):
    if pref is None:return None
    text=json.dumps({'schema':1,'version':MARK,**asdict(pref)},ensure_ascii=True,sort_keys=True,separators=(',',':'))
    return tuple((1,text[i:i+240]) for i in range(0,len(text),240))


def _set_preferences(dwg,tags):
    root=dwg.rootdict
    if tags is None:
        _remove_created_entry(dwg,root,RECORD);return
    rec=root.get(RECORD)
    if rec is None:rec=root.add_xrecord(RECORD)
    rec.reset(tags)


def tag(e):
    if not e.has_xdata(APPID):return None
    ts=e.get_xdata(APPID)
    if len(ts)!=7 or any(t.code!=1000 for t in ts) or ts[0].value!=MARK:raise ValueError('Metadatos de referencia auxiliar desconocidos.')
    values=tuple(t.value for t in ts[1:]);p,t,s,l,f,key=values
    for v in (p,t,s):_id(v)
    _id(l,True)
    if f not in FAMILIES or not key or len(key.encode('utf8'))>240:raise ValueError('Referencia auxiliar no válida.')
    return values


def _xy(p):
    xy=tuple(float(v) for v in tuple(p)[:2])
    if len(xy)!=2 or not all(math.isfinite(v) for v in xy):raise ValueError('Coordenadas auxiliares no válidas.')
    return xy


def _native_wall_outline(w):
    if isinstance(w,AxisWall):return ('POLY',tuple((p[0],p[1],0.) for p in w.quad()))
    # Exact arc faces, with radial end planes. The footprint used for zone
    # classification is the same sampled polygon as the spatial resolver.
    a,b=w.start_angle,w.start_angle+w.sweep
    def pt(r,angle,bulge):
        return (w.center[0]+r*math.cos(math.radians(angle)),w.center[1]+r*math.sin(math.radians(angle)),bulge)
    bulge=math.tan(math.radians(w.sweep)/4);outer=w.radius+w.thickness/2;inner=w.radius-w.thickness/2
    return ('POLY',(pt(outer,a,bulge),pt(outer,b,0.),pt(inner,b,-bulge),pt(inner,a,0.)))


def _poly(ring):return ('POLY',tuple((*_xy(p),0.) for p in ring))


def _family_objects(child,families,*,allow_legacy):
    """Family, stable key, level-test footprint, and native outline.

    Wall guides are full uncut footprints, not furniture/door graphics.
    Roof voids inherit their roof's level; no local holes are manufactured.
    """
    doc=child.doc;model=doc.modelspace()
    if {'wall','shunt'}&set(families):
        for w in read_scene(doc).walls:
            f='shunt' if is_shunt(w) else 'wall'
            if f not in families:continue
            layer=doc.layers.get(w.layer) if w.layer in doc.layers else None
            if layer is not None and (layer.is_off() or layer.is_frozen()):continue
            ring=w.quad() if isinstance(w,AxisWall) else w.polygon()
            yield f,'wall:'+w.wall_id,ring,_native_wall_outline(w)
        # Old native parallel-face walls have no authoritative polygon; only
        # project their actual tagged LINEs when the whole file is selected.
        for e in model.query('LINE'):
            data=_data(e) or {}
            if data.get('type')!='parallel_face' or not _visible(doc,e):continue
            f='shunt' if e.dxf.layer.upper()=='ARQ-SHUNT' else 'wall'
            if f not in families:continue
            if not allow_legacy:raise ValueError('Hay muros antiguos sin huella de zona; selecciona el archivo completo.')
            a,b=e.dxf.start,e.dxf.end
            if abs(a.z)>1e-8 or abs(b.z)>1e-8:raise ValueError('Cara antigua no plana.')
            yield f,'face:'+e.dxf.handle,(),('LINE',*_xy(a),*_xy(b))
    if 'pillar' in families:
        for p in read_pillars(model):
            if p.circular:
                r=p.radius/math.cos(math.pi/96)
                ring=tuple((p.center[0]+r*math.cos(2*math.pi*i/96),p.center[1]+r*math.sin(2*math.pi*i/96)) for i in range(96))
                shape=('CIRCLE',*p.center,p.radius)
            else:ring=p.points;shape=_poly(ring)
            yield 'pillar',p.key,ring,shape
    if 'hole' in families:
        for e in model.query('INSERT'):
            if not e.has_xdata(HOLE) or not _visible(doc,e):continue
            matrix=e.matrix44()
            ring=polygon(tuple(tuple(matrix.transform((*p,0.))) for p in local_opening(e)))
            yield 'hole','hole:'+e.dxf.handle,ring,_poly(ring)
        for e in elements(child,include_hidden=True):
            if e.kind!='roof' or not e.holes:continue
            layer=doc.layers.get('ARQ-CUBIERTAS') if 'ARQ-CUBIERTAS' in doc.layers else None
            if layer is not None and (layer.is_off() or layer.is_frozen()):continue
            for i,ring in enumerate(e.holes):yield 'hole',e.key+'#'+str(i),e.ring,_poly(ring)


def _mapped(shape,source,target):
    def p(v):return _xy(source.alignment.map_to(target.alignment,v))
    if shape[0]=='POLY':return ('POLY',tuple((*p(v),v[2]) for v in shape[1]))
    if shape[0]=='LINE':return ('LINE',*p(shape[1:3]),*p(shape[3:5]))
    return ('CIRCLE',*p(shape[1:3]),shape[3]*source.alignment.metres_per_unit/target.alignment.metres_per_unit)


@dataclass(frozen=True)
class Plan:
    pref:Preferences
    groups:tuple
    stamps:tuple
    target_path:Path
    unit_code:int


def prepare(document,pref=None):
    _check_modelspace(document)
    path,registry,target,project=locate_member(document)
    pref=pref or read_preferences(document) or Preferences(registry.id,target.id)
    if (pref.project_id,pref.target_id)!=(registry.id,target.id):raise ValueError('Las referencias pertenecen a otro proyecto; retíralas expresamente.')
    stamp=_stamp(path);dwg,_=_disk(path);master=SimpleNamespace(doc=dwg,path=path)
    if read_files(master)!=registry or validate_registry(master,registry)!=project:raise ValueError('El coordinador cambió durante la lectura.')
    sources={f.id:f for f in registry.files};selected=defaultdict(set)
    for fid,lid in pref.sources:
        f=sources.get(fid)
        if f is None or lid and lid not in f.levels:raise ValueError('Una planta o zona seleccionada ya no está registrada; revisa la configuración.')
        selected[fid].add(lid)
    groups=[];stamps=[(path,stamp)];settings=read_settings(master)
    for fid,lids in selected.items():
        if not pref.families:break
        source=sources[fid];src=resolve(path,source.path)
        try:
            before=_stamp(src);child_dwg,_=_disk(src);stamps.append((src,before));m=read_member(child_dwg)
            if read_files(child_dwg) is not None or not m or (m.project_id,m.file_id)!=(registry.id,fid) or resolve(src,m.master_path)!=path or insunits(child_dwg)!=source.unit_code:raise ValueError('Identidad, vínculo o unidades no válidos.')
            child=SimpleNamespace(doc=child_dwg,path=src);all_levels='' in lids
            assign=None
            if not all_levels and len(source.levels)>1:assign=LevelAssignment(master,_scopes(master,project,settings,src),source)
            for f,key,ring,shape in _family_objects(child,pref.families,allow_legacy=all_levels or len(source.levels)==1):
                if all_levels:lid=''
                elif assign is None:lid=source.levels[0]
                else:lid=assign.level(key.split('#')[0],ring)
                if not all_levels and lid not in lids:continue
                groups.append(((registry.id,target.id,fid,lid,f,key),_mapped(shape,source,target)))
        except Exception as exc:raise ValueError(source.path+': '+_t(str(exc))) from exc
    plan=Plan(pref,tuple(groups),tuple(stamps),active_path(document),target.unit_code)
    verify(document,plan);return plan


def verify(document,plan):
    m=read_member(document)
    if m is None or (m.project_id,m.file_id)!=(plan.pref.project_id,plan.pref.target_id) or active_path(document)!=plan.target_path or insunits(document.doc)!=plan.unit_code:raise ValueError('El vínculo o unidades de la planta han cambiado.')
    if any(_stamp(p)!=s for p,s in plan.stamps):raise ValueError('Una fuente cambió durante la operación; repite la actualización.')


def _primitive(e):
    if e.dxftype()=='LWPOLYLINE' and e.closed and not e.dxf.elevation and tuple(e.dxf.extrusion)==(0.,0.,1.):return ('POLY',tuple(tuple(map(float,p)) for p in e.get_points('xyb')))
    if e.dxftype()=='LINE' and not e.dxf.start.z and not e.dxf.end.z:return ('LINE',*_xy(e.dxf.start),*_xy(e.dxf.end))
    if e.dxftype()=='CIRCLE' and not e.dxf.center.z and tuple(e.dxf.extrusion)==(0.,0.,1.):return ('CIRCLE',*_xy(e.dxf.center),float(e.dxf.radius))
    return ('INVALID',)


def _entity(t,shape):
    attrs={'layer':FAMILIES[t[4]][0],'color':256,'linetype':'BYLAYER','lineweight':-1}
    if shape[0]=='POLY':
        e=LWPolyline.new(dxfattribs={**attrs,'flags':128});e.set_points(shape[1],format='xyb');e.closed=True
    elif shape[0]=='LINE':e=Line.new(dxfattribs={**attrs,'start':shape[1:3],'end':shape[3:5]})
    else:e=Circle.new(dxfattribs={**attrs,'center':shape[1:3],'radius':shape[3]})
    e.set_xdata(APPID,[(1000,MARK),*((1000,v) for v in t)]);return e


class ChangeReferences(Command):
    name='Referencias auxiliares de otras plantas'
    needs_regen=True
    def __init__(self,document,plan=None,*,visible=None,clear=False):
        _check_modelspace(document)
        if sum((plan is not None,visible is not None,clear))!=1:raise ValueError('Operación de referencias no válida.')
        self.drawing=document.doc;self.space(document);self.plan=plan;self.first=True;self.applied=False
        self.before=read_preferences(document);self.old_tags=_tags(document,RECORD)
        if plan is not None:verify(document,plan);self.after=plan.pref
        elif clear:self.after=None
        else:
            if self.before is None:raise ValueError('Configura primero las referencias de planta.')
            self.after=replace(self.before,visible=bool(visible))
        self.new_tags=_pref_tags(self.after);self.old=[];self.new=[]
        existing=defaultdict(list)
        for e in self._space:
            t=tag(e)
            if t is not None:
                if plan is not None and t[:2]!=(plan.pref.project_id,plan.pref.target_id):raise ValueError('Hay referencias de otro proyecto; retíralas expresamente.')
                existing[t].append(e)
        if plan is not None or clear:
            wanted=defaultdict(list)
            if plan is not None:
                for t,p in plan.groups:wanted[t].append(p)
            for t in dict.fromkeys((*existing,*wanted)):
                old=existing[t];geo=wanted[t];layer=FAMILIES[t[4]][0]
                if sorted(_key(_primitive(e)) for e in old)==sorted(_key(p) for p in geo) and all(e.dxf.layer==layer and e.dxf.color==256 and e.dxf.linetype=='BYLAYER' and e.dxf.lineweight==-1 and not e.dxf.get('invisible',0) for e in old):continue
                self.old.extend(old);self.new.extend(_entity(t,p) for p in geo)
        self.entities=self.new
        # Existing reserved layers: do not make a user's ordinary CAD geometry
        # non-printable or locked silently if they have reused a reserved name.
        self.layer_changes={};names={e.dxf.layer for e in self.new}
        names.update(e.dxf.layer for es in existing.values() for e in es if e.dxf.layer.casefold() in LAYERS)
        for f,(name,color,_) in FAMILIES.items():
            if name not in names and name not in self.drawing.layers:continue
            row=self.drawing.layers.get(name) if name in self.drawing.layers else None
            if row is not None and any(e.dxf.get('layer','0').casefold()==name.casefold() and not e.has_xdata(APPID) for b in self.drawing.blocks for e in b):
                if not clear:raise ValueError(_t('La capa auxiliar reservada contiene objetos ajenos: ')+name)
                continue
            if clear:continue
            before=None if row is None else (row.dxf.get('plot',1),row.dxf.flags,row.dxf.color)
            flags=(before[1] if before else 0)|4
            signed=before[2] if before else color
            if row is None or visible is not None or self.before is None or self.before.visible!=self.after.visible:
                signed=abs(signed) if self.after.visible else -abs(signed)
            elif not self.after.visible:signed=-abs(signed)
            after=(0,flags,signed)
            if before!=after:self.layer_changes[name]=(before,after)
        self.config_changed=self.before!=self.after

    @property
    def changed(self):return bool(self.old or self.new or self.layer_changes or self.config_changed)

    def _layer(self,name,state):
        if state is None:
            if name in self.drawing.layers and self.drawing.header.get('$CLAYER','0').casefold()!=name.casefold():self.drawing.layers.remove(name)
            return
        row=self.drawing.layers.get(name) if name in self.drawing.layers else self.drawing.layers.new(name)
        row.dxf.plot,row.dxf.flags,row.dxf.color=state

    def do(self,document):
        if document.doc is not self.drawing or self.applied:raise ValueError('Operación auxiliar no válida.')
        if _tags(document,RECORD)!=self.old_tags:raise ValueError('La configuración de referencias ha cambiado.')
        if self.first and self.plan is not None:verify(document,self.plan)
        added=[];removed=[];changed_layers=[];appid=False
        try:
            if self.new and APPID not in self.drawing.appids:self.drawing.appids.new(APPID);appid=True
            for name,(before,after) in self.layer_changes.items():self._layer(name,after);changed_layers.append(name)
            for e in self.old:self._space.unlink_entity(e);removed.append(e)
            for e in self.new:self._space.add_entity(e);added.append(e)
            if self.config_changed:_set_preferences(self.drawing,self.new_tags)
        except Exception:
            for e in added:self._space.unlink_entity(e)
            for e in removed:self._space.add_entity(e)
            for name in reversed(changed_layers):self._layer(name,self.layer_changes[name][0])
            if self.config_changed:_set_preferences(self.drawing,self.old_tags)
            if appid:self.drawing.appids.remove(APPID)
            raise
        self.applied=True;self.first=False;self.removed_handles=[e.dxf.handle for e in self.old];document.dirty=True

    def undo(self,document):
        if document.doc is not self.drawing or not self.applied:raise ValueError('Operación auxiliar no válida.')
        for e in self.new:self._space.unlink_entity(e)
        for e in self.old:self._space.add_entity(e)
        for name,(before,_) in self.layer_changes.items():self._layer(name,before)
        if self.config_changed:_set_preferences(self.drawing,self.old_tags)
        self.applied=False;self.removed_handles=[e.dxf.handle for e in self.new];document.dirty=True
