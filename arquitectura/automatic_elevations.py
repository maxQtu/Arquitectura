# SPDX-License-Identifier: GPL-3.0-or-later
"""Orthographic elevations from ordered XREFs, in their shared source coordinates.

The XREF's placement in the presentation drawing is deliberately irrelevant.
The source drawing units are converted to the output units. The near envelope
of joined wall footprints hides interior walls; windows are clipped to visible face spans.
No source drawing is written, and no linked manual facade is modified.
"""
from dataclasses import dataclass, replace
import hashlib
import math
import ezdxf
from ezdxf.entities import Text, Insert, Hatch
from .elevation_carpentry import Library, Placement, Views, HINGED_SINGLE, door_face_details, door_mirrored
from .carpentry_models import COMMANDS as EXTERIOR_MODELS
from .doorstyles import WICKET_COMMAND
from .axis_scene_dxf import read_scene
from .building_defaults import DEFAULT_SLAB_M, STOREY_HEIGHT_M
from .axis_walls import AxisWall, _corner_miter_polygons
from .annotations import text_height, unit_factor
from .elevations import AddElevationCommand, ELEVATION_LAYER, ELEVATION_COLOR, _metres, _opening_levels
from .facade_elevations import _new_line, _wall_openings
from .actions import _check_modelspace, LAYERS, LAYER_LINEWEIGHTS
from .roof_elevations import recognize, segments as roof_segments
from .roof_detail import LAYER as ROOF_DETAIL, RoofDetailLayer
from .pillar_elevations import projected_edges
from .pillar_xrefs import floor_pillars
from .slabs import read_slabs
from .special_walls import is_shunt, shunt_levels
from .slab_elevations import project_slabs, merge_horizontal_at, slab_front, coplanar_intervals, remove_horizontal_at
from .railings import RailSymbol, read_railings, project_railings, LAYER as RAILING_LAYER, ensure_layer as ensure_railing_layer, remove_unused_layer as remove_railing_layer

ORIENTATIONS = ('Norte', 'Sur', 'Este', 'Oeste')
LABEL_LAYER, LABEL_COLOR = LAYERS['label']

@dataclass(frozen=True)
class Source:
    key: str
    name: str
    factor: float
    scene: object = None
    walls: tuple = ()
    roof: object = None
    height_m: float = STOREY_HEIGHT_M
    slab_m: float = DEFAULT_SLAB_M
    railings: tuple = ()
    pillars: tuple = ()
    slabs: tuple = ()
    stairs: tuple = ()
    foundations: tuple = ()
    ramps: tuple = ()
    # Roofs drawn in a storey share its finished-floor datum. In a dedicated
    # final roof reference, roof retains its historical meaning; roofs holds
    # any additional, independent roof footprints at that same datum.
    roofs: tuple = ()
    spirals: tuple = ()
    slab_openings: tuple = ()
    ceilings: tuple = ()

    @property
    def slab_depth_m(self):
        # Stack floors using the same full depth as the projected slab,
        # so the underside meets the clear height of the level below.
        if self.roof is not None and self.roof.inclined_slab_m:
            return self.roof.inclined_slab_m
        return max((slab.total_depth_m for slab in self.slabs),default=self.slab_m)


def source_from_insert(document, entity, height_m=STOREY_HEIGHT_M, slab_m=DEFAULT_SLAB_M, *, roof_only=False, as_floor=False):
    from core import xrefs
    from .roomdetect import _visible
    if entity is None or not xrefs.is_xref_insert(entity) or not _visible(document.doc, entity):
        raise ValueError('Selecciona una entidad visible de una planta emplazada (XREF).')
    if entity.doc is not document.doc:
        raise ValueError('Selecciona la referencia exterior del dibujo activo.')
    child = xrefs.referenced_for_insert(document, entity)
    if child is None:
        raise ValueError('No se encuentra la referencia o esta descargada.')
    # Shared original drawing coordinates, not INSERT translation/rotation/scale.
    factor = unit_factor(child) / unit_factor(document)
    scene = read_scene(child.doc)
    def visible(wall):
        layer = child.doc.layers.get(wall.layer) if wall.layer in child.doc.layers else None
        return layer is None or not (layer.is_off() or layer.is_frozen())
    walls = tuple(w for w in scene.walls if visible(w))
    pillars = tuple(floor_pillars(child)) if not roof_only else ()
    roofs = tuple(recognize(child.doc.modelspace()))
    slabs = tuple(read_slabs(child))
    from .slab_grades import Grade
    from .slab_openings import read_openings
    slab_openings=tuple(read_openings(child)) if any(s.grade!=Grade() for s in slabs) else ()
    from .intelligent_stairs import read_stairs
    from .spiral_stairs import read_spirals
    from .foundations import read_foundations
    from .ramprun import read_ramps
    stairs=tuple(read_stairs(child, include_plan=True)) if not roof_only else ()
    spirals=tuple(read_spirals(child, include_plan=True)) if not roof_only else ()
    foundations=tuple(read_foundations(child)) if not roof_only else ()
    ramps=tuple(read_ramps(child)) if not roof_only else ()
    key = str(entity.dxf.handle)
    name = str(entity.dxf.name)
    roof_shunts=tuple(w for w in walls if is_shunt(w) and w.height_m is not None)
    railings=tuple(read_railings(child.doc.modelspace()))
    from .ceilings import ceilings_of, refresh_stair_holes
    ceilings=refresh_stair_holes(child,ceilings_of(child.doc.modelspace())) if not roof_only else ()
    winders = any(stair.plan_only or stair.landing_pattern is not None or stair.uses_slab_levels for stair in stairs)
    floor_content = walls or pillars or ((slabs or ramps or railings or spirals or winders) and not roofs)
    if not roof_only and ((as_floor and (walls or pillars or slabs or ramps or roofs or railings or spirals or winders)) or
            (floor_content and not (roofs and not pillars and len(roof_shunts)==len(walls)))):
        if scene.corner_openings:
            raise ValueError('La planta contiene carpinterias de esquina no admitidas en el modo automatico.')
        return Source(key, name, factor, scene, walls, None, height_m, slab_m,
                      railings, pillars, slabs, stairs, foundations, ramps,
                      roofs=roofs, spirals=spirals,slab_openings=slab_openings,ceilings=ceilings)
    if not roofs:
        raise ValueError('Selecciona una referencia con muros inteligentes, pilares, forjados o cubiertas reconocidas.')
    if len(roofs)>1:
        # For a final XREF containing several roofs, the deepest underside
        # determines the common datum, independent of recognition order.
        horizontal=max((slab.total_depth_m for slab in slabs),default=slab_m)
        primary=max(range(len(roofs)),key=lambda i:roofs[i].inclined_slab_m or horizontal)
        roofs=(roofs[primary],*roofs[:primary],*roofs[primary+1:])
    return Source(key, name, factor, scene=scene, walls=roof_shunts, roof=roofs[0], height_m=height_m, slab_m=slab_m,
                  railings=railings if roofs[0].peto is not None else tuple(r for r in railings if r.kind=="peto"), slabs=slabs,
                  roofs=roofs[1:])


def basis(orientation, north_angle=0.):
    # Viewer looking toward the origin; x grows to the viewer's right.
    angle = math.radians(north_angle + {'Norte':90, 'Sur':270, 'Este':0, 'Oeste':180}[orientation])
    d = (round(math.cos(angle),14), round(math.sin(angle),14))
    u = (-d[1], d[0])
    # Looking from South, east is to the right; from North, west is right.
    return u,d


