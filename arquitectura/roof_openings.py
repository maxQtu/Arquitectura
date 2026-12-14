# SPDX-License-Identifier: GPL-3.0-or-later
"""Interior roof voids, independent of their graphical slab-opening symbols.
No third-party geometry dependency. All coordinates in drawing units.
"""
from dataclasses import replace
import math
from .roofs import (_point,_contains,_edges,_segments_intersect,_cross,_sub,_dot,_at,_area2,_interior_point,_ray_limit)

INCLINED_SLAB = 'INCLINED_SLAB_V1'


def _eps(outer):
    return max(1e-9,max(math.dist(a,b) for a,b in _edges(outer))*1e-9)


def _overlap(a,b,eps):
    return (any(_segments_intersect(p,q,r,s,eps) for p,q in _edges(a) for r,s in _edges(b))
            or _contains(a,b[0],eps) or _contains(b,a[0],eps))


def validate_holes(outer,holes,*,ignore_outside=False):
    from .slabs import polygon
    holes=tuple(holes)
    if not holes: return ()
    outer=polygon(outer); eps=_eps(outer); result=[]
    for ring in holes:
        ring=polygon(ring)
        inside=all(_contains(outer,p,eps,strict=True) for p in ring)
        crossing=any(_segments_intersect(a,b,c,d,eps) for a,b in _edges(outer) for c,d in _edges(ring))
        if not inside or crossing:
            if ignore_outside and not _overlap(outer,ring,eps): continue
            raise ValueError('El hueco debe quedar completamente dentro de la cubierta, sin tocar su borde. Para un hueco abierto al exterior, modifica el contorno.')
        if any(_overlap(other,ring,eps) for other in result):
            raise ValueError('Los huecos de cubierta no pueden tocarse ni solaparse.')
        result.append(ring)
    if sum(len(r) for r in result)>124:
        raise ValueError('Demasiados vertices en los huecos de cubierta (maximo 124).')
    return tuple(result)


def document_holes(document,outer):
    from .slab_openings import read_openings
    return validate_holes(outer,read_openings(document),ignore_outside=True)


def hole_tags(holes):
    # A marker separates holes from the legacy support point in XDATA.
    # 1011 world coordinates follow a native DXF transform.
    return [(code,value) for ring in holes for code,value in [(1000,'HOLE_V1')]+[(1011,(*p,0.)) for p in ring]]


def holes_from_tags(tags):
    result=[]
    for t in tags:
        if t.code==1000 and t.value=='HOLE_V1': result.append([])
        elif result and t.code==1011: result[-1].append((float(t.value[0]),float(t.value[1])))
    return tuple(tuple(r) for r in result)


def support_tags(tags):
    from .roof_plan_detail import DETAIL

    for t in tags:
        if t.code==1000 and t.value in ('HOLE_V1',INCLINED_SLAB,DETAIL): break
        yield t


def cuts(a,b,rings,eps):
    v=_sub(b,a); size=math.hypot(*v)
    if size<=eps: return (0.,1.)
    out=[0.,1.]
    for ring in rings:
        for c,d in _edges(ring):
            w=_sub(d,c); q=_sub(c,a); den=_cross(v,w)
            if abs(den)<=eps*max(size,math.hypot(*w)):
                if abs(_cross(q,v))<=eps*size:
                    out.extend(max(0.,min(1.,_dot(_sub(p,a),v)/(size*size))) for p in (c,d))
                continue
            t=_cross(q,w)/den; u=_cross(q,v)/den
            if -eps/size<=t<=1+eps/size and -eps/max(math.hypot(*w),eps)<=u<=1+eps/max(math.hypot(*w),eps): out.append(max(0.,min(1.,t)))
    result=[]
    for t in sorted(out):
        if not result or (t-result[-1])*size>eps: result.append(t)
    if result[-1]<1: result[-1]=1.
    return tuple(result)


