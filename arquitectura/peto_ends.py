# SPDX-License-Identifier: GPL-3.0-or-later
"""Fit open parapet ends to the straight geometry they touch in plan."""
from dataclasses import replace
import math

from .railings import APPID, PETO_MARK, PREFIX, _add, _cross, _dot, _mul, _sub, read_railings
from .railing_peto import side_paths
from .roof_detail import COPING_DRIP, COPING_HIGH, COPING_OVERHANG
from .roofs import _contains


def _segments(entity):
    kind=entity.dxftype()
    if kind=='LINE':
        yield entity.dxf.start,entity.dxf.end
    elif kind=='LWPOLYLINE' or kind=='POLYLINE' and entity.is_2d_polyline:
        for segment in entity.virtual_entities():
            if segment.dxftype()=='LINE':
                yield segment.dxf.start,segment.dxf.end


def _distance_to_segment(point,a,b):
    offset=_sub(point,a)
    span=_sub(b,a)
    square=_dot(span,span)
    ratio=max(0.,min(1.,_dot(offset,span)/square)) if square else 0.
    return math.hypot(*_sub(offset,_mul(span,ratio)))


def _face_fit(edge,point,direction,normal,click,width,tol,*,side=0,inside=False,cap=None,reach=None):
    start,end=edge
    vector=_sub(end,start)
    length=math.hypot(*vector)
    if length<=tol:
        return None
    tangent=_mul(vector,1/length)
    transverse=_dot(normal,tangent)
    if abs(transverse)<.25 or side*transverse<0.:
        return None
    slope=_dot(direction,tangent)/transverse
    advance=_cross(_sub(start,point),tangent)/transverse
    if abs(advance)>(width if reach is None else reach):
        return None

    # Snapping to a vertex permits a short extension across the end.
    distance=_distance_to_segment(click,start,end)
    if cap is not None:
        distance=min(distance,_distance_to_segment(click,*cap))
    if distance>tol and not inside:
        if abs(slope)<=1e-10:
            return None
        lateral=-advance/slope
        contact=_add(point,_mul(normal,lateral))
        station=_dot(_sub(contact,start),tangent)
        if abs(lateral)>width/2+tol or not -tol<=station<=length+tol:
            return None
    return distance,advance,slope


def _peto_faces(target,factor):
    """Physical faces in clockwise order, with the corresponding coping face."""
    left,right=side_paths(target,factor)
    cap_left,cap_right=side_paths(target,factor,coping=True) if target.coping!='none' else (left,right)
    closed=math.dist(target.points[0],target.points[-1])<=1e-9
    for i in range(len(left)-1):
        body=(left[i],left[i+1],right[i+1],right[i])
        cap=(cap_left[i],cap_left[i+1],cap_right[i+1],cap_right[i])
        indices=[0,2]
        if not closed and i==0:
            indices.append(3)
        if not closed and i==len(left)-2:
            indices.append(1)
        for j in indices:
            k=(j+1)%4
            yield (body[j],body[k]),(cap[j],cap[k]),body,cap


def _target_peto(drawing,entity):
    block=entity.block()
    owner=entity if entity.has_xdata(APPID) else block.block_record if block and entity.dxf.name.startswith(PREFIX) else None
    if owner is not None and owner.has_xdata(APPID) and owner.get_xdata(APPID)[0].value==PETO_MARK:
        return next(read_railings(drawing.modelspace(),entity=entity),None)
    return None


