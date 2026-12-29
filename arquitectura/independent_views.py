# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent project levels: one read-only spatial model for all views.

Plan alignment follows the existing shared source-coordinate convention.
XREF INSERT transformations are used for classifying zones and drawing the
section trace, never to move a plan in the building. Explicit floor elevations
are metres relative to the project origin. No implicit cross-block storey order.
"""
from .textos import _t
from dataclasses import dataclass, replace, asdict
import hashlib
import json
import math
from pathlib import Path

from core import xrefs
from .annotations import unit_factor, text_height
from .automatic_elevations import Source, basis, ORIENTATIONS
from .axis_scene import WallScene
from .axis_scene_dxf import read_scene
from .level_zones import (Scope, Resolver, SpatialObject, read_zones, read_overrides,
                          scope_for, scope_status, objects_for_scope, level_for,
                          intersection_area, area)
from .project_levels import read_project, reference_status, payload
from .tools import _scale_from_header

EPS = 1e-7


@dataclass(frozen=True)
class PlacedSource(Source):
    level: object = None
    scope: object = None
    holes: tuple = ()
    pillar_heights: tuple = ()
    adjusted_walls: tuple = ()
    closures: tuple = ()
    connections_enabled: bool = False
    spiral_rise_m: float | None = None

    @property
    def base_m(self):
        return self.level.elevation_m

    @property
    def top_m(self):
        return self.base_m+self.height_m


@dataclass(frozen=True)
class Building:
    project: object
    sources: tuple
    scopes: tuple
    signature: list
    warnings: tuple = ()

    @property
    def extras(self):
        # Never re-read legacy stair projections once per slice of an XREF.
        return tuple((s.holes,None) for s in self.sources)


def _scopes(document,project):
    scopes={}
    for level in project.levels:
        if level.reference:
            if reference_status(document,level.reference)!='Disponible':
                raise ValueError(_t('{a0}: referencia no disponible.', a0=level.name))
            scope=scope_for(document,level.reference.handle)
            scopes[scope.key]=scope
    for item in (*read_zones(document),*read_overrides(document)):
        scope=item.scope
        if scope_status(document,scope)!='Disponible':
            raise ValueError(_t('{a0}: referencia o emplazamiento de zona modificado. Revisa ARCHLEVELZONES.', a0=scope.label))
        if scope.key in scopes and scopes[scope.key]!=scope:
            raise ValueError(_t('{a0}: origen incoherente.', a0=scope.label))
        scopes[scope.key]=scope
    if not scopes:
        raise ValueError('Asigna referencias o delimita zonas de nivel antes de generar vistas.')
    return tuple(sorted(scopes.values(),key=lambda s:s.key))


def _child(document,scope,*,fresh=False):
    if scope.reference is None:return document
    ins=document.doc.entitydb[scope.reference.handle]
    path=xrefs.resolve_path(document.path,scope.path)
    if path is None:raise ValueError(_t('{a0}: archivo no encontrado.', a0=scope.label))
    if fresh:xrefs.forget(Path(path))
    child=xrefs.referenced_for_insert(document,ins)
    if child is None:raise ValueError(_t('{a0}: no se puede leer el DXF.', a0=scope.label))
    return child


def _local_fingerprint(document):
    """Hash the actual source entities, not generated views or dirty flags.

    The native axis XRECORD, visible/hidden architectural source entities,
    their layer state and intelligent block metadata are authoritative. This
    remains stable when new linked view entities and layers are inserted.
    """
    from ezdxf.lldxf.tagwriter import TagCollector
    from .axis_scene_dxf import _RECORD
    from .roof_elevations import LAYER as ROOF_LAYER
    from .slabs import APPID as SLAB
    from .foundations import APPID as FOUNDATION
    from .slab_openings import APPID as HOLE
    from .railings import APPID as RAIL, PREFIX
    from .intelligent_stairs import APPID as STAIR
    from .stair_plan import APPID as PLAN_STAIR
    from .ramprun import APPID as RAMP
    from .spiral_stairs import APPID as SPIRAL, PLAN_APPID as PLAN_SPIRAL
    from .pillars import pillar_data
    doc=document.doc
    h=hashlib.sha256()
    def add(data):h.update(repr(data).encode('utf-8'));h.update(b'\n')
    def tags(entity):
        collector=TagCollector(dxfversion=doc.dxfversion,optional=False)
        entity.export_dxf(collector)
        return tuple((t.code,str(t.value)) for t in collector.tags)
    rec=doc.rootdict.get(_RECORD)
    if rec is not None:add(tuple((t.code,t.value) for t in rec.tags))
    scene=read_scene(doc)
    layers={w.layer for w in scene.walls}
    for e in doc.modelspace():
        block=None
        if e.dxftype()=='INSERT' and not xrefs.is_xref_insert(e):block=doc.blocks.get(e.dxf.name)
        smart_block=block is not None and any(block.block_record.has_xdata(a)
                                              for a in (STAIR,PLAN_STAIR,RAMP,SPIRAL,PLAN_SPIRAL))
        if (e.dxf.layer==ROOF_LAYER or any(e.has_xdata(a) for a in (SLAB,FOUNDATION,HOLE,RAIL))
                or (e.dxftype()=='INSERT' and str(e.dxf.name).startswith(PREFIX))
                or smart_block or (e.dxftype() in ('CIRCLE','LWPOLYLINE') and pillar_data(e) is not None)):
            layers.add(e.dxf.layer);add(tags(e))
            if block is not None and (smart_block or e.has_xdata(RAIL) or str(e.dxf.name).startswith(PREFIX)):
                add(tags(block.block_record))
    for layer in sorted(layers):
        row=doc.layers.get(layer) if layer in doc.layers else None
        add((layer,row.is_off(),row.is_frozen()) if row is not None else (layer,))
    return h.hexdigest()


def project_signature(document):
    project=read_project(document)
    if not project or not project.levels:raise ValueError('Define primero los niveles con ARCHBLOCKLEVELS.')
    if _scale_from_header(document) is None:raise ValueError('Define las unidades del DXF anfitrión.')
    scopes=_scopes(document,project)
    states=[]
    for scope in scopes:
        if scope.reference is None:states.append(('LOCAL',_local_fingerprint(document)))
        else:
            p=xrefs.resolve_path(document.path,scope.path)
            try:st=Path(p).stat()
            except (OSError,TypeError) as exc:raise ValueError(_t('{a0}: archivo no encontrado.', a0=scope.label)) from exc
            from .roomdetect import _visible
            if not _visible(document.doc,document.doc.entitydb[scope.reference.handle]):
                raise ValueError(_t('{a0}: referencia oculta.', a0=scope.label))
            from .pillar_xrefs import load_source,nested_signature
            state=(scope.key,str(p),st.st_size,st.st_mtime_ns,scope.placement)
            nested=nested_signature(load_source(p)[0])
            if nested:state=(*state,'nested-pillars-v1',nested)
            states.append(state)
    zone_rows=[{key:value for key,value in asdict(zone).items() if key!='offset_m' or value is not None}
               for zone in read_zones(document)]
    data=(payload(project),zone_rows,
          [asdict(o) for o in read_overrides(document)],states)
    from .level_connections import read_settings
    settings=read_settings(document)
    # Preserve the signature of previous projects until explicitly enabled.
    if settings.enabled:data=(*data,asdict(settings))
    raw=json.dumps(data,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False)
    return [unit_factor(document),hashlib.sha256(raw.encode('ascii')).hexdigest()]


def _components(child,*,nested=False):
    """Pair the exact same native objects used by the zone resolver with data."""
    from .roomdetect import _visible
    from .pillar_elevations import read_pillars
    from .slabs import APPID as SLAB, slab_from_entity
    from .foundations import APPID as FOUND, from_entity as foundation
    from .railings import read_railings
    from .intelligent_stairs import read_stairs, APPID as STAIR
    from .stair_plan import APPID as PLAN_STAIR
    from .ramprun import read_ramps, APPID as RAMP
    from .spiral_stairs import read_spirals, APPID as SPIRAL, PLAN_APPID as PLAN_SPIRAL
    from .roof_elevations import recognize
    scene=read_scene(child.doc)
    if scene.corner_openings:raise ValueError('Las carpinterías de esquina no se admiten en las vistas por niveles independientes.')
    model=child.doc.modelspace()
    for w in scene.walls:
        layer=child.doc.layers.get(w.layer) if w.layer in child.doc.layers else None
        if layer is not None and (layer.is_off() or layer.is_frozen()):continue
        yield 'wall:'+w.wall_id,'walls',w
    from .pillar_xrefs import floor_pillars
    for p in (floor_pillars(child) if nested else read_pillars(model)):yield p.key,'pillars',p
    for e in model:
        if not _visible(child.doc,e):continue
        handle=str(e.dxf.handle)
        if e.has_xdata(SLAB):yield 'slab:'+handle,'slabs',slab_from_entity(child,e)
        if e.has_xdata(FOUND):yield 'foundation:'+handle,'foundations',foundation(child,e)
        if e.dxftype()!='INSERT' or xrefs.is_xref_insert(e):continue
        for rail in read_railings(model,entity=e):yield 'railing:'+handle,'railings',rail
        from .ceilings import read_ceilings
        for _e,ceiling in read_ceilings(model,entity=e):yield 'ceiling:'+handle,'ceilings',ceiling
        block=child.doc.blocks.get(e.dxf.name)
        if block is None:continue
        record = block.block_record
        if record.has_xdata(STAIR) or record.has_xdata(PLAN_STAIR):
            for stair in read_stairs(child,e,include_plan=True):yield 'stair:'+handle,'stairs',stair
        if record.has_xdata(SPIRAL) or record.has_xdata(PLAN_SPIRAL):
            for spiral in read_spirals(child,e,include_plan=True):yield 'spiral:'+handle,'spirals',spiral
        if record.has_xdata(RAMP):
            for ramp in read_ramps(child,e):yield 'ramp:'+handle,'ramps',ramp
    for i,r in enumerate(recognize(model,identify=True)):
        key='roof:'+min(str(e.dxf.handle) for e in r.outline) if r.outline else 'legacy-roof:'+str(i+1)
        yield key,'roofs',r


def _read_slices(document,scope,project,*,fresh=False,settings=None,resolver=None,managed_parents=None):
    from .level_connections import Settings, wall_parts, connection_for, resized
    settings=settings or Settings()
    from .slab_openings import read_openings
    from .spiral_stairs import level_rise
    from .special_walls import is_shunt
    child=_child(document,scope,fresh=fresh)
    if _scale_from_header(child) is None:raise ValueError(_t('{a0}: define las unidades del DXF fuente.', a0=scope.label))
    resolver=resolver or Resolver(document,scope)
    if resolver.issue or resolver.conflict:raise ValueError(_t('{a0}: revisa las zonas solapadas o los niveles no disponibles.', a0=scope.label))
    original=read_scene(child.doc)
    objects={o.key:o for o in objects_for_scope(document,scope)}
    assignments={key:resolver.resolve(o) for key,o in objects.items()}
    failures=[]; data={};notes=[]
    fields=('walls','pillars','slabs','foundations','railings','stairs','spirals','ramps','roofs','holes','ceilings')
    def bucket(level_id):return data.setdefault(level_id,{f:[] for f in fields})
    def assigned(key):
        a=assignments.get(key)
        if a is None or a.level_id is None:
            failures.append(f'{objects[key].label if key in objects else key}: {a.status if a else "geometría no evaluable"}')
            return None
        return a.level_id
    seen=set();split_openings={};derived_owners={};used_links=set()
    virtual_holes=[]
    matrix=document.doc.entitydb[scope.reference.handle].matrix44() if scope.reference else None
    def transform(p):return tuple(matrix.transform((*p,0.)))[:2] if matrix is not None else p
    inverse=matrix.copy() if matrix is not None else None
    if inverse is not None:inverse.inverse()
    def from_host(p):return tuple(inverse.transform((*p,0.)))[:2] if inverse is not None else p
    regions=tuple((z.level_id,z.ring) for z in resolver.zones)
    fallback=next((l.id for l in project.levels if l.reference==scope.reference),None) if managed_parents is not None else None
    main_levels=tuple(l for l in project.levels if managed_parents is None or l.id not in managed_parents)
    def at_managed_height(value,field,lid):
        if managed_parents is None or field not in ('stairs','ramps'):
            return value
        if field=='stairs' and value.local_rise or field=='ramps' and not value.linked:
            return value
        origin=level_for(project,lid)
        direction=-1. if field=='ramps' and value.rise_m<0. else 1.
        deltas=[level.elevation_m-origin.elevation_m for level in main_levels
                if level.id!=managed_parents.get(lid,lid)
                and direction*(level.elevation_m-origin.elevation_m)>1e-8]
        return resized(value,min(deltas,key=abs),unit_factor(child)) if deltas else value
    for key,field,value in _components(child,nested=scope.reference is not None):
        seen.add(key);a=assignments.get(key)
        if fallback is not None and field=='slabs' and a is not None and a.status=='Cruza límites':
            try:
                from .managed_slab_split import split_slab
                for lid,slab,holes in split_slab(value,regions,fallback,from_host):
                    bucket(lid)['slabs'].append(slab)
                    virtual_holes.extend((lid,slab,hole) for hole in holes)
                continue
            except ValueError as exc:
                failures.append(f'{objects[key].label}: {exc}')
                continue
        if fallback is not None and field=='stairs' and value.slab_start:
            from .stair_slab_levels import start_landing
            start,outside=start_landing(value,unit_factor(child))
            origin=resolver.point(transform(outside)).level_id or resolver.point(transform(start)).level_id
            lid=origin or fallback
            bucket(lid)[field].append(at_managed_height(value,field,lid))
            continue
        if settings.enabled and field in ('stairs','ramps') and not getattr(value,'local_rise',False):
            try:
                connection=connection_for(value,key,objects[key],resolver,settings,transform,unit_factor(child))
                if connection is not None:
                    lid,value,note=connection;bucket(lid)[field].append(value);notes.append(note);used_links.add(key);continue
            except (ValueError,KeyError) as exc:
                failures.append(f'{key}: {exc}');continue
        if (settings.enabled and settings.split_walls and field=='walls' and a is not None and a.status=='Cruza límites'):
            try:
                if is_shunt(value):raise ValueError('Muro especial: necesita asignación manual.')
                ops=tuple(o for o in original.openings.values() if o.wall_id==value.wall_id)
                parts=wall_parts(value,regions,unit_factor(document),ops,transform=transform,fallback=fallback)
                for lid,part,openings in parts:
                    if any(assignments.get('opening:'+o.opening_id) is None or assignments['opening:'+o.opening_id].level_id!=lid for o in openings):
                        raise ValueError('Una carpintería no pertenece al mismo nivel que su tramo de muro.')
                for lid,part,openings in parts:
                    bucket(lid)[field].append(part);derived_owners[part.wall_id]=value.wall_id
                    split_openings.update((o.opening_id,o) for o in openings)
                notes.append(f'{objects[key].label}: {len(parts)} tramos virtuales por zonas.')
                continue
            except ValueError as exc:
                failures.append(f'{objects[key].label}: {exc}');continue
        lid=assigned(key)
        if lid is not None:bucket(lid)[field].append(at_managed_height(value,field,lid))
    if settings.enabled:
        for link in settings.links:
            if link.scope.key==scope.key and link.key not in used_links:
                failures.append(f'{link.key}: conexión no disponible o pendiente de revisión.')
    # An unrenderable but recognized native component is not silently dropped.
    for key in objects.keys()-seen:
        if not key.startswith('opening:'):failures.append(objects[key].label+': geometría no admitida en vistas')
    for op in original.openings.values():
        wall='wall:'+op.wall_id; key='opening:'+op.opening_id
        if wall not in seen or op.opening_id in split_openings:continue
        lid=assigned(key); owner=assignments.get(wall)
        if lid is not None and owner is not None and owner.level_id!=lid:
            failures.append(objects[key].label+': debe compartir el nivel de su muro anfitrión')
    # Legacy independent slab openings are classified by their actual contour.
    matrix=document.doc.entitydb[scope.reference.handle].matrix44() if scope.reference else None
    for index,ring in enumerate(read_openings(child)):
        host_ring=tuple(tuple(matrix.transform((*p,0.)))[:2] for p in ring) if matrix is not None else ring
        a=resolver.resolve(SpatialObject('',f'Hueco de forjado {index+1}',(host_ring,)))
        if a.level_id is None:failures.append(f'Hueco de forjado {index+1}: {a.status}')
        else:bucket(a.level_id)['holes'].append(ring)
    for lid,slab,hole in virtual_holes:
        group=bucket(lid)
        if any(other is not slab and intersection_area(hole,other.footprint)>area(hole)*1e-8 for other in group['slabs']):
            failures.append('El hueco virtual de la zona coincide con otro forjado de la misma cota.')
        group['holes'].append(hole)
    if failures:
        shown='; '.join(failures[:8])
        if len(failures)>8:shown+=f'; y {len(failures)-8} más'
        remedy=('Revisa el perímetro de la zona. Dibuja un contorno de forjado por cada cota.' if managed_parents is not None
                else 'Resuelve las asignaciones en ARCHLEVELZONES antes de generar.')
        raise ValueError(f'{scope.label}: {shown}. {remedy}')
    if not seen and scope.reference is not None and any(l.reference==scope.reference for l in project.levels):
        raise ValueError(_t('{a0}: referencia asignada sin geometría arquitectónica reconocida.', a0=scope.label))
    ratio=unit_factor(child)/unit_factor(document)
    upper_levels=main_levels
    out=[]
    for lid,group in data.items():
        l=level_for(project,lid)
        walls=tuple(group['walls']);ids={w.wall_id for w in walls}
        scene=WallScene(walls,tolerance=original.tolerance)
        scene.metres_per_unit=original.metres_per_unit
        scene.connections={pair for pair in original.connections if set(pair)<=ids}
        scene.openings={k:o for k,o in original.openings.items() if o.wall_id in ids and k not in split_openings}
        scene.openings.update((k,o) for k,o in split_openings.items() if o.wall_id in ids)
        if derived_owners and original.connections:
            # Keep original explicit connections only where the derived ends meet.
            from .axis_walls import AxisWall
            for i,w in enumerate(walls):
                for v in walls[i+1:]:
                    if not isinstance(w,AxisWall) or not isinstance(v,AxisWall):continue
                    pair=tuple(sorted((derived_owners.get(w.wall_id,w.wall_id),derived_owners.get(v.wall_id,v.wall_id))))
                    if pair in original.connections and min(math.dist(a,b) for a in (w.start,w.end) for b in (v.start,v.end))<=original.tolerance*2:
                        scene.connections.add(tuple(sorted((w.wall_id,v.wall_id))))
        roofs=tuple(group['roofs']);primary=None
        if l.kind=='roof':
            if any(not is_shunt(w) and w.height_m is None for w in walls) or group['pillars']:
                raise ValueError(_t('{a0}: una cubierta terminal no tiene altura libre; asigna los muros/pilares a un nivel de planta o indica la altura propia del muro.', a0=l.name))
            if roofs and all(is_shunt(w) for w in walls):
                index=max(range(len(roofs)),key=lambda i:roofs[i].inclined_slab_m or l.slab_m)
                primary=roofs[index];roofs=roofs[:index]+roofs[index+1:]
        group['stairs'] = [replace(stair,rise_m=level_rise(l,upper_levels,missing=0. if stair.slab_start else None))
                           if not stair.local_rise and (stair.plan_only or stair.landing_pattern is not None or stair.slab_start) and stair.rise_m<=0 else stair
                           for stair in group['stairs']]
        if any(not s.local_rise and s.rise_m<=0 for s in group['stairs']):
            notes.append(f'{l.name}: escalera sin desnivel propio; define una conexión entre niveles.')
        if (group['ramps'] or any(not s.uses_slab_levels and not s.plan_only and s.landing_pattern is None for s in group['stairs'])) and not settings.enabled:
            notes.append(f'{l.name}: las conexiones verticales no se calculan entre niveles independientes; las secciones usan el desnivel propio y las vistas exteriores no representan las escaleras/rampas.')
        if group['holes'] and not (group['slabs'] or primary or roofs or walls):
            raise ValueError(_t('{a0}: hueco de forjado sin geometría de soporte en su nivel.', a0=l.name))
        if not any(group[f] for f in fields if f!='holes'):continue
        from .ceilings import refresh_stair_holes
        out.append(PlacedSource(key=f'{scope.key}:{lid}',name=l.name,factor=ratio,scene=scene,walls=walls,
            roof=primary,height_m=l.height_m,slab_m=l.slab_m,railings=tuple(group['railings']),
            pillars=tuple(group['pillars']),slabs=tuple(group['slabs']),stairs=tuple(group['stairs']),
            foundations=tuple(group['foundations']),ramps=tuple(group['ramps']),roofs=roofs,
            spirals=tuple(group['spirals']),
            ceilings=refresh_stair_holes(child,group['ceilings']),
            spiral_rise_m=level_rise(l,upper_levels) if group['spirals'] else None,
            level=l,scope=scope,holes=tuple(group['holes']),connections_enabled=settings.enabled))
    return out,notes


def load_building(document,*,fresh=False):
    sig=project_signature(document)
    project=read_project(document);scopes=_scopes(document,project)
    from .level_connections import read_settings,common_ceilings,step_closures
    settings=read_settings(document)
    if settings.enabled and any(x.scope.key not in {s.key for s in scopes} for x in settings.links):
        raise ValueError('Hay conexiones a un origen que ya no pertenece al proyecto.')
    result=[];notes=[]
    for scope in scopes:
        sources,warnings=_read_slices(document,scope,project,fresh=fresh,settings=settings)
        result.extend(sources);notes.extend(warnings)
    if not result:raise ValueError('No hay elementos arquitectónicos asignados a niveles.')
    present={s.level.id for s in result}
    missing=[l.name for l in project.levels if l.id not in present]
    if missing:notes.append('Niveles sin geometría asignada (no se dibujan): '+', '.join(missing))
    for level in project.levels:
        if level.id not in present or len(level.blocks)<2:continue
        heights=[h for _,rows in project.upper_candidates(level) for _,h in rows]
        if heights and max(heights)-min(heights)>EPS:
            notes.append(f'{level.name}: techos distintos según bloque ({min(heights):.2f} a {max(heights):.2f} m). '+('Se comprueban los apoyos explícitos de cada elemento.' if settings.enabled and settings.adjust_common else f'Se conserva la altura nominal {level.height_m:.2f} m; revisa los encuentros.'))
    result.sort(key=lambda s:(s.base_m,s.level.id,s.scope.key))
    from .wall_top import resolve_placed
    result=resolve_placed(result,project)
    if settings.enabled:
        if settings.adjust_common:
            result,more=common_ceilings(result,project,unit_factor(document));notes.extend(more)
        closures,more=step_closures(result,settings.closure_m,unit_factor(document));notes.extend(more)
        result=[replace(s,closures=tuple(closures.get(s.key,()))) for s in result]
    if project_signature(document)!=sig:raise ValueError('Ha cambiado el proyecto mientras se leía. Vuelve a generar.')
    return Building(project,tuple(result),scopes,sig,tuple(dict.fromkeys(notes)))


def is_placed(source):return isinstance(source,PlacedSource)


def base_for(source,datum,depth):return source.base_m if is_placed(source) else datum+depth


def lower_for_roof(sources,index,roof,base,depth):
    """Only a unique spatially relevant, seated wall support, never next row.

    Mixed/cross-zone construction junctions are deliberately not invented.
    """
    source=sources[index]
    if not is_placed(source):return sources[index-1] if index else None
    if not roof.inclined_slab_m:return None
    outline=getattr(roof.geometry,'eaves',roof.geometry.points)
    ring=tuple((x*source.factor,y*source.factor) for x,y in outline)
    found=[]
    for candidate in sources:
        if (candidate is source or candidate.roof is not None or not candidate.walls
                or not set(source.level.blocks).intersection(candidate.level.blocks)
                or abs(candidate.top_m-(base-depth))>EPS):continue
        for wall in candidate.walls:
            poly=wall.quad() if hasattr(wall,'quad') else wall.polygon()
            other=tuple((x*candidate.factor,y*candidate.factor) for x,y in poly)
            if intersection_area(ring,other)>max(1e-12,area(other)*1e-8):
                found.append(candidate);break
    return found[0] if len(found)==1 else None


def upper_roof_for(sources,index):
    """Unique terminal inclined roof whose measured seat is on this slice."""
    source=sources[index]
    if not is_placed(source):return sources[index+1] if index+1<len(sources) else None
    matches=[r for i,r in enumerate(sources) if r.roof is not None and r.roof.inclined_slab_m
             and lower_for_roof(sources,i,r.roof,r.base_m,r.slab_depth_m) is source]
    return matches[0] if len(matches)==1 else None


def spatial_drawing(document,building,projector,*,flush_slabs=False,terrain_m=None,graphics=None,accessories=None,capsule_ends=False):
    """True depth masks across all independent levels, in common metric XY/Z."""
    from .isometric import _Drawing,_GroundDrawing,_wall,_prism,_railings,_roof,_roof_shunts
    from .axis_walls import AxisWall,_corner_miter_polygons
    from .facade_elevations import _wall_openings
    from .elevations import _opening_levels
    from .elevation_carpentry import Library
    from .slab_grades import draw as draw_slab
    from .slab_returns import with_returns
    from .level_roofs import draw_additional,draw_level_roof
    from .roof_rims import wall_faces
    from .roof_tiles import strokes as tile_strokes,visible as visible_tiles
    from .roof_detail import TILE_DEPTH
    from .isometric_junctions import Volume,add_junctions
    from .intelligent_stairs import quad
    from .peto_contacts import add_contacts
    from .railing_peto import cells
    from .roof_shunt_geometry import project_shunts
    from .level_connections import pillar_top,draw_connections
    sources=building.sources;uf=unit_factor(document)
    drawing=_Drawing(projector) if terrain_m is None else _GroundDrawing(projector,terrain_m)
    if graphics is not None:drawing.graphic_details=set()
    if accessories is not None or graphics is not None:
        drawing.accessory_roles={}
        if accessories is None:accessories={}
    drawing.capture_contacts=any(r.kind=='peto' for s in sources for r in s.railings)
    library=Library();tiles=[]
    for i,s in enumerate(sources):
        f=s.factor*uf;base=s.base_m;top=s.top_m;depth=s.slab_depth_m
        def scaled(ring):return tuple((x*f,y*f) for x,y in ring)
        for slab in with_returns(s.slabs,f,s.holes):
            draw_slab(drawing,slab,f,base,s.holes,flush=flush_slabs,unified=flush_slabs)
        for ring,lo,hi in s.closures:_prism(drawing,scaled(ring),lo,hi)
        if s.roof is not None:
            support=lower_for_roof(sources,i,s.roof,base,depth)
            walls=wall_faces(support,support.factor/s.factor) if support is not None else ()
            if s.roof.peto is None and not s.roof.inclined_slab_m:
                draw_level_roof(drawing,s.roof,f,base,depth,bool(s.slabs),wall_edges=walls,extra_holes=s.holes)
            else:_roof(drawing,s.roof,f,base,depth,bool(s.slabs),s.holes,wall_edges=walls)
            # draw_level_roof masks the flat roof with its 10 cm tile skin,
            # so the strokes must sit on that skin, as with inclined slabs;
            # at tile_depth=0 they lie under it and are all occluded.
            tiles.extend(tile_strokes(s.roof,f,base,tile_depth=TILE_DEPTH,wall_edges=walls,holes=s.holes))
            if s.roof.inclined_slab_m:
                project_shunts(drawing,s,f,base,s.holes,roof_depth=TILE_DEPTH)
                if support is not None and upper_roof_for(sources,next(j for j,c in enumerate(sources) if c is support)) is s:
                    from .roof_support import RoofSoffit,add_extensions
                    add_extensions(drawing,support,support.factor*uf,RoofSoffit(s.roof,f),support.top_m)
            else:_roof_shunts(drawing,s,f,base,1.)
        else:
            from .wall_slab_support import for_source
            support=for_source(s,f,base)
            volumes=[];protected=[]
            for w,ring in zip(s.walls,_corner_miter_polygons(s.walls,getattr(s.scene,'tolerance',1e-7))):
                height=top if w.height_m is None else base+w.height_m
                low=base if s.slabs or (w.height_m is not None and not w.next_slab and w.wall_id not in s.adjusted_walls) else base-depth
                if height<=low:continue
                openings=[(station,info,lo*uf,hi*uf) for station,info in _wall_openings(s.scene,w.wall_id)
                          for lo,hi in [_opening_levels(document,info)]]
                _wall(drawing,w,ring,openings,f,low,base,height,library,support=support,flush=flush_slabs)
                if support is None:
                    volumes.append(Volume(scaled(ring),low,height,not isinstance(w,AxisWall),w.thickness*f))
                if isinstance(w,AxisWall):
                    from .isometric import _lerp
                    n=math.dist(w.start,w.end)
                    for station,info,lo,hi in openings:
                        a=_lerp(w.start,w.end,max(0.,station-info['width']/(2*n)))
                        b=_lerp(w.start,w.end,min(1.,station+info['width']/(2*n)))
                        if math.dist(a,b)>EPS:protected.append((scaled(quad(a,b,w.thickness*1.001)),base+lo,base+hi))
            for pillar in s.pillars:
                ring=pillar.points if not pillar.circular else tuple((pillar.center[0]+pillar.radius*math.cos(j*math.tau/64),pillar.center[1]+pillar.radius*math.sin(j*math.tau/64)) for j in range(64))
                high=pillar_top(s,pillar,base,top)
                _prism(drawing,scaled(ring),base,high,smooth=pillar.circular)
                volumes.append(Volume(scaled(ring),base,high,pillar.circular))
            for rail in s.railings:
                if rail.kind=='peto':volumes.extend(Volume(poly,base+lo,base+hi[0],thickness=rail.width_m,peto=True) for poly,lo,hi,cap in cells(rail,f) if not cap)
            add_junctions(drawing,volumes,protected=protected)
        for roof in s.roofs:
            pos=draw_additional(drawing,sources,i,roof,f,base,depth)
            walls=wall_faces(pos.support,pos.support.factor/s.factor) if pos.support is not None else ()
            tiles.extend(tile_strokes(roof,f,pos.base,wall_edges=walls))
        for foundation in s.foundations:
            _prism(drawing,scaled(foundation.points),base-foundation.offset_m-foundation.depth_m,base-foundation.offset_m)
        _railings(drawing,s.railings,f,base,capsule_ends=capsule_ends)
        if s.spirals:
            from .spiral_stairs import draw_spirals, rise_for
            draw_spirals(drawing, s.spirals, f, base, rise_for(sources, i))
        from .intelligent_stairs import draw_stairs
        from .stair_slab_levels import resolve
        for stair in s.stairs:
            if stair.uses_slab_levels:
                resolved,stair_base=resolve(s,stair,f,base)
                draw_stairs(drawing,(resolved,),f,stair_base)
        if s.connections_enabled:
            draw_connections(drawing,replace(s,stairs=tuple(stair for stair in s.stairs if not stair.uses_slab_levels)),f,base)
        else:
            draw_stairs(drawing,(stair for stair in s.stairs if not stair.uses_slab_levels
                                 and (stair.plan_only or stair.landing_pattern is not None)),f,base)
    add_contacts(drawing)
    detail_out=set() if graphics is not None else None
    visible=tuple(drawing.visible(detail_out=detail_out,accessory_out=accessories))
    if graphics is not None:
        from .view_graphics_2d import styled_lines,clean_strokes
        graphics.extend(clean_strokes(styled_lines(visible,drawing.masks,detail_out,accessories)))
    return visible,tuple(visible_tiles(drawing,tiles)) if tiles else (),tuple(library.warnings.items())


def build_project_views(document,building,orientations=ORIENTATIONS,north_angle=0.,*,terrain_m=None,minimum_z=None,graphic=False):
    from .elevation_carpentry import Views
    from .automatic_elevations import _segments_above
    from .view_graphics_2d import key
    uf=unit_factor(document);x=0.;rows=[];offsets=[];hatch=[];warnings=[];styles=[]
    if minimum_z is not None and terrain_m is not None and terrain_m<minimum_z:
        terrain_m=None
    if not orientations or any(o not in ORIENTATIONS for o in orientations):raise ValueError('Selecciona una orientación válida.')
    for orientation in orientations:
        u,d=basis(orientation,north_angle)
        def project(p):return (p[0]*u[0]+p[1]*u[1],p[0]*d[0]+p[1]*d[1],p[2])
        graphics=[] if graphic else None
        accessories={}
        lines,tiles,notes=spatial_drawing(document,building,project,flush_slabs=True,terrain_m=minimum_z,
                                         graphics=graphics,accessories=accessories,
                                         capsule_ends=True)
        if graphics is None:
            graphics=[(a,b,accessories.get(key(a,b),'body')) for a,b in lines]
        if terrain_m is not None:
            graphics=[(a,b,k) for a,b,k in graphics for a,b in _segments_above(((a,b),),terrain_m)]
            tiles=tuple(_segments_above(tiles,terrain_m))
        lines=tuple((a,b) for a,b,k in graphics)
        if not lines:raise ValueError('No hay geometría visible para este alzado.')
        points=[p for ab in (*lines,*tiles) for p in ab];lo=min(p[0] for p in points);hi=max(p[0] for p in points);bottom=min(p[1] for p in points)
        if terrain_m is not None:lines+=(((lo-1,terrain_m),(hi+1,terrain_m)),);bottom=min(bottom,terrain_m)
        def shift(p):return ((p[0]-lo)/uf+x,p[1]/uf)
        offsets.append(x);rows.append((orientation,tuple((shift(a),shift(b)) for a,b in lines),(x+(hi-lo)/(2*uf),(bottom-max(.55,text_height(document,text_type='heading')*uf/2+.2))/uf)))
        styles.extend(k for a,b,k in graphics)
        if terrain_m is not None:styles.append('terrain')
        hatch.extend((shift(a),shift(b)) for a,b in tiles)
        warnings.extend(notes);x+=(hi-lo+2+(2 if terrain_m is not None else 0))/uf
    warnings.extend(('Niveles independientes',w) for w in building.warnings)
    result=Views(rows,warnings=warnings,roof_hatches=hatch);result.offsets=tuple(offsets);result.graphic_styles=tuple(styles);return result


def build_project_isometric(document,building,orientation,north_angle=0.,*,terrain_m=None,minimum_z=None,graphic=False):
    from .isometric import Isometric,projector,LAYER
    from .roof_detail import HATCH_LAYER
    from .view_graphics_2d import ACCESSORY_LAYERS, OUTLINE, CARPENTRY, key
    if orientation not in ('NE','NO','SO','SE'):raise ValueError('Orientación isométrica no válida.')
    graphics=[] if graphic else None
    ground=max(z for z in (terrain_m,minimum_z) if z is not None) if minimum_z is not None else terrain_m
    accessories={}
    lines,tiles,notes=spatial_drawing(document,building,projector(orientation,north_angle),terrain_m=ground,
                                     graphics=graphics,accessories=accessories)
    if not lines:raise ValueError('No hay geometría visible para la isométrica.')
    uf=unit_factor(document);points=[p for ab in (*lines,*tiles) for p in ab];lo=min(p[0] for p in points);hi=max(p[0] for p in points);bottom=min(p[1] for p in points)
    def shift(p):return ((p[0]-lo)/uf,(p[1]-bottom)/uf)
    if graphics is None:
        graphics=[(a,b,accessories.get(key(a,b),'body')) for a,b in lines]
    layers={**ACCESSORY_LAYERS,'outline':OUTLINE,'detail':CARPENTRY,'body':LAYER}
    strokes=tuple((shift(a),shift(b),layers[kind]) for a,b,kind in graphics)
    strokes+=tuple((shift(a),shift(b),HATCH_LAYER) for a,b in tiles)
    return Isometric(strokes,orientation,((hi-lo)/(2*uf),-max(.5/uf,1.5*text_height(document,text_type='heading'))),warnings=tuple((*building.warnings,*(f'{k}: {v}' for k,v in notes))))


def build_project_section(document,building,cut,label='A-A',background=True,*,terrain_m=None,mass_color=False):
    from .sections import build_section
    result=build_section(document,building.sources,cut,label,background,extras=building.extras,
                         terrain_m=terrain_m,mass_color=mass_color)
    return replace(result,warnings=tuple(dict.fromkeys((*result.warnings,*building.warnings))))


def trace_source(document,building,scope_key):
    scope=next((s for s in building.scopes if s.key==scope_key),None)
    if scope is None:raise ValueError('El origen de la traza ya no pertenece al proyecto.')
    child=_child(document,scope)
    return Source(scope.key,scope.label,unit_factor(child)/unit_factor(document))


def source_point(document,building,scope_key,p):
    source=trace_source(document,building,scope_key)
    if scope_key=='LOCAL':return tuple(v*unit_factor(document) for v in p[:2])
    matrix=document.doc.entitydb[scope_key].matrix44();matrix.inverse();q=matrix.transform((*p[:2],0.))
    f=source.factor*unit_factor(document)
    return q.x*f,q.y*f


def project_trace(document,building,scope_key,cut,label):
    from .sections import trace_geometry
    return trace_geometry(document,(trace_source(document,building,scope_key),),cut,label)
