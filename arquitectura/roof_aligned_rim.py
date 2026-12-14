# SPDX-License-Identifier: GPL-3.0-or-later
"""Continuous external inclined rim for a convex all-eave roof with voids.

The outer strip has the same local planes as the exterior eaves even when
courtyards change the interior roof partition. Reuse the convex solid kernel
only for that strip. Preserve the interior roof faces and vertical holes.
"""
from dataclasses import dataclass, replace
from functools import lru_cache
import math
from .roofs import _edges, _sub, _cross, _area2, _point_segment_distance
from .roof_rims import overlap


@dataclass(frozen=True)
class AlignedRim:
    rings: tuple
    corners: tuple
    mesh: object
    factor: float

    def upper_point(self,p,eps):
        return next((q for a,q in self.corners if math.dist(p,a)<=eps),p)


@lru_cache(maxsize=24)
def aligned(g,factor,depth,walls=()):
    """Return exact top face rings and side cells, or None for unsupported rims.

    No change to a partial wall contact, gable, or concave exterior. These
    need a separate nonconvex offset solver; retain the established renderer.
    """
    if not g.holes or not g.eave_slopes or any(s<=0. for s in g.eave_slopes):return None
    if max(g.eave_slopes)-min(g.eave_slopes)<=1e-8:return None
    eps=max(g.epsilon*16,1e-8/factor)
    outer=g.eaves
    if any(_cross(_sub(a,outer[i-1]),_sub(b,a))<=eps**2 for i,(a,b) in enumerate(_edges(outer))):return None
    ids=[]
    for a,b in _edges(outer):
        hits=[i for i,f in enumerate(g.faces) if min(max(math.dist(a,f.edge[0]),math.dist(b,f.edge[1])),max(math.dist(a,f.edge[1]),math.dist(b,f.edge[0])))<=eps]
        if len(hits)!=1:return None
        ids.append(hits[0])
    from .inclined_slab_edges import mesh
    try:
        m=mesh(replace(g,holes=(),faces=tuple(g.faces[i] for i in ids)),(None,)*len(outer),factor,depth,walls,())
    except (ValueError,ArithmeticError):return None
    rings=[f.points for f in g.faces];corners={}
    for cell in m.cells:
        idx=ids[cell.face];f=g.faces[idx]
        poly=next((r for key,r in cell.faces if key=='top'),())
        top=tuple(((p[0]+m.origin[0])/factor,(p[1]+m.origin[1])/factor) for p in poly)
        if len(top)<3:return None
        # Exterior part of the upper cell's boundary, in its actual order.
        on=[any(overlap(a,b,c,d,eps) is not None and _point_segment_distance(a,c,d)<=eps and _point_segment_distance(b,c,d)<=eps for c,d in _edges(m.rim)) for a,b in _edges(top)]
        starts=[i for i,t in enumerate(on) if t and not on[i-1]]
        if len(starts)!=1:return None
        i=starts[0];path=[top[i]]
        while on[i]:
            i=(i+1)%len(top);path.append(top[i])
        a,b=f.edge
        if math.dist(path[0],a)+math.dist(path[-1],b)>math.dist(path[-1],a)+math.dist(path[0],b):path.reverse()
        for original,new in ((a,path[0]),(b,path[-1])):
            if original in corners and math.dist(corners[original],new)>eps:return None
            corners[original]=new
        ring=f.points;new_ring=None
        for k,(p,q) in enumerate(_edges(ring)):
            if math.dist(p,a)<=eps and math.dist(q,b)<=eps:
                new_ring=tuple(path)+ring[k+2:]+ring[:k] if k+1<len(ring) else tuple(path)+ring[1:k]
                break
            if math.dist(p,b)<=eps and math.dist(q,a)<=eps:
                new_ring=tuple(reversed(path))+ring[k+2:]+ring[:k] if k+1<len(ring) else tuple(reversed(path))+ring[1:k]
                break
        if not new_ring or len(new_ring)<3 or _area2(new_ring)<=eps**2:return None
        rings[idx]=new_ring
    if len(corners)!=len(outer) or len(m.cells)!=len(ids):return None
    return AlignedRim(tuple(rings),tuple(corners.items()),m,factor)


def draw_sides(drawing,model,base,units,tile_depth):
    """Only the outside shell, never the outer-only mesh's interior creases."""
    for cell in model.mesh.cells:
        for name,ring in cell.faces:
            if not isinstance(name,tuple) or name[0]!='side':continue
            points=tuple(model.mesh.world(cell,p,base,units) for p in ring)
            drawing.surface(points,structural=True)
            drawing.shell(points,joint=True)
            tops=[p for p in ring if abs(p[2])<=1e-8]
            if len(tops)<2:continue
            a,b=max(((p,q) for p in tops for q in tops),key=lambda ab:math.dist(*ab))
            a,b=(model.mesh.world(cell,p,base,units) for p in (a,b))
            A,B=((p[0],p[1],p[2]+tile_depth) for p in (a,b))
            drawing.surface((a,b,B,A),structural=True)
            drawing.line(a,b);drawing.line(A,B)
            drawing.line(a,A,joint=True);drawing.line(b,B,joint=True)
