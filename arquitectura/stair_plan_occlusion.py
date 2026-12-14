# SPDX-License-Identifier: GPL-3.0-or-later
"""Hide covered parts of catalogue stairs, using editable DXF insertions."""
from dataclasses import dataclass, replace
from functools import cached_property
import math
from uuid import uuid4

from ezdxf import bbox, reorder
from ezdxf.math import arc_angle_span_deg

from core.commands import Command
from .intelligent_stairs import APPID as MODEL, add, dot, mul, panels, riser_count, stair_from_tags, sub
from .roof_openings import cuts
from .roofs import _contains
from .roomdetect import _visible
from .planar_geometry import EPS, merge
from .spiral_stairs import APPID as SPIRAL, PLAN_APPID as SPIRAL_2D, plan_geometry, radial, spiral_data
from .stair_plan import APPID as PLAN, plan_stair_data, projected_stair_style
from . import stair_slab_masks
from .stair_winders import division_count

APPID = 'INGECAD_ARCH_STAIR_OCCLUSION'
STAIR_APPIDS = (MODEL, PLAN, SPIRAL, SPIRAL_2D)
ARCHIVE_LAYER = 'ARQ-ESCALERAS-ORIGINAL'


def original_geometry(block):
    """Unclipped strokes travel with a copied or exported display block."""
    if not block.block_record.has_xdata(APPID):
        return tuple(block)
    geometry=[]
    for entity in block:
        if entity.has_xdata(APPID):
            _,layer,invisible=entity.get_xdata(APPID)
            copy=entity.copy()
            copy.discard_xdata(APPID)
            copy.dxf.layer=layer.value
            copy.dxf.invisible=invisible.value
            geometry.append(copy)
    return tuple(geometry)


def _original_block(block):
    if block.block_record.has_xdata(APPID):
        data=block.block_record.get_xdata(APPID)
        if len(data)>1:
            original=block.doc.blocks.get(data[1].value)
            if original is not None and not original.block_record.has_xdata(APPID):
                return original
    return None


def _xy(p):
    return p[0],p[1]


def _bbox(points):
    xs,ys=zip(*points)
    return min(xs),min(ys),max(xs),max(ys)


def _overlap(a,b):
    return a[0]<=b[2]+EPS and b[0]<=a[2]+EPS and a[1]<=b[3]+EPS and b[1]<=a[3]+EPS


def _clip_half(ring, a, b, keep):
    normal = (a[1]-b[1],b[0]-a[0])
    sign = 1. if dot(sub(keep,a),normal)>=0. else -1.
    result=[]
    for p,q in zip(ring,ring[1:]+ring[:1]):
        v,w = sign*dot(sub(p,a),normal),sign*dot(sub(q,a),normal)
        if v>=0.:
            result.append(p)
        if (v<0.<w) or (w<0.<v):
            result.append(add(p,mul(sub(q,p),v/(v-w))))
    return tuple(result)


def _regular_rings(insert, block, geometry, *, opaque_only=True):
    record = block.block_record
    if record.has_xdata(PLAN):
        stair,variant,cut = plan_stair_data(insert,record)
    else:
        stair = stair_from_tags(insert,record.get_xdata(MODEL))
        variant,cut = projected_stair_style(record,stair) or ('complete',None)
    limit = math.inf
    if variant == 'start' and opaque_only:
        flight,index=cut
        patterns=(stair.landing_pattern,stair.exit_landing_pattern)[:flight]
        previous=sum(n+1 for _,_,n,_ in stair.flights[:flight])
        previous+=sum(division_count(p)-1 for p in patterns if p is not None)
        limit=(previous+index+1)/riser_count(stair)
        marker=next((line for line in geometry if line.dxftype()=='LINE' and line.dxf.color==7),None)
    # Use unit total rise to locate the cut tread in the existing model
    # footprint. An explicitly configured physical rise is irrelevant here.
    for ring,z,_ in panels(replace(stair,rise_m=0.),0.,1.):
        if z>limit+EPS:
            continue
        if abs(z-limit)<=EPS and marker is not None:
            a,b=(stair.point(_xy(p)) for p in (marker.dxf.start,marker.dxf.end))
            ring=_clip_half(ring,a,b,stair.point(stair.flights[cut[0]][0]))
        if len(ring)>=3:
            yield ring


