# SPDX-License-Identifier: GPL-3.0-or-later
"""Spatial level assignment, independent of the legacy view generators.

Zones are native, non-printing Model polylines. Their WCS outline is the
source of truth; XREF placements are scoped explicitly, never by file name.
No external geometric dependency beyond ezdxf (already required by IngeCAD).
"""
from .textos import _t
from dataclasses import dataclass, asdict, replace
import json
import hashlib
import math
from functools import cached_property

from ezdxf.entities import LWPolyline
from ezdxf.math.triangulation import mapbox_earcut_2d
from core.commands import Command
from core import xrefs
from .actions import _check_modelspace
from .annotations import unit_factor, _remove_created_entry
from .tools import _scale_from_header
from .project_levels import (Reference, read_project, reference_for, reference_status,
                             _text)
from .slabs import polygon
from .roofs import roof_polyline_points, _area2, _edges, _contains

APPID = 'INGECAD_ARCH_LEVEL_ZONE'
LAYER = 'ARQ-ZONAS-NIVEL'
OVERRIDES = 'INGECAD_ARCH_LEVEL_OVERRIDES_V1'
MAX_ZONES = 500
COLORS = (4, 30, 3, 6, 140, 10, 90, 200)


def area(points):
    origin = points[0]
    return abs(_area2(tuple((x-origin[0], y-origin[1]) for x,y in points)))*.5


def bbox(points):
    xs,ys=zip(*points)
    return min(xs),min(ys),max(xs),max(ys)


def box_overlap(a,b):
    return min(a[2],b[2])>max(a[0],b[0]) and min(a[3],b[3])>max(a[1],b[1])