def _project(point, vector, factor):
    return (point[0]*vector[0]+point[1]*vector[1])*factor


@dataclass(frozen=True)
class Edge:
    lo: float
    hi: float
    y0: float
    y1: float
    wall: str
    face: bool
    pillar: bool = False
    circular: bool = False

    def depth(self, x):
        return self.y0+(self.y1-self.y0)*(x-self.lo)/(self.hi-self.lo)

    @property
    def slope(self):
        return (self.y1-self.y0)/(self.hi-self.lo)


def _front_spans(edges, eps):
    """Sweep breakpoints and pairwise front-face intersections (same level)."""
    edges = sorted(edges, key=lambda e:e.lo)
    cuts = {v for e in edges for v in (e.lo,e.hi)}
    for i,a in enumerate(edges):
        for j in range(i+1,len(edges)):
            b=edges[j]
            if b.lo >= a.hi-eps: break
            lo,hi = b.lo,min(a.hi,b.hi)
            if hi-lo<=eps: continue
            diff0=a.depth(lo)-b.depth(lo); diff1=a.depth(hi)-b.depth(hi)
            if diff0*diff1<0:
                cuts.add(lo+(hi-lo)*diff0/(diff0-diff1))
    xs=[]
    for x in sorted(cuts):
        if not xs or x-xs[-1]>eps: xs.append(x)
    spans=[]; active=[]; i=0
    for a,b in zip(xs,xs[1:]):
        x=(a+b)/2
        while i<len(edges) and edges[i].lo<=x:
            active.append(edges[i]); i+=1
        active=[e for e in active if e.hi>=x]
        if not active: continue
        top=max(e.depth(x) for e in active)
        # Prefer a longitudinal face at exact coincident joins; stable by ID.
        edge=min((e for e in active if top-e.depth(x)<=eps),key=lambda e:(e.pillar,not e.face,e.wall))
        if spans and spans[-1][2]==edge and abs(spans[-1][1]-a)<=eps:
            spans[-1]=(spans[-1][0],b,edge)
        else: spans.append((a,b,edge))
    return spans


def _merged(intervals,eps):
    out=[]
    for a,b in sorted(intervals):
        if out and a<=out[-1][1]+eps: out[-1]=(out[-1][0],max(b,out[-1][1]))
        else: out.append((a,b))
    return out


def floor_front(source,u,d,eps,*,all_edges=False,ceiling=False):
    f=source.factor
    edges=[]
    # Use the very same mitred footprints as WallScene's plan boundary.
    # Projecting isolated raw quads creates false half-thickness steps at
    # L-shaped returns and misplaces the occlusion limit for railings.
    # The polygon edge ordering still identifies both longitudinal faces;
    # keep the original axes for opening stations (do not stretch openings
    # when a miter extends a wall face).
    tolerance = getattr(source.scene, 'tolerance', 1e-7)
    footprints = _corner_miter_polygons(source.walls, tolerance)
    for wall, polygon in zip(source.walls, footprints):
        if ceiling and wall.height_m is not None and wall.height_m<source.height_m-1e-7:
            continue
        q=[(_project(p,u,f),_project(p,d,f)) for p in polygon]
        for i,(a,b) in enumerate(zip(q,q[1:]+q[:1])):
            if abs(a[0]-b[0])<=eps: continue
            if a[0]>b[0]: a,b=b,a
            edges.append(Edge(a[0],b[0],a[1],b[1],wall.wall_id,isinstance(wall,AxisWall) and i in (0,2),False,not isinstance(wall,AxisWall)))
    wall_edges=tuple(edges)
    for pillar in source.pillars:
        for a,b in projected_edges(pillar,u,d,f,eps):
            edges.append(Edge(a[0],b[0],a[1],b[1],pillar.key,False,True,pillar.circular))
    return edges if all_edges else _front_spans(edges,eps),wall_edges


def wall_bands(edges, base, top, tops, eps):
    """Visible spans of the walls and pillars in each occupied height band."""
    levels=sorted({base,top,*tops.values()})
    for low,high in zip(levels,levels[1:]):
        if high-low>eps:
            mid=(low+high)/2
            yield low,high,_front_spans([edge for edge in edges if mid<tops.get(edge.wall,top)],eps)


def wall_band_lines(bands,eps):
    """Outlines and real changes of depth, across successive height bands."""
    previous=[]
    out=[]
    for low,high,spans in bands:
        xs=sorted({x for a,b,_ in (*previous,*spans) for x in (a,b)})
        horizontal=[]
        for a,b in zip(xs,xs[1:]):
            mid=(a+b)/2
            below=next((edge for l,r,edge in previous if l<mid<r),None)
            above=next((edge for l,r,edge in spans if l<mid<r),None)
            if below is None and above is None:
                continue
            if (below is None or above is None or abs(below.depth(mid)-above.depth(mid))>eps
                    or abs(below.slope-above.slope)>1e-6):
                horizontal.append((a,b))
        out.extend(((a,low),(b,low)) for a,b in _merged(horizontal,eps))
        for a,b in _merged([(a,b) for a,b,_ in spans],eps):
            out.extend((((a,low),(a,high)),((b,low),(b,high))))
        for (_,b,e),(c,_,g) in zip(spans,spans[1:]):
            if abs(c-b)>eps or (e.wall==g.wall and e.circular and g.circular):
                continue
            if abs(e.depth(b)-g.depth(c))>eps or abs(e.slope-g.slope)>1e-6:
                out.append(((b,low),(b,high)))
        previous=spans
    if bands:
        high=bands[-1][1]
        out.extend(((a,high),(b,high)) for a,b in _merged([(a,b) for a,b,_ in previous],eps))
    return out