def _spiral_rings(insert, *, opaque_only=True):
    spiral=spiral_data(insert.doc,insert)
    if not opaque_only:
        yield from (ring for _,ring in spiral.tread_rings(facets=True))
        return
    settings=spiral.settings
    _,arcs=plan_geometry(settings,spiral.bearing,spiral.factor,spiral.landing)
    outer=settings.radius_m/spiral.factor
    # The visible outside arc describes exactly which turns are opaque.
    for radius,start,end,color,hidden in arcs:
        if radius!=outer or hidden:
            continue
        # Tangents include the circular edge itself, so coincident arcs on
        # the lower stair are hidden too. Bound the polygon error to 0.1 mm.
        max_step=2.*math.acos(1./(1.+.0001/settings.radius_m))
        count=max(1,math.ceil((end-start)/max_step))
        step=(end-start)/count
        corner=radius/math.cos(step/2.)
        ring=((0.,0.),radial(radius,start),
              *(radial(corner,start+(i+.5)*step) for i in range(count)),
              radial(radius,end))
        yield tuple(map(spiral.point,ring))
    yield spiral.post()
    if settings.variant=='arrival' and spiral.landing:
        for i,ring in spiral.tread_rings(facets=True):
            if i==settings.steps:
                yield ring


def _entities(document):
    drawing=document.doc
    if not any(appid in drawing.appids for appid in STAIR_APPIDS):
        return ()
    layout=drawing.modelspace()
    candidates=[]
    for insert in layout.query('INSERT'):
        block=insert.block()
        if block is not None and any(block.block_record.has_xdata(appid) for appid in STAIR_APPIDS):
            candidates.append(insert)
    ordered=reorder.ascending(candidates,layout.get_redraw_order())
    return tuple(sorted(ordered,key=lambda e:e.ocs().to_wcs(e.dxf.insert).z))


@dataclass(frozen=True)
class Mask:
    ring: tuple
    holes: tuple = ()
    covered: tuple = ()

    @cached_property
    def boundary(self):
        return _bbox(self.ring)

    @cached_property
    def boundaries(self):
        return ((self.boundary,self.ring),*((_bbox(hole),hole) for hole in self.holes),
                *(row for mask in self.covered for row in mask.boundaries))

    def contains(self, point):
        return (_contains(self.ring,point,EPS)
                and not any(_contains(hole,point,EPS) for hole in self.holes)
                and not any(mask.contains(point) for mask in self.covered))

    def transform(self, point):
        return Mask(tuple(map(point,self.ring)),tuple(tuple(map(point,hole)) for hole in self.holes),
                    tuple(mask.transform(point) for mask in self.covered))


def _outside_intervals(events, point, masks):
    events=sorted(set(events))
    return merge((a,b) for a,b in zip(events,events[1:])
                 if b-a>EPS and not any(mask.contains(point((a+b)/2)) for mask in masks))


def _line_parts(line, masks, rings):
    a,b=map(_xy,(line.dxf.start,line.dxf.end))
    vector=sub(b,a)
    point=lambda t:add(a,mul(vector,t))
    spans=_outside_intervals(cuts(a,b,rings,EPS),point,masks)
    return spans,point


