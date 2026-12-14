# SPDX-License-Identifier: GPL-3.0-or-later
"""Perpendicular and wall-aligned edge cuts for an inclined roof slab."""
from dataclasses import dataclass
import math

from .axis_walls import _corner_miter_polygons
from .roof_openings import cuts
from .roofs import _at, _contains, _cross, _dot, _edges, _point_segment_distance, _sub


def wall_faces(source, factor):
    """Exposed plan faces of the full-height walls that reach the soffit."""
    if source is None:
        return ()
    polygons = _corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',1e-7))
    return tuple((tuple(v*factor for v in a),tuple(v*factor for v in b))
                 for wall,ring in zip(source.walls,polygons) if wall.height_m is None
                 for a,b in _edges(ring))


def overlap(a,b,c,d,eps):
    direction = _sub(b,a)
    length = math.hypot(*direction)
    if length<=eps or max(abs(_cross(direction,_sub(p,a))) for p in (c,d))>eps*length:
        return None
    low,high = sorted(_dot(_sub(p,a),direction)/(length*length) for p in (c,d))
    low,high = max(0.,low),min(1.,high)
    return (low,high) if (high-low)*length>eps else None


@dataclass(frozen=True)
class Rim:
    a: tuple
    b: tuple
    upper_a: tuple
    upper_b: tuple
    flush: bool


class InclinedRims:
    def __init__(self, geometry, holes, depth, walls=(), *, vertical_holes=()):
        self.eps = geometry.epsilon*8
        masks = tuple(f.points for f in geometry.faces)
        self.rings = []
        for ring in (geometry.eaves,*dict.fromkeys(holes)):
            pieces = []
            for a,b in _edges(ring):
                vector = _sub(b,a)
                length = math.hypot(*vector)
                if length<=self.eps:
                    continue
                normal = (-vector[1]/length,vector[0]/length)
                contacts = [h for c,d in walls if (h:=overlap(a,b,c,d,self.eps)) is not None]
                stations = sorted(set(cuts(a,b,masks,self.eps)).union(v for h in contacts for v in h))
                for l,r in zip(stations,stations[1:]):
                    if (r-l)*length<=self.eps:
                        continue
                    mid = (l+r)/2
                    p = _at(a,vector,mid)
                    face = next((f for f in geometry.faces if _contains(f.points,p,self.eps)),None)
                    flush = ring in vertical_holes or any(start<=mid<=end for start,end in contacts)
                    slope = 0. if flush or face is None else _dot(face.normal,normal)*geometry.face_slope(face)/100.
                    distance = -depth*slope/(1.+slope*slope)
                    pieces.append((_at(a,vector,l),_at(a,vector,r),normal,distance,flush))
            rims = []
            for i,(a,b,normal,distance,flush) in enumerate(pieces):
                def miter(p,neighbor):
                    _,_,other,offset, _ = neighbor
                    det = _cross(normal,other)
                    if abs(det)<=1e-8:
                        return _at(p,normal,distance)
                    shift=((distance*other[1]-offset*normal[1])/det,
                           (offset*normal[0]-distance*other[0])/det)
                    # Near a straight continuation, different setbacks can
                    # intersect far past the roof. Keep each offset local so
                    # the rim renderer can close the short change in section.
                    if _dot(normal,other)>0. and math.hypot(*shift)>depth:
                        return _at(p,normal,distance)
                    return _at(p,shift,1.)
                rims.append(Rim(a,b,miter(a,pieces[i-1]),miter(b,pieces[(i+1)%len(pieces)]),flush))
            self.rings.append(tuple(rims))
        self.edges = tuple(part for ring in self.rings for part in ring)

    def upper_point(self,p):
        for rim in self.edges:
            if _point_segment_distance(p,rim.a,rim.b)<=self.eps:
                vector = _sub(rim.b,rim.a)
                t = max(0.,min(1.,_dot(_sub(p,rim.a),vector)/_dot(vector,vector)))
                return _at(rim.upper_a,_sub(rim.upper_b,rim.upper_a),t)
        return p

    def upper_ring(self,ring):
        result = []
        for a,b in _edges(ring):
            parts = []
            direction = _sub(b,a)
            length = math.hypot(*direction)
            if length<=self.eps:
                continue
            tolerance = self.eps/length
            for rim in self.edges:
                hit = overlap(a,b,rim.a,rim.b,self.eps)
                if hit is None:
                    continue
                vector = _sub(rim.b,rim.a)
                def upper(t):
                    p = _at(a,direction,t)
                    station = max(0.,min(1.,_dot(_sub(p,rim.a),vector)/_dot(vector,vector)))
                    return _at(rim.upper_a,_sub(rim.upper_b,rim.upper_a),station)
                parts.append((*hit,upper(hit[0]),upper(hit[1])))
            points = []
            cursor = 0.
            for left,right,u,v in sorted(parts):
                if left-cursor>tolerance:
                    points.extend(self.upper_point(_at(a,direction,t)) for t in (cursor,left))
                points.extend((u,v))
                cursor = max(cursor,right)
            if 1.-cursor>tolerance:
                points.extend((self.upper_point(_at(a,direction,cursor)),self.upper_point(b)))
            for p in points:
                if not result or math.dist(p,result[-1])>self.eps:
                    result.append(p)
        if len(result)>1 and math.dist(result[0],result[-1])<=self.eps:
            result.pop()
        return tuple(result)

    def free_edge(self,p):
        hits = [part for part in self.edges if _point_segment_distance(p,part.a,part.b)<=self.eps]
        return bool(hits) and not any(part.flush for part in hits)
