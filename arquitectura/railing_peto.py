# SPDX-License-Identifier: GPL-3.0-or-later
"""Solid straight-run parapets and continuous sloping coping.

All mesh dimensions are metric. Left/right are relative to the stored path.
The masonry is 1 m by default; coping overlaps its head by the roof drip.
"""
import math
from .roof_detail import COPING_OVERHANG, COPING_DRIP, COPING_HIGH, COPING_LOW
from .railings import aligned_centerline, _add, _dot, _mul, _sub


def _side_paths(points, width, slopes, offsets=(0.,0.)):
    modes=(1,)*(len(points)-1)
    left=aligned_centerline(points,width,modes)
    right=aligned_centerline(points,width,tuple(-v for v in modes))
    for path in (left,right):
        if any(math.dist(a,b)>2*width+1e-8 for a,b in zip(path,points)):
            raise ValueError('Esquina demasiado aguda para el peto; divide el recorrido.')
    if not any((*slopes,*offsets)):
        return left,right
    left,right=list(left),list(right)
    for i,adjacent,slope,offset in ((0,1,slopes[0],offsets[0]),(-1,-2,slopes[1],offsets[1])):
        delta=_sub(points[adjacent],points[i]) if i==0 else _sub(points[i],points[adjacent])
        axis=_mul(delta,1/math.hypot(*delta))
        shift=width*slope/2
        left[i]=_add(left[i],_mul(axis,offset+shift))
        right[i]=_add(right[i],_mul(axis,offset-shift))
    for a,b,l1,l2,r1,r2 in zip(points,points[1:],left,left[1:],right,right[1:]):
        direction=_sub(b,a)
        if min(_dot(direction,_sub(l2,l1)),_dot(direction,_sub(r2,r1)))<=0:
            raise ValueError('El remate del peto reduce demasiado un tramo.')
    return tuple(left),tuple(right)


def side_paths(rail,factor,*,coping=False):
    width=(rail.width_m+2*COPING_OVERHANG*rail.coping_scale*coping)/factor
    offsets=tuple(v/factor for v in rail.coping_end_offsets) if coping else (0.,0.)
    return _side_paths(rail.points,width,rail.end_slopes,offsets)


def paths(rail, factor, *, coping=False):
    left,right=side_paths(rail,factor,coping=coping)
    if len(rail.points)>3 and math.dist(rail.points[0],rail.points[-1])<=1e-9:
        return ((left[:-1],True),(right[:-1],True))
    return ((left+tuple(reversed(right)),True),)


def cells(rail,factor):
    """Paired mitred left/right edges. Reject acute or collapsed mitres."""
    points=tuple((x*factor,y*factor) for x,y in rail.points)
    for cap in (False,True) if rail.coping!='none' else (False,):
        width=rail.width_m+(2*COPING_OVERHANG*rail.coping_scale if cap else 0.)
        left,right=_side_paths(points,width,rail.end_slopes,rail.coping_end_offsets if cap else (0.,0.))
        for i,(a,b) in enumerate(zip(points,points[1:])):
            poly=(left[i],left[i+1],right[i+1],right[i])
            if any(math.dist(p,q)<=1e-8 for p,q in zip(poly,poly[1:]+poly[:1])):
                raise ValueError('El ancho del peto reduce demasiado un tramo.')
            head=rail.base_m+rail.height_m
            low=head-COPING_DRIP if rail.coping!='none' else head
            if cap:
                # Extend the 1 cm fall from the masonry faces to the drip.
                extra=(COPING_HIGH-COPING_LOW)*COPING_OVERHANG*rail.coping_scale/rail.width_m
                l,r=COPING_LOW-extra,COPING_HIGH+extra
                if rail.coping=='right':l,r=r,l
                elif rail.coping=='flat':l=r=(COPING_HIGH+COPING_LOW)/2
                yield poly,low,(head+l,head+l,head+r,head+r),True
            else:
                yield poly,rail.base_m,(low,)*4,False