def _arc_parts(arc,masks,rings):
    center=_xy(arc.dxf.center)
    radius=arc.dxf.radius
    start=math.radians(arc.dxf.start_angle)
    span=math.radians(arc_angle_span_deg(arc.dxf.start_angle,arc.dxf.end_angle))
    if radius<=EPS or span<=EPS:
        return [(0.,1.)],start,span
    events=[0.,1.]
    for ring in rings:
        for a,b in zip(ring,ring[1:]+ring[:1]):
            delta=sub(b,a);offset=sub(a,center);length=dot(delta,delta)
            if length<=EPS**2:
                continue
            station=-dot(offset,delta)/length
            distance=math.dist(add(offset,mul(delta,station)),(0.,0.))
            if distance>radius:
                continue
            half=math.sqrt(max(0.,radius**2-distance**2)/length)
            for t in (station-half,station+half):
                if 0.<=t<=1.:
                    x,y=add(offset,mul(delta,t))
                    angle=(math.atan2(y,x)-start)%math.tau
                    if EPS<angle<span-EPS:
                        events.append(angle/span)
    def point(t):
        angle=start+span*t
        return add(center,(radius*math.cos(angle),radius*math.sin(angle)))
    return _outside_intervals(events,point,masks),start,span


def _clip_block(geometry, masks):
    output=[];changed=False
    for entity in geometry:
        kind=entity.dxftype()
        if kind not in ('LINE','ARC'):
            output.append(entity)
            continue
        box=bbox.extents((entity,),fast=True)
        boundary=(*_xy(box.extmin),*_xy(box.extmax))
        active=[mask for mask in masks if _overlap(boundary,mask.boundary)]
        if not active:
            output.append(entity)
            continue
        rings=tuple(dict.fromkeys(ring for mask in active for box,ring in mask.boundaries
                                 if _overlap(boundary,box)))
        if kind=='LINE':
            spans,point=_line_parts(entity,active,rings)
        else:
            spans,start,sweep=_arc_parts(entity,active,rings)
        if spans==[(0.,1.)]:
            output.append(entity)
            continue
        changed=True
        for a,b in spans:
            part=entity.copy()
            if kind=='LINE':
                part.dxf.start,part.dxf.end=point(a),point(b)
            else:
                part.dxf.start_angle=math.degrees(start+sweep*a)%360.
                part.dxf.end_angle=math.degrees(start+sweep*b)%360.
            output.append(part)
    return tuple(output) if changed else None


@dataclass(frozen=True)
class Replacement:
    insert: object
    block: object
    original: object | None
    geometry: tuple
    contents: tuple | None


def _graphics(entities):
    return tuple((e.dxftype(),{key:value for key,value in e.dxf.all_existing_dxf_attribs().items()
                              if key not in ('handle','owner')}) for e in entities)


def changes(document, entities, slab_elements=None):
    drawing=document.doc
    if not entities:
        return
    if slab_elements is None:
        slab_elements=stair_slab_masks.elements(drawing)
    slabs,standalone=stair_slab_masks.footprints(drawing,slab_elements)
    if len(entities)<2 and not (slabs or standalone or entities[0].block().block_record.has_xdata(APPID)):
        return
    upper=[]
    for insert in reversed(entities):
        current=insert.block()
        trimmed=current.block_record.has_xdata(APPID)
        original=_original_block(current) if trimmed else current
        geometry=tuple(original) if original is not None else original_geometry(current)
        matrix=insert.matrix44()
        if not _visible(drawing,insert) or insert.mcount!=1 or any(
                abs(matrix.transform_direction(axis).z)>EPS for axis in ((1,0,0),(0,1,0))):
            if trimmed:
                yield Replacement(insert,current,original,geometry,None)
            continue
        extent=bbox.extents(geometry,fast=True)
        if not extent.has_data:
            continue
        world=_bbox(tuple(_xy(matrix.transform((x,y,0.))) for x in (extent.extmin.x,extent.extmax.x)
                          for y in (extent.extmin.y,extent.extmax.y)))
        z=matrix.transform((0,0,0)).z
        spiral=any(current.block_record.has_xdata(key) for key in (SPIRAL,SPIRAL_2D))
        rings_for=lambda opaque: (_spiral_rings(insert,opaque_only=opaque) if spiral else
                                  _regular_rings(insert,current,geometry,opaque_only=opaque))
        try:
            cover=tuple(Mask(ring,holes) for ring,holes in
                        stair_slab_masks.masks(rings_for(False),world,z,slabs,standalone))
        except (ValueError,TypeError,IndexError,ArithmeticError):
            cover=()
        overlapping=[*cover,*(mask for mask in upper if _overlap(world,mask.boundary))]
        contents=None
        if overlapping:
            inverse=matrix.copy()
            try:
                inverse.inverse()
            except ZeroDivisionError:
                continue
            contents=_clip_block(geometry,[mask.transform(lambda p:_xy(inverse.transform((*p,z))))
                                           for mask in overlapping])
        if contents is not None:
            if not trimmed or _graphics(contents)!=_graphics(e for e in current if not e.has_xdata(APPID)):
                yield Replacement(insert,current,original,geometry,contents)
        elif trimmed:
            yield Replacement(insert,current,original,geometry,None)
        try:
            rings=tuple(rings_for(True))
        except (ValueError,TypeError,IndexError,ArithmeticError):
            continue
        upper.extend(Mask(ring,covered=tuple(mask for mask in cover if _overlap(_bbox(ring),mask.boundary)))
                     for ring in rings)