def _fit_end(drawing,index,point,direction,click,width,tol,hidden,rail,factor,side,cache):
    from .axis_scene_dxf import is_axis_projection
    from .roomdetect import _visible

    radius=width+tol
    if APPID in drawing.appids:
        radius+=(.30+2*COPING_OVERHANG)/factor
    rect=(point[0]-radius,point[1]-radius,point[0]+radius,point[1]+radius)
    normal=(-direction[1],direction[0])
    best_key=None
    result=None
    for handle in index.crossing(rect):
        entity=index.entity(handle)
        if entity is None or handle in hidden or not _visible(drawing,entity):
            continue
        if entity.dxftype()=='INSERT':
            if handle not in cache:
                try:
                    target=_target_peto(drawing,entity)
                    cache[handle]=(target,tuple(_peto_faces(target,factor))) if target is not None else (None,())
                except (ValueError,TypeError,KeyError,IndexError,ArithmeticError):
                    cache[handle]=(None,())
            target,faces=cache[handle]
            if target is None:
                continue
            head=rail.base_m+rail.height_m
            target_head=target.base_m+target.height_m
            if min(head,target_head)<=max(rail.base_m,target.base_m)+.001:
                continue
            caps_touch=(rail.coping!='none' and target.coping!='none'
                        and abs(head-target_head)<COPING_DRIP+COPING_HIGH)
            candidates=[]
            for edge,cap,body_ring,cap_ring in faces:
                if _distance_to_segment(click,*edge)>radius:
                    continue
                inside=_contains(body_ring,click,tol) or _contains(cap_ring,click,tol)
                hit=_face_fit(edge,point,direction,normal,click,width,tol,side=side,inside=inside,cap=cap,
                              reach=width+target.width_m/factor if inside else width)
                if hit is None:
                    continue
                offset=0.
                if caps_touch:
                    tangent=_sub(edge[1],edge[0])
                    offset=_cross(_sub(cap[0],edge[0]),tangent)/_dot(normal,tangent)*factor
                candidates.append((*hit,offset))
        else:
            edges=(((a.x,a.y),(b.x,b.y)) for a,b in _segments(entity) if max(abs(a.z),abs(b.z))<=tol)
            candidates=[(*hit,0.) for edge in edges
                        if (hit:=_face_fit(edge,point,direction,normal,click,width,tol)) is not None]
        for distance,advance,slope,offset in candidates:
            key=(round(distance/tol),not is_axis_projection(entity),abs(advance),abs(slope),handle)
            if best_key is None or key<best_key:
                best_key=key
                result=_add(point,_mul(direction,advance)),slope,offset
    return result


def fit_ends(rail,clicks,document,index,factor,*,exclude=None):
    if index is None or math.dist(rail.points[0],rail.points[-1])<=1e-9:
        return rail
    width=rail.width_m/factor
    tol=.001/factor
    hidden=set(getattr(document,'_isolated_hidden',None) or ())
    hidden.add(exclude)
    adjusted=list(rail.points)
    slopes=list(rail.end_slopes)
    offsets=list(rail.coping_end_offsets)
    cache={}
    for i,adjacent,side in ((0,1,-1),(-1,-2,1)):
        point=rail.points[i]
        delta=_sub(rail.points[adjacent],point)
        length=math.hypot(*delta)
        direction=_mul(delta,(1 if i==0 else -1)/length)
        hit=_fit_end(document.doc,index,point,direction,clicks[i],width,tol,hidden,rail,factor,side,cache)
        if hit is not None and _dot(_sub(rail.points[adjacent],hit[0]),delta)>0:
            adjusted[i],slopes[i],offsets[i]=hit
    if len(adjusted)==2 and _dot(_sub(adjusted[1],adjusted[0]),_sub(rail.points[1],rail.points[0]))<=0:
        return rail
    fitted=replace(rail,points=tuple(adjusted),end_slopes=tuple(slopes),coping_end_offsets=tuple(offsets))
    if fitted==rail:
        return rail
    try:
        return fitted.checked(factor)
    except ValueError:
        # A nearby steep face must not collapse an otherwise drawable run.
        return rail


def refit_insert(rail,entity,document,index,factor):
    """Reapply the same fit to a previously drawn peto without moving its INSERT."""
    matrix=entity.matrix44()
    px,py=(matrix.transform_direction(axis) for axis in ((1.,0.,0.),(0.,1.,0.)))
    scale=px.magnitude
    points=tuple(matrix.transform((*p,0.)) for p in rail.points)
    if (scale<=1e-10 or abs(scale-py.magnitude)>scale*1e-7
            or any(abs(p.z)>.001/factor for p in points) or abs(px.z)+abs(py.z)>scale*1e-7):
        raise ValueError('El ajuste requiere un peto horizontal con escala uniforme.')
    handedness=-1 if px.x*py.y-px.y*py.x<0 else 1
    flip={'left':'right','right':'left'}
    world=replace(rail,points=tuple((p.x,p.y) for p in points),width_m=rail.width_m*scale,
                  coping=flip.get(rail.coping,rail.coping) if handedness<0 else rail.coping,
                  coping_scale=scale,end_slopes=tuple(s*handedness for s in rail.end_slopes),
                  coping_end_offsets=tuple(v*scale for v in rail.coping_end_offsets))
    fitted=fit_ends(world,world.points,document,index,factor,exclude=entity.dxf.handle)
    if fitted==world:
        return rail
    inverse=matrix.copy()
    inverse.inverse()
    start,end=tuple(tuple(inverse.transform((*p,0.)))[:2] for p in (fitted.points[0],fitted.points[-1]))
    return replace(rail,points=(start,*rail.points[1:-1],end),
                   end_slopes=tuple(s*handedness for s in fitted.end_slopes),
                   coping_end_offsets=tuple(v/scale for v in fitted.coping_end_offsets))
