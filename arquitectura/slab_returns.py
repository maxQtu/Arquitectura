# SPDX-License-Identifier: GPL-3.0-or-later
"""Derived vertical returns at the common edge of two graded slab panels."""
from functools import lru_cache
import math

from .slab_grades import Grade


def with_returns(slabs,factor,holes=()):
    """Keep authored panels intact and add view-only material below the high panel."""
    slabs=tuple(slabs)
    return slabs+returns(slabs,factor,tuple(tuple(hole) for hole in holes))


@lru_cache(maxsize=32)
def returns(slabs,factor,holes=()):
    from .level_connections import plain_slab,shared_edge
    from .roofs import _edges
    from .slabs import Slab

    flat=sorted((slab for slab in slabs if plain_slab(slab)),key=lambda slab:slab.grade.start)
    if len(flat)<2 or flat[-1].grade.start-flat[0].grade.start<.001-1e-9:
        return ()

    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPainterPath,QPolygonF

    origin=flat[0].footprint[0]
    eps=1e-6/factor

    def path(ring):
        result=QPainterPath()
        result.addPolygon(QPolygonF([QPointF(x-origin[0],y-origin[1]) for x,y in ring]))
        result.closeSubpath()
        return result

    borders=[path(slab.footprint) for slab in flat]
    obstacles=[path(slab.footprint) for slab in slabs if slab.grade.kind=='step']
    voids=[path(hole) for hole in holes]
    output=[]
    for index,high in enumerate(flat):
        upper=borders[index]
        # The return starts at the fixed high edge and projects into its
        # footprint, below the soffit of the high slab.
        top=high.grade.start-high.total_depth_m
        fills={}
        for low,lower in zip(flat[:index],borders[:index]):
            if high.grade.start-low.grade.start<.001-1e-9:
                continue
            bottom=low.grade.start-low.total_depth_m
            if top-bottom<=1e-6:
                continue
            if not upper.boundingRect().adjusted(-eps,-eps,eps,eps).intersects(lower.boundingRect()):
                continue
            width=low.thickness_m/factor
            for a,b in _edges(high.footprint):
                for p,q in _edges(low.footprint):
                    # CCW outlines run in opposite directions when their
                    # interiors meet on opposite sides of this shared edge.
                    if (b[0]-a[0])*(q[0]-p[0])+(b[1]-a[1])*(q[1]-p[1])>=0.:
                        continue
                    edge=shared_edge(a,b,p,q,eps)
                    if edge is None:
                        continue
                    u,v=edge
                    length=math.dist(a,b)
                    # Slab points are stored counterclockwise, so the left of
                    # the original high edge is the supporting side.
                    dx,dy=(a[1]-b[1])*width/length,(b[0]-a[0])*width/length
                    strip=path((u,v,(v[0]+dx,v[1]+dy),(u[0]+dx,u[1]+dy))).intersected(upper)
                    for blocked in obstacles:
                        strip=strip.subtracted(blocked)
                    fills[bottom]=fills[bottom].united(strip) if bottom in fills else strip

        covered=QPainterPath()
        for bottom,fill in sorted(fills.items()):
            for void in voids:
                fill=fill.subtracted(void)
            output.extend(Slab(ring,high.name,top-bottom,grade=Grade('flat',top,top))
                          for ring in _solid_rings(fill.subtracted(covered),origin,eps))
            covered=covered.united(fill)
    return tuple(output)


def _solid_rings(path,origin,eps):
    from ezdxf.math.triangulation import mapbox_earcut_2d
    from .level_zones import area
    from .roofs import _contains
    from .slabs import polygon

    loops=[]
    for subpath in path.simplified().toSubpathPolygons():
        ring=tuple((p.x()+origin[0],p.y()+origin[1]) for p in subpath)
        try:
            loops.append(polygon(ring))
        except ValueError:
            continue
    loops.sort(key=area,reverse=True)
    parents=[];depths=[]
    for i,ring in enumerate(loops):
        parent=next((j for j in reversed(range(i)) if _contains(loops[j],ring[0],eps,strict=True)),None)
        parents.append(parent)
        depths.append(0 if parent is None else depths[parent]+1)
    for i,ring in enumerate(loops):
        if depths[i]%2:
            continue
        holes=[loop for j,loop in enumerate(loops) if parents[j]==i]
        if not holes:
            yield ring
            continue
        for triangle in mapbox_earcut_2d(ring,holes):
            points=tuple((point.x,point.y) for point in triangle)
            if area(points)>eps**2:
                yield polygon(points)
