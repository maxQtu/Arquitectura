# SPDX-License-Identifier: GPL-3.0-or-later
"""Spatial contacts of masonry parapets and their sloping coping.

Intersect actual nonparallel planar faces, including their holes. Depth-test
all resulting lines in the caller's ordinary visibility solver. No screen
space guessing or joints between coincident planes.
"""
from dataclasses import dataclass
import math
from .roofs import _contains
from .roof_openings import cuts

EPS=1e-7


def _sub(a,b):return tuple(x-y for x,y in zip(a,b))
def _dot(a,b):return sum(x*y for x,y in zip(a,b))
def _at(a,v,t):return tuple(x+t*y for x,y in zip(a,v))
def _cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])


@dataclass(frozen=True)
class Face:
    ring: tuple
    holes: tuple
    normal: tuple
    bounds: tuple
    axes: tuple

    @classmethod
    def from_ring(cls,ring,holes):
        if len(ring)<3:return None
        o=ring[0]; n=None
        for i in range(1,len(ring)-1):
            v=_cross(_sub(ring[i],o),_sub(ring[i+1],o)); length=math.hypot(*v)
            if length>EPS**2:n=tuple(x/length for x in v);break
        if n is None:return None
        if any(abs(_dot(_sub(p,o),n))>EPS*8 for p in ring):return None
        drop=max(range(3),key=lambda i:abs(n[i]))
        return cls(tuple(ring),tuple(holes),n,tuple((min(p[i] for p in ring),max(p[i] for p in ring)) for i in range(3)),tuple(i for i in range(3) if i!=drop))


def _span(face,p,v):
    ts=tuple(_dot(_sub(q,p),v) for q in face.ring)
    return min(ts),max(ts)


def intersection(a,b):
    if any(x>Y+EPS or y>X+EPS for (x,X),(y,Y) in zip(a.bounds,b.bounds)):return ()
    direction=_cross(a.normal,b.normal);size=math.hypot(*direction)
    if size<=1e-8:return ()
    direction=tuple(x/size for x in direction)
    # Work relative to the first face to preserve precision at survey coordinates.
    v=_at(b.normal,a.normal,-_dot(a.normal,b.normal))
    p=_at(a.ring[0],v,_dot(_sub(b.ring[0],a.ring[0]),b.normal)/_dot(v,v))
    l,r=_span(a,p,direction);L,R=_span(b,p,direction);lo,hi=max(l,L),min(r,R)
    if hi-lo<=EPS:return ()
    start,end=_at(p,direction,lo),_at(p,direction,hi)
    planes=[];stations={0.,1.}
    for face in (a,b):
        def xy(p):return tuple(p[i]-face.ring[0][i] for i in face.axes)
        ring=tuple(map(xy,face.ring));holes=tuple(tuple(map(xy,h)) for h in face.holes)
        s,t=xy(start),xy(end)
        stations.update(cuts(s,t,(ring,*holes),EPS))
        planes.append((s,t,ring,holes))
    out=[];ts=sorted(stations)
    for l,r in zip(ts,ts[1:]):
        if (r-l)*(hi-lo)<=EPS:continue
        m=(l+r)/2
        if all(_contains(ring,_at(s,_sub(t,s),m),EPS*4) and not any(_contains(h,_at(s,_sub(t,s),m),EPS*4,strict=True) for h in holes) for s,t,ring,holes in planes):
            out.append((_at(start,_sub(end,start),l),_at(start,_sub(end,start),r)))
    return tuple(out)


def add_contacts(drawing):
    """Intersect peto/other faces and faces of different parapet runs."""
    if not drawing.peto_faces:return
    other=[f for ring,holes in drawing.contact_faces if (f:=Face.from_ring(ring,holes)) is not None]
    petos=[(Face.from_ring(ring,holes),owner) for (ring,holes),owner in zip(drawing.peto_faces,drawing.peto_owners)]
    for i,(face,owner) in enumerate(petos):
        if face is not None:
            for f in other:
                for a,b in intersection(face,f):drawing.line(a,b)
            for f,other_owner in petos[:i]:
                if f is not None and owner is not other_owner:
                    for a,b in intersection(face,f):drawing.line(a,b)
