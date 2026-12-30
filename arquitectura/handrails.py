# SPDX-License-Identifier: GPL-3.0-or-later
"""Closed five-centimetre handrails for stair flights and ramps."""
import math

from .intelligent_stairs import add, face, mul, projected_lines, unit
from .planar_geometry import EPS, edges
from .stair_railings import offset_path, offset_path_widths, sides

WIDTH_M=.05
LAYER='ARQ-PASAMANOS'


def plan_lines(points,width,factor,side,route_widths=None,route_offsets=None):
    active=sides(side)
    if not active or len(points)<2:
        return ()
    size=WIDTH_M/factor
    distance=max(0.,width/2.-1.5*size)
    lines=[]
    for sign in active:
        if route_offsets:
            centres=[max(0.,lo-1.5*size) if sign>0 else -max(0.,ro-1.5*size) for lo,ro in route_offsets]
            left=offset_path_widths(points,[c+size/2. for c in centres])
            right=offset_path_widths(points,[c-size/2. for c in centres])
        elif route_widths:
            centres=[sign*max(0.,rw/2.-1.5*size) for rw in route_widths]
            left=offset_path_widths(points,[c+size/2. for c in centres])
            right=offset_path_widths(points,[c-size/2. for c in centres])
        else:
            centre=sign*distance
            left=offset_path(points,centre+size/2.)
            right=offset_path(points,centre-size/2.)
        lines.extend(edges(left+right[::-1]))
    return tuple(lines)


def stair_plan(segments,width,factor,side,route_widths=None,route_offsets=None):
    route=tuple((a,b) for a,b,colour in segments if colour==1)[:-3]
    if not route:
        return ()
    points=(route[0][0],)+tuple(b for _,b in route)
    return tuple((a,b,153) for a,b in plan_lines(points,width,factor,side,route_widths,route_offsets))


def ramp_paths(ramp,polygon,base,axis=None):
    if getattr(ramp,'outline',()):
        from .ramprun import _inset_chain,_station,outline_side_chains
        axis=axis or ramp.axis
        chains=outline_side_chains(polygon,*axis)
        for side in sides(ramp.handrail_side):
            if side not in chains:continue
            points=_inset_chain(chains[side],side,1.5*WIDTH_M)
            levels=tuple((base+ramp.rise_m*min(1.,max(0.,_station(a,*axis)[0]/math.dist(*axis))),
                          base+ramp.rise_m*min(1.,max(0.,_station(b,*axis)[0]/math.dist(*axis))))
                         for a,b in zip(points,points[1:]))
            yield points,levels,WIDTH_M
        return
    width=math.dist(polygon[0],polygon[3])
    offset=min(width/2.,1.5*WIDTH_M)
    for side in sides(ramp.handrail_side):
        a,b,c,d=polygon if side==-1 else (polygon[3],polygon[2],polygon[1],polygon[0])
        a=add(a,mul(unit(a,d),offset))
        b=add(b,mul(unit(b,c),offset))
        yield (a,b),((base,base+ramp.rise_m),),WIDTH_M


def _mesh(paths,height):
    """Generate square-ended rails. Cross sections are normal to the pitch."""
    for points,levels,_ in paths:
        left=offset_path(points,WIDTH_M/2.)
        right=offset_path(points,-WIDTH_M/2.)
        for i,(a,b,(z,Z)) in enumerate(zip(points,points[1:],levels)):
            direction=unit(a,b)
            slope=(Z-z)/math.dist(a,b)
            drop=WIDTH_M/math.hypot(1.,slope)
            shift=mul(direction,slope*drop)
            rim=(left[i],left[i+1],right[i+1],right[i])
            heights=(z+height,Z+height,Z+height,z+height)
            top=tuple((*p,h) for p,h in zip(rim,heights))
            bottom=tuple((*add(p,shift),h-drop) for p,h in zip(rim,heights))
            yield top,bottom


def draw(drawing,paths,height):
    with drawing.accessory('handrail'):
        for top,bottom in _mesh(paths,height):
            drawing.surface(top,outline=True)
            drawing.surface(bottom,outline=True)
            for a,b,c,d in zip(top,top[1:]+top[:1],bottom[1:]+bottom[:1],bottom):
                drawing.surface((a,b,c,d),outline=True)


def _behind(ring):
    for a,b in edges(ring):
        if a[1]<=0.:
            yield a
        if a[1]*b[1]<0.:
            t=a[1]/(a[1]-b[1])
            yield tuple(x+(y-x)*t for x,y in zip(a,b))


def project(paths,height,transform,occluders=(),*,cut=None,background=True):
    from .section_visibility import clip_outside,clip_segment_x

    polys=[];faces=[];strokes=[]
    for top,bottom in _mesh(paths,height):
        top=tuple(transform(p[:2],p[2]) for p in top)
        bottom=tuple(transform(p[:2],p[2]) for p in bottom)
        wire=(*edges(top),*edges(bottom),*zip(top,bottom))
        if cut is not None:
            points=set()
            for a,b in wire:
                if abs(a[1])<=EPS:
                    points.add((a[0],a[2]))
                if abs(b[1])<=EPS:
                    points.add((b[0],b[2]))
                if a[1]*b[1]<0.:
                    t=a[1]/(a[1]-b[1])
                    points.add((a[0]+(b[0]-a[0])*t,a[2]+(b[2]-a[2])*t))
            if len(points)>=3:
                x=sum(p[0] for p in points)/len(points)
                z=sum(p[1] for p in points)/len(points)
                polys.append(tuple(sorted(points,key=lambda p:math.atan2(p[1]-z,p[0]-x))))
        if background:
            strokes.extend(wire)
            for ring in (top,bottom,*zip(top,top[1:]+top[:1],bottom[1:]+bottom[:1],bottom)):
                polygon=tuple(_behind(ring)) if cut is not None else ring
                if len(polygon)>=3 and (surface:=face(polygon)):
                    faces.append(surface)
    detail=[]
    for i,poly in enumerate(polys):
        others=polys[:i]+polys[i+1:]
        for ab in edges(poly):
            for line in clip_outside(ab,others,keep_shared_boundary=True):
                detail.extend(clip_segment_x(line,0.,cut.length))
    rear=projected_lines(((),faces,strokes),occluders,cut=cut) if background else []
    return detail,rear
