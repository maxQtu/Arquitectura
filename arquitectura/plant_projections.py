# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only distributed sources; derived printable arrival plans in the active DXF.
No authoritative stair/ramp tags are copied. Source files are never written.
"""
from .textos import _t
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
import math
from collections import defaultdict
from ezdxf.entities import Line, Text, LWPolyline
from ezdxf.math import Matrix44
from core.commands import Command
from .actions import _check_modelspace
from .annotations import insunits
from .project_files import (active_path, locate_member, read_files, read_member, resolve,
                            _disk, validate_registry)
from .level_zones import (read_zones, read_overrides, scope_for, Resolver, SpatialObject,
                          object_signature)
from .level_connections import read_settings, endpoints, resized
from .intelligent_stairs import APPID as STAIR, read_stairs, panels, Stair
from .ramprun import APPID as RAMP, read_ramps
from .roomdetect import _visible
from core import xrefs

APPID = 'INGECAD_ARCH_PLANT_PROJECTION'
MARK = 'arrival-v1'
LAYERS = {'stair': 'ARQ-PROY-ESCALERAS', 'ramp': 'ARQ-PROY-RAMPAS',
          'slab':'ARQ-PROY-FORJADOS','roof':'ARQ-PROY-CUBIERTAS','hole':'ARQ-PROY-HUECOS'}
COLORS = {kind:153 for kind in LAYERS}
OVERHEAD = frozenset(('slab','roof','hole'))
TOL_M = .05  # automatic connection only when nominal rise agrees within 5 cm


def _stamp(path):
    s=Path(path).stat()
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns


def _scopes(master, project, settings, path):
    refs={l.reference.handle:l.reference for l in project.levels if l.reference}
    for item in (*read_zones(master),*read_overrides(master),*settings.links):
        if item.scope.reference: refs[item.scope.reference.handle]=item.scope.reference
    result=[]
    for ref in refs.values():
        block=master.doc.blocks.get(ref.name)
        raw=xrefs.xref_path_of(block) if block is not None else None
        if raw and resolve(master.path,raw)==path:
            scope=scope_for(master,ref.handle)
            if scope.reference!=ref:raise ValueError('Referencia de planta modificada.')
            result.append(scope)
    return tuple(result)


def _scope_assignment(master, scopes, f, key, value, settings):
    """Use coordinator zone geometry in host WCS, NOT for plan alignment."""
    if len(scopes)>1:
        raise ValueError('Varias referencias del mismo archivo: revisa el origen de la conexión.')
    origin=f.levels[0] if len(f.levels)==1 else None
    if not scopes:
        if origin is None:raise ValueError('Archivo con varios niveles sin zonas de origen en el coordinador.')
        return origin,None
    scope=scopes[0]
    resolver=Resolver(master,scope)
    if resolver.issue or resolver.conflict:raise ValueError('Zonas no disponibles o solapadas.')
    matrix=Matrix44(scope.placement)
    def transform(p):return tuple(matrix.transform((*p,0.)))[:2]
    rings=(tuple(poly for poly,_,_ in panels(value,0.,1.)) if isinstance(value,Stair)
           else tuple(p.footprint for p in getattr(value,'pieces',(value,))))
    obj=SpatialObject(key,key,tuple(tuple(transform(p) for p in ring) for ring in rings))
    a,b=(resolver.point(transform(p)).level_id for p in endpoints(value))
    assignment=resolver.resolve(obj)
    if assignment.status=='Excepción pendiente de revisión':raise ValueError(assignment.status)
    link=next((v for v in settings.links if v.scope.key==scope.key and v.key==key),None) if settings.enabled else None
    if link:
        if link.scope!=scope or link.signature!=object_signature(obj):raise ValueError('Conexión explícita pendiente de revisión (ARCHLEVELCONNECTIONS).')
        if link.origin not in f.levels or (a is not None and a!=link.origin):raise ValueError('Origen de conexión incompatible con la planta.')
        if assignment.status=='Manual' and assignment.level_id!=link.origin:raise ValueError('Excepción individual incompatible con la conexión.')
        return link.origin,link.destination
    if a in f.levels and b in f.levels and a!=b:
        # Connection is already represented in this DXF; never project into itself.
        levels={l.id:l for l in resolver.project.levels}
        if abs(levels[b].elevation_m-levels[a].elevation_m-value.rise_m)>TOL_M and not settings.enabled:
            raise ValueError('El recorrido cruza zonas a un desnivel distinto; revisa la conexión.')
        return a,b
    if assignment.level_id in f.levels:origin=assignment.level_id
    elif a in f.levels and len(f.levels)>1:origin=a
    elif len(f.levels)>1:origin=None
    if origin is None:raise ValueError('No se puede determinar la zona de origen.')
    return origin,None


def choose_destination(project, registry, f, origin, destination, value):
    levels={l.id:l for l in project.levels}
    a=levels.get(origin)
    if a is None or origin not in f.levels:raise ValueError('Nivel de origen no determinado.')
    if destination is not None:
        b=levels.get(destination)
        if b is None:raise ValueError('Nivel de destino inexistente.')
        resized(value,b.elevation_m-a.elevation_m,f.alignment.metres_per_unit)
        if registry.for_level(b.id) is None:raise ValueError('Nivel de destino sin archivo registrado.')
        return b
    rise=value.rise_m
    if a.kind=='roof' or abs(rise)<1e-7:return None
    # Do not project a local half-flight or short access ramp to the next floor.
    candidates=[l for l in project.levels if l.id!=a.id and set(l.blocks)&set(a.blocks)
                and (l.elevation_m-a.elevation_m)*rise>0]
    if not candidates:return None
    # A common basement may have a different immediate successor in each block.
    nearest={}
    for block in a.blocks:
        local=[l for l in candidates if block in l.blocks]
        if not local:continue
        distance=min(abs(l.elevation_m-a.elevation_m) for l in local)
        nearest.update((l.id,l) for l in local if abs(abs(l.elevation_m-a.elevation_m)-distance)<1e-7)
    matching=[l for l in nearest.values() if abs(l.elevation_m-a.elevation_m-rise)<=TOL_M+1e-9]
    if not matching:return None
    if len(matching)!=1:raise ValueError('Varios destinos posibles: vincula los niveles en ARCHLEVELCONNECTIONS.')
    if registry.for_level(matching[0].id) is None:raise ValueError('Nivel de destino sin archivo registrado.')
    return matching[0]


def _point(p):return tuple(float(v) for v in tuple(p)[:2])


def _outline(block, matrix, source, target):
    from .stair_plan_occlusion import original_geometry
    def mapped(p):return target.alignment.from_project(source.alignment.to_project(_point(tuple(matrix.transform((*_point(p),0.))))))
    # Source outline includes the actual treads and accessories; exclude the
    # original red direction arrow and labels. Sample arcs in source units.
    for e in original_geometry(block):
        if int(e.dxf.get('color',256))==1:continue
        kind=e.dxftype()
        if kind=='LINE':pts=(e.dxf.start,e.dxf.end)
        elif kind=='ARC':
            # 0.5 mm chord tolerance in common metres, incl. insert scale.
            u=matrix.transform_direction((1,0,0));v=matrix.transform_direction((0,1,0))
            scale=math.hypot(u.magnitude,v.magnitude)*source.alignment.metres_per_unit
            pts=tuple(e.flattening(.0005/max(scale,1e-12)))
        elif kind=='TEXT':continue
        else:raise ValueError(_t('Geometría de planta de escalera/rampa no admitida: ')+kind)
        for a,b in zip(pts,pts[1:]):yield mapped(a),mapped(b)


def _route(value):
    if isinstance(value,Stair):
        return tuple(value.point(p) for p in (value.route[0][0],*(b for a,b in value.route)))
    pieces=getattr(value,'pieces',(value,))
    return (endpoints(pieces[0])[0],*(endpoints(p)[1] for p in pieces))


def arrival_geometry(insert, block, value, source, target, rise):
    """Return canonical tuples: continuous outline and reverse route + arrow.
    A complete arrival symbol, not a cut/hole or a second model element.
    """
    matrix=insert.matrix44()
    o=matrix.transform((0,0,0));u=matrix.transform_direction((1,0,0));v=matrix.transform_direction((0,1,0))
    if (abs(o.z)>1e-8 or abs(u.z)>1e-8 or abs(v.z)>1e-8 or
            abs(u.x*v.y-u.y*v.x)<1e-16 or insert.dxf.get('row_count',1)!=1 or insert.dxf.get('column_count',1)!=1):
        raise ValueError('Inserción no plana, degenerada o múltiple.')
    def line(a,b):
        if not all(math.isfinite(x) for x in (*a,*b)):raise ValueError('Coordenadas no válidas.')
        if math.dist(a,b)*target.alignment.metres_per_unit>1e-8:return ('LINE',*a,*b)
    for a,b in _outline(block,matrix,source,target):
        p=line(a,b)
        if p:yield p
    route=tuple(source.alignment.map_to(target.alignment,p) for p in reversed(_route(value)))
    route=tuple(p for i,p in enumerate(route) if not i or math.dist(p,route[i-1])*target.alignment.metres_per_unit>1e-8)
    if len(route)<2:raise ValueError('Recorrido de llegada no válido.')
    for a,b in zip(route,route[1:]):yield line(a,b)
    a,b=route[-2:];length=math.dist(a,b);f=target.alignment.metres_per_unit
    ux,uy=(b[0]-a[0])/length,(b[1]-a[1])/length
    h=min(.20/f,length*.65);w=h*.55
    left=(b[0]-h*ux-w*uy,b[1]-h*uy+w*ux);right=(b[0]-h*ux+w*uy,b[1]-h*uy-w*ux)
    yield line(b,left);yield line(left,right);yield line(right,b)
    # Label near the arrival, readable even with rotated plan alignment.
    a,b=route[:2];length=math.dist(a,b);ux,uy=(b[0]-a[0])/length,(b[1]-a[1])/length
    angle=(math.degrees(math.atan2(uy,ux))+90)%180-90
    pos=((a[0]+b[0])/2-.20/f*uy,(a[1]+b[1])/2+.20/f*ux)
    label='BAJA' if rise>0 else 'SUBE'
    if not isinstance(value,Stair):
        adjusted=value if abs(value.rise_m-rise)<1e-8 else resized(value,rise,source.alignment.metres_per_unit)
        grades=[abs(p.grade_percent if p.grade_percent is not None else 100*p.rise_m/(math.dist(*endpoints(p))*source.alignment.metres_per_unit)) for p in getattr(adjusted,'pieces',(adjusted,)) if abs(p.rise_m)>1e-8]
        if grades:label+=' '+(f'{min(grades):.1f}%' if max(grades)-min(grades)<.05 else f'{min(grades):.1f}-{max(grades):.1f}%')
    yield ('TEXT',*pos,.15/f,angle,label)


@dataclass(frozen=True)
class Plan:
    project_id:str
    target_id:str
    groups:tuple
    stamps:tuple
    notes:tuple
    keep:tuple=()
    target_signature:str=''
    metres_per_unit:float=1.


def prepare(document):
    _check_modelspace(document)
    master_path,reg,target,project=locate_member(document)
    before=_stamp(master_path);drawing,_=_disk(master_path)
    master=SimpleNamespace(doc=drawing,path=master_path)
    if read_files(master)!=reg or validate_registry(master,reg)!=project:raise ValueError('El coordinador ha cambiado; repite la sincronización.')
    stamps=[(master_path,before)];settings=read_settings(master)
    previous=tuple(t for e in document.doc.modelspace() if (t:=_tag(e)) is not None and t[:2]==(reg.id,target.id))
    groups=[];notes=[];keep=[]
    from .overhead_projections import Envelope, relevant_source, source_groups, target_signature
    signature='';envelope=None
    if any(relevant_source(project,f,target) for f in reg.files if f.id!=target.id) or any(t[3].partition(':')[0] in OVERHEAD for t in previous):
        signature=target_signature(document)
        # Resolver is lazy: a full perimeter does not require an envelope.
        try:envelope=Envelope(document,master,_scopes(master,project,settings,active_path(document)),target)
        except ValueError as exc:
            envelope=exc
    if any(t[2] not in {f.id for f in reg.files} for t in previous):
        raise ValueError('Se ha retirado una fuente del registro. Revisa o elimina expresamente las proyecciones antiguas.')
    for source in reg.files:
        if source.id==target.id:continue
        path=resolve(master_path,source.path)
        try:
            stamp=_stamp(path);dwg,_=_disk(path);stamps.append((path,stamp))
            m=read_member(dwg)
            if read_files(dwg) is not None or not m or (m.project_id,m.file_id)!=(reg.id,source.id) or resolve(path,m.master_path)!=master_path or insunits(dwg)!=source.unit_code:
                raise ValueError('Identidad, vínculo o unidades no válidos.')
            child=SimpleNamespace(doc=dwg,path=path)
            scopes=None
            for insert in dwg.modelspace().query('INSERT'):
                block=dwg.blocks.get(insert.dxf.name)
                if block is None:continue
                rec=block.block_record
                kind='stair' if rec.has_xdata(STAIR) else 'ramp' if rec.has_xdata(RAMP) else None
                if kind is None:
                    if any(t[2]==source.id and t[3].partition(':')[0] in ('stair','ramp') and t[3].partition(':')[2]==str(insert.dxf.handle) for t in previous):
                        raise ValueError('Un original proyectado ha perdido sus datos inteligentes. Revisa el elemento antes de actualizar.')
                    continue
                key=kind+':'+str(insert.dxf.handle)
                if not _visible(dwg,insert):
                    # Layer visibility is not a deletion: do not invalidate existing output.
                    raise ValueError(_t('{a0}: elemento original oculto; muestra su capa antes de sincronizar.', a0=key))
                values=tuple((read_stairs if kind=='stair' else read_ramps)(child,insert))
                if len(values)!=1:raise ValueError(_t('{a0}: datos inteligentes no válidos.', a0=key))
                value=values[0]
                if scopes is None:scopes=_scopes(master,project,settings,path)
                origin,destination=_scope_assignment(master,scopes,source,key,value,settings)
                dest=choose_destination(project,reg,source,origin,destination,value)
                if dest is None:
                    if any(t[2:4]==(source.id,key) for t in previous):
                        raise ValueError(_t('{a0}: ya no coincide el desnivel de una llegada existente. Revisa el original o vincula los niveles con ARCHLEVELCONNECTIONS.', a0=key))
                    notes.append(f'{source.path} / {key}: sin destino inequívoco por desnivel; no se proyecta.');continue
                if dest.id not in target.levels:continue
                a=next(l for l in project.levels if l.id==origin)
                rise=dest.elevation_m-a.elevation_m
                geo=tuple(arrival_geometry(insert,block,value,source,target,rise))
                tag=(reg.id,target.id,source.id,key,origin,dest.id)
                groups.append((tag,geo))
            previous_upper=tuple(dict.fromkeys(t for t in previous if t[2]==source.id and t[3].partition(':')[0] in OVERHEAD))
            if relevant_source(project,source,target) or previous_upper:
                try:
                    from .overhead_projections import SLAB, _roof_marker
                    for t in previous_upper:
                        parent=t[3].removeprefix('hole:');kind,_,handle=parent.partition(':')
                        ent=dwg.entitydb.get(handle)
                        if ent is not None and ent.is_alive and ent.dxf.get('owner')==dwg.modelspace().block_record_handle:
                            if (kind=='slab' and not ent.has_xdata(SLAB)) or (kind=='roof' and _roof_marker(ent) not in ('SLOPED','FLAT','SELECTED_V1')):
                                raise ValueError(parent+_t(': original sin datos inteligentes; revisa la fuente.'))
                    if isinstance(envelope,Exception):raise envelope
                    if scopes is None:scopes=_scopes(master,project,settings,path)
                    upper,messages=source_groups(child,master,project,reg,source,target,scopes,envelope)
                    groups.extend(upper)
                    notes.extend('Proyección superior — '+source.path+': '+m for m in messages)
                except (ValueError,TypeError,ArithmeticError,KeyError,IndexError) as exc:
                    # No valid envelope or ambiguous upper element is not a
                    # deletion. Keep this source's last upper representations;
                    # stair/ramp arrivals and other sources can still update.
                    keep.extend(previous_upper)
                    notes.append('Proyección superior — '+source.path+': '+str(exc)+' Se conserva la última representación de esta fuente.')
        except Exception as exc:raise ValueError(f'{source.path}: {exc}') from exc
    plan=Plan(reg.id,target.id,tuple(groups),tuple(stamps),tuple(notes),tuple(keep),signature,target.alignment.metres_per_unit)
    verify(document,plan)
    return plan


def verify(document,plan):
    member=read_member(document)
    if member is None or (member.project_id,member.file_id)!=(plan.project_id,plan.target_id):raise ValueError('El vínculo de la planta ha cambiado.')
    if any(_stamp(path)!=stamp for path,stamp in plan.stamps):raise ValueError('Alguna fuente cambió durante la operación. Repite la sincronización.')
    if plan.target_signature:
        from .overhead_projections import target_signature
        if target_signature(document)!=plan.target_signature:raise ValueError('La geometría de la planta activa cambió; repite la sincronización.')


def _tag(e):
    if not e.has_xdata(APPID):return None
    ts=e.get_xdata(APPID)
    if len(ts)!=7 or any(t.code!=1000 for t in ts) or ts[0].value!=MARK:raise ValueError('Representación derivada con metadatos desconocidos.')
    return tuple(t.value for t in ts[1:])


def _key(primitive):
    return tuple(_key(v) if isinstance(v,tuple) else round(v,8) if isinstance(v,float) else v for v in primitive)


def _primitive(e):
    if e.dxftype()=='LINE':
        if max(abs(e.dxf.start.z),abs(e.dxf.end.z))>1e-9:return ('INVALID',)
        return ('LINE',*_point(tuple(e.dxf.start)),*_point(tuple(e.dxf.end)))
    if e.dxftype()=='LWPOLYLINE':
        if (abs(e.dxf.elevation)>1e-9 or tuple(e.dxf.extrusion)!=(0.,0.,1.) or not e.dxf.flags&128
                or any(abs(v[2])>1e-12 for v in e.get_points('xyb'))):return ('INVALID',)
        return ('POLY',bool(e.closed),tuple(_point(p) for p in e.get_points('xy')))
    if e.dxftype()=='TEXT':return ('TEXT',*_point(tuple(e.dxf.insert)),float(e.dxf.height),float(e.dxf.rotation),e.dxf.text)
    return ('INVALID',)


def _entity(tag,primitive):
    kind=tag[3].partition(':')[0];layer=LAYERS[kind]
    if primitive[0]=='LINE':e=Line.new(dxfattribs={'start':primitive[1:3],'end':primitive[3:5],'layer':layer,'color':256,'linetype':'BYLAYER'})
    elif primitive[0]=='POLY':
        e=LWPolyline.new(dxfattribs={'layer':layer,'color':256,'linetype':'BYLAYER','flags':128})
        e.set_points(primitive[2],format='xy');e.closed=primitive[1]
    else:e=Text.new(dxfattribs={'insert':primitive[1:3],'height':primitive[3],'rotation':primitive[4],'text':primitive[5],'layer':layer,'color':256})
    e.set_xdata(APPID,[(1000,MARK),*((1000,v) for v in tag)])
    return e


class ChangeProjections(Command):
    name='Sincronizar proyecciones de planta'
    needs_regen=True
    def __init__(self,document,plan=None):
        _check_modelspace(document)
        if plan is not None:verify(document,plan)
        self.drawing=document.doc;self.space(document);self.plan=plan;self.first=True;self.applied=False
        existing=defaultdict(list)
        for e in self._space:
            tag=_tag(e)
            if tag is None:continue
            if plan is not None and tag[:2]!=(plan.project_id,plan.target_id):raise ValueError('Hay proyecciones de otro proyecto; utiliza Eliminar proyecciones tras revisar.')
            existing[tag].append(e)
        wanted=dict(plan.groups) if plan is not None else {};self.old=[];self.new=[]
        if plan is None:self.name='Eliminar proyecciones de planta'
        for tag in dict.fromkeys((*existing,*wanted)):
            if plan is not None and tag in plan.keep:continue
            old=existing.get(tag,());geo=wanted.get(tag,())
            layer=LAYERS.get(tag[3].partition(':')[0])
            if layer is None:raise ValueError('Tipo de proyección desconocido.')
            if sorted(_key(_primitive(e)) for e in old)==sorted(_key(p) for p in geo) and all(e.dxf.layer==layer for e in old):continue
            self.old.extend(old);self.new.extend(_entity(tag,p) for p in geo)
        self.entities=self.new
    @property
    def changed(self):return bool(self.old or self.new)
    def do(self,document):
        if document.doc is not self.drawing or self.applied:raise ValueError('Operación no válida.')
        if self.first and self.plan is not None:verify(document,self.plan)
        for e in (*self.old,*self.new):
            layer=self.drawing.layers.get(e.dxf.layer) if e.dxf.layer in self.drawing.layers else None
            if layer is not None and layer.is_locked():raise ValueError(_t('Capa bloqueada: {a0}.', a0=e.dxf.layer))
        created=[];added=[];removed=[];appid=False;dash_created=False
        from .overhead_projections import DASH
        try:
            if self.new and APPID not in self.drawing.appids:self.drawing.appids.new(APPID);appid=True
            for kind,layer in LAYERS.items():
                if any(e.dxf.layer==layer for e in self.new) and layer not in self.drawing.layers:
                    attrs={'color':COLORS[kind],'plot':1}
                    if kind in OVERHEAD:
                        if DASH not in self.drawing.linetypes:
                            f=self.plan.metres_per_unit
                            self.drawing.linetypes.new(DASH,dxfattribs={'description':'Proyecciones superiores - discontinuo','pattern':[.25/f,.15/f,-.10/f]});dash_created=True
                        attrs['linetype']=DASH
                    self.drawing.layers.new(layer,dxfattribs=attrs);created.append(layer)
            for e in self.old:self._space.unlink_entity(e);removed.append(e)
            for e in self.new:self._space.add_entity(e);added.append(e)
        except Exception:
            for e in added:self._space.unlink_entity(e)
            for e in removed:self._space.add_entity(e)
            for layer in created:self.drawing.layers.remove(layer)
            if dash_created:self.drawing.linetypes.remove(DASH)
            if appid:self.drawing.appids.remove(APPID)
            raise
        self.created=created;self.appid=appid;self.applied=True;self.first=False
        self.removed_handles=[e.dxf.handle for e in self.old];document.dirty=True
    def undo(self,document):
        if document.doc is not self.drawing or not self.applied:raise ValueError('Operación no válida.')
        for e in self.new:self._space.unlink_entity(e)
        for e in self.old:self._space.add_entity(e)
        for layer in self.created:
            if layer in self.drawing.layers and self.drawing.header.get('$CLAYER','0')!=layer and not any(e.dxf.get('layer','0')==layer for b in self.drawing.blocks for e in b):self.drawing.layers.remove(layer)
        # APPID can safely remain registered; it has no geometry or plotting effect.
        self.applied=False;self.removed_handles=[e.dxf.handle for e in self.new];document.dirty=True
