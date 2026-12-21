# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only overhead plan projections, in common metric coordinates.

The original physical edges are clipped, not the boundary of a polygon
subtraction (which would add a fictitious edge along the lower facade).
No new geometry dependency, no edits to remote files or authoritative objects.
"""
from .textos import _t
from dataclasses import dataclass
import hashlib
import math
from collections import defaultdict
from ezdxf.entities import LWPolyline
from ezdxf.math import Matrix44
from core.commands import Command
from .actions import _check_modelspace
from .roomdetect import _visible
from .roofs import _edges, _contains, _at, _sub, roof_polyline_points
from .roof_openings import cuts
from .slabs import APPID as SLAB, slab_from_entity, polygon
from .slab_openings import APPID as HOLE, arc_points, local_opening
from .roof_elevations import APPID as ROOF, LAYER as ROOF_LAYER, recognize
from .roof_plan import SOURCE, FRAGMENT, line_role
from .selected_roof_holes import support_holes
from .level_zones import Resolver, SpatialObject

RULE_APPID='INGECAD_ARCH_OVERHEAD_RULE'
RULE_MARK='overhead-rule-v1'
BOUNDARY_APPID='INGECAD_ARCH_PROJECTION_BOUNDARY'
BOUNDARY_LAYER='ARQ-REF-ENVOLVENTE'
BOUNDARY_MARK='projection-boundary-v1'
DASH='ARQ-PROY-SUPERIOR-DISCONTINUA'
MODES=('flights','all','selected','off')
EPS=.000001  # metres, for intersections and assembling paths
COVER_TOL=.001  # metres, avoid false tiny flights at coincident envelopes


@dataclass(frozen=True)
class Rule:
    mode:str='flights'
    holes:bool=True
    destination:str=''
    sides:tuple=()
    signature:str=''

    def __post_init__(self):
        if self.mode not in MODES or type(self.holes) is not bool:
            raise ValueError('Modo de proyección superior no válido.')
        if not isinstance(self.destination,str) or len(self.destination)>80 or len(self.destination.encode('utf-8'))>240 or any(ord(c)<32 for c in self.destination):
            raise ValueError('Destino de proyección no válido.')
        if not isinstance(self.sides,tuple) or len(set(self.sides))!=len(self.sides) or any(type(i) is not int or not 0<=i<512 for i in self.sides):
            raise ValueError('Selección de bordes no válida.')
        if self.mode=='selected':
            if not self.sides or len(self.signature)!=64 or any(c not in '0123456789abcdef' for c in self.signature):
                raise ValueError('Selecciona al menos un borde válido.')
        elif self.sides or self.signature:raise ValueError('Selección de bordes incompatible.')


def rule_tags(rule):
    return [(1000,RULE_MARK),(1000,rule.mode),(1070,int(rule.holes)),(1000,'d:'+rule.destination),
            (1000,'s:'+rule.signature),*((1070,i) for i in rule.sides)]


def read_rule(entities):
    rules=[]
    for e in entities:
        if not e.has_xdata(RULE_APPID):rules.append(Rule());continue
        t=e.get_xdata(RULE_APPID)
        if len(t)<5 or tuple(v.code for v in t[:5])!=(1000,1000,1070,1000,1000) or t[0].value!=RULE_MARK or t[2].value not in (0,1) or not t[3].value.startswith('d:') or not t[4].value.startswith('s:') or any(v.code!=1070 for v in t[5:]):
            raise ValueError('Datos de configuración de proyección superior no válidos.')
        rules.append(Rule(t[1].value,bool(t[2].value),t[3].value[2:],
                          tuple(v.value for v in t[5:]),t[4].value[2:]))
    if not rules or any(r!=rules[0] for r in rules):raise ValueError('Configuración de proyección incompleta en cubierta.')
    return rules[0]


def side_signature(sides):
    return hashlib.sha256(repr(tuple(tuple(tuple(round(v,9) for v in p) for p in side) for side in sides)).encode('ascii')).hexdigest()


@dataclass(frozen=True)
class Element:
    key:str
    label:str
    ring:tuple
    sides:tuple
    owners:tuple
    rule:Rule
    holes:tuple=()
    level_mode:str='floor'
    level_offset:float=0.

    @property
    def kind(self):return self.key.split(':',1)[0]

    @property
    def signature(self):return side_signature(self.sides)


def _polyline_sides(document,entity):
    vertices=roof_polyline_points(document,entity,with_bulges=True)
    return tuple(tuple(arc_points(a,b,bulge)) for (a,bulge),(b,_) in zip(vertices,vertices[1:]+vertices[:1]))


def _roof_marker(e):
    if not e.has_xdata(ROOF):return ''
    tags=e.get_xdata(ROOF)
    return tags[0].value if tags and tags[0].code==1000 else ''


def elements(document,*,include_hidden=False):
    """Only intelligent slabs and identifiable roof perimeters, not generic CAD.
    A damaged tagged roof may not be silently interpreted as deleted.
    """
    drawing=document.doc;model=drawing.modelspace()
    for e in model:
        if not e.has_xdata(SLAB):continue
        slab=slab_from_entity(document,e)
        owners=(e,);rule=read_rule(owners)
        if not include_hidden and rule.mode!='off' and not _visible(drawing,e):
            raise ValueError(_t('Forjado ')+e.dxf.handle+_t(' oculto; revisa la capa antes de proyectar.'))
        yield Element('slab:'+e.dxf.handle,slab.name+' ['+e.dxf.handle+']',slab.footprint,_polyline_sides(document,e),owners,rule)
    tagged={e.dxf.handle:e for e in model if e.dxftype()=='LINE' and _roof_marker(e) in ('SLOPED','FLAT','SELECTED_V1') and line_role(e)[:1]!=(FRAGMENT,)}
    if not tagged:return
    found=set()
    for roof in recognize(model,respect_layer=False,identify=True):
        if not roof.outline:continue
        owners=roof.outline;found.update(e.dxf.handle for e in owners)
        rule=read_rule(owners)
        if not include_hidden and rule.mode!='off':
            layer=drawing.layers.get(ROOF_LAYER) if ROOF_LAYER in drawing.layers else None
            if (layer is not None and (layer.is_off() or layer.is_frozen())) or any(not _visible(drawing,e) and line_role(e)!=(SOURCE,) for e in owners):
                raise ValueError('Cubierta oculta; revisa la capa antes de proyectar.')
        # selected roofs have native eaves, including asymmetric overhangs.
        ring=tuple(getattr(roof.geometry,'eaves',roof.geometry.points))
        holes=tuple(dict.fromkeys((*roof.geometry.holes,*support_holes(roof))))
        key='roof:'+min(str(e.dxf.handle) for e in owners)
        yield Element(key,'Cubierta '+key.split(':')[1],ring,tuple(_edges(ring)),owners,rule,holes,roof.level_mode,roof.level_offset_m)
    if set(tagged)-found:
        raise ValueError(_t('Cubierta inteligente incompleta o no reconocida: ')+', '.join(sorted(set(tagged)-found)[:6])+'.')


def _mask_ring(document,e):
    ts=e.get_xdata(BOUNDARY_APPID)
    if len(ts)!=1 or ts[0].code!=1000 or ts[0].value!=BOUNDARY_MARK:
        raise ValueError('Datos de envolvente auxiliar no válidos.')
    # Its visibility is merely graphical: an explicit auxiliary contour is
    # still authoritative when the user hides its nonprinting layer.
    return polygon(tuple(p for side in _polyline_sides(document,e) for p in side[:-1]))


def masks(document):
    for e in document.doc.modelspace():
        if e.has_xdata(BOUNDARY_APPID):yield e,_mask_ring(document,e)


def target_signature(document):
    """Changes to the active geometry (including new masks), not projections."""
    from .independent_views import _local_fingerprint
    from ezdxf.lldxf.tagwriter import TagCollector
    digest=hashlib.sha256(_local_fingerprint(document).encode('ascii'))
    for e in document.doc.modelspace():
        if e.has_xdata(BOUNDARY_APPID):
            c=TagCollector(dxfversion=document.doc.dxfversion,optional=False);e.export_dxf(c)
            digest.update(repr((tuple((t.code,str(t.value)) for t in c.tags),_visible(document.doc,e))).encode('utf-8'))
    return digest.hexdigest()


class ChangeRule(Command):
    name='Configurar proyección superior';needs_regen=True
    def __init__(self,document,element,rule):
        _check_modelspace(document);self.space(document);self.drawing=document.doc
        if not isinstance(rule,Rule):raise ValueError('Regla no válida.')
        if rule.mode=='selected' and (rule.signature!=element.signature or max(rule.sides)>=len(element.sides)):
            raise ValueError('Los bordes seleccionados no coinciden con el elemento.')
        self.owners=element.owners;self.rule=rule;self.before=tuple(tuple(e.get_xdata(RULE_APPID)) if e.has_xdata(RULE_APPID) else None for e in self.owners);self.applied=False
    def _check(self,document):
        if document.doc is not self.drawing or any(not e.is_alive or e.doc is not self.drawing or e not in self._space for e in self.owners):raise ValueError('El elemento ya no está disponible.')
        for e in self.owners:
            if e.dxf.layer in self.drawing.layers and self.drawing.layers.get(e.dxf.layer).is_locked():raise ValueError(_t('Capa bloqueada: ')+e.dxf.layer)
    def _write(self,values):
        if any(t is not None for t in values) and RULE_APPID not in self.drawing.appids:self.drawing.appids.new(RULE_APPID)
        for e,t in zip(self.owners,values):
            if t is None:e.discard_xdata(RULE_APPID)
            else:e.set_xdata(RULE_APPID,t)
    def do(self,document):
        self._check(document)
        if self.applied:raise ValueError('Operación ya aplicada.')
        try:self._write((None if self.rule==Rule() else rule_tags(self.rule),)*len(self.owners))
        except Exception:self._write(self.before);raise
        self.applied=True;document.dirty=True
    def undo(self,document):
        self._check(document)
        if not self.applied:raise ValueError('Operación no aplicada.')
        self._write(self.before);self.applied=False;document.dirty=True


class ChangeBoundary(Command):
    """Copy explicit closed outlines to a nonprinting auxiliary layer."""
    name='Envolvente para proyecciones';needs_regen=True
    def __init__(self,document,source=(),*,clear=False):
        _check_modelspace(document);self.space(document);self.drawing=document.doc;self.applied=False
        self.old=[e for e in self._space if e.has_xdata(BOUNDARY_APPID)] if clear else []
        self.new=[]
        for e in source:
            if e.has_xdata(BOUNDARY_APPID):raise ValueError('Selecciona un contorno original, no una copia auxiliar.')
            ring=polygon(tuple(p for side in _polyline_sides(document,e) for p in side[:-1]))
            new=LWPolyline.new(dxfattribs={'layer':BOUNDARY_LAYER,'color':256,'linetype':'BYLAYER'})
            new.set_points(ring);new.closed=True;new.set_xdata(BOUNDARY_APPID,[(1000,BOUNDARY_MARK)]);self.new.append(new)
        self.entities=self.new
    @property
    def changed(self):return bool(self.old or self.new)
    def do(self,document):
        if document.doc is not self.drawing or self.applied:raise ValueError('Operación no válida.')
        if BOUNDARY_LAYER in self.drawing.layers and self.drawing.layers.get(BOUNDARY_LAYER).is_locked():raise ValueError('Capa de envolvente bloqueada.')
        self.created=False;added=[];removed=[]
        try:
            if self.new and BOUNDARY_APPID not in self.drawing.appids:self.drawing.appids.new(BOUNDARY_APPID)
            if self.new and BOUNDARY_LAYER not in self.drawing.layers:
                self.drawing.layers.new(BOUNDARY_LAYER,dxfattribs={'color':94,'plot':0});self.created=True
            for e in self.old:self._space.unlink_entity(e);removed.append(e)
            for e in self.new:self._space.add_entity(e);added.append(e)
        except Exception:
            for e in added:self._space.unlink_entity(e)
            for e in removed:self._space.add_entity(e)
            if self.created:self.drawing.layers.remove(BOUNDARY_LAYER)
            raise
        self.applied=True;self.removed_handles=[e.dxf.handle for e in self.old];document.dirty=True
    def undo(self,document):
        if document.doc is not self.drawing or not self.applied:raise ValueError('Operación no válida.')
        for e in self.new:self._space.unlink_entity(e)
        for e in self.old:self._space.add_entity(e)
        if self.created and self.drawing.header.get('$CLAYER','0')!=BOUNDARY_LAYER and not any(e.dxf.get('layer','0')==BOUNDARY_LAYER for b in self.drawing.blocks for e in b):self.drawing.layers.remove(BOUNDARY_LAYER)
        self.applied=False;self.removed_handles=[e.dxf.handle for e in self.new];document.dirty=True


def _contains_ring(outer,ring,eps):
    # All edge intervals, not just vertices (concave lower envelopes).
    for a,b in _edges(ring):
        ts=cuts(a,b,(outer,),eps)
        if any(not _contains(outer,_at(a,_sub(b,a),(l+r)/2),eps) for l,r in zip(ts,ts[1:])):return False
    return True


def _physical_wall_envelope(document):
    """Conservative wall-only fallback: closed centreline faces + wall solids.
    No convex hull or automatic bridging of open ends. Curves and ambiguous
    unbounded wings require an explicit lower outline or slab.
    """
    from .axis_scene_dxf import read_scene
    from .axis_walls import AxisWall,_corner_miter_polygons
    from .special_walls import is_shunt
    from core import hatch_trace as ht
    import numpy as np
    scene=read_scene(document.doc);walls=[]
    for w in scene.walls:
        if is_shunt(w) or w.height_m is not None:continue
        layer=document.doc.layers.get(w.layer) if w.layer in document.doc.layers else None
        if layer is not None and (layer.is_off() or layer.is_frozen()):raise ValueError('Muros ocultos: indica la envolvente inferior.')
        walls.append(w)
    if not walls or len(walls)>2000 or any(not isinstance(w,AxisWall) for w in walls):return ()
    origin=walls[0].start
    segments=np.array([(*_sub(w.start,origin),*_sub(w.end,origin)) for w in walls],dtype=float)
    tol=max(1e-9,scene.tolerance)
    graph=ht._Graph(ht._split_at_crossings(segments,tol),tol);seen=set();faces=[]
    for a,b in sorted(graph.edges):
        for edge in ((a,b),(b,a)):
            if edge in seen:continue
            walk=graph.walk_face(*edge)
            if not walk:continue
            seen.update(zip(walk,walk[1:]+walk[:1]))
            loop=ht._dedupe(graph.polygon(walk))
            if len(loop)<3 or ht.signed_area(loop)<=tol*tol:continue
            try:faces.append(polygon(tuple((p[0]+origin[0],p[1]+origin[1]) for p in loop)))
            except ValueError:return ()
    if not faces:return ()
    # Reject an open wing of walls outside the inferred closed rooms.
    for w in walls:
        ts=cuts(w.start,w.end,faces,tol)
        if any(not any(_contains(r,_at(w.start,_sub(w.end,w.start),(l+h)/2),tol) for r in faces) for l,h in zip(ts,ts[1:])):return ()
    try:return tuple(faces)+tuple(polygon(tuple(p)) for p in _corner_miter_polygons(walls,tol))
    except ValueError:return ()


class LevelAssignment:
    def __init__(self,master,scopes,file):
        self.file=file;self.scopes=scopes;self.resolver=None
        if len(scopes)>1:raise ValueError('Varias referencias del mismo archivo: revisa las zonas.')
        if scopes:
            self.resolver=Resolver(master,scopes[0]);self.matrix=Matrix44(scopes[0].placement)
            if self.resolver.issue or self.resolver.conflict:raise ValueError('Zonas no disponibles o solapadas.')
    def level(self,key,ring):
        if self.resolver:
            host=tuple(tuple(self.matrix.transform((*p,0.)))[:2] for p in ring)
            assignment=self.resolver.resolve(SpatialObject(key,key,(host,)))
            if assignment.status=='Excepción pendiente de revisión':raise ValueError(key+': '+assignment.status)
            if assignment.level_id in self.file.levels:return assignment.level_id
            if assignment.level_id is not None or len(self.file.levels)>1 or any(z.name in assignment.zones and z.level_id not in self.file.levels for z in self.resolver.zones):raise ValueError(key+_t(': nivel o zona ambiguos; revisa ARCHLEVELZONES.'))
        if len(self.file.levels)==1:return self.file.levels[0]
        raise ValueError(key+_t(': archivo con varios niveles sin zona inequívoca.'))


class Envelope:
    def __init__(self,document,master,scopes,file):
        self.document=document;self.master=master;self.scopes=scopes;self.file=file;self.cache=None
    def rings(self,level):
        if self.cache is None:
            assign=LevelAssignment(self.master,self.scopes,self.file);chosen=defaultdict(list)
            explicit=tuple(masks(self.document))
            for e,ring in explicit:chosen[assign.level('boundary:'+e.dxf.handle,ring)].append(ring)
            # Explicit boundaries override inferred ones for their level.
            inferred=defaultdict(list)
            for e in self.document.doc.modelspace():
                if len(self.file.levels)==1 and self.file.levels[0] in chosen:break
                if not e.has_xdata(SLAB):continue
                slab=slab_from_entity(self.document,e)
                lid=assign.level('slab:'+e.dxf.handle,slab.footprint)
                if lid in chosen:continue
                if not _visible(self.document.doc,e):raise ValueError('Forjado inferior oculto; indica la envolvente explícita.')
                inferred[lid].append(slab.footprint)
            if len(self.file.levels)==1:
                lid=self.file.levels[0]
                if lid not in chosen and lid not in inferred:inferred[lid].extend(_physical_wall_envelope(self.document))
            inferred.update(chosen)
            self.cache={k:tuple(tuple(self.file.alignment.to_project(p) for p in r) for r in rings) for k,rings in inferred.items()}
        return self.cache.get(level,())


def lower_candidates(project,origin):
    result={}
    for block in origin.blocks:
        eligible=[l for l in project.levels if block in l.blocks and origin.elevation_m-l.elevation_m>1e-7 and l.kind!='roof']
        if eligible:
            high=max(l.elevation_m for l in eligible)
            result.update((l.id,l) for l in eligible if abs(l.elevation_m-high)<1e-7)
    return tuple(result.values())


def destination_for(project,registry,origin,rule):
    if rule.destination:
        hit=[l for l in project.levels if l.id==rule.destination and l.kind!='roof' and l.elevation_m<origin.elevation_m-1e-7 and set(l.blocks)&set(origin.blocks)]
        if len(hit)!=1:raise ValueError('Destino explícito de proyección no compatible con el nivel de origen.')
    else:hit=lower_candidates(project,origin)
    if len(hit)>1:raise ValueError('Varios niveles inferiores posibles; indica el destino en ARCHPROJECTIONOPTIONS.')
    if not hit:return None
    if registry.for_level(hit[0].id) is None:raise ValueError('Nivel inferior sin archivo registrado.')
    return hit[0]


def relevant_source(project,source,target):
    # Also allow explicit compatible lower (not necessarily immediate) levels.
    origins=[l for l in project.levels if l.id in source.levels]
    return any(a.elevation_m>b.elevation_m+1e-7 and set(a.blocks)&set(b.blocks) for a in origins for b in project.levels if b.id in target.levels)


def _pieces(a,b,lower,upper=(),own=()):
    length=math.dist(a,b)
    if length<=EPS:return
    ts=cuts(a,b,(*lower,*upper),EPS);v=_sub(b,a)
    for l,r in zip(ts,ts[1:]):
        if (r-l)*length<=EPS:continue
        mid=_at(a,v,(l+r)/2)
        if any(_contains(ring,mid,COVER_TOL) for ring in lower):continue
        if upper:
            # In automatic flight mode, suppress internal seams at the same
            # level. A shared physical edge has upper material on both sides;
            # a coincident exterior edge still has an empty side.
            if any(_contains(ring,mid,EPS,strict=True) for ring in upper):continue
            delta=min(.0001,(r-l)*length/8.)
            if delta>EPS*2:
                n=(-v[1]/length,v[0]/length)
                if all(any(_contains(ring,_at(mid,n,t),EPS,strict=True) for ring in (own,*upper)) for t in (-delta,delta)):continue
        yield _at(a,v,l),_at(a,v,r)


def _join(segments):
    """Join adjacent physical edge fragments so linetype runs through bends."""
    out=[]
    for a,b in segments:
        if math.dist(a,b)<=EPS:continue
        if out and math.dist(out[-1][-1],a)<=EPS:out[-1].append(b)
        else:out.append([a,b])
    if len(out)>1 and math.dist(out[-1][-1],out[0][0])<=EPS:
        out[0]=out[-1]+out[0][1:];out.pop()
    return out


def _primitive_paths(paths,alignment):
    for points in paths:
        closed=len(points)>3 and math.dist(points[0],points[-1])<=EPS
        pts=tuple(alignment.from_project(p) for p in (points[:-1] if closed else points))
        if len(pts)==2:yield ('LINE',*pts[0],*pts[1])
        elif len(pts)>=3:yield ('POLY',closed,pts)


def outline_geometry(element,source,target,lower=(),*,upper=(),emitted=None):
    rule=element.rule
    if rule.mode=='off':return ()
    if rule.mode=='flights' and not lower:raise ValueError('No se puede determinar la envolvente inferior. Define un contorno con ARCHPROJECTIONBOUNDARY o elige Todo el perímetro.')
    if rule.mode=='selected' and (rule.signature!=element.signature or max(rule.sides)>=len(element.sides)):
        raise ValueError('Los bordes seleccionados han cambiado. Revisa ARCHPROJECTIONOPTIONS.')
    segments=[];own=tuple(source.alignment.to_project(p) for p in element.ring) if upper else ()
    for i,side in enumerate(element.sides):
        if rule.mode=='selected' and i not in rule.sides:continue
        p=tuple(source.alignment.to_project(q) for q in side)
        for a,b in zip(p,p[1:]):
            if rule.mode=='flights':
                for c,d in _pieces(a,b,lower,upper,own):
                    sig=tuple(sorted((tuple(round(v,6) for v in c),tuple(round(v,6) for v in d))))
                    if emitted is not None and sig in emitted:continue
                    if emitted is not None:emitted.add(sig)
                    segments.append((c,d))
            else:segments.append((a,b))
    return tuple(_primitive_paths(_join(segments),target.alignment))


def hole_geometry(rings,source,target):
    """Closed, dashed opening perimeter; no synthetic diagonals or cuts."""
    return tuple(_primitive_paths([list(map(source.alignment.to_project,(*ring,ring[0]))) for ring in rings],target.alignment))


def source_groups(child,master,project,registry,source,target,scopes,envelope):
    """Return overhead groups for one source. Fail atomically on ambiguity."""
    elems=tuple(e for e in elements(child) if e.rule.mode!='off')
    if not elems:return (),()
    levels={l.id:l for l in project.levels};assign=LevelAssignment(master,scopes,source)
    groups=[];notes=[];eligible=[]
    # Source ownership is required even if its visible outline is identical.
    for e in elems:
        if e.rule.mode=='off':continue
        lid=assign.level(e.key,e.ring);a=levels[lid]
        if e.kind=='roof' and (e.level_mode!='floor' or abs(e.level_offset)>1e-8):
            # A ceiling roof already lies over its own plan. Nonstandard
            # offsets have no inferred inter-file receiving level.
            if e.rule.destination:raise ValueError(e.key+_t(': cubierta con cota especial; no se admite destino explícito en esta fase.'))
            notes.append(f'{e.key}: cubierta en techo propio o con desfase; no se proyecta entre archivos.');continue
        dest=destination_for(project,registry,a,e.rule)
        if dest is None or dest.id not in target.levels:continue
        eligible.append((e,a,dest))
    # Adjacent slabs in the same source level/receiving level: their common
    # edge is not an exterior flight. All/selected remain literal per element.
    emitted=defaultdict(set)
    for e,a,dest in sorted(eligible,key=lambda row:row[0].key):
        lower=envelope.rings(dest.id) if e.rule.mode=='flights' else ()
        others=tuple(tuple(source.alignment.to_project(p) for p in other.ring)
                     for other,orig,below in eligible if other is not e and e.kind==other.kind=='slab'
                     and other.rule.mode=='flights' and orig.id==a.id and below.id==dest.id) if e.rule.mode=='flights' else ()
        geo=outline_geometry(e,source,target,lower,upper=others,
                             emitted=emitted[(e.kind,a.id,dest.id)] if e.kind=='slab' and e.rule.mode=='flights' else None)
        tag=(registry.id,target.id,source.id,e.key,a.id,dest.id)
        if geo:groups.append((tag,geo))
    # Independent slab openings are owned only by a containing slab (not any
    # unrelated opening elsewhere in the drawing). Roof-owned holes read from
    # the intelligent roof, including its independent support cutouts.
    holes=defaultdict(list)
    for e,a,dest in eligible:
        if e.rule.holes:
            holes[(e.key,a.id,dest.id)].extend(e.holes)
    eligible_slabs=[(e,a,d) for e,a,d in eligible if e.kind=='slab' and e.rule.holes]
    if eligible_slabs:
        for ent in child.doc.modelspace():
            if not ent.has_xdata(HOLE):continue
            if not _visible(child.doc,ent):raise ValueError('Hueco de forjado oculto; revisa la fuente.')
            ring=polygon(tuple(tuple(ent.matrix44().transform((*p,0.))) for p in local_opening(ent)))
            matched=[(e,a,d) for e,a,d in eligible_slabs if _contains_ring(e.ring,ring,EPS/max(source.alignment.metres_per_unit,1e-12))]
            # Same opening inside overlapping slabs of the same destination
            # is projected once, not duplicated. Different destinations need review.
            if len({(a.id,d.id) for e,a,d in matched})>1:raise ValueError(_t('Hueco ')+ent.dxf.handle+_t(' asociado a niveles distintos.'))
            if matched:
                e,a,d=sorted(matched,key=lambda x:x[0].key)[0];holes[(e.key,a.id,d.id)].append(ring)
    seen=set()
    for (key,a,d),rings in holes.items():
        # Suppress coincident hole rings in this source/target pair, irrespective
        # of winding and start vertex (e.g. legacy roof + independent opening).
        unique=[]
        for ring in rings:
            sig=(a,d,tuple(sorted(tuple(sorted((tuple(round(v,6) for v in source.alignment.to_project(p)),tuple(round(v,6) for v in source.alignment.to_project(q))))) for p,q in _edges(ring))))
            if sig not in seen:seen.add(sig);unique.append(ring)
        geo=hole_geometry(unique,source,target)
        if geo:groups.append(((registry.id,target.id,source.id,'hole:'+key,a,d),geo))
    return tuple(groups),tuple(notes)