class RefreshStairOcclusion(Command):
    name = 'Actualizar superposición de escaleras'
    needs_regen = touches_blocks = True

    def __init__(self, replacements):
        self.replacements=tuple(replacements)
        self.before=tuple(r.insert.dxf.name for r in self.replacements)
        self.after=None

    def do(self, document):
        drawing=document.doc
        if self.after is None:
            names=[];created=[]
            try:
                for row in self.replacements:
                    if row.contents is None and row.original is not None:
                        names.append(row.original.name)
                        continue
                    target=drawing.blocks.new('ARQ_ESCALERA_VISTA_'+uuid4().hex,
                                              base_point=row.block.block.dxf.base_point)
                    created.append(target.name)
                    for appid,tags in row.block.block_record.xdata.data.items():
                        if appid!=APPID:
                            target.block_record.set_xdata(appid,tags[1:])
                    for entity in row.geometry if row.contents is None else row.contents:
                        target.add_entity(entity.copy())
                    if row.contents is not None:
                        if APPID not in drawing.appids:
                            drawing.appids.new(APPID)
                        if ARCHIVE_LAYER not in drawing.layers:
                            layer=drawing.layers.new(ARCHIVE_LAYER,dxfattribs={'plot':0})
                            layer.off()
                        target.block_record.set_xdata(APPID,[(1000,'stair-plan-v1'),
                                                            (1000,row.original.name if row.original is not None else '')])
                        for entity in row.geometry:
                            archive=entity.copy()
                            archive.set_xdata(APPID,[(1000,'original'),(1000,entity.dxf.layer),
                                                     (1070,entity.dxf.get('invisible',0))])
                            archive.dxf.layer=ARCHIVE_LAYER
                            archive.dxf.invisible=1
                            target.add_entity(archive)
                    names.append(target.name)
            except Exception:
                for name in created:
                    drawing.blocks.delete_block(name,safe=False)
                raise
            self.after=tuple(names)
        for row,name in zip(self.replacements,self.after):
            row.insert.dxf.name=name
        document.blocks_revision+=1
        document.dirty=True

    def undo(self, document):
        for row,name in zip(self.replacements,self.before):
            row.insert.dxf.name=name
        document.blocks_revision+=1
        document.dirty=True


def _state(document,entities):
    return tuple((e.dxf.handle,e.dxf.name,tuple(e.matrix44()),e.mcount,_visible(document.doc,e)) for e in entities)


class StairOcclusionReactor:
    def before(self, document):
        entities=_entities(document)
        elements=stair_slab_masks.elements(document.doc) if entities else ((),())
        return _state(document,entities),stair_slab_masks.signature(*elements)

    def react(self, document, before):
        entities=_entities(document)
        elements=stair_slab_masks.elements(document.doc) if entities else ((),())
        if (_state(document,entities),stair_slab_masks.signature(*elements))==before:
            return None
        replacements=tuple(changes(document,entities,elements))
        return RefreshStairOcclusion(replacements) if replacements else None


REACTOR = StairOcclusionReactor()


def sync_opened(document):
    edits=tuple(changes(document,_entities(document)))
    if edits:
        RefreshStairOcclusion(edits).do(document)
    return bool(edits)
