# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit selection of railing paths and slab opening footprints in 2D."""
import math
from ezdxf.entities import LWPolyline
from ezdxf.math import Matrix44
from ezdxf.math.transformtools import NonUniformScalingError
from .annotations import unit_factor
from .dimension_xrefs import placed_drawings, visible, _segment_distance, planar_matrix
from .roomdetect import _local_curve, _primitives
from .railings import APPID as RAILING, PREFIX, railing_data
from .slab_openings import APPID as OPENING, MARK, CURVED_MARK


def _outline(doc, entity, outer=None):
    if entity.dxftype()!='INSERT':return None
    if not entity.has_xdata(RAILING) and not entity.has_xdata(OPENING) and not entity.dxf.name.startswith(PREFIX):return None
    matrix=entity.matrix44()
    if outer is not None:matrix=Matrix44.chain(matrix,outer)
    if not planar_matrix(matrix):return None
    outline=LWPolyline.new()
    if entity.has_xdata(OPENING):
        tags=entity.get_xdata(OPENING)
        mark=next((t.value for t in tags if t.code==1000),None)
        values=[float(t.value) for t in tags if t.code==1040]
        if mark==MARK:
            rows=[(x,y,0.) for x,y in zip(values[::2],values[1::2])]
        elif mark==CURVED_MARK:
            rows=list(zip(values[::3],values[1::3],values[2::3]))
        else:return None
        if len(rows)<2:return None
        kind='opening';pad=0.;outline.closed=True
    else:
        factor=unit_factor(doc)
        rail=railing_data(entity,entity.block(),factor)
        if rail is None:return None
        rows=[(*p,b) for p,b in zip(rail.points,(*(rail.bulges or (0.,)*(len(rail.points)-1)),0.))]
        kind='railing'
        pad=rail.width_m/factor/2*max(matrix.transform_direction((1,0,0)).magnitude,matrix.transform_direction((0,1,0)).magnitude)
    outline.set_points(rows,format='xyb');outline.transform(matrix)
    outline=_local_curve(outline,(0.,0.))
    return kind,outline,pad


def _distance(outline,point):
    # Only an explicit pick near a real contour counts, not arbitrary interiors.
    result=[]
    for edge in _primitives([outline]):
        if edge.dxftype()=='LINE':
            result.append(_segment_distance(point,tuple(edge.dxf.start)[:2],tuple(edge.dxf.end)[:2]))
        elif edge.dxftype()=='ARC':
            center=tuple(edge.dxf.center)[:2]; radius=edge.dxf.radius
            angle=math.degrees(math.atan2(point[1]-center[1],point[0]-center[0]))%360
            a,b=edge.dxf.start_angle%360,edge.dxf.end_angle%360
            if (angle-a)%360 <= (b-a)%360+1e-8:result.append(abs(math.dist(point,center)-radius))
            else:result.append(min(math.dist(point,tuple(edge.start_point)[:2]),math.dist(point,tuple(edge.end_point)[:2])))
    return min(result,default=math.inf)


def pick(document,entity,point,tolerance):
    from core import xrefs
    if entity is not None and not xrefs.is_xref_insert(entity):
        if not visible(document.doc,entity):return None
        try:return _outline(document,entity)
        except (ValueError,TypeError,ArithmeticError,AttributeError,KeyError,NonUniformScalingError):return None
    if point is None or tolerance is None:return None
    point=tuple(point[:2]);tolerance=max(1e-10,float(tolerance))
    best=None
    def source(doc,matrix=None,rules=()):
        nonlocal best
        for e in doc.doc.modelspace().query('INSERT'):
            if not visible(doc.doc,e,rules):continue
            try:
                result=_outline(doc,e,matrix)
                if result is None:continue
                kind,outline,pad=result
                distance=_distance(outline,point)
                if distance>tolerance+pad:continue
                if best is None or distance<best[0]:best=(distance,result)
            except (ValueError,TypeError,ArithmeticError,AttributeError,KeyError,IndexError,NonUniformScalingError):continue
    if entity is None:source(document)
    refs=(entity,) if entity is not None else document.doc.modelspace().query('INSERT')
    for e in refs:
        if xrefs.is_xref_insert(e):
            for doc,matrix,rules in placed_drawings(document,e):source(doc,matrix,rules)
    return best[1] if best else None


def commands(document,result,factor,offset_m):
    from .autodim import _automatic_dimension_commands_from_points,_stair_commands
    from .dimensions import add_arch_dimension
    kind,outline,_=result
    rows=tuple(outline.get_points('xyb'));pts=tuple(p[:2] for p in rows)
    if kind=='opening':
        if any(p[2] for p in rows):
            # Exact overall extents for curved openings, as for spiral stairs.
            return _stair_commands(document,outline,True,factor,offset_m)
        return _automatic_dimension_commands_from_points(document,pts,factor,offset_m,outside=True)
    # Railing: lengths along its actual centreline, never individual slats or posts.
    # For arcs use overall chord dimensions rather than pretending the chord is an arc length.
    offset=offset_m/factor; result=[]
    for a,b in zip(pts,pts[1:]):
        dx,dy=b[0]-a[0],b[1]-a[1];length=math.hypot(dx,dy)
        if length<=1e-12:continue
        loc=((a[0]+b[0])/2-dy/length*offset,(a[1]+b[1])/2+dx/length*offset)
        result.append(add_arch_dimension(document,a,b,loc,mode='aligned',metres_per_unit=factor,text_type='normal'))
    if not result:raise ValueError('La barandilla no contiene tramos acotables.')
    return result
