# SPDX-License-Identifier: GPL-3.0-or-later
"""Tile details that belong only to the plan view of a sloped roof."""
from collections import defaultdict
import math

from .roof_openings import clip_segment, cuts
from .roofs import _at, _contains, _cross, _dot, _edges, _point_segment_distance, _sub

APPID='INGECAD_ARCH_ROOF_PLAN_DETAIL'
DETAIL='PLAN_DETAIL_V1'
HATCH='PLAN_HATCH_V1'
TILE_PATTERN='PLAN_TILE_PATTERN_V1'


def detail_owner(entity):
    if not entity.has_xdata(APPID):
        return None
    return next((tag.value for tag in entity.get_xdata(APPID) if tag.code==1005),None)


def _offsets(geometry, distance, eps):
    """Offset the roof graph by joining the two boundaries of each sector."""
    graph=defaultdict(list)
    edges=tuple((a,b) for a,b in geometry.inner_segments if math.dist(a,b)>eps)
    for index,(a,b) in enumerate(edges):
        for end,(p,q) in enumerate(((a,b),(b,a))):
            length=math.dist(p,q)
            u=tuple(v/length for v in _sub(q,p))
            node=p if p in graph else next((key for key in graph if math.dist(key,p)<=eps),p)
            graph[node].append((index,end,u))

    endpoints={}
    caps=[]
    boundaries=(geometry.eaves,*geometry.holes)
    boundary_edges=tuple(edge for ring in boundaries for edge in _edges(ring))
    eaves=geometry.eaves
    corners={p for i,p in enumerate(eaves)
             if _cross(_sub(p,eaves[i-1]),_sub(eaves[(i+1)%len(eaves)],p))>eps*eps}
    for p,rays in graph.items():
        if len(rays)==1:
            index,end,u=rays[0]
            n=(-u[1],u[0])
            points=[]
            exterior=any(math.dist(p,corner)<=eps for corner in corners)
            for side in (1,-1):
                q=_at(p,n,side*distance)
                if not exterior:
                    nearest=None
                    for a,b in boundary_edges:
                        if _point_segment_distance(p,a,b)>eps:
                            continue
                        v=_sub(b,a)
                        den=_cross(u,v)
                        if abs(den)<=eps:
                            continue
                        t=_cross(_sub(a,q),v)/den
                        point=_at(q,u,t)
                        if abs(t)<=4.*distance and _point_segment_distance(point,a,b)<=eps:
                            if nearest is None or abs(t)<nearest[0]:
                                nearest=(abs(t),point)
                    if nearest is not None:
                        q=nearest[1]
                endpoints[index,end,side]=q
                points.append(q)
            if exterior:
                caps.append(tuple(points))
            continue
        rays.sort(key=lambda ray:math.atan2(ray[2][1],ray[2][0]))
        for (i,end,u),(j,next_end,v) in zip(rays,rays[1:]+rays[:1]):
            a=_at(p,(-u[1],u[0]),distance)
            b=_at(p,(v[1],-v[0]),distance)
            den=_cross(u,v)
            if abs(den)>1e-10:
                t=_cross(_sub(b,a),v)/den
                if abs(t)<=4.*distance:
                    a=b=_at(a,u,t)
            endpoints[i,end,1]=a
            endpoints[j,next_end,-1]=b
            if math.dist(a,b)>eps:
                caps.append((a,b))

    lines=list(caps)
    bands=[]
    for i,(start,end) in enumerate(edges):
        a,b=endpoints[i,0,1],endpoints[i,1,-1]
        c,d=endpoints[i,1,1],endpoints[i,0,-1]
        axis=_sub(end,start)
        for p,q in ((a,b),(d,c)):
            if _dot(_sub(q,p),axis)>eps*eps:
                lines.append((p,q))
        for ring in ((start,end,b,a),(start,d,c,end)):
            bands.append(ring)
    return tuple(lines),tuple(bands)


def _box(point,u,v,half_width,half_height):
    return tuple(_at(_at(point,u,x),v,y) for x,y in
                 ((-half_width,-half_height),(half_width,-half_height),
                  (half_width,half_height),(-half_width,half_height)))