def floor_lines(document, source, orientation, north_angle=0., *, library=None, blocks=None,
                lower_joint=(), upper_joint=(), raised_ceiling=(), opaque_masks=(), datum_m=0., opening_lines=None):
    u,d=basis(orientation,north_angle); f=source.factor
    eps=max(1e-8,_metres(document,1e-6)); slab=_metres(document,source.slab_depth_m)
    h=_metres(document,source.height_m); top=slab+h
    spans,wall_edges=floor_front(source,u,d,eps)
    from .wall_slab_support import for_source
    factor=f*unit_factor(document)
    support=for_source(source,factor,slab*unit_factor(document)) if source.walls else None
    if support is not None:
        return _supported_floor_lines(document,source,u,d,slab,top,support,spans,library,blocks,
                                      opaque_masks,datum_m,lower_joint,upper_joint,raised_ceiling)
    partitions={w.wall_id:slab+_metres(document,w.height_m) for w in source.walls if w.height_m is not None}
    winders = any(stair.plan_only or stair.landing_pattern is not None or stair.uses_slab_levels for stair in source.stairs)
    if not (spans or source.slabs or source.roofs or source.railings or source.spirals or winders):
        raise ValueError('La planta no tiene una fachada proyectable.')
    out=[]
    def line(a,b):
        if math.dist(a,b)>eps: out.append((a,b))
    silhouette=_merged([(a,b) for a,b,_ in spans],eps)
    if partitions:
        all_edges,_=floor_front(source,u,d,eps,all_edges=True)
        bands=list(wall_bands(all_edges,slab,top,partitions,eps))
        out.extend(wall_band_lines(bands,eps))
        if source.slabs:
            out.extend(project_slabs(document,source.slabs,f,u,d,slab,source.slab_openings))
        elif slab>eps:
            extended={w.wall_id for w in source.walls if w.next_slab}
            for a,b in _merged([(e.lo,e.hi) for e in wall_edges if e.wall not in partitions or e.wall in extended],eps):
                line((a,0),(b,0));line((a,0),(a,slab));line((b,0),(b,slab))
    elif source.slabs:
        # The real slab is independent of the wall and pillar silhouette.
        for a,b in silhouette:
            line((a,slab),(b,slab)); line((a,top),(b,top))
            line((a,slab),(a,top)); line((b,slab),(b,top))
        out.extend(project_slabs(document,source.slabs,f,u,d,slab,source.slab_openings))
    elif not any(e.pillar for _,_,e in spans):
        # Keep exactly the previous wall-only output (including hidden pillars).
        for a,b in silhouette:
            line((a,slab),(b,slab)); line((a,top),(b,top))
            line((a,0),(a,top)); line((b,0),(b,top))
            if slab>eps: line((a,0),(b,0))
    else:
        # Pillars run from finished floor to ceiling. They do not invent a
        # slab under an isolated support outside the existing wall footprint.
        slab_spans=_merged([(e.lo,e.hi) for e in wall_edges],eps)
        for a,b in silhouette:
            line((a,slab),(b,slab)); line((a,top),(b,top))
            line((a,slab),(a,top)); line((b,slab),(b,top))
        for a,b in slab_spans:
            if slab>eps:
                line((a,0),(b,0)); line((a,0),(a,slab)); line((b,0),(b,slab))
    for (a,b,e),(c,t,g) in zip(spans,spans[1:]):
        if partitions or abs(c-b)>eps: continue
        # A circular pillar has no vertical edges between sampled chords.
        if e.wall==g.wall and e.circular and g.circular: continue
        if abs(e.depth(b)-g.depth(c))>eps or abs(e.slope-g.slope)>1e-6:
            line((b,slab),(b,top))
    # Remove only structural seams on genuinely coplanar exposed faces.
    if source.slabs:
        own_joint=coplanar_intervals(spans,slab_front(document,source,u,d),eps)
        out=list(remove_horizontal_at(out,slab,own_joint,eps))
    out=list(remove_horizontal_at(out,0.,lower_joint,eps))
    out=list(remove_horizontal_at(out,top,_merged((*upper_joint,*raised_ceiling),eps),eps))
    # Opening widths follow the wall axis; only the exposed longitudinal face
    # contributes. Occluded portions and internal walls never draw windows.
    visible={}
    light_bands=bands if partitions else [(slab,top,spans)]
    for z,Z,band in light_bands:
        for a,b,e in band:
            if e.face:
                visible.setdefault(e.wall,{}).setdefault((z,Z),[]).append((a,b))
    for wall in source.walls:
        for level in shunt_levels(wall,slab,partitions.get(wall.wall_id,top),unit_factor(document)):
            runs=[(a,b) for low,high,band in light_bands if low<=level<high
                  for a,b,edge in band if edge.wall==wall.wall_id]
            for a,b in _merged(runs,eps):
                line((a,level),(b,level))
        intervals=visible.get(wall.wall_id)
        if not intervals: continue
        dx=wall.end[0]-wall.start[0]; dy=wall.end[1]-wall.start[1]
        length=math.hypot(dx,dy)
        # Face offset matters for oblique walls; use each exposed face's own
        # projection shift (a wall can expose opposite sides in one view).
        for station,info in _wall_openings(source.scene,wall.wall_id):
            bottom,head=_opening_levels(document,info); head=min(partitions.get(wall.wall_id,top)-slab,head)
            if head-bottom<=eps: continue
            bottom+=slab; head+=slab
            t0=max(0.,station-info['width']/(2*length)); t1=min(1.,station+info['width']/(2*length))
            # Choose front long face by its average depth.
            face=max(wall.faces(),key=lambda ab:sum(_project(p,d,f) for p in ab))
            x0,x1=(_project(p,u,f) for p in face)
            left,right=sorted((x0+(x1-x0)*t0,x0+(x1-x0)*t1))
            if right-left<=eps: continue
            d0,d1=(_project(p,d,f) for p in face)
            depth_at=lambda x:d0+(d1-d0)*(x-x0)/(x1-x0)
            def opening_line(a,b):
                if math.dist(a,b)<=eps:return
                if opaque_masks:
                    from .elevation_occlusion import clip_at_depth
                    parts=clip_at_depth((a,b),depth_at,opaque_masks,unit_factor(document),datum_m)
                    (out if opening_lines is None else opening_lines).extend(parts)
                else:line(a,b)
            # Keep full symbols as INSERTs. Partially visible exterior models
            # are drawn as DXF strokes clipped to the exposed wall face.
            visible_bands=[(max(bottom,z),min(head,Z),_merged(ranges,eps))
                           for (z,Z),ranges in intervals.items() if min(head,Z)-max(bottom,z)>eps]
            command=info.get('catalog_command','')
            fully_visible=(visible_bands and
                    sum(Z-z for z,Z,_ in visible_bands)>=head-bottom-eps and all(
                        any(a<=left+eps and b>=right-eps for a,b in runs) for _,_,runs in visible_bands))
            if (library is not None and blocks is not None and visible_bands
                    and (fully_visible or command in EXTERIOR_MODELS or command == WICKET_COMMAND or info.get("custom_model"))):
                mirror=info.get('door_style') in HINGED_SINGLE and door_mirrored(info,x1<x0)
                width_factor=abs(x1-x0)/(length*f) if command in EXTERIOR_MODELS else 1.
                from .custom_carpentry import place_info
                placement=place_info(library,info,left,bottom,right-left,head-bottom,
                                        _metres(document,1.),mirror=mirror,width_factor=width_factor,reversed_axis=x1<x0)
                if placement is not None:
                    if fully_visible:
                        if opaque_masks:
                            from .elevation_occlusion import clip_block
                            placement=clip_block(placement,(),opaque_masks,unit_factor(document),depth_at=depth_at,datum_m=datum_m)
                        if placement is not None:blocks.append(placement)
                    else:
                        from .section_visibility import clip_segment_x
                        for stroke in placement.segments():
                            for z,Z,runs in visible_bands:
                                for a,b in runs:
                                    for p,q in clip_segment_x(stroke,a,b):
                                        for p,q in clip_segment_x((p[::-1],q[::-1]),z,Z):
                                            opening_line(p[::-1],q[::-1])
                    continue
            style=str(info.get('window_style',info.get('door_style',''))).lower()
            partitions_style=(1/3,2/3) if 'triple' in style else ((.5,) if ('double' in style or 'sliding' in style) else ())
            door_lines=door_face_details(info,left,right,bottom,head,x1<x0)
            for z,Z,ranges in visible_bands:
                for a,b in ranges:
                    l,r=max(a,left),min(b,right)
                    if r-l<=eps:continue
                    if abs(z-bottom)<=eps:opening_line((l,bottom),(r,bottom))
                    if abs(Z-head)<=eps:opening_line((l,head),(r,head))
                    if abs(l-left)<=eps:opening_line((l,z),(l,Z))
                    if abs(r-right)<=eps:opening_line((r,z),(r,Z))
                    for fraction in partitions_style:
                        x=left+(right-left)*fraction
                        if l+eps<x<r-eps:opening_line((x,z),(x,Z))
                    for (ax,ay),(bx,by) in door_lines:
                        start,end=sorted((ax,bx))
                        if ay==by and z<=ay<Z and min(r,end)>max(l,start)+eps:
                            opening_line((max(l,start),ay),(min(r,end),ay))
                        elif ay!=by and l<=ax<r:
                            opening_line((ax,max(z,ay)),(ax,min(Z,by)))
    if source.railings:
        railing=project_railings(document,source.railings,f,u,d,spans,base=slab,occluder_height=h,opaque_masks=opaque_masks,datum_m=datum_m)
        if railing is not None:
            if blocks is not None: blocks.append(railing)
            else: out.extend(railing.segments())
    return (merge_horizontal_at(out,slab,eps) if source.slabs else tuple(out)),top


