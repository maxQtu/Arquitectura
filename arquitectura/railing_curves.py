# SPDX-License-Identifier: GPL-3.0-or-later
"""Circular offsets and joins for railing centreline and plan outline."""
from dataclasses import dataclass
import math

from ezdxf.math import ConstructionCircle, ConstructionRay, ParallelRaysError, Vec2, bulge_to_arc


@dataclass(frozen=True)
class Edge:
    a: Vec2
    b: Vec2
    bulge: float

    @property
    def sweep(self):
        return 4.*math.atan(self.bulge)

    @property
    def circle(self):
        center,_,_,radius=bulge_to_arc(self.a,self.b,self.bulge)
        return ConstructionCircle(center,radius)

    @property
    def length(self):
        return self.circle.radius*abs(self.sweep) if self.bulge else self.a.distance(self.b)

    def offset(self,distance):
        if not self.bulge:
            v=(self.b-self.a).normalize().orthogonal()*distance
            return Edge(self.a+v,self.b+v,0.)
        circle=self.circle
        radius=circle.radius-math.copysign(1.,self.bulge)*distance
        if radius<=1e-10:
            raise ValueError('El radio de la curva debe permitir el ancho de la barandilla.')
        c=circle.center
        return Edge(c+(self.a-c).normalize(radius),c+(self.b-c).normalize(radius),self.bulge)

    def trimmed(self,a,b,tol):
        if not self.bulge:
            if (b-a).dot((self.b-self.a).normalize())<=tol:
                raise ValueError('La unión reduce demasiado un tramo de barandilla.')
            return Edge(a,b,0.)
        c=self.circle.center
        turn=lambda old,new: math.remainder((new-c).angle-(old-c).angle,math.tau)
        sweep=self.sweep+turn(self.b,b)-turn(self.a,a)
        if sweep*self.bulge<=0. or abs(sweep)>=math.tau-1e-9:
            raise ValueError('La unión reduce demasiado un arco de barandilla.')
        return Edge(a,b,math.tan(sweep/4.))

    def points(self,count):
        if not self.bulge:
            return (tuple(self.a),tuple(self.b))
        circle=self.circle
        angle=(self.a-circle.center).angle
        return (tuple(self.a),*(tuple(circle.point_at(angle+self.sweep*i/count))
                                for i in range(1,count)),tuple(self.b))


def _edges(points,bulges):
    return tuple(Edge(Vec2(a),Vec2(b),bulge) for a,b,bulge in zip(points,points[1:],bulges))


def _join(left,right,corner,limit,tol):
    if left.b.distance(right.a)<=tol:
        return left.b,left.b
    try:
        if left.bulge and right.bulge:
            intersections=left.circle.intersect_circle(right.circle,abs_tol=tol)
        elif left.bulge:
            intersections=left.circle.intersect_ray(ConstructionRay(right.a,right.b),abs_tol=tol)
        elif right.bulge:
            intersections=right.circle.intersect_ray(ConstructionRay(left.a,left.b),abs_tol=tol)
        else:
            intersections=(ConstructionRay(left.a,left.b).intersect(ConstructionRay(right.a,right.b)),)
    except ParallelRaysError:
        intersections=()
    if intersections:
        nearest=min(intersections,key=corner.distance)
        if corner.distance(nearest)<=limit:
            return nearest,nearest
    return left.b,right.a


def _offset_path(edges,offsets,closed,width):
    shifted=[edge.offset(distance) for edge,distance in zip(edges,offsets)]
    tol=max(width*1e-8,1e-11)
    joins=[_join(a,b,source.b,width*4.,tol)
           for a,b,source in zip(shifted,shifted[1:],edges)]
    closing=_join(shifted[-1],shifted[0],edges[0].a,width*4.,tol) if closed else None
    starts=[closing[1] if closing else shifted[0].a,*(b for _,b in joins)]
    ends=[*(a for a,_ in joins),closing[0] if closing else shifted[-1].b]
    result=[]
    for i,(edge,a,b) in enumerate(zip(shifted,starts,ends)):
        if result and result[-1].b.distance(a)>tol:
            result.append(Edge(result[-1].b,a,0.))
        result.append(edge.trimmed(a,b,tol))
    if closing and result[-1].b.distance(result[0].a)>tol:
        result.append(Edge(result[-1].b,result[0].a,0.))
    return tuple(result)


def aligned_curves(points,bulges,width,modes):
    if not any(modes):
        return points,bulges
    origin=Vec2(points[0])
    edges=_edges(tuple(Vec2(p)-origin for p in points),bulges)
    closed=len(points)>2 and math.dist(points[0],points[-1])<=1e-9
    axis=_offset_path(edges,tuple(mode*width/2. for mode in modes),closed,width)
    return (tuple(tuple(edge.a+origin) for edge in axis)+(tuple(axis[-1].b+origin),),
            tuple(edge.bulge for edge in axis))


def outline_paths(points,bulges,width):
    edges=_edges(points,bulges)
    closed=len(points)>2 and math.dist(points[0],points[-1])<=1e-9
    left=_offset_path(edges,(width/2.,)*len(edges),closed,width)
    right=_offset_path(edges,(-width/2.,)*len(edges),closed,width)
    if closed:
        return tuple(tuple((*e.a,e.bulge) for e in side) for side in (left,right))
    reverse=tuple(Edge(e.b,e.a,-e.bulge) for e in reversed(right))
    end=Edge(left[-1].b,reverse[0].a,0.)
    start=Edge(reverse[-1].b,left[0].a,0.)
    return (tuple((*e.a,e.bulge) for e in (*left,end,*reverse,start)),)


def preview_paths(paths):
    for path in paths:
        points=tuple(p[:2] for p in path)
        for edge in _edges(points+(points[0],),tuple(p[2] for p in path)):
            samples=edge.points(max(2,math.ceil(abs(edge.sweep)/math.radians(3.))))
            yield from zip(samples,samples[1:])


def bay_points(points,bulges,spacing):
    result=[points[0]]
    for edge in _edges(points,bulges):
        if not edge.bulge:
            result.append(tuple(edge.b))
            continue
        count=max(1,math.ceil(edge.length/spacing-1e-9),math.ceil(abs(edge.sweep)/math.radians(45.)))
        if count>10000:
            raise ValueError('La barandilla no puede medir más de 1000 m.')
        result.extend(edge.points(count)[1:])
    return tuple(result)
