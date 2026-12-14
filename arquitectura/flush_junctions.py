# SPDX-License-Identifier: GPL-3.0-or-later
"""Remove only true continuous exterior faces at targeted solid contacts.

The comparison is in the projection's affine depth coordinates (metric in
building views). A coincident screen segment alone is not a joint. Both
supporting faces must have the same plane and cover opposite sides of the
segment. True folds, setbacks and eaves remain independent.
"""
import math
from .planar_geometry import intersect, subtract
from .roof_rims import overlap

EPS=1e-7
MASONRY_ALIGNMENT_M=.001


def _lerp(a,b,t):
    return tuple(x+(y-x)*t for x,y in zip(a,b))


def _edges(ring):
    return zip(ring,ring[1:]+ring[:1])


def _depth(mask,p):
    _,o,z,g,*_=mask
    return z+sum((x-y)*k for x,y,k in zip(p,o,g))


def _bounds_overlap(a,b):
    return a[0]<=b[1]+EPS and b[0]<=a[1]+EPS and a[2]<=b[3]+EPS and b[2]<=a[3]+EPS


def seams(drawing):
    """Return projected 3D seam pieces; no DXF or geometry mutation."""
    targets={id(m) for m in drawing.flush_masks}
    if not targets:return ()
    masks=tuple(m for m in drawing.masks if m[-1])
    result={}
    # Pair only faces belonging to different geometric polygons. Pairs of
    # identical masks never create an artificial joint.
    for i,a in enumerate(masks):
        if id(a) not in targets:continue
        for j,b in enumerate(masks):
            if i==j or (id(b) in targets and j<i):continue
            if not _bounds_overlap(a[4],b[4]):continue
            if math.dist(a[3],b[3])>1e-6:continue
            # Compare at an actual nearby point, not at the world origin.
            if abs(_depth(a,a[1])-_depth(b,a[1]))>4*EPS:continue
            borders=[(m[0],m[3],m[5]) for m in (a,b)]
            for m in (a,b):
                for ring in (m[0],*m[5]):
                    for p,q in _edges(ring):
                        if math.dist(p,q)<=EPS:continue
                        box=(min(p[0],q[0]),max(p[0],q[0]),min(p[1],q[1]),max(p[1],q[1]))
                        if not _bounds_overlap(box,(b if m is a else a)[4]):continue
                        for l,r in drawing._joint_intervals(p,q,borders):
                            s,t=_lerp(p,q,l),_lerp(p,q,r)
                            if math.dist(s,t)<=EPS or any(abs(_depth(a,x)-_depth(b,x))>4*EPS for x in (s,t)):continue
                            P=(s[0],_depth(a,s),s[1]);Q=(t[0],_depth(a,t),t[1])
                            key=tuple(sorted(tuple(round(v,7) for v in x) for x in (P,Q)))
                            result[key]=(P,Q)
    return tuple(result.values())


def _masonry_rectangles(drawing):
    """Vertical structural faces and their real opening ranges, in metres."""
    for ring,holes,kind in drawing.masonry_faces:
        if len(ring)!=4:
            continue
        a,b,c,d=ring
        if max(abs(a[2]-b[2]),abs(c[2]-d[2]),math.dist(a[:2],d[:2]),math.dist(b[:2],c[:2]))>EPS:
            continue
        if math.dist(a[:2],b[:2])>EPS and c[2]-a[2]>EPS:
            yield a,b,c[2],holes,kind