def _supported_floor_lines(document,source,u,d,base,top,support,spans,library,blocks,
                           opaque_masks,datum_m,lower_joint,upper_joint,raised_ceiling):
    from .isometric import _Drawing,_prism
    from .level_roofs import local_masks
    from .slab_grades import draw as draw_slab
    from .slab_returns import with_returns
    from .wall_slab_support import draw_walls

    unit=unit_factor(document)
    factor=source.factor*unit
    drawing=_Drawing(lambda p:(_project(p[:2],u,1.),_project(p[:2],d,1.),p[2]))
    draw_walls(document,source,drawing,factor,base*unit,top*unit,support,library=library)
    for slab in with_returns(source.slabs,factor,source.slab_openings):
        draw_slab(drawing,slab,factor,base*unit,source.slab_openings,flush=True,unified=True)
    for pillar in source.pillars:
        polygon=pillar.points if not pillar.circular else tuple(
            (pillar.center[0]+pillar.radius*math.cos(j*math.tau/64),
             pillar.center[1]+pillar.radius*math.sin(j*math.tau/64)) for j in range(64))
        _prism(drawing,tuple((x*factor,y*factor) for x,y in polygon),base*unit,top*unit,smooth=pillar.circular)
    drawing.masks.extend(local_masks(opaque_masks,0.,0.,datum_m,1.))
    lines=[((a[0]/unit,a[1]/unit),(b[0]/unit,b[1]/unit)) for a,b in drawing.visible()]
    eps=max(1e-8,_metres(document,1e-6))
    lines=list(remove_horizontal_at(lines,0.,lower_joint,eps))
    lines=list(remove_horizontal_at(lines,top,_merged((*upper_joint,*raised_ceiling),eps),eps))
    if source.railings:
        projected=project_railings(document,source.railings,source.factor,u,d,spans,base=base,
                                   occluder_height=top-base,opaque_masks=opaque_masks,datum_m=datum_m)
        if projected is not None:
            if blocks is not None:blocks.append(projected)
            else:lines.extend(projected.segments())
    return tuple(lines),top


def parapet_front(source,u,d,eps):
    edges=[]
    for a,b in source.roof.edges:
        a,b=sorted(((_project(a,u,source.factor),_project(a,d,source.factor)),
                    (_project(b,u,source.factor),_project(b,d,source.factor))))
        if b[0]-a[0]>eps: edges.append(Edge(a[0],b[0],a[1],b[1],'peto',True))
    return _front_spans(edges,eps)


