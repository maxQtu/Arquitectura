# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared planar geometry, independent of elevation/section generators."""
from dataclasses import dataclass
import math
from .roofs import _contains

EPS=1e-7 # metres

def dot(a,b): return a[0]*b[0]+a[1]*b[1]


def sub(a,b): return (a[0]-b[0],a[1]-b[1])


def scale(p,f): return (p[0]*f,p[1]*f)


def edges(poly): return zip(poly,poly[1:]+poly[:1])


@dataclass(frozen=True)
class Cut:
    a: tuple
    b: tuple
    # positive: look towards the left of A -> B; negative reverses view.
    side: int=1
    def __post_init__(self):
        if len(self.a)!=2 or len(self.b)!=2 or not all(math.isfinite(v) for v in (*self.a,*self.b)) or self.side not in (-1,1) or self.length<.001:
            raise ValueError('Indica dos puntos distintos para la línea de sección.')
    @property
    def length(self): return math.dist(self.a,self.b)
    @property
    def u(self): return scale(sub(self.b,self.a),1/self.length)
    @property
    def n(self): return (-self.u[1],self.u[0])
    def xy(self,p,f=1.):
        q=sub(scale(p,f),self.a);return dot(q,self.u),dot(q,self.n)
    def point(self,t,f=1.): return ((self.a[0]+t*self.u[0])/f,(self.a[1]+t*self.u[1])/f)
    def project(self,x): return x if self.side==1 else self.length-x


def merge(ranges):
    out=[]
    for a,b in sorted((a,b) for a,b in ranges if b-a>EPS):
        if out and a<=out[-1][1]+EPS:out[-1]=(out[-1][0],max(b,out[-1][1]))
        else:out.append((a,b))
    return out


def subtract(ranges,holes):
    out=[];holes=merge(holes)
    for a,b in merge(ranges):
        for c,d in holes:
            if d<=a+EPS:continue
            if c>=b-EPS:break
            if c>a+EPS:out.append((a,min(b,c)))
            a=max(a,d)
            if a>=b-EPS:break
        if b-a>EPS:out.append((a,b))
    return out


def intersect(a,b):
    return merge((max(x,u),min(y,v)) for x,y in a for u,v in b)


def intervals(cut,poly,f=1.):
    """True intervals of the finite cut inside a simple planar polygon."""
    p=tuple(cut.xy(v,f) for v in poly)
    xs=[0.,cut.length]
    for (x,y),(X,Y) in edges(p):
        if abs(y)<=EPS:xs.append(x)
        if abs(Y)<=EPS:xs.append(X)
        if y*Y<0:xs.append(x+(X-x)*(-y)/(Y-y))
    xs=sorted(set(max(0.,min(cut.length,t)) for t in xs))
    return merge((a,b) for a,b in zip(xs,xs[1:]) if b-a>EPS and _contains(p,((a+b)/2,0.),EPS))


def rectangle_union(rects):
    """Boundary of union of axis-aligned section rectangles, without seams."""
    rects=[tuple(round(v,7) for v in r) for r in rects if r[1]-r[0]>EPS and r[3]-r[2]>EPS]
    if not rects:return []
    levels=sorted({z for a,b,c,d in rects for z in (c,d)})
    out=[];last=[];vertical={}
    for lo,hi in zip(levels,levels[1:]):
        mid=(lo+hi)/2
        current=merge((a,b) for a,b,c,d in rects if c<mid<d)
        for a,b in subtract(current,last)+subtract(last,current):out.append(((a,lo),(b,lo)))
        for a,b in current:
            for x in (a,b):vertical.setdefault(x,[]).append((lo,hi))
        last=current
    out.extend(((a,levels[-1]),(b,levels[-1])) for a,b in last)
    for x,ranges in vertical.items():out.extend(((x,a),(x,b)) for a,b in merge(ranges))
    return out