def clip_segment(a,b,holes,eps):
    v=_sub(b,a); ts=cuts(a,b,holes,eps)
    return tuple((_at(a,v,l),_at(a,v,r)) for l,r in zip(ts,ts[1:])
                 if math.dist(a,b)*(r-l)>eps and not any(_contains(h,_at(a,v,(l+r)/2),eps,strict=True) for h in holes))


def clip_roof(base,holes):
    """1/2/3 waters: true voids through the requested fixed roof planes.
    Retain selected drainage directions; no new slopes around these cutouts.
    """
    all_holes=validate_holes(base.points,(*base.holes,*holes))
    holes=all_holes[len(base.holes):]
    if not holes: return base
    eps=base.epsilon*8
    faces=[]
    for face in base.faces:
        # Prefer the normal arrow. If it intersects a void, place a small
        # closed arrow in a clear portion of the same face.
        def clear(p): return _contains(face.points,p,eps,strict=True) and not any(_contains(h,p,eps) for h in holes)
        arrow=face.arrow_segments; label=face.label_point
        if not clear(label) or any(len(clip_segment(a,b,holes,eps))!=1 or any(not clear(p) for p in (a,b)) or any(_segments_intersect(a,b,c,d,eps) for h in holes for c,d in _edges(h)) for a,b in arrow):
            candidates=[_interior_point(face.points,eps)]
            x0,y0=(min(p[k] for p in face.points) for k in (0,1)); x1,y1=(max(p[k] for p in face.points) for k in (0,1))
            for i in range(1,16):
                for j in range(1,16): candidates.append((x0+(x1-x0)*i/16,y0+(y1-y0)*j/16))
            from .roofs import _point_segment_distance
            edges=_edges(face.points)+tuple(ab for h in holes for ab in _edges(h))
            avail=[(min(_point_segment_distance(p,*ab) for ab in edges),p) for p in candidates if clear(p)]
            if not avail: raise ValueError('No hay espacio para anotar un faldon con estos huecos.')
            radius,p=max(avail); n=face.normal; v=(-n[1],n[0]); size=radius*.60
            pts=[_at(p,n,-size),_at(_at(p,n,-size*.2),v,size*.35),_at(_at(p,n,-size*.2),v,size*.13),_at(_at(p,n,size*.15),v,size*.13),_at(_at(p,n,size*.15),v,-size*.13),_at(_at(p,n,-size*.2),v,-size*.13),_at(_at(p,n,-size*.2),v,-size*.35)]
            arrow=_edges(tuple(pts));label=_at(p,n,size*.8)
        if base.mixed is not None and base.face_slope(face)==0: arrow=()
        faces.append(replace(face,arrow_segments=arrow,label_point=label))
    def clip_all(lines):return tuple(ab for a,b in lines for ab in clip_segment(a,b,holes,eps))
    result=replace(base,holes=all_holes,faces=tuple(faces),hips=clip_all(base.hips),ridges=clip_all(base.ridges),valleys=clip_all(base.valleys))
    from .roofs import RoofNode
    nodes=tuple(RoofNode(p,result.height_at(p)) for p in dict.fromkeys(p for ab in roof_net_segments(result) for p in ab))
    return replace(result,nodes=nodes,max_height=max(n.height for n in nodes))


def roof_net_segments(g,*,include_inner=True):
    """Split structural edges wherever the supporting plane changes."""
    eps=g.epsilon*4
    rings=tuple(f.points for f in g.faces)
    out=[]
    segments=g.segments if include_inner else _edges(g.eaves)+tuple(ab for h in g.holes for ab in _edges(h))
    for a,b in segments:
        ts=cuts(a,b,rings,eps)
        out.extend((_at(a,_sub(b,a),l),_at(a,_sub(b,a),r)) for l,r in zip(ts,ts[1:]) if (r-l)*math.dist(a,b)>eps)
    return tuple(out)