def roof_lines(document, source, orientation, north_angle=0., *, details=None, support=None, extra_masks=(), datum_m=0.):
    u,d=basis(orientation,north_angle); f=source.factor; roof=source.roof
    # Only suppress the lower interior when the caller emits the upper skin.
    clean_finish=details is not None
    if source.roofs and roof.peto is None and not roof.inclined_slab_m:
        roof=replace(roof,roof_type=5)
    if source.roofs and roof.peto is not None:
        from .isometric import _Drawing
        from .level_roofs import draw_level_roof
        from .roof_shunt_geometry import project_shunts
        from .roof_opening_elevations import merge_projected_lines
        units=unit_factor(document)
        depth=source.slab_depth_m
        drawing=_Drawing(lambda p:(_project(p,u,1.),_project(p,d,1.),p[2]))
        draw_level_roof(drawing,roof,f*units,depth,depth,bool(source.slabs))
        project_shunts(drawing,source,f*units,depth,())
        lines=tuple(((a[0]/units,a[1]/units),(b[0]/units,b[1]/units)) for a,b in drawing.visible())
        if source.slabs:
            lines+=project_slabs(document,source.slabs,f,u,d,depth/units,source.slab_openings)
        lines=merge_projected_lines(lines,max(1e-8,_metres(document,1e-6)))
        if not lines: raise ValueError('No se pudo proyectar la cubierta plana.')
        return lines,max(p[1] for ab in lines for p in ab)
    if roof.inclined_slab_m:
        from .isometric import _Drawing
        from .roof_detail import TILE_DEPTH, draw_inclined_roof
        from .roof_rims import wall_faces
        from .roof_shunt_geometry import project_shunts
        from .roof_opening_elevations import merge_projected_lines

        def project(p):
            return _project(p,u,1.),_project(p,d,1.),p[2]
        drawing=_Drawing(project)
        units=unit_factor(document)
        depth=source.slab_depth_m/units
        wall_edges=wall_faces(support,support.factor/f) if support is not None else ()
        draw_inclined_roof(drawing,roof,f,depth,units,wall_edges=wall_edges)
        if support is not None:
            from .roof_support import RoofSoffit,add_extensions
            add_extensions(drawing,support,support.factor,RoofSoffit(roof,f,units),0.)
        project_shunts(drawing,source,f,depth,(),roof_depth=TILE_DEPTH/units,metres_per_unit=units)
        lines=drawing.visible()
        height=max((p[1] for ab in lines for p in ab),default=depth+roof.geometry.max_height*f)
        if extra_masks:
            from .level_roofs import local_masks
            drawing.masks.extend(local_masks(extra_masks,0.,0.,datum_m,units))
            lines=drawing.visible()
        if source.slabs:
            lines=tuple(lines)+project_slabs(document,source.slabs,f,u,d,depth,source.slab_openings)
        lines=merge_projected_lines(lines,max(1e-8,roof.geometry.epsilon*f*8))
        return lines,height if extra_masks else max(p[1] for ab in lines for p in ab)
    if roof.roof_type==5 and roof.openings is not None and roof.geometry.holes:
        # Perforated roofs require the same closed tile skin used by the
        # spatial visibility solver. Independent lower/upper projections
        # can retain a rear edge through a nearer lip of a courtyard.
        from .isometric import _Drawing
        from .level_roofs import draw_level_roof,local_masks
        from .roof_shunt_geometry import project_shunts
        from .roof_detail import TILE_DEPTH
        from .roof_opening_elevations import merge_projected_lines
        units=unit_factor(document);depth=source.slab_depth_m
        drawing=_Drawing(lambda p:(_project(p,u,1.),_project(p,d,1.),p[2]))
        upper={}
        draw_level_roof(drawing,roof,f*units,depth,depth,bool(source.slabs),elevation_finish=clean_finish,finish_edges=upper)
        project_shunts(drawing,source,f*units,depth,(),roof_depth=TILE_DEPTH)
        if extra_masks:drawing.masks.extend(local_masks(extra_masks,0.,0.,datum_m,1.))
        lower=drawing.visible();drawing.lines=upper;finish=drawing.visible()
        def output(lines):return tuple(((a[0]/units,a[1]/units),(b[0]/units,b[1]/units)) for a,b in lines)
        tol=max(1e-8,roof.geometry.epsilon*f*8)
        lines=output(lower)
        if details is None:lines+=output(finish)
        else:details.extend(merge_projected_lines(output(finish),tol))
        if source.slabs:lines+=tuple(project_slabs(document,source.slabs,f,u,d,depth/units,source.slab_openings))
        lines=merge_projected_lines(lines,tol)
        height=max((p[1] for ab in (*lines,*output(finish)) for p in ab),default=depth/units)
        if not lines and not finish and not extra_masks:raise ValueError('No se pudo proyectar la cubierta perforada.')
        return lines,height
    if roof.roof_type==5:
        # Arbitrary convex and supported concave footprints: use exact
        # orthographic visibility, not the rectangular panel shortcut.
        from .roof_detail import TILE_DEPTH, elevation_under_tiles, elevation_detail
        from .roof_opening_elevations import merge_projected_lines
        from .isometric import _Drawing, _prism, roof_with_shunts_elevation
        g=roof.geometry
        a=min(g.eaves,key=lambda p:_project(p,u,1.))
        width=max(_project(p,u,1.) for p in g.eaves)-_project(a,u,1.)
        b=(a[0]+width*u[0],a[1]+width*u[1])
        offset=_project(a,u,f)
        depth=_metres(document,source.slab_depth_m)
        unit=unit_factor(document)*f
        footprints=_corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',1e-7))
        vertical_faces=tuple((tuple(poly),wall.height_m/unit) for wall,poly in zip(source.walls,footprints) if wall.height_m is not None)
        def place(p): return offset+p[0]*f,depth+p[1]*f
        # Do not change the native terminal roof when there are no other
        # roofs. For simple selected roofs, hide native edges behind the
        # additional roofs with true spatial depth, not screen rectangles.
        lower_masks=upper_masks=()
        if extra_masks and not source.walls and not source.slabs:
            from .level_roofs import local_masks
            x0,y0=_project(a,u,unit),_project(a,d,unit)
            z0=datum_m+source.slab_depth_m
            lower_masks=local_masks(extra_masks,x0,y0,z0,unit)
            upper_masks=local_masks(extra_masks,x0,y0,z0+TILE_DEPTH,unit)
        lines=tuple((place(p),place(q)) for p,q in elevation_under_tiles(roof,a,b,unit,vertical_faces,lower_masks,hide_inner=clean_finish))
        if details is not None:
            details.extend((place(p),place(q)) for p,q in elevation_detail(roof,a,b,unit,vertical_faces,upper_masks))
        if source.slabs:
            lines+=tuple(project_slabs(document,source.slabs,f,u,d,depth,source.slab_openings))
        elif depth>0.:
            drawing=_Drawing(lambda p:(_project(p,u,1.),_project(p,d,1.),p[2]))
            from .roof_slab_edges import draw_support,active as active_edges
            if active_edges(roof) or roof.openings is not None:
                draw_support(drawing,roof,f,depth,depth,g.holes,units=unit_factor(document))
            else:
                plan=tuple(tuple(v*f for v in p) for p in g.points)
                holes=tuple(tuple(tuple(v*f for v in p) for p in ring) for ring in g.holes)
                _prism(drawing,plan,0.,depth,holes)
            if lower_masks:
                drawing.masks.extend(local_masks(extra_masks,0.,0.,datum_m,unit_factor(document)))
            lines+=tuple(drawing.visible())
        if source.walls:
            lines=roof_with_shunts_elevation(document,source,u,d,depth,lines)
        lines=merge_projected_lines(lines,max(1e-8,g.epsilon*f*8))
        if not lines and not lower_masks:
            raise ValueError('No se pudo proyectar la cubierta por aleros.')
        # A completely hidden roof is valid in a multi-roof scene. Its
        # nominal level must not depend on which edges happen to be visible.
        height=depth+g.max_height*f
        if not lower_masks:height=max(height,max((p[1] for ab in lines for p in ab),default=depth))
        return lines,height
    # Use the proven dev103 roof and cornice renderer for cardinal rectangular
    # roofs. Refuse an unsupported roof rather than generate a false silhouette.
    if len(roof.edges)!=4:
        raise ValueError('Cubierta no rectangular: utiliza el modo manual de alzados.')
    xs=[_project(p,u,f) for ab in roof.edges for p in ab]
    ds=[_project(p,d,f) for ab in roof.edges for p in ab]
    lo,hi=min(xs),max(xs); near=max(ds)
    eps=max(1e-7,(hi-lo)*1e-7)
    choices=[]
    for i,(a,b) in enumerate(roof.edges):
        xa,xb=_project(a,u,f),_project(b,u,f)
        da,db=_project(a,d,f),_project(b,d,f)
        if abs(min(xa,xb)-lo)<=eps and abs(max(xa,xb)-hi)<=eps and abs(da-near)<=eps and abs(db-near)<=eps:
            choices.append((i,xb<xa))
    if len(choices)!=1:
        raise ValueError('La cubierta no esta alineada con la orientacion elegida. Ajusta el giro del norte o utiliza el modo manual.')
    i,flip=choices[0]
    r=replace(roof,scale=f)
    if details is None and roof.peto is None:
        details=[]
    unit=unit_factor(document)*f
    footprints=_corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',1e-7))
    vertical_faces=tuple((tuple(poly),wall.height_m/unit) for wall,poly in zip(source.walls,footprints))
    depth=_metres(document,source.slab_depth_m)
    tol=max(1e-8,_metres(document,1e-6))
    if source.slabs:
        # Explicit slab takes precedence over the inferred slab/cornice band.
        # Preserve roof geometry above the actual slab top.
        lines=roof_segments(r,[i],(lo,depth),flip,slab_m=0.,document=document,details=details,
                            vertical_faces=vertical_faces,hide_inner=clean_finish)
        lines=merge_horizontal_at(tuple(lines)+project_slabs(document,source.slabs,f,u,d,depth,source.slab_openings),depth,tol)
    else:
        lines=roof_segments(r,[i],(lo,0.),flip,slab_m=source.slab_m,document=document,details=details,
                            vertical_faces=vertical_faces,hide_inner=clean_finish)
    has_coping=roof.peto is not None and roof.peto*f>tol
    if source.walls or has_coping:
        from .isometric import roof_with_shunts_elevation
        lower_lines=lines if roof.peto is None else tuple((a,b) for a,b in lines if max(a[1],b[1])<=depth+eps)
        lines=roof_with_shunts_elevation(document,source,u,d,depth,lower_lines)
    if has_coping and depth>tol:
        # The Shunt projection contributes its own roof edges, including the
        # parapet base. Remove flush joints after combining all linework.
        parapet=parapet_front(source,u,d,tol)
        slab=slab_front(document,source,u,d) if source.slabs else parapet
        lines=remove_horizontal_at(lines,depth,coplanar_intervals(parapet,slab,tol),tol)
    height=max(p[1] for ab in lines for p in ab)
    if roof.peto is None:height=max(height,depth+roof.geometry.max_height*f)
    return lines,height