def near_masonry_seams(drawing):
    """Suppress sub-millimetre joins of adjoining wall, parapet and slab faces.

    Compare real plan offsets at both ends of a shared edge. Keep open
    corners, door/window reveals, and measurable changes of plane.
    """
    tol=MASONRY_ALIGNMENT_M
    faces=tuple(_masonry_rectangles(drawing))
    out=[]
    for i,(a,b,top,holes,kind) in enumerate(faces):
        length=math.dist(a[:2],b[:2])
        ux,uy=((b[k]-a[k])/length for k in (0,1))

        def coords(p):
            x,y=p[0]-a[0],p[1]-a[1]
            return x*ux+y*uy,-x*uy+y*ux

        for c,d,head,voids,other in faces[:i]:
            if kind==other or max(a[2],c[2])>min(top,head)+tol:
                continue
            (s,ds),(t,dt)=coords(c),coords(d)
            if t<s:
                s,t,ds,dt=t,s,dt,ds
            # A coplanar join of a slab with another solid in the same
            # height band can be its exposed return, so only join at its bed.
            horizontal=abs(top-c[2])<=tol or abs(head-a[2])<=tol
            vertical='slab' not in (kind,other) and min(abs(s-length),abs(t))<=tol
            lo,hi=max(0.,s),min(length,t)
            if not (horizontal and hi-lo>tol or vertical) or t-s<=EPS:
                continue
            slope=(dt-ds)/(t-s)
            if abs(slope)>tol:
                continue

            def offset(x):return ds+slope*(x-s)

            def point(x,z,second):
                y=offset(x) if second else 0.
                return drawing.project((a[0]+x*ux-y*uy,a[1]+x*uy+y*ux,z))

            def open_runs(rings,axis,value):
                for ring in rings:
                    pts=[(coords(p)[0],p[2]) for p in ring]
                    if min(p[axis] for p in pts)-tol<=value<=max(p[axis] for p in pts)+tol:
                        yield min(p[1-axis] for p in pts),max(p[1-axis] for p in pts)

            if horizontal and hi-lo>tol and max(abs(offset(lo)),abs(offset(hi)))<=tol:
                z,Z=(top,c[2]) if abs(top-c[2])<=tol else (a[2],head)
                if max(abs(offset(lo)),abs(offset(hi)),abs(z-Z))>EPS:
                    runs=subtract([(lo,hi)],[*open_runs(holes,1,z),*open_runs(voids,1,Z)])
                    out.extend((point(l,h,side),point(r,h,side)) for l,r in runs
                               for h,side in ((z,False),(Z,True)))
            if vertical:
                x,X=(length,s) if abs(s-length)<=tol else (0.,t)
                gap=max(abs(offset(X)),abs(x-X))
                if gap<=tol and max(gap,abs(slope))>EPS:
                    runs=intersect([(a[2],top)],[(c[2],head)])
                    runs=subtract(runs,[*open_runs(holes,0,x),*open_runs(voids,0,X)])
                    out.extend((point(q,l,side),point(q,r,side)) for l,r in runs
                               for q,side in ((x,False),(X,True)))
    return tuple(out)


def intervals(p,q,segments,*,spatial=False,eps=EPS,depth_eps=None):
    """Collinear overlap; optional equality in actual projected depth."""
    a,b=(p[::2],q[::2]) if spatial else (p,q)
    if depth_eps is None:depth_eps=eps*4
    for P,Q in segments:
        c,d=(P[::2],Q[::2]) if spatial else (P,Q)
        hit=overlap(a,b,c,d,eps)
        if hit is None:continue
        if spatial:
            dc=(d[0]-c[0],d[1]-c[1]);den=sum(x*x for x in dc)
            if den<=eps**2:continue
            if any(abs(_lerp(p,q,t)[1]-(P[1]+(Q[1]-P[1])*sum((x-y)*k for x,y,k in zip(_lerp(a,b,t),c,dc))/den))>depth_eps for t in hit):continue
        yield hit


def trim(line,segments,eps=EPS):
    a,b=line
    hidden=list(intervals(a,b,segments,eps=eps))
    if not hidden:return [line]
    return [(_lerp(a,b,l),_lerp(a,b,r)) for l,r in subtract([(0.,1.)],hidden) if math.dist(a,b)*(r-l)>eps]


def projected_seams(drawing):
    """Only frontmost joints, for native 2D facade/background linework."""
    raw=seams(drawing)+near_masonry_seams(drawing)
    if not raw:return ()
    previous=drawing.lines
    try:
        drawing.lines={i:(a,b,False) for i,(a,b) in enumerate(raw)}
        return drawing.visible(apply_flush=False)
    finally:drawing.lines=previous


def trim_block(block,segments,eps=EPS):
    """Trim structural railing strokes, not glass or carpentry detail."""
    from .railings import RailSymbol
    from dataclasses import replace
    import hashlib
    symbol=block.symbol
    if not isinstance(symbol,RailSymbol):return block
    sx,sy,_=block.scales
    def world(p):return (block.x+p[0]*sx,block.y+p[1]*sy)
    def local(p):return ((p[0]-block.x)/sx,(p[1]-block.y)/sy)
    out=[];changed=False
    for a,b in symbol.strokes:
        line=world(a),world(b);parts=trim(line,segments,eps)
        if parts==[line]:out.append((a,b))
        else:changed=True;out.extend((local(p),local(q)) for p,q in parts)
    if not changed:return block
    if not(out or symbol.glass or symbol.fine):return None
    name=symbol.name+'_FL_'+hashlib.sha256(repr(out).encode('ascii')).hexdigest()[:16]
    return replace(block,symbol=replace(symbol,strokes=tuple(out),name=name))


def cut_seams(targets,others):
    """Shared boundaries inside actually cut material (2D polygons)."""
    from .isometric import _Drawing
    d=_Drawing(lambda p:(p[0],0.,p[1]))
    for poly in others:d.surface(poly,structural=True)
    for poly in targets:d.surface(poly,structural=True,flush=True)
    return tuple((a[::2],b[::2]) for a,b in seams(d))
