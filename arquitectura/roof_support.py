# SPDX-License-Identifier: GPL-3.0-or-later
"""Intersections between the inclined soffit and level-height supports."""
import math

from .axis_walls import AxisWall, _corner_miter_polygons
from .roof_openings import cuts
from .roofs import _at, _contains, _edges, _sub


class RoofSoffit:
    def __init__(self, roof, factor, metres_per_unit=1.):
        from .roof_hole_edges import model
        self.remats=model(roof.geometry,roof.openings,factor*metres_per_unit,roof.inclined_slab_m)
        self.depth=roof.inclined_slab_m
        self.units=metres_per_unit
        self.geometry = roof.geometry
        if self.geometry.mixed is not None:
            from .mixed_roof import soffit
            self.geometry=soffit(self.geometry)
        self.factor = factor
        self.boundaries = (self.geometry.eaves, *self.geometry.holes)
        self.rings = (*self.boundaries,
                      *(face.points for face in self.geometry.faces))

    def runs(self, a, b):
        """Return parameter intervals and rise above the nominal ceiling."""
        runs=self._nominal_runs(a,b)
        if self.remats:
            yield from self.remats.raise_runs(a,b,tuple(runs),self.depth,self.units)
        else:yield from runs

    def _nominal_runs(self,a,b):
        a = tuple(v/self.factor for v in a)
        b = tuple(v/self.factor for v in b)
        direction = _sub(b,a)
        g = self.geometry
        eps = g.epsilon*8
        stations = cuts(a,b,self.rings,eps)
        for left,right in zip(stations,stations[1:]):
            point = _at(a,direction,(left+right)/2)
            if _contains(g.eaves,point,eps) and not any(
                    _contains(hole,point,eps,strict=True) for hole in g.holes):
                yield left,right,g.height_at(_at(a,direction,left))*self.factor,g.height_at(_at(a,direction,right))*self.factor

    def section(self, cut, intervals, datum):
        for start,end in intervals:
            for a,b,za,zb in self.runs(cut.point(start),cut.point(end)):
                yield start+(end-start)*a,start+(end-start)*b,datum+za,datum+zb

    def raised_front(self, spans, point, support_keys, eps):
        """Only the face drawn at the ceiling can lose its horizontal edge."""
        for left,right,edge in spans:
            if edge.wall not in support_keys:
                continue
            a = point(left,edge.depth(left))
            b = point(right,edge.depth(right))
            for start,end,za,zb in self.runs(a,b):
                if max(za,zb)>eps:
                    yield left+(right-left)*start,left+(right-left)*end


def support_keys(source):
    return {w.wall_id for w in source.walls if w.height_m is None} | {p.key for p in source.pillars}


def section_extensions(profiles, datum, contacts):
    """Free edges of the material between the old ceiling and the soffit."""
    from .planar_geometry import EPS, subtract

    profile = [part for part in profiles if max(part[2:])>datum+EPS]
    for i,(a,b,za,zb) in enumerate(profile):
        before = profile[i-1] if i else None
        after = profile[i+1] if i+1<len(profile) else None
        left = before[3] if before and abs(before[1]-a)<=EPS else datum
        right = after[2] if after and abs(after[0]-b)<=EPS else datum
        if za>left+EPS:
            yield (a,left),(a,za)
        if zb>right+EPS:
            yield (b,right),(b,zb)
        for start,end in subtract([(a,b)],contacts):
            yield (start,datum),(end,datum)


def trim_section_soffit(lines, contacts):
    from .planar_geometry import EPS, subtract

    for a,b in lines:
        if b[0]-a[0]<=EPS:
            yield a,b
            continue
        slope = (b[1]-a[1])/(b[0]-a[0])
        for left,right in subtract([(a[0],b[0])],contacts):
            yield (left,a[1]+(left-a[0])*slope),(right,a[1]+(right-a[0])*slope)


def pillar_ring(pillar, drawing):
    if not pillar.circular:
        return pillar.points
    # Align the sampled extrema to the projection in both parts of the pillar.
    origin = drawing.project((0.,0.,0.))[0]
    angle = math.atan2(drawing.project((0.,1.,0.))[0]-origin,
                       drawing.project((1.,0.,0.))[0]-origin)
    return tuple((pillar.center[0]+pillar.radius*math.cos(angle+i*math.tau/48),
                  pillar.center[1]+pillar.radius*math.sin(angle+i*math.tau/48)) for i in range(48))


def add_extensions(drawing, source, source_factor, soffit, datum):
    """Extend exterior faces without introducing a line at the old ceiling."""
    from .isometric import EPS, _lerp

    walls = _corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',EPS))
    rings = [(ring,not isinstance(wall,AxisWall)) for wall,ring in zip(source.walls,walls)
             if wall.height_m is None]
    rings.extend((pillar_ring(pillar,drawing),pillar.circular) for pillar in source.pillars)
    boundaries = [tuple(tuple(v*soffit.factor for v in p) for p in ring) for ring in soffit.boundaries]
    for ring,smooth in rings:
        polygon = tuple(tuple(v*source_factor for v in p) for p in ring)
        extrema = (min(polygon,key=lambda p:drawing.project((*p,0.))[0]),
                   max(polygon,key=lambda p:drawing.project((*p,0.))[0])) if smooth else ()
        for a,b in _edges(polygon):
            runs = tuple(soffit.runs(a,b))
            for i,(start,end,za,zb) in enumerate(runs):
                if max(za,zb)<=EPS:
                    continue
                p,q = _lerp(a,b,start),_lerp(a,b,end)
                upper = ((*p,datum+za),(*q,datum+zb))
                drawing.surface(((*p,datum),(*q,datum),upper[1],upper[0]),structural=True)
                drawing.line(*upper,joint=True)
                if (i==0 or runs[i-1][1]<start-EPS) and (start>EPS or not smooth or a in extrema):
                    drawing.line((*p,datum),upper[0],joint=True)
                if (i+1==len(runs) or runs[i+1][0]>end+EPS) and (end<1.-EPS or not smooth or b in extrema):
                    drawing.line((*q,datum),upper[1],joint=True)
        for boundary in boundaries:
            for a,b in _edges(boundary):
                stations = cuts(a,b,(polygon,),EPS)
                for start,end in zip(stations,stations[1:]):
                    if not _contains(polygon,_lerp(a,b,(start+end)/2),EPS,strict=True):
                        continue
                    p,q = _lerp(a,b,start),_lerp(a,b,end)
                    for l,r,za,zb in soffit.runs(p,q):
                        u,v = _lerp(p,q,l),_lerp(p,q,r)
                        if max(za,zb)>EPS:
                            rim = ((*u,datum),(*v,datum),(*v,datum+zb),(*u,datum+za))
                            drawing.surface(rim,outline=True,structural=True)