def _tile_segments(origin,u,v,across,depth,factor):
    """Staggered courses with scalloped lower edges, in source units."""
    width=.20/factor; pitch=.32/factor; sag=.045/factor
    first=math.floor(min(depth)/pitch);last=math.ceil(max(depth)/pitch)
    left=math.floor(min(across)/width)-1;right=math.ceil(max(across)/width)+1
    if (last-first)*(right-left)>25000:
        raise ValueError('El patrón de teja es demasiado extenso para un solo faldón. Usa el rayado de tejas.')
    def point(x,y):return _at(_at(origin,u,x),v,y)
    for row in range(first,last):
        y=row*pitch
        for column in range(left,right):
            x=(column+.5*(row%2))*width
            arc=tuple(point(x+width*i/4,y-sag*math.sin(math.pi*i/4)) for i in range(5))
            yield from zip(arc,arc[1:])
            yield arc[0],point(x,y+pitch-sag)


def _face_strokes(face, ring, factor, masks, eps, *, annotations=False, label_height=0., tile_pattern=False):
    """Hatch one planar face in plan, preserving the original tile phase."""
    if len(ring)<3 or face.slope_percent==0:
        return ()
    spacing=.20/factor
    clearance=.035/factor
    v=face.normal
    u=(v[1],-v[0])
    origin=face.edge[0]
    across=[_dot(_sub(p,origin),u) for p in ring]
    depth=[_dot(_sub(p,origin),v) for p in ring]
    masks=list(masks)
    if annotations:
        arrows=tuple(p for line in face.arrow_segments for p in line)
        if arrows:
            xs=[p[0] for p in arrows]
            ys=[p[1] for p in arrows]
            masks.append(_box(((min(xs)+max(xs))/2.,(min(ys)+max(ys))/2.),
                              (1.,0.),(0.,1.),(max(xs)-min(xs))/2.+clearance,
                              (max(ys)-min(ys))/2.+clearance))
        masks.append(_box(face.label_point,u,v,5.*label_height+clearance,
                          1.4*label_height+clearance))
    strokes=[]
    if tile_pattern:
        candidates=_tile_segments(origin,u,v,across,depth,factor)
    else:
        candidates=((_at(p,v,min(depth)),_at(p,v,max(depth)))
                    for i in range(math.floor(min(across)/spacing),math.ceil(max(across)/spacing))
                    for p in (_at(origin,u,(i+.5)*spacing),))
    for a,b in candidates:
        delta=_sub(b,a)
        stations=cuts(a,b,(ring,),eps)
        for left,right in zip(stations,stations[1:]):
            if _contains(ring,_at(a,delta,(left+right)/2.),eps,strict=True):
                strokes.extend(clip_segment(_at(a,delta,left),_at(a,delta,right),masks,eps))
    return tuple(strokes)


def spatial_face_strokes(geometry,factor,rings,voids,tile_pattern=False):
    """Generate strokes on the actual upper face footprints, by face owner.

    In an inclined slab, the upper rim may extend beyond the soffit in plan.
    Clipping already finite plan strokes cannot fill that extra strip. Use
    the true upper footprint as the sampling domain and retain the same 20 cm
    phase, slope direction and ridge/hip/valley clearance as the plan.
    """
    eps=max(geometry.epsilon*8.,1e-9)
    _,bands=_offsets(geometry,.05/factor,eps)
    masks=(*voids,*bands)
    return tuple(_face_strokes(face,ring,factor,masks,eps,tile_pattern=tile_pattern)
                 for face,ring in zip(geometry.faces,rings))


def plan_detail(geometry,factor,*,hatch=False,annotations=False,label_height=0.,tile_pattern=False):
    eps=max(geometry.epsilon*8.,1e-9)
    lines,bands=_offsets(geometry,.05/factor,eps)
    trims=tuple(part for a,b in lines for part in clip_segment(a,b,geometry.holes,eps))
    strokes=[]
    if hatch:
        for face in geometry.faces:
            strokes.extend(_face_strokes(face,face.points,factor,(*geometry.holes,*bands),eps,
                                         annotations=annotations,label_height=label_height,tile_pattern=tile_pattern))
    return trims,tuple(strokes)