def cross(a,b,c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def triangles(points):
    o=points[0]
    local=tuple((x-o[0],y-o[1]) for x,y in points)
    out=[]
    for tri in mapbox_earcut_2d(local):
        t=tuple((p.x+o[0],p.y+o[1]) for p in tri)
        if cross(*t)<0:t=t[::-1]
        if cross(*t)>0:out.append((t,bbox(t)))
    if not out or abs(sum(area(t) for t,_ in out)-area(points))>max(area(points)*1e-7,1e-16):
        raise ValueError('No se puede descomponer el contorno de nivel.')
    return tuple(out)


def _clip_triangle(a,b):
    # Translate both triangles to a common local origin before clipping.
    ox,oy=a[0]
    points=[(x-ox,y-oy) for x,y in a]
    clip=tuple((x-ox,y-oy) for x,y in b)
    for p,q in _edges(clip):
        result=[]
        if not points:break
        for x,y in _edges(points):
            dx,dy=cross(p,q,x),cross(p,q,y)
            if dx>=0:result.append(x)
            if (dx<0<dy) or (dy<0<dx):
                k=dx/(dx-dy)
                result.append((x[0]+k*(y[0]-x[0]),x[1]+k*(y[1]-x[1])))
        points=result
    return area(points) if len(points)>=3 else 0.


def intersection_area(a,b,ta=None,tb=None):
    if not box_overlap(bbox(a),bbox(b)):return 0.
    ta=triangles(a) if ta is None else ta
    tb=triangles(b) if tb is None else tb
    return math.fsum(_clip_triangle(x,y) for x,bx in ta for y,by in tb if box_overlap(bx,by))


@dataclass(frozen=True)
class Scope:
    reference: Reference | None = None
    placement: tuple = ()
    path: str = ''

    def __post_init__(self):
        if self.reference is None:
            if self.placement or self.path:raise ValueError('Origen local no válido.')
            object.__setattr__(self,'placement',())
        else:
            if not isinstance(self.reference,Reference) or len(self.placement)!=16 or not all(type(v) in (float,int) and math.isfinite(v) for v in self.placement):
                raise ValueError('Emplazamiento de zona no válido.')
            object.__setattr__(self,'placement',tuple(self.placement))
            if not isinstance(self.path,str) or not self.path or len(self.path)>2048:
                raise ValueError('Ruta de referencia de zona no válida.')

    @property
    def key(self):
        return self.reference.handle.upper() if self.reference else 'LOCAL'

    @property
    def label(self):
        return f'{self.reference.name} [{self.reference.handle}]' if self.reference else 'Modelo local'


def scope_for(document,handle=None):
    if handle is None:return Scope()
    ref=reference_for(document,handle)
    ins=document.doc.entitydb[ref.handle]
    if ins.dxf.get('row_count',1)!=1 or ins.dxf.get('column_count',1)!=1:
        raise ValueError('No se admiten matrices de referencias en zonas de nivel.')
    matrix=ins.matrix44()
    o=matrix.transform((0,0,0)); u=matrix.transform_direction((1,0,0)); v=matrix.transform_direction((0,1,0))
    if abs(o.z)>1e-8 or abs(u.z)>1e-8 or abs(v.z)>1e-8 or abs(u.x*v.y-u.y*v.x)<1e-16:
        raise ValueError('La referencia de zona debe ser plana y no degenerada.')
    return Scope(ref,tuple(matrix),xrefs.xref_path_of(document.doc.blocks.get(ref.name)))


def scope_status(document,scope):
    if scope.reference is None:return 'Disponible'
    status=reference_status(document,scope.reference)
    if status!='Disponible':return status
    try: current=scope_for(document,scope.reference.handle)
    except (ValueError,TypeError,ArithmeticError):return 'Emplazamiento no válido'
    if current!=scope:return 'Referencia modificada: revisar zona'
    return 'Disponible'


@dataclass(frozen=True)
class Zone:
    name: str
    level_id: str
    scope: Scope
    ring: tuple
    color: int = 4
    handle: str = ''
    offset_m: float | None = None

    def __post_init__(self):
        object.__setattr__(self,'name',_text(self.name,'Nombre de zona',80))
        object.__setattr__(self,'level_id',_text(self.level_id,'Nivel',80))
        if not isinstance(self.scope,Scope) or type(self.color) is not int or not 1<=self.color<=255:
            raise ValueError('Datos de zona no válidos.')
        if self.offset_m is not None and (type(self.offset_m) not in (int,float)
                or not math.isfinite(self.offset_m) or abs(self.offset_m)<.001 or abs(self.offset_m)>50):
            raise ValueError('Indica un desnivel de al menos 0,001 m y como máximo 50 m.')
        try: pts=polygon(self.ring)
        except (ValueError,ArithmeticError,TypeError,IndexError) as exc:
            raise ValueError('La zona necesita un perímetro cerrado simple, de lados rectos y sin cruces.') from exc
        if len(pts)>256:raise ValueError('Máximo 256 vértices por zona.')
        object.__setattr__(self,'ring',pts)

    @cached_property
    def triangles(self):return triangles(self.ring)

    @cached_property
    def bounds(self):return bbox(self.ring)

    @cached_property
    def surface(self):return area(self.ring)


def _encode(data):
    raw=json.dumps(data,ensure_ascii=True,separators=(',',':'),allow_nan=False)
    return [(1000,raw[i:i+240]) for i in range(0,len(raw),240)]


def _scope(data):
    data=dict(data)
    ref=data.pop('reference')
    return Scope(Reference(**ref) if ref is not None else None,**data)


def zone_tags(zone):
    data=dict(schema=1,name=zone.name,level_id=zone.level_id,scope=asdict(zone.scope))
    if zone.offset_m is not None:data['offset_m']=zone.offset_m
    return _encode(data)


def read_zone(document,entity):
    if entity is None or not entity.has_xdata(APPID):return None
    try:
        if entity.dxftype()!='LWPOLYLINE' or not entity.closed or entity.dxf.layer!=LAYER:
            raise ValueError('Contorno de zona no válido.')
        tags=entity.get_xdata(APPID)
        if any(t.code!=1000 for t in tags):raise ValueError('Etiquetas no válidas.')
        d=json.loads(''.join(t.value for t in tags))
        schema=d.pop('schema')
        offset=d.pop('offset_m',None)
        if type(schema) is not int or schema!=1 or set(d)!={'name','level_id','scope'}:raise ValueError('Versión no compatible.')
        return Zone(d['name'],d['level_id'],_scope(d['scope']),roof_polyline_points(document,entity),int(entity.dxf.color),str(entity.dxf.handle),offset)
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as exc:
        raise ValueError(_t('Zona {a0}: {a1}', a0=entity.dxf.handle, a1=exc)) from exc


def read_zones(document):
    return tuple(read_zone(document,e) for e in document.doc.modelspace() if e.has_xdata(APPID))


def _area_tol(a,b,factor):
    return max(1e-10/(factor*factor),min(a,b)*1e-9)


def overlaps(a,b,factor):
    return (a.scope.key==b.scope.key and box_overlap(a.bounds,b.bounds)
            and intersection_area(a.ring,b.ring,a.triangles,b.triangles)>_area_tol(a.surface,b.surface,factor))


def level_for(project,level_id):
    return next((l for l in project.levels if l.id==level_id),None) if project is not None else None


def validate_zone(document,zone,others):
    if _scale_from_header(document) is None:raise ValueError('Define las unidades del DXF antes de crear zonas de nivel.')
    if zone.offset_m is not None:
        from .managed_zones import validate_managed_zone
        validate_managed_zone(document,zone)
    elif level_for(read_project(document),zone.level_id) is None:
        raise ValueError('El nivel seleccionado no existe. Abre ARCHBLOCKLEVELS.')
    if scope_status(document,zone.scope)!='Disponible':raise ValueError('La referencia de la zona no está disponible o ha cambiado.')
    if len(others)>=MAX_ZONES:raise ValueError(_t('Máximo {a0} zonas por dibujo.', a0=MAX_ZONES))
    for other in others:
        if other.scope.key==zone.scope.key and other.name.casefold()==zone.name.casefold():
            raise ValueError('Ya existe una zona con ese nombre en este origen.')
        if overlaps(zone,other,unit_factor(document)):
            raise ValueError(_t('La zona se solapa con «{a0}». Solo se admiten límites compartidos.', a0=other.name))


def _layer(document):
    layers=document.doc.layers
    if LAYER not in layers:layers.add(LAYER,color=4,plot=False)
    layer=layers.get(LAYER)
    if layer.is_locked():raise ValueError('Desbloquea la capa ARQ-ZONAS-NIVEL.')
    if layer.dxf.plot:raise ValueError('La capa ARQ-ZONAS-NIVEL debe tener desactivada la impresión.')
    return layer


class ChangeZone(Command):
    name='Zona de nivel'
    needs_regen=True
    touches_blocks=False

    def __init__(self,document,zone=None,entity=None):
        _check_modelspace(document)
        self.drawing=document.doc
        self.before=read_zone(document,entity) if entity is not None else None
        if entity is not None and self.before is None:raise ValueError('Selecciona una zona de nivel.')
        self.zone=zone
        self.entity=entity if entity is not None else LWPolyline.new(dxfattribs={'layer':LAYER})
        if self.before is None and zone is None:raise ValueError('Faltan datos de zona.')
        if zone is not None:validate_zone(document,zone,[z for z in read_zones(document) if self.before is None or z.handle!=self.before.handle])
        self.applied=False

    def _write(self,zone):
        self.entity.set_points(zone.ring,format='xy')
        self.entity.closed=True
        self.entity.dxf.layer=LAYER
        self.entity.dxf.color=zone.color
        self.entity.dxf.elevation=0.
        self.entity.dxf.extrusion=(0,0,1)
        self.entity.set_xdata(APPID,zone_tags(zone))

    def do(self,document):
        if document.doc is not self.drawing or self.applied:raise ValueError('El dibujo ha cambiado.')
        if self.zone is not None:
            validate_zone(document,self.zone,[z for z in read_zones(document) if self.before is None or z.handle!=self.before.handle])
        _layer(document)
        if APPID not in self.drawing.appids:self.drawing.appids.add(APPID)
        model=self.drawing.modelspace()
        if self.zone is None:
            model.unlink_entity(self.entity)
            self.removed_handles=[self.entity.dxf.handle]
        else:
            self._write(self.zone)
            if self.before is None:model.add_entity(self.entity)
        self.applied=True
        document.dirty=True

    def undo(self,document):
        model=self.drawing.modelspace()
        if not self.applied:return
        if self.before is None:
            self.removed_handles=[self.entity.dxf.handle]
            model.unlink_entity(self.entity)
        else:
            self._write(self.before)
            if self.zone is None:model.add_entity(self.entity)
        self.applied=False
        document.dirty=True


@dataclass(frozen=True)
class Override:
    scope: Scope
    object_key: str
    level_id: str
    signature: str = ''

    def __post_init__(self):
        if self.signature and (len(self.signature)!=64 or any(c not in '0123456789abcdef' for c in self.signature)):
            raise ValueError('Firma de elemento no válida.')
        if not isinstance(self.scope,Scope):raise ValueError('Origen de excepción no válido.')
        object.__setattr__(self,'object_key',_text(self.object_key,'Elemento',160))
        object.__setattr__(self,'level_id',_text(self.level_id,'Nivel',80))


def override_tags(document):
    record=document.doc.rootdict.get(OVERRIDES)
    if record is None:return None
    if record.dxftype()!='XRECORD':raise ValueError('Registro de excepciones no válido.')
    return tuple(record.tags)


def read_overrides(document):
    tags=override_tags(document)
    if tags is None:return ()
    try:
        if any(t.code!=1 for t in tags):raise ValueError('Etiquetas no válidas.')
        d=json.loads(''.join(t.value for t in tags))
        if type(d['schema']) is not int or d['schema']!=1 or not isinstance(d['items'],list):raise ValueError('Versión no válida.')
        out=tuple(Override(_scope(v['scope']),v['object_key'],v['level_id'],v.get('signature','')) for v in d['items'])
        if len(out)>10000 or len({(o.scope.key,o.object_key) for o in out})!=len(out):raise ValueError('Excepciones duplicadas o excesivas.')
        return out
    except (ValueError,TypeError,KeyError,AttributeError) as exc:raise ValueError(_t('Registro de excepciones no válido: ')+_t(str(exc))) from exc


class ChangeOverride(Command):
    name='Asignación individual de nivel'
    def __init__(self,document,scope,key,level_id=None,*,signature=''):
        _check_modelspace(document)
        self.drawing=document.doc
        self.before=override_tags(document)
        items=[o for o in read_overrides(document) if (o.scope.key,o.object_key)!=(scope.key,key)]
        if level_id is not None:
            if level_for(read_project(document),level_id) is None or scope_status(document,scope)!='Disponible':raise ValueError('Nivel u origen no disponible.')
            items.append(Override(scope,key,level_id,signature))
        if len(items)>10000:raise ValueError('Máximo 10000 excepciones.')
        self.raw=json.dumps(dict(schema=1,items=[asdict(o) for o in items]),ensure_ascii=True,separators=(',',':'))
        self.after=None
    def do(self,document):
        if document.doc is not self.drawing or override_tags(document)!=self.before:raise ValueError('El registro de excepciones ha cambiado.')
        root=self.drawing.rootdict
        record=root.get(OVERRIDES)
        if record is None:record=root.add_xrecord(OVERRIDES)
        record.reset([(1,self.raw[i:i+240]) for i in range(0,len(self.raw),240)])
        self.after=override_tags(document)
        document.mark_dirty_no_revision()
    def undo(self,document):
        if document.doc is not self.drawing or override_tags(document)!=self.after:raise ValueError('El registro de excepciones ha cambiado.')
        if self.before is None:_remove_created_entry(self.drawing,self.drawing.rootdict,OVERRIDES)
        else:self.drawing.rootdict[OVERRIDES].reset(self.before)
        document.mark_dirty_no_revision()


def protect_levels(document,project):
    ids={z.level_id for z in read_zones(document)}|{o.level_id for o in read_overrides(document)}
    if not ids<={l.id for l in project.levels}:
        raise ValueError('Hay zonas o asignaciones individuales vinculadas a niveles que se eliminarían. Elimínalas o reasígnalas primero.')


@dataclass(frozen=True)
class SpatialObject:
    key: str
    label: str
    rings: tuple


def object_signature(obj):
    # Detect regenerated/reused native handles or logical wall IDs. A manual
    # assignment remains visible but must be confirmed after a geometry edit.
    raw=json.dumps((obj.key,tuple(tuple(tuple(round(v,9) for v in p) for p in ring) for ring in obj.rings)),separators=(',',':'),allow_nan=False)
    return hashlib.sha256(raw.encode('ascii')).hexdigest()


@dataclass(frozen=True)
class Assignment:
    status: str
    level_id: str | None = None
    zones: tuple = ()


class Resolver:
    def __init__(self,document,scope,*,project=None,zones=None,overrides=None):
        self.document=document
        self.scope=scope
        self.project=read_project(document) if project is None else project
        if _scale_from_header(document) is None:raise ValueError('Define las unidades del DXF para resolver zonas de nivel.')
        self.factor=unit_factor(document)
        self.zones=tuple(z for z in (read_zones(document) if zones is None else zones) if z.scope.key==scope.key)
        self.overrides={o.object_key:o for o in (read_overrides(document) if overrides is None else overrides) if o.scope.key==scope.key}
        self.issue=scope_status(document,scope)!='Disponible' or any(z.scope!=scope or level_for(self.project,z.level_id) is None for z in self.zones)
        self.conflict=any(overlaps(a,b,self.factor) for i,a in enumerate(self.zones) for b in self.zones[i+1:])

    def resolve(self,obj):
        if self.issue:return Assignment('Origen o nivel no disponible')
        if self.conflict:return Assignment('Zonas solapadas')
        override=self.overrides.get(obj.key)
        if override is not None:
            if (override.scope!=self.scope or level_for(self.project,override.level_id) is None
                    or (override.signature and override.signature!=object_signature(obj))):return Assignment('Excepción pendiente de revisión')
            return Assignment('Manual',override.level_id)
        if not obj.rings:return Assignment('Geometría no evaluable')
        hit=set();contained=set();partial=False
        for ring in obj.rings:
            if len(ring)==1:
                matches=[z for z in self.zones if _contains(z.ring,ring[0],1e-7/self.factor)]
                hit.update(z.handle for z in matches)
                if len(matches)==1:contained.add(matches[0].handle)
                else:partial=True
                continue
            size=area(ring)
            if size<=0:return Assignment('Geometría no evaluable')
            tr=None; matches=[]; bounds=bbox(ring)
            for z in self.zones:
                if not box_overlap(bounds,z.bounds):continue
                if tr is None:tr=triangles(ring)
                amount=intersection_area(ring,z.ring,tr,z.triangles)
                tolerance=_area_tol(size,z.surface,self.factor)
                if amount>tolerance:
                    hit.add(z.handle)
                    if size-amount<=tolerance:matches.append(z.handle)
            if len(matches)==1:contained.add(matches[0])
            else:partial=True
        names=tuple(z.name for z in self.zones if z.handle in hit)
        if len(hit)==1 and len(contained)==1 and not partial:
            z=next(z for z in self.zones if z.handle in hit)
            return Assignment('Automática',z.level_id,names)
        if hit:return Assignment('Cruza límites',None,names)
        # Whole-reference level is only a fallback where no zone is touched.
        if self.scope.reference and self.project:
            fallback=[l for l in self.project.levels if l.reference==self.scope.reference]
            if len(fallback)==1:return Assignment('Nivel de referencia',fallback[0].id)
        return Assignment('Sin zona')

    def point(self,p):
        return self.resolve(SpatialObject('', 'Punto',((tuple(p[:2]),),)))


def objects_for_scope(document,scope):
    """List authoritative spatial objects, not replaceable projected strokes.

    Returned footprints are in the host's WCS (visual placement). This is only
    for assigning zones, never for aligning plans in automatic building views.
    Curves are sampled; slab/roof voids are treated as part of the outer
    footprint conservatively. Source DXFs are read-only.
    """
    from .axis_scene_dxf import read_scene
    from .axis_walls import AxisWall
    from .roomdetect import _visible
    from .pillar_elevations import read_pillars
    from .slabs import APPID as SLAB_APPID, slab_from_entity
    from .foundations import APPID as FOUNDATION_APPID, from_entity as foundation
    from .roof_elevations import recognize
    from .railings import APPID as RAIL_APPID, PREFIX, railing_data
    from .slab_openings import arc_points
    from .intelligent_stairs import APPID as STAIR_APPID, read_stairs, panels, quad
    from .stair_plan import APPID as PLAN_STAIR_APPID
    from .ramprun import APPID as RAMP_APPID, read_ramps
    from .spiral_stairs import APPID as SPIRAL_APPID, PLAN_APPID as PLAN_SPIRAL_APPID, read_spirals
    if scope_status(document,scope)!='Disponible':raise ValueError('El origen no está disponible o ha cambiado.')
    if scope.reference:
        ins=document.doc.entitydb[scope.reference.handle]
        source=xrefs.referenced_for_insert(document,ins)
        if source is None:raise ValueError('No se puede leer el DXF de referencia.')
        host_matrix=ins.matrix44()
        def transform(p):
            v=host_matrix.transform((*p[:2],0.))
            return v.x,v.y
    else:
        source=document
        def transform(p):return tuple(p[:2])
    def obj(key,label,rings):
        try:return SpatialObject(key,label,tuple(tuple(transform(p) for p in ring) for ring in rings))
        except (ValueError,TypeError,ArithmeticError):return SpatialObject(key,label,())
    scene=read_scene(source.doc)
    walls={w.wall_id:w for w in scene.walls}
    for w in scene.walls:
        layer=source.doc.layers.get(w.layer) if w.layer in source.doc.layers else None
        if layer is not None and (layer.is_off() or layer.is_frozen()):continue
        yield obj('wall:'+w.wall_id,'Muro '+w.wall_id,(w.quad() if isinstance(w,AxisWall) else w.polygon(),))
    visible_wall_ids=set()
    for w in scene.walls:
        layer=source.doc.layers.get(w.layer) if w.layer in source.doc.layers else None
        if layer is None or not (layer.is_off() or layer.is_frozen()):visible_wall_ids.add(w.wall_id)
    for op in scene.openings.values():
        w=walls.get(op.wall_id)
        if not isinstance(w,AxisWall) or w.wall_id not in visible_wall_ids:continue
        n=math.dist(w.start,w.end); dx=(w.end[0]-w.start[0])/n;dy=(w.end[1]-w.start[1])/n
        mid=(w.start[0]+dx*n*op.station,w.start[1]+dy*n*op.station)
        a=(mid[0]-dx*op.width/2,mid[1]-dy*op.width/2);b=(mid[0]+dx*op.width/2,mid[1]+dy*op.width/2)
        yield obj('opening:'+op.opening_id,('Puerta ' if op.kind=='door' else 'Ventana ')+op.opening_id,(quad(a,b,w.thickness),))
    model=source.doc.modelspace()
    from .pillar_xrefs import floor_pillars
    for pillar in (floor_pillars(source) if scope.reference else read_pillars(model)):
        if pillar.circular:
            # Circumscribed polygon avoids accepting a real circular pillar
            # whose tiny arc projects beyond a zone boundary.
            r=pillar.radius/math.cos(math.pi/96)
            ring=tuple((pillar.center[0]+r*math.cos(2*math.pi*i/96),pillar.center[1]+r*math.sin(2*math.pi*i/96)) for i in range(96))
        else:ring=pillar.points
        yield obj(pillar.key,'Pilar '+pillar.key.split(':')[-1],(ring,))
    for e in model:
        if not _visible(source.doc,e):continue
        h=str(e.dxf.handle)
        if e.has_xdata(SLAB_APPID) or e.has_xdata(FOUNDATION_APPID):
            is_slab=e.has_xdata(SLAB_APPID);kind='Forjado' if is_slab else 'Cimentación';key=('slab:' if is_slab else 'foundation:')+h
            try:rings=(slab_from_entity(source,e).footprint if is_slab else foundation(source,e).points,)
            except (ValueError,TypeError,ArithmeticError,KeyError):rings=()
            yield obj(key,kind+' '+h,rings)
        if e.dxftype()!='INSERT' or xrefs.is_xref_insert(e):continue
        block=source.doc.blocks.get(e.dxf.name)
        if block is None:continue
        if e.has_xdata(RAIL_APPID) or e.dxf.name.startswith(PREFIX):
            try:
                r=railing_data(e,block,unit_factor(source)); path=[]
                for a,b,bulge in zip(r.points,r.points[1:],r.bulges or (0.,)*(len(r.points)-1)):
                    path.extend(arc_points(a,b,bulge)[:-1])
                path.append(r.points[-1]);matrix=e.matrix44()
                # A non-uniform insertion is handled by transforming each
                # local strip, rather than estimating a scalar thickness.
                rings=tuple(tuple(tuple(matrix.transform((*p,0.)))[:2] for p in quad(a,b,r.width_m/unit_factor(source))) for a,b in zip(path,path[1:]))
            except (ValueError,AttributeError,TypeError,ArithmeticError,KeyError):rings=()
            yield obj('railing:'+h,'Barandilla / peto '+h,rings)
        from .ceilings import APPID as CEILING_APPID, PREFIX as CEILING_PREFIX, read_ceilings
        if e.has_xdata(CEILING_APPID) or e.dxf.name.startswith(CEILING_PREFIX):
            try:
                rings=tuple(ceiling.points for _e,ceiling in read_ceilings(model,entity=e))
            except (ValueError,AttributeError,TypeError,ArithmeticError,KeyError):rings=()
            yield obj('ceiling:'+h,'Falso techo '+h,rings)
        record = block.block_record
        if record.has_xdata(STAIR_APPID) or record.has_xdata(PLAN_STAIR_APPID):
            try:
                stairs = tuple(read_stairs(source, e, include_plan=True))
                if stairs:
                    rings = tuple(poly for stair in stairs for poly, _, _ in panels(stair, 0., 1.))
                else:
                    rings = None
            except (ValueError,TypeError,ArithmeticError,KeyError,IndexError):rings=()
            if rings is not None:
                yield obj('stair:'+h,'Escalera '+h,rings)
        if record.has_xdata(SPIRAL_APPID) or record.has_xdata(PLAN_SPIRAL_APPID):
            for spiral in read_spirals(source, e, include_plan=True):
                rings = tuple(ring for _, ring in spiral.tread_rings(facets=True))
                yield obj('spiral:'+h, 'Escalera de caracol '+h, (*rings, spiral.post()))
        if block.block_record.has_xdata(RAMP_APPID):
            try:rings=tuple(piece.corners for r in read_ramps(source,e) for piece in getattr(r,'pieces',(r,)))
            except (ValueError,TypeError,ArithmeticError,KeyError,IndexError):rings=()
            yield obj('ramp:'+h,'Rampa '+h,rings)
    for i,roof in enumerate(recognize(model,identify=True)):
        # Legacy roof without identified source edges has no stable handle.
        # Such a roof can be classified but not given a durable exception.
        key='roof:'+min(str(e.dxf.handle) for e in roof.outline) if roof.outline else 'legacy-roof:'+str(i+1)
        ring=getattr(roof.geometry,'eaves',roof.geometry.points)
        yield obj(key,'Cubierta '+key.split(':')[-1],(ring,))