def stair_occluders(sources, u, d, uf, eps):
    """Opaque faces across the stack, in the same metric datum as the stairs."""
    from .slabs import layers as slab_layers
    from .slab_returns import with_returns
    from .stair_railings import wall_faces
    from .wall_slab_support import for_source

    faces = []
    level = 0.
    for source in sources:
        base = level + source.slab_depth_m
        top = base + source.height_m
        f = source.factor * uf
        support=for_source(source,f,base) if source.walls else None
        if source.roof is None:
            spans, wall_edges = floor_front(source, u, d, eps)
            tops={w.wall_id:base+w.height_m for w in source.walls if w.height_m is not None}
            if support:
                from .isometric import _Drawing,_wall
                drawing=_Drawing(lambda p:(_project(p[:2],u,1.),_project(p[:2],d,1.),p[2]))
                for wall,ring in zip(source.walls,_corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',1e-7))):
                    _wall(drawing,wall,ring,(),f,base,base,tops.get(wall.wall_id,top),None,support=support)
                faces.extend(mask[:5] for mask in drawing.masks)
                pillar_spans,_=floor_front(replace(source,walls=()),u,d,eps)
                faces.extend(wall_faces(pillar_spans,base,top,uf))
            elif tops:
                all_edges,_=floor_front(source,u,d,eps,all_edges=True)
                for low,high,band in wall_bands(all_edges,base,top,tops,1e-7):
                    faces.extend(wall_faces(band,low,high,uf))
            else:
                faces.extend(wall_faces(spans,base,top,uf))
            if not source.slabs and base > level:
                extended={w.wall_id for w in source.walls if w.next_slab}
                faces.extend(wall_faces(_front_spans([e for e in wall_edges if e.wall not in tops or e.wall in extended],eps),level,base,uf))
        elif source.roof.peto is not None:
            spans = parapet_front(source, u, d, eps)
            faces.extend(wall_faces(spans, base, base + source.roof.peto * source.factor * uf, uf))
            if not source.slabs and base > level:
                faces.extend(wall_faces(spans, level, base, uf))
        for slab in with_returns(source.slabs,f,source.slab_openings):
            if slab.grade.kind=='slope':
                from .isometric import _Drawing
                from .slab_grades import draw
                drawing=_Drawing(lambda p:(_project(p[:2],u,1.),_project(p[:2],d,1.),p[2]))
                draw(drawing,slab,f,base,unified=True)
                faces.extend(mask[:5] for mask in drawing.masks)
                continue
            for polygon, _bottom, lower, upper in slab_layers(slab, f):
                # Upper outline is the occluder envelope of a chamfer.
                points = tuple((_project(p, u, f), _project(p, d, f)) for p in polygon)
                spans = []
                for a, b in zip(points, points[1:] + points[:1]):
                    a, b = sorted((a, b))
                    if b[0] - a[0] > eps * uf:
                        spans.append((a[0], b[0], Edge(a[0], b[0], a[1], b[1], '', True)))
                faces.extend(wall_faces(spans, base - lower, base - upper))
        level = top
    return faces


def _segments_above(lines, level):
    for a,b in lines:
        if min(a[1],b[1]) >= level:
            yield a,b
        elif max(a[1],b[1]) > level:
            t = (level-a[1])/(b[1]-a[1])
            edge = (a[0]+t*(b[0]-a[0]),level)
            yield (edge,b) if a[1] < level else (a,edge)


def _block_above(block, level):
    symbol = block.symbol
    # Crop in symbol coordinates so the INSERT keeps its scale and layer.
    cut = (level-block.y)/block.scales[1]
    segments = tuple(symbol.segments())
    is_railing = isinstance(symbol,RailSymbol)
    if all(p[1] >= cut for ab in segments for p in ab) and (
            not is_railing or all(bottom >= cut for _,bottom,_,_ in symbol.glass)):
        return block
    suffix = hashlib.sha256(cut.hex().encode('ascii')).hexdigest()[:16]
    name = symbol.name+'_TER_'+suffix
    if is_railing:
        strokes = tuple(_segments_above(symbol.strokes,cut))
        fine = tuple(_segments_above(symbol.fine,cut))
        glass = tuple((left,max(bottom,cut),right,top) for left,bottom,right,top in symbol.glass if top > cut)
        if not (strokes or fine or glass):
            return None
        cropped = replace(symbol,name=name,strokes=strokes,fine=fine,glass=glass)
    else:
        shapes = tuple((ab,False) for ab in _segments_above(segments,cut))
        if not shapes:
            return None
        cropped = replace(symbol,name=name,shapes=shapes)
    return replace(block,symbol=cropped)


def build_views(document, sources, orientations, north_angle=0., *, detailed=True, library=None,
                terrain_m=None, basements=0):
    if not sources or sources[0].roof is not None:
        raise ValueError('Selecciona al menos una planta antes de la cubierta.')
    if any(s.roof is not None for s in sources[:-1]):
        raise ValueError('La cubierta debe ser el ultimo nivel.')
    if len({s.key for s in sources})!=len(sources):
        raise ValueError('Hay referencias repetidas.')
    from .managed_zones import load_zoned_building
    building=load_zoned_building(document,sources)
    if building is not None:
        from .independent_views import build_project_views
        return build_project_views(document,building,orientations,north_angle,terrain_m=terrain_m)
    from .wall_top import resolve_stacked
    sources=resolve_stacked(sources)
    # Ground floor has no inferred slab: only an explicit one is drawn.
    # Keep the other levels and their fallback depths unchanged.
    roof_sources=tuple(sources)
    sources=list(sources)
    if not basements and not sources[0].slabs:
        sources[0]=replace(sources[0],slab_m=0.)
    views=[]; placements=[]; finish=[]; hatch=[]; offsets=[]; x=0.; gap=_metres(document,2.)
    if detailed and library is None: library=Library()
    if not detailed: library=None
    uf=unit_factor(document)
    label_gap=max(_metres(document,.55),text_height(document,text_type='heading')/2+_metres(document,.20))
    start_z = (-sum(s.slab_depth_m for s in sources[:basements+1])
               -sum(s.height_m for s in sources[:basements])) if basements else 0.
    terrain_z = None if terrain_m is None else _metres(
        document, (-start_z if basements else sources[0].slab_depth_m) + terrain_m)
    terrain_extension = _metres(document, 1.)
    has_stairs=any(source.stairs or source.spirals for source in sources if source.roof is None)
    for orientation in orientations:
        lines=[]; view_blocks=[]; view_finish=[]; y=0.
        u,d=basis(orientation,north_angle)
        eps=max(1e-8,_metres(document,1e-6))
        masks=stair_occluders(sources,u,d,uf,eps) if has_stairs else ()
        stair_lines=[]
        # Keep the native facade path unchanged when no opaque addition can
        # cover it. With a roof/peto, recover the supporting depth per floor.
        clip_facade=any(s.roof is not None or s.roofs or any(r.kind=="peto" for r in s.railings) for s in sources)
        facade_masks=()
        if clip_facade:
            from .elevation_occlusion import masks_by_level,clip_line
            roof_supports=[];peto_masks=[]
            support_masks,_,facade_masks=masks_by_level(sources,uf,u,d,roof_supports=roof_supports,peto_masks=peto_masks,rail_support=False)
        other_roofs=()
        if any(s.roofs or any(r.kind=="peto" for r in s.railings) for s in sources) and any(s.roof is not None for s in sources):
            from .isometric import _Drawing
            from .level_roofs import additional_masks
            drawing=_Drawing(lambda p:(_project(p,u,1.),_project(p,d,1.),p[2]))
            other_roofs=additional_masks(drawing,roof_sources,uf,[s.slab_depth_m for s in sources],include_petos=True)
        joints=[() for _ in sources]
        for i in range(1,len(sources)):
            previous,current=sources[i-1],sources[i]
            if previous.roof is None and (current.slabs or (current.roof is not None and current.roof.peto is not None
                    and (current.slab_m>0 or current.roof.peto>0))):
                # A wall shorter than the clear storey may be flush with
                # the slab in plan but leaves an opening beneath its soffit.
                below,_=floor_front(previous,u,d,eps,ceiling=True)
                front=slab_front(document,current,u,d,bottom=True) if current.slabs else parapet_front(current,u,d,eps)
                joints[i]=coplanar_intervals(below,front,eps)
        for index,source in enumerate(sources):
            local=[];opening_lines=[]
            if source.roof is not None:
                roof_finish=[]
                part,height=roof_lines(document,source,orientation,north_angle,details=roof_finish,
                                       support=sources[index-1] if index else None,
                                       extra_masks=other_roofs,datum_m=y*uf)
                finish_here=tuple(((a[0],a[1]+y),(b[0],b[1]+y)) for a,b in roof_finish)
                if peto_masks:
                    finish_here=tuple(ab for line in finish_here for ab in clip_line(line,roof_supports[index],peto_masks,uf))
                view_finish.extend(finish_here)
                part=remove_horizontal_at(part,0.,joints[index],eps)
                if source.railings:
                    # Walkable flat roof or solid petos beside a pitched roof.
                    # Walkable flat roof: railings start at the upper slab face.
                    # The front parapet hides only their lower, occluded portion.
                    u,d=basis(orientation,north_angle); f=source.factor
                    xs=[_project(p,u,f) for ab in source.roof.edges for p in ab]
                    depths=[_project(p,d,f) for ab in source.roof.edges for p in ab]
                    lo,hi=min(xs),max(xs); near=max(depths)
                    peto=(source.roof.peto or 0.)*f
                    spans=((lo,hi,Edge(lo,hi,near,near,'peto',True)),) if peto>0 else ()
                    rail=project_railings(document,source.railings,f,u,d,spans,
                                          base=_metres(document,source.slab_depth_m),occluder_height=peto,opaque_masks=facade_masks,datum_m=y*uf)
                    if rail is not None: local.append(rail)
            else:
                raised_ceiling=()
                next_roof=sources[index+1] if index+1<len(sources) else None
                if next_roof and next_roof.roof and next_roof.roof.inclined_slab_m:
                    from .roof_support import RoofSoffit,support_keys
                    soffit=RoofSoffit(next_roof.roof,next_roof.factor,uf)
                    front,_=floor_front(source,u,d,eps,ceiling=True)
                    raised_ceiling=tuple(soffit.raised_front(front,
                        lambda x,y:(x*u[0]+y*d[0],x*u[1]+y*d[1]),support_keys(source),eps))
                if source.roofs:
                    from .level_roofs import joins_ceiling
                    from .roof_support import RoofSoffit,support_keys
                    for roof in source.roofs:
                        if joins_ceiling(roof):
                            front,_=floor_front(source,u,d,eps,ceiling=True)
                            soffit=RoofSoffit(roof,source.factor,uf)
                            raised_ceiling+=tuple(soffit.raised_front(front,
                                lambda x,y:(x*u[0]+y*d[0],x*u[1]+y*d[1]),support_keys(source),eps))
                part,height=floor_lines(document,source,orientation,north_angle,library=library,blocks=local,
                    lower_joint=joints[index],upper_joint=joints[index+1] if index+1<len(sources) else (),
                    raised_ceiling=raised_ceiling,opaque_masks=facade_masks,datum_m=y*uf,opening_lines=opening_lines)
            if source.roof is None and source.stairs:
                from .intelligent_stairs import elevation_lines
                from .stair_slab_levels import resolve
                rise=source.height_m+sources[index+1].slab_depth_m if index+1<len(sources) else 0.
                stair_base=y*uf+source.slab_depth_m
                stairs=tuple(stair for stair in source.stairs if not stair.uses_slab_levels)
                if rise>0.:
                    stairs=tuple(replace(stair,rise_m=0.) for stair in stairs)
                projected=elevation_lines(stairs,source.factor*uf,u,d,stair_base,rise,masks)
                for stair in source.stairs:
                    if stair.uses_slab_levels:
                        resolved,base_z=resolve(source,stair,source.factor*uf,stair_base,floor_rise=rise)
                        projected.extend(elevation_lines((resolved,),source.factor*uf,u,d,base_z,resolved.rise_m,masks))
                stair_lines.extend(((a[0]/uf,a[1]/uf),(b[0]/uf,b[1]/uf)) for a,b in projected)
            if source.roof is None and source.spirals:
                from .intelligent_stairs import projected_lines
                from .spiral_stairs import projection, rise_for
                from .spiral_railings import rail_components
                from .stair_railings import project_components

                def project(p, z):
                    return _project(p, u, 1.), _project(p, d, 1.), z

                height = rise_for(sources, index)
                factor = source.factor * uf
                base = y * uf + source.slab_depth_m
                for spiral in source.spirals:
                    volume = projection(spiral, factor, base, height, project)
                    strokes = projected_lines(volume, masks)
                    _, rails = project_components(rail_components(spiral, factor, base, height),
                                                  project, (*masks, *volume[1]))
                    stair_lines.extend(((a[0]/uf, a[1]/uf), (b[0]/uf, b[1]/uf))
                                       for a,b in (*strokes, *rails))

            shifted_part=tuple(((a[0],a[1]+y),(b[0],b[1]+y)) for a,b in part)
            shifted_blocks=tuple(b.shifted(0,y) for b in local)
            if clip_facade and source.roof is None:
                shifted_part=tuple(ab for line in shifted_part for ab in clip_line(line,support_masks[index],facade_masks,uf))
            elif clip_facade and peto_masks:
                shifted_part=tuple(ab for line in shifted_part for ab in clip_line(line,roof_supports[index],peto_masks,uf))
            # Opening and railing primitives have already been clipped at their
            # actual depth. Do not recover depth again from unrelated supports.
            lines.extend(shifted_part)
            lines.extend(((a[0],a[1]+y),(b[0],b[1]+y)) for a,b in opening_lines)
            view_blocks.extend(shifted_blocks)
            # Avoid overlapping floor/ceiling edges at the common level seam
            # only when using the new explicit slab geometry.
            if index and (source.slabs or sources[index-1].slabs):
                lines=list(merge_horizontal_at(lines,y,max(1e-8,_metres(document,1e-6))))
            y+=height
        lines.extend(stair_lines)
        if any(source.roofs for source in sources):
            from .level_roofs import elevation_roofs
            lines.extend(elevation_roofs(document,roof_sources,u,d))
        # Fine tile strokes and true parapet contacts, depth-tested in the
        # common metric building geometry, not a 2D silhouette overlay.
        from .view_details import details as spatial_details
        from .isometric import _Drawing
        seams=[]
        contacts,tiles=spatial_details(document,_Drawing(lambda p:(_project(p,u,1.),_project(p,d,1.),p[2])),
                                       sources,uf,[s.slab_depth_m for s in sources],placement_sources=roof_sources,
                                       seams_out=seams,flush_slabs=True)
        lines.extend(((a[0]/uf,a[1]/uf),(b[0]/uf,b[1]/uf)) for a,b in contacts)
        view_hatch=tuple(((a[0]/uf,a[1]/uf),(b[0]/uf,b[1]/uf)) for a,b in tiles)
        if seams:
            from .flush_junctions import MASONRY_ALIGNMENT_M,trim,trim_block
            local_seams=tuple(((a[0]/uf,a[1]/uf),(b[0]/uf,b[1]/uf)) for a,b in seams)
            seam_tol=MASONRY_ALIGNMENT_M/uf
            lines=[ab for line in lines for ab in trim(line,local_seams,seam_tol)]
            view_blocks=[b for block in view_blocks if (b:=trim_block(block,local_seams,seam_tol)) is not None]
        bounds=lines+[ab for b in view_blocks if b.layer==RAILING_LAYER for ab in b.segments()]
        if not bounds:
            raise ValueError('No hay geometría visible para este alzado.')
        lo=min(p[0] for ab in bounds for p in ab); hi=max(p[0] for ab in bounds for p in ab)
        shifted=tuple(((a[0]+x-lo,a[1]),(b[0]+x-lo,b[1])) for a,b in lines)
        label_z = -label_gap
        if terrain_z is not None:
            terrain_bounds = lines + view_finish + [ab for block in view_blocks for ab in block.segments()]
            left = min(p[0] for ab in terrain_bounds for p in ab) + x - lo - terrain_extension
            right = max(p[0] for ab in terrain_bounds for p in ab) + x - lo + terrain_extension
            shifted = remove_horizontal_at(_segments_above(shifted,terrain_z),terrain_z,[(left,right)],eps)
            shifted += (((left, terrain_z), (right, terrain_z)),)
            view_finish = tuple(_segments_above(view_finish,terrain_z))
            view_hatch = tuple(_segments_above(view_hatch,terrain_z))
            view_blocks = [clipped for block in view_blocks if (clipped := _block_above(block,terrain_z)) is not None]
            label_z = min(label_z, terrain_z - label_gap)
        offsets.append(x)
        delta=_metres(document,start_z)
        views.append((orientation,tuple(((a,z+delta),(b,w+delta)) for (a,z),(b,w) in shifted),
                      (x+(hi-lo)/2,label_z+delta)))
        placements.extend(b.shifted(x-lo,delta) for b in view_blocks)
        finish.extend(((a[0]+x-lo,a[1]+delta),(b[0]+x-lo,b[1]+delta)) for a,b in view_finish)
        hatch.extend(((a[0]+x-lo,a[1]+delta),(b[0]+x-lo,b[1]+delta)) for a,b in view_hatch)
        x+=hi-lo+gap
        if terrain_z is not None:
            x += 2 * terrain_extension
    result=Views(views,placements,library.warnings.items() if library else (),roof_details=finish,roof_hatches=hatch)
    result.offsets=tuple(offsets)
    return result


def preview(views, point):
    x,y=point
    lines=tuple(((a[0]+x,a[1]+y),(b[0]+x,b[1]+y)) for _,lines,_ in views for a,b in lines)
    lines+=tuple(((a[0]+x,a[1]+y),(b[0]+x,b[1]+y)) for a,b in (*getattr(views,'roof_details',()),*getattr(views,'roof_hatches',())))
    return lines+tuple(ab for b in getattr(views,'blocks',()) for ab in b.shifted(x,y).segments())


class AddAutomaticElevations(RoofDetailLayer, AddElevationCommand):
    name='Crear alzados automaticos por plantas'
    touches_blocks=True
    def __init__(self, document, views, insertion):
        _check_modelspace(document)
        self._drawing=document.doc; self.space(document)
        if ELEVATION_LAYER in document.doc.layers and document.doc.layers.get(ELEVATION_LAYER).is_locked():
            raise ValueError('La capa ARQ-ALZADOS esta bloqueada.')
        dx,dy=insertion
        self.placement_lines=tuple(tuple(_new_line(document,(a[0]+dx,a[1]+dy),(b[0]+dx,b[1]+dy))
                                         for a,b in lines) for _,lines,_ in views)
        self.entities=[e for group in self.placement_lines for e in group]
        for a,b in getattr(views,'roof_details',()):
            detail=_new_line(document,(a[0]+dx,a[1]+dy),(b[0]+dx,b[1]+dy))
            detail.dxf.layer=ROOF_DETAIL
            detail.dxf.color=ELEVATION_COLOR
            self.entities.append(detail)
        from .roof_detail import HATCH_LAYER,LINEWEIGHT
        for a,b in getattr(views,'roof_hatches',()):
            detail=_new_line(document,(a[0]+dx,a[1]+dy),(b[0]+dx,b[1]+dy))
            detail.dxf.layer=HATCH_LAYER;detail.dxf.color=9;detail.dxf.lineweight=LINEWEIGHT
            self.entities.append(detail)
        self._symbols={}
        self._created_blocks=set()
        # Generated views are plain editable geometry, not blocks:
        # carpentry and railing symbols are exploded into lines/hatches.
        for b in getattr(views,'blocks',()):
            layer=b.layer or ELEVATION_LAYER
            for a,bb in b.segments():
                e=_new_line(document,(a[0]+dx,a[1]+dy),(bb[0]+dx,bb[1]+dy))
                e.dxf.layer=layer
                self.entities.append(e)
            for l,r,bot,top in b.glass_rectangles():
                hatch=Hatch.new(dxfattribs={'layer':layer,'color':5})
                hatch.set_solid_fill(rgb=(128,191,247))
                hatch.transparency=.20
                hatch.paths.add_polyline_path(
                    ((l+dx,bot+dy),(r+dx,bot+dy),(r+dx,top+dy),(l+dx,top+dy)),is_closed=True)
                self.entities.append(hatch)
        label_height=text_height(document,text_type='heading')
        self.placement_titles=[]
        for orientation,_,(x,y) in views:
            e=Text.new(dxfattribs={'text':'ALZADO '+orientation.upper(),
                                   'height':label_height,'layer':LABEL_LAYER,'color':256})
            from ezdxf.enums import TextEntityAlignment
            e.set_placement((x+insertion[0],y+insertion[1]),align=TextEntityAlignment.MIDDLE_CENTER)
            self.entities.append(e)
            self.placement_titles.append(e)
        self._created_layer=False; self._applied=False
        self._created_label_layer=False
        self._needs_railing_layer=any(b.layer==RAILING_LAYER for b in getattr(views,'blocks',()))
        self._created_railing_layer=False


    def _remove_created_blocks(self, document):
        for name in tuple(self._created_blocks):
            try:
                if name in document.doc.blocks: document.doc.blocks.delete_block(name,safe=True)
                self._created_blocks.discard(name)
            except ezdxf.DXFError:
                # An independent reference may still use the definition.
                pass

    def _remove_label_layer(self, document):
        drawing = document.doc
        if (self._created_label_layer and LABEL_LAYER in drawing.layers
                and drawing.header.get('$CLAYER', '0').upper() != LABEL_LAYER
                and not any(e.dxf.get('layer', '0').upper() == LABEL_LAYER
                            for block in drawing.blocks for e in block)):
            drawing.layers.remove(LABEL_LAYER)
            self._created_label_layer=False

    def do(self, document):
        self._check(document)
        if self._applied: raise ValueError('El alzado ya esta insertado.')
        try:
            layers = document.doc.layers
            if LABEL_LAYER not in layers:
                layers.add(LABEL_LAYER,color=LABEL_COLOR,lineweight=LAYER_LINEWEIGHTS[LABEL_LAYER])
                self._created_label_layer=True
            elif layers.get(LABEL_LAYER).is_locked():
                raise ValueError('Capa bloqueada: '+LABEL_LAYER)
            if self._needs_railing_layer:
                self._created_railing_layer |= ensure_railing_layer(document.doc)
            for name,symbol in self._symbols.values():
                if name not in document.doc.blocks:
                    symbol.define(document.doc,name)
                    self._created_blocks.add(name)
                elif name not in self._created_blocks:
                    raise ValueError('El nombre de un bloque de alzado ya esta ocupado.')
            super().do(document)
        except Exception:
            self._remove_created_blocks(document)
            if self._created_railing_layer: remove_railing_layer(document.doc)
            self._remove_label_layer(document)
            raise

    def undo(self, document):
        super().undo(document)
        self._remove_created_blocks(document)
        if self._created_railing_layer: remove_railing_layer(document.doc)
        self._remove_label_layer(document)