def draw(drawing,rail,factor,base,*,include=None):
    """Send the same faces to the isometric, elevation and section solvers."""
    before=getattr(drawing,"_peto_surface",False)
    drawing._peto_surface=True
    owner=getattr(drawing,"_peto_owner",None)
    drawing._peto_owner=object()
    try:
        _draw_faces(drawing,rail,factor,base,include)
    finally:
        drawing._peto_surface=before
        drawing._peto_owner=owner


def _draw_faces(drawing,rail,factor,base,include=None):
    for poly,low,high,cap in cells(rail,factor):
        if include is not None and not include(poly):
            continue
        bottom=tuple((*p,base+low) for p in poly)
        top=tuple((*p,base+z) for p,z in zip(poly,high))
        # Keep shared coplanar seams suppressed, but preserve true folds.
        drawing.surface(top,outline=True,structural=True,flush=not cap)
        # The underside of the overhanging coping participates in the same
        # spatial contacts as its top and lateral faces.
        if cap or rail.base_m:drawing.surface(bottom,structural=True,flush=not cap)
        for i,a in enumerate(bottom):
            j=(i+1)%4
            drawing.surface((a,bottom[j],top[j],top[i]),structural=True,flush=not cap,
                            masonry=None if cap else 'peto')
            drawing.line(a,bottom[j],joint=True)
            drawing.line(a,top[i],joint=True)


def section_geometry(rail,cut,factor,base):
    """Actual cut through the mitred masonry and inclined coping surfaces."""
    from .planar_geometry import intervals, EPS
    from .intelligent_stairs import outline
    body=[];cap=[];solids=[]
    for poly,low,high,is_cap in cells(rail,factor):
        # Linear transverse fall, exactly as the rendered top face.
        a,b,_,d=poly; dx=b[0]-a[0];dy=b[1]-a[1];den=dx*(d[1]-a[1])-dy*(d[0]-a[0])
        def z(t):
            p=cut.point(t,1.)
            return base+high[0]+(high[3]-high[0])*(dx*(p[1]-a[1])-dy*(p[0]-a[0]))/den
        for l,r in intervals(cut,poly):
            h=base+low
            if is_cap:
                cap.append((l,r,h,h,z(l),z(r)))
                solids.append(((l,h),(r,h),(r,z(r)),(l,z(l))))
            else:body.append((l,r,h,base+high[0]))
    return body,outline(cap),solids


def elevation(document,railings,source_factor,u,d,wall_spans,base,occluder_height,*,opaque_masks=(),datum_m=0.):
    from .isometric import _Drawing
    from .annotations import unit_factor
    from .roof_opening_elevations import merge_projected_lines
    from .stair_railings import wall_faces
    uf=unit_factor(document)
    drawing=_Drawing(lambda p:(p[0]*u[0]+p[1]*u[1],p[0]*d[0]+p[1]*d[1],p[2]))
    for rail in railings:draw(drawing,rail,source_factor*uf,base*uf)
    height=max((r.base_m+r.height_m+COPING_HIGH+COPING_OVERHANG for r in railings),default=0.)
    if occluder_height is not None:height=min(height,occluder_height*uf)
    for face in wall_faces(wall_spans,base*uf,base*uf+height,uf):
        ring,origin,depth,gradient,bb=face
        nearest=max(depth+sum((x-o)*k for x,o,k in zip(p,origin,gradient)) for p in ring)
        drawing.masks.append((*face,(),nearest,True))
    if opaque_masks:
        from .level_roofs import local_masks
        drawing.masks.extend(local_masks(opaque_masks,0.,0.,datum_m,1.))
    return merge_projected_lines(tuple(((a[0]/uf,a[1]/uf-base),(b[0]/uf,b[1]/uf-base))
                                       for a,b in drawing.visible()),1e-6/uf)
