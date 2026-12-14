# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in architectural connections in the independent view model.

Source DXFs are never edited. Geometry that cannot be proved to belong to
one level is rejected rather than guessed. This is not structural design.
"""
from dataclasses import dataclass, asdict, replace
import json, math
from core.commands import Command
from .annotations import unit_factor, _remove_created_entry
from .actions import _check_modelspace
from .level_zones import (Scope, _scope, object_signature, level_for, area,
                          intersection_area, _area_tol, SpatialObject)
from .project_levels import read_project
from .axis_walls import AxisWall
from .roof_openings import cuts
from .roofs import _contains, _edges

RECORD='INGECAD_ARCH_LEVEL_CONNECTIONS_V1'
EPS=1e-7

@dataclass(frozen=True)
class Connection:
    scope: Scope
    key: str
    origin: str
    destination: str
    signature: str
    def __post_init__(self):
        if (not isinstance(self.scope,Scope) or not isinstance(self.key,str)
                or not self.key.startswith(('stair:','ramp:'))
                or any(not isinstance(v,str) or not v for v in (self.origin,self.destination,self.signature))
                or self.origin==self.destination):
            raise ValueError('Conexión de niveles no válida.')

@dataclass(frozen=True)
class Settings:
    enabled: bool=False
    split_walls: bool=True
    adjust_common: bool=True
    closure_m: float=0.
    links: tuple=()
    def __post_init__(self):
        if any(type(v) is not bool for v in (self.enabled,self.split_walls,self.adjust_common)):
            raise ValueError('Opciones de encuentros no válidas.')
        if type(self.closure_m) not in (int,float) or not math.isfinite(self.closure_m) or not (self.closure_m==0 or .05<=self.closure_m<=.5):
            raise ValueError('Cierre: 0 (desactivado) o espesor entre 0,05 y 0,50 m.')
        links=tuple(self.links)
        if not all(isinstance(v,Connection) for v in links) or len({(v.scope.key,v.key) for v in links})!=len(links):
            raise ValueError('Conexiones repetidas o no válidas.')
        object.__setattr__(self,'links',links)


def record_tags(document):
    rec=document.doc.rootdict.get(RECORD)
    if rec is None:return None
    if rec.dxftype()!='XRECORD':raise ValueError('Registro de encuentros no válido.')
    return tuple(rec.tags)


def read_settings(document):
    tags=record_tags(document)
    if tags is None:return Settings()
    try:
        if any(t.code!=1 for t in tags):raise ValueError('Etiquetas no válidas.')
        data=json.loads(''.join(t.value for t in tags))
        if data.pop('schema')!=1:raise ValueError('Versión no compatible.')
        links=tuple(Connection(scope=_scope(v['scope']),key=v['key'],origin=v['origin'],destination=v['destination'],signature=v['signature']) for v in data.pop('links'))
        return Settings(**data,links=links)
    except (ValueError,TypeError,KeyError,AttributeError) as exc:raise ValueError('Registro de encuentros: '+str(exc)) from exc


class ChangeConnections(Command):
    name='Configurar encuentros entre niveles'
    def __init__(self,document,settings):
        _check_modelspace(document);self.drawing=document.doc;self.before=record_tags(document)
        read_settings(document)
        project=read_project(document)
        if not project or not project.levels:raise ValueError('Define primero los niveles del proyecto.')
        if not isinstance(settings,Settings):raise ValueError('Configuración no válida.')
        if any(level_for(project,x.origin) is None or level_for(project,x.destination) is None for x in settings.links):
            raise ValueError('Hay una conexión a un nivel inexistente.')
        self.raw=json.dumps(dict(schema=1,**asdict(settings)),ensure_ascii=True,allow_nan=False,separators=(',',':'))
        self.after=None
    def do(self,document):
        if document.doc is not self.drawing or record_tags(document)!=self.before:raise ValueError('Ha cambiado el registro de encuentros.')
        root=self.drawing.rootdict;rec=root.get(RECORD)
        if rec is None:rec=root.add_xrecord(RECORD)
        rec.reset([(1,self.raw[i:i+240]) for i in range(0,len(self.raw),240)])
        self.after=record_tags(document);document.mark_dirty_no_revision()
    def undo(self,document):
        if document.doc is not self.drawing or record_tags(document)!=self.after:raise ValueError('Ha cambiado el registro de encuentros.')
        if self.before is None:_remove_created_entry(self.drawing,self.drawing.rootdict,RECORD)
        else:self.drawing.rootdict[RECORD].reset(self.before)
        document.mark_dirty_no_revision()


def protect_levels(document,project):
    if any(level_for(project,x.origin) is None or level_for(project,x.destination) is None for x in read_settings(document).links):
        raise ValueError('El nivel pertenece a una conexión de escalera/rampa. Elimina primero la conexión.')


def lerp(a,b,t):return tuple(x+(y-x)*t for x,y in zip(a,b))


def full_cover(ring,regions,factor):
    """One unique covering value; never accept partial area or two owners."""
    size=area(ring);hits={};covered=[]
    for value,poly in regions:
        amount=intersection_area(ring,poly)
        if amount>_area_tol(size,area(poly),factor):
            # Regions of the same height may overlap (unlike validated
            # level zones). Reject rather than double count their area.
            if any(intersection_area(poly,other)>_area_tol(area(poly),area(other),factor) for other in covered):return None
            covered.append(poly);hits[value]=hits.get(value,0.)+amount
    if len(hits)!=1:return None
    value,total=next(iter(hits.items()))
    return value if abs(total-size)<=max(1e-10/factor**2,size*1e-8) else None


def wall_parts(wall,regions,factor,openings,*,transform=lambda p:p,namespace='zone',fallback=None):
    """Virtual straight cuts, including exact oblique end planes.

    Each complete wall quad must belong to one region. Longitudinal cuts,
    ambiguous vertices, short inverted caps and crossed openings are refused.
    Returns (owner, wall, openings) rows or raises without mutating input.
    """
    from .roofs import _point_segment_distance
    if not isinstance(wall,AxisWall):raise ValueError('Muro curvo: necesita resolución manual.')
    a,b=transform(wall.start),transform(wall.end)
    ts=cuts(a,b,tuple(poly for _,poly in regions),EPS/factor)
    length=math.dist(wall.start,wall.end)
    ux,uy=(wall.end[0]-wall.start[0])/length,(wall.end[1]-wall.start[1])/length
    ax,ay=(b[0]-a[0])/length,(b[1]-a[1])/length
    def cross(a,b):return a[0]*b[1]-a[1]*b[0]
    def skew(t):
        if t==0:return wall.start_skew
        if t==1:return wall.end_skew
        mid=lerp(wall.start,wall.end,t);center=transform(mid)
        q=transform((mid[0]+uy*wall.thickness/2,mid[1]-ux*wall.thickness/2))
        values=[]
        for _,ring in regions:
            for c,d in _edges(ring):
                if _point_segment_distance(center,c,d)>2*EPS/factor:continue
                edge=(d[0]-c[0],d[1]-c[1]);den=cross(edge,(ax,ay))
                if abs(den)<=1e-10*math.hypot(*edge)*math.hypot(ax,ay):
                    raise ValueError('Límite longitudinal o ambiguo: revisa el espesor del muro.')
                values.append(-cross(edge,(q[0]-c[0],q[1]-c[1]))/den)
        if not values or max(values)-min(values)>max(1e-9,wall.thickness*1e-7):
            raise ValueError('Vértice de zona ambiguo: revisa el espesor del muro.')
        return math.fsum(values)/len(values)
    skews={t:skew(t) for t in ts}
    def piece(lo,hi,ident=wall.wall_id):
        return replace(wall,wall_id=ident,start=lerp(wall.start,wall.end,lo),end=lerp(wall.start,wall.end,hi),start_skew=skews[lo],end_skew=skews[hi])
    spans=[]
    for lo,hi in zip(ts,ts[1:]):
        if hi-lo<1e-10:continue
        part=piece(lo,hi)
        ring=tuple(map(transform,part.quad()))
        owner=full_cover(ring,regions,factor)
        if owner is None and fallback is not None and all(
                intersection_area(ring,poly)<=_area_tol(area(ring),area(poly),factor) for _,poly in regions):
            owner=fallback
        if owner is None:raise ValueError('El espesor del muro no queda íntegramente dentro de una zona; revisa el límite longitudinal o sin cobertura.')
        if spans and spans[-1][0]==owner:spans[-1]=(owner,spans[-1][1],hi)
        else:spans.append((owner,lo,hi))
    if not spans:raise ValueError('Muro sin tramos válidos.')
    result=[]
    for i,(owner,lo,hi) in enumerate(spans):
        ident=wall.wall_id if len(spans)==1 else f'{wall.wall_id}@93-{namespace}-{i+1}'
        part=piece(lo,hi,ident)
        ops=[]
        for op in openings:
            half=op.width/(2*length)
            if lo-1e-10<=op.station<=hi+1e-10:
                left=lo+(abs(skews[lo])/length if lo>0 else 0.)
                right=hi-(abs(skews[hi])/length if hi<1 else 0.)
                if op.station-half<left-1e-10 or op.station+half>right+1e-10:
                    raise ValueError(f'El encuentro atraviesa la carpintería {op.opening_id}.')
                ops.append(replace(op,wall_id=ident,station=(op.station-lo)/(hi-lo)))
        result.append((owner,part,tuple(ops)))
    if sum(len(ops) for _,_,ops in result)!=len(openings):raise ValueError('No se puede conservar la asociación de todas las carpinterías.')
    return tuple(result)


def endpoints(value):
    from .intelligent_stairs import Stair
    if isinstance(value,Stair):return value.point(value.flights[0][0]),value.point(value.flights[-1][1])
    pieces=getattr(value,'pieces',(value,))
    first,last=pieces[0].corners,pieces[-1].corners
    return lerp(first[0],first[3],.5),lerp(last[1],last[2],.5)


def resized(value,rise,factor):
    """Update view geometry, not source plan dimensions or tread count."""
    from .intelligent_stairs import Stair
    from .ramprun import SectionRampRoute
    from .rampcurved import CurvedRampRoute
    if not math.isfinite(rise) or abs(rise)<EPS or abs(rise)>30:raise ValueError('El desnivel entre niveles debe ser distinto de cero y no superar 30 m.')
    if isinstance(value,Stair):
        if rise<0:raise ValueError('La escalera asciende desde el primer tramo: invierte origen/destino o el dibujo.')
        return replace(value,rise_m=rise)
    if not isinstance(value,SectionRampRoute):
        return replace(value,rise_m=rise,linked=False,grade_percent=None)
    if isinstance(value,CurvedRampRoute):
        indices=value.straight_indices
        fixed=math.fsum(p.rise_m for i,p in enumerate(value.pieces) if i not in indices)
    else:
        indices=tuple(range(0,len(value.pieces),2));fixed=0.
    lengths={i:math.dist(*endpoints(value.pieces[i]))*factor for i in indices}
    total=sum(lengths.values())
    if total<=EPS:raise ValueError('La rampa no tiene longitud inclinada válida.')
    remaining=rise-fixed
    if remaining*rise<-EPS or any(p.rise_m*rise<-EPS for i,p in enumerate(value.pieces) if i not in indices):
        raise ValueError('El desnivel es incompatible con la pendiente fija de los tramos curvos.')
    pieces=tuple(replace(p,rise_m=remaining*lengths[i]/total,linked=False,grade_percent=None) if i in indices else replace(p,linked=False) for i,p in enumerate(value.pieces))
    if isinstance(value,CurvedRampRoute):return replace(value,pieces=pieces,nominal_rise_m=rise)
    return replace(value,pieces=pieces)


def connection_for(value,key,obj,resolver,settings,transform,factor):
    """Explicit persistent link takes priority, else unique spatial endpoints."""
    link=next((x for x in settings.links if (x.scope.key,x.key)==(resolver.scope.key,key)),None)
    first,last=map(transform,endpoints(value))
    a,b=resolver.point(first),resolver.point(last)
    if link:
        if link.scope!=resolver.scope or link.signature!=object_signature(obj):raise ValueError('Conexión pendiente de revisión (geometría u origen modificado).')
        origin,destination=link.origin,link.destination
        if a.level_id is not None and a.level_id!=origin:raise ValueError('El inicio no coincide con el nivel de origen de la conexión.')
        manual=resolver.overrides.get(key)
        if manual and (manual.level_id!=origin or resolver.resolve(obj).status!='Manual'):
            raise ValueError('La excepción individual no coincide con el nivel de origen o necesita revisión.')
        available={z.level_id for z in resolver.zones}|{l.id for l in resolver.project.levels if resolver.scope.reference and l.reference==resolver.scope.reference}
        if origin not in available and not manual:raise ValueError('El nivel de origen no pertenece a este dibujo.')
    else:
        if key in resolver.overrides or (key.startswith('ramp:') and not value.linked):return None
        if a.level_id is None or b.level_id is None or a.level_id==b.level_id:return None
        origin,destination=a.level_id,b.level_id
        # No guessing of a destination in another reference or unzoned level.
    lower,upper=level_for(resolver.project,origin),level_for(resolver.project,destination)
    if lower is None or upper is None:raise ValueError('Falta un nivel de la conexión.')
    if lower.kind=='roof':raise ValueError('El origen de la conexión no puede ser una cubierta terminal.')
    rise=upper.elevation_m-lower.elevation_m
    adjusted=resized(value,rise,factor)
    from .intelligent_stairs import Stair,riser_count
    if isinstance(adjusted,Stair):
        note=f'{riser_count(adjusted)} contrahuellas de {100*rise/riser_count(adjusted):.2f} cm'
    else:
        grades=[100*p.rise_m/(math.dist(*endpoints(p))*factor) for p in getattr(adjusted,'pieces',(adjusted,)) if abs(p.rise_m)>EPS]
        if not grades:note='sin tramo inclinado'
        elif max(grades)-min(grades)<.01:note=f'pendiente {grades[0]:+.2f} %'
        else:note=f'pendientes {min(grades):+.2f} a {max(grades):+.2f} %'
    return origin,adjusted,f'{obj.label}: {lower.name} → {upper.name}; desnivel {rise:+.3f} m; {note}. Comprueba huecos y desembarcos.'


def shared_edge(a,b,c,d,eps):
    length=math.dist(a,b)
    if length<=eps:return None
    u=((b[0]-a[0])/length,(b[1]-a[1])/length)
    def xy(p):return ((p[0]-a[0])*u[0]+(p[1]-a[1])*u[1],(p[0]-a[0])*u[1]-(p[1]-a[1])*u[0])
    x,y=xy(c);X,Y=xy(d)
    if max(abs(y),abs(Y))>eps:return None
    lo=max(0.,min(x,X));hi=min(length,max(x,X))
    if hi-lo<=eps:return None
    return lerp(a,b,lo/length),lerp(a,b,hi/length)


def plain_slab(slab):
    return slab.edge_steps==1 and not slab.edge_profiles and not any(slab.bulges) and slab.grade.kind=='flat'


def pillar_ring(p):
    if not p.circular:return p.points
    r=p.radius/math.cos(math.pi/96)
    return tuple((p.center[0]+r*math.cos(i*math.tau/96),p.center[1]+r*math.sin(i*math.tau/96)) for i in range(96))


def common_ceilings(sources,project,host_factor):
    """Resolve nominal shared-level walls/pillars only under explicit flat slabs.

    For ambiguous or partial support keep the previous nominal height with a
    warning. Source-level identity and original plan are not altered.
    """
    from .axis_scene import WallScene
    from .special_walls import is_shunt
    out=[];notes=[]
    for s in sources:
        if len(s.level.blocks)<2 or s.roof is not None or not(s.walls or s.pillars):out.append(s);continue
        ids={l.id for _,rows in project.upper_candidates(s.level) for l,_ in rows}
        regions=[];voids=[];factor=s.factor*host_factor
        for upper in sources:
            if upper.level.id not in ids:continue
            ratio=upper.factor/s.factor
            def scaled(ring):return tuple((x*ratio,y*ratio) for x,y in ring)
            voids.extend(scaled(h) for h in upper.holes)
            for slab in upper.slabs:
                height=upper.base_m-s.base_m-slab.total_depth_m
                if .1<=height<=50 and plain_slab(slab) and upper.roof is None and not upper.roofs:regions.append((height,scaled(slab.footprint)))
                else:voids.append(scaled(slab.footprint))
        def obstructed(ring):return any(intersection_area(ring,h)>1e-10/factor**2 for h in voids)
        walls=[];ops={};heights={};adjusted=[];unresolved=0;changed=0
        for w in s.walls:
            originals=tuple(o for o in s.scene.openings.values() if o.wall_id==w.wall_id)
            if w.height_m is not None or is_shunt(w):walls.append(w);ops.update((o.opening_id,o) for o in originals);continue
            try:
                if not isinstance(w,AxisWall) or obstructed(w.quad()) or not regions:raise ValueError('Apoyo no único.')
                parts=wall_parts(w,regions,factor,originals,namespace='ceiling')
                for height,part,openings in parts:
                    # Reject any inferred lintel clipping, not just plan splits.
                    from .opening_levels import resolved_levels
                    if any(sum(resolved_levels(o.sill_m,o.height_m,command=o.catalog_command,kind=o.kind))>height+EPS for o in openings):raise ValueError('Carpintería sobrepasaría el techo.')
                for height,part,openings in parts:
                    walls.append(replace(part,height_m=height));adjusted.append(part.wall_id);ops.update((o.opening_id,o) for o in openings)
                changed+=1
            except (ValueError,TypeError):
                walls.append(w);ops.update((o.opening_id,o) for o in originals);unresolved+=1
        for p in s.pillars:
            ring=pillar_ring(p);height=None if obstructed(ring) else full_cover(ring,regions,factor)
            if height is not None:heights[p.key]=height;changed+=1
            else:unresolved+=1
        scene=WallScene(walls,tolerance=s.scene.tolerance);scene.metres_per_unit=s.scene.metres_per_unit
        scene.openings=ops;ids_w={w.wall_id for w in walls};scene.connections={pair for pair in s.scene.connections if set(pair)<=ids_w}
        out.append(replace(s,walls=tuple(walls),scene=scene,pillar_heights=tuple(sorted(heights.items())),adjusted_walls=tuple(adjusted)))
        if changed:notes.append(f'{s.name}: {changed} elementos ajustados bajo forjados superiores explícitos.')
        if unresolved:notes.append(f'{s.name}: {unresolved} elementos conservan altura nominal; apoyo incompleto, curvo, con huecos o ambiguo.')
    return out,notes


def step_closures(sources,thickness,host_factor):
    """Opt-in non-structural vertical infill between adjacent plain slabs.

    Same source only, shared straight edge, <=1.5 m difference, no voids.
    Return closure footprints in source units with metric Z limits.
    """
    rows={};notes=[]
    if not thickness:return rows,notes
    from .intelligent_stairs import quad,panels
    from .planar_geometry import subtract
    def protections(scope):
        for s in sources:
            if s.scope.key!=scope.key:continue
            for stair in s.stairs:
                for ring,_,_ in panels(stair,0.,stair.rise_m or 1.):yield ring
            for ramp in s.ramps:
                for p in getattr(ramp,'pieces',(ramp,)):yield p.corners
            for w in s.walls:
                if not isinstance(w,AxisWall):continue
                length=math.dist(w.start,w.end)
                for o in s.scene.openings.values():
                    if o.wall_id==w.wall_id:
                        yield quad(lerp(w.start,w.end,o.station-o.width/(2*length)),lerp(w.start,w.end,o.station+o.width/(2*length)),w.thickness)
    for i,a in enumerate(sources):
        if a.roof or a.level.kind=='roof' or a.holes or a.scope is None:continue
        for b in sources[i+1:]:
            dz=b.base_m-a.base_m
            if a.scope.key!=b.scope.key or a.level.id==b.level.id or b.roof or b.level.kind=='roof' or b.holes or not EPS<dz<=1.5:continue
            f=a.factor*host_factor;eps=EPS/f
            if abs(a.factor-b.factor)>1e-10:continue
            for sa in a.slabs:
                if not plain_slab(sa):continue
                for sb in b.slabs:
                    if not plain_slab(sb) or dz<=sb.total_depth_m+EPS:continue
                    A,B=sa.footprint,sb.footprint
                    if intersection_area(A,B)>max(1e-10/f**2,min(area(A),area(B))*1e-8):continue
                    for p,q in _edges(A):
                        for r,t in _edges(B):
                            edge=shared_edge(p,q,r,t,eps)
                            if edge is None:continue
                            ring=quad(*edge,thickness/f)
                            # Entire infill is supported in plan by the union
                            # of both slabs. Do not protrude from their ends.
                            if abs(intersection_area(ring,A)+intersection_area(ring,B)-area(ring))>max(1e-10/f**2,area(ring)*1e-8):continue
                            # Avoid closing an explicitly drawn passage. A
                            # conservative longitudinal projection leaves the
                            # entire access strip free, not just its centre.
                            start,end=edge;length=math.dist(start,end)
                            ux,uy=(end[0]-start[0])/length,(end[1]-start[1])/length
                            blocked=[]
                            for obstacle in protections(a.scope):
                                if intersection_area(ring,obstacle)<=1e-10/f**2:continue
                                stations=[(x-start[0])*ux+(y-start[1])*uy for x,y in obstacle]
                                blocked.append((max(0.,min(stations)),min(length,max(stations))))
                            spans=subtract([(0.,length)],blocked)
                            for lo,hi in spans:
                                if hi-lo>eps:
                                    segment=quad(lerp(start,end,lo/length),lerp(start,end,hi/length),thickness/f)
                                    rows.setdefault(a.key,[]).append((segment,a.base_m,b.base_m-sb.total_depth_m))
                            if spans:notes.append(f'{a.name} / {b.name}: cierre de desnivel de {thickness:.2f} m (representación arquitectónica).')
                            if blocked:notes.append(f'{a.name} / {b.name}: cierre recortado para respetar los pasos de carpinterías, escaleras o rampas.')
    return rows,notes


def pillar_top(source,pillar,base,top):return base+dict(getattr(source,'pillar_heights',())).get(pillar.key,top-base)


def draw_connections(drawing,source,factor,base):
    """Use the same stair and ramp profiles as the section generator."""
    from .intelligent_stairs import draw_stairs
    from .stair_railings import draw_components, draw_prism
    from .section_ramps import section_runs,ramp_rails
    from .handrails import _mesh,ramp_paths
    def handrail(path,height):
        for A,B in _mesh(path,height):
            drawing.surface(A,outline=True);drawing.surface(B,outline=True)
            for a,b,c,d in zip(A,A[1:]+A[:1],B[1:]+B[:1],B):drawing.surface((a,b,c,d),outline=True)
    draw_stairs(drawing,source.stairs,factor,base)
    for ramp,z,_,_ in section_runs(source.ramps,(source,),(source.slab_depth_m,),0,base):
        ring=tuple((x*factor,y*factor) for x,y in ramp.corners)
        top=(z,z+ramp.rise_m,z+ramp.rise_m,z);bottom=tuple(v-ramp.thickness_m for v in top)
        draw_prism(drawing, ring, bottom, top, True, ramp.ends)
        if ramp.railing_side!='none':draw_components(drawing, ramp_rails(ramp,ring,z))
        if ramp.handrail_side!='none':handrail(ramp_paths(ramp,ring,z),ramp.railing_height_m)
