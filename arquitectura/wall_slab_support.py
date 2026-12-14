# SPDX-License-Identifier: GPL-3.0-or-later
"""Use the upper surfaces of local slab panels as a wall's physical support."""
from dataclasses import dataclass
import math

from .intelligent_stairs import add, dot, mul, sub
from .roof_openings import cuts
from .roofs import _area2, _clip, _contains, _edges, _interior_point
from .slab_grades import Grade, plane

EPS=1e-7


@dataclass(frozen=True)
class Surface:
    ring: tuple
    z: object

    @property
    def bounds(self):
        return bounds(self.ring)


def bounds(ring):
    xs,ys=zip(*ring)
    return min(xs),max(xs),min(ys),max(ys)


def overlaps(a,b):
    return a[0]<=b[1]+EPS and b[0]<=a[1]+EPS and a[2]<=b[3]+EPS and b[2]<=a[3]+EPS


class Support:
    def __init__(self,slabs,holes,factor,datum):
        scale=lambda ring:tuple(mul(p,factor) for p in ring)
        surfaces=[]
        for slab in slabs:
            if slab.grade.kind=='slope':
                z=plane(slab,factor)
                height=lambda p,z=z:datum+z(p)
            else:
                height=lambda _,z=datum+slab.grade.end:z
            surfaces.append(Surface(scale(slab.footprint),height))
        self.surfaces=tuple((s.bounds,s) for s in surfaces)
        self.graded=tuple(s.bounds for s,slab in zip(surfaces,slabs) if slab.grade!=Grade())
        self.holes=tuple(map(scale,holes))
        self.datum=datum

    def surfaces_at(self,p):
        if any(_contains(h,p,EPS,strict=True) for h in self.holes):
            return ()
        x,y=p
        return tuple(s for box,s in self.surfaces if overlaps((x,x,y,y),box) and _contains(s.ring,p,EPS))

    def boundaries(self,box):
        return tuple(s.ring for b,s in self.surfaces if overlaps(box,b))+tuple(
            hole for hole in self.holes if overlaps(box,bounds(hole)))

    def affects(self,polygon):
        box=bounds(polygon)
        return any(overlaps(box,grade) for grade in self.graded)

    def runs(self,a,b):
        """Yield consecutive linear bottom profiles on a plan segment."""
        p=lambda t:add(a,mul(sub(b,a),t))
        stations=cuts(a,b,self.boundaries(bounds((a,b))),EPS)
        for l,r in zip(stations,stations[1:]):
            active=self.surfaces_at(p((l+r)/2))
            if not active:
                yield l,r,self.datum,self.datum
                continue
            heights=[(s.z(p(l)),s.z(p(r))) for s in active]
            events={0.,1.}
            for i,(z,Z) in enumerate(heights):
                for y,Y in heights[:i]:
                    if (z-y)*(Z-Y)<0.:
                        events.add((z-y)/((z-y)-(Z-Y)))
            events=sorted(events)
            for s,t in zip(events,events[1:]):
                low=max(z+s*(Z-z) for z,Z in heights)
                high=max(z+t*(Z-z) for z,Z in heights)
                yield l+(r-l)*s,l+(r-l)*t,low,high

    def opening_base(self,wall,station,width,factor):
        """Frames remain horizontal, seated above the floor across the opening."""
        a,b=mul(wall.start,factor),mul(wall.end,factor)
        length=math.dist(a,b)
        tangent=mul(sub(b,a),1/length)
        center=add(a,mul(tangent,length*station))
        across=mul((-tangent[1],tangent[0]),wall.thickness*factor/2)
        reach=mul(tangent,width*factor/2)
        return max(z for offset in (mul(across,-1.),(0.,0.),across)
                   for _,_,lo,hi in self.runs(sub(add(center,offset),reach),add(add(center,offset),reach))
                   for z in (lo,hi))

    def draw_bottom(self,drawing,polygon,head,apertures):
        """Split the underside at real contact edges and close any height steps."""
        from .level_zones import triangles
        box=bounds(polygon)
        rings=self.boundaries(box)
        planes={}
        origin=polygon[0]
        for ring in rings:
            for a,b in _edges(ring):
                if not overlaps(bounds((a,b)),box):
                    continue
                dx,dy=sub(b,a)
                length=math.hypot(dx,dy)
                if length<=EPS:
                    continue
                n=(-dy/length,dx/length)
                if n[0]<0. or n[0]==0. and n[1]<0.:
                    n=mul(n,-1.)
                c=dot(sub(a,origin),n)
                planes[(round(n[0],9),round(n[1],9),round(c,7))]=(n,c)
        if apertures:
            start,direction,voids=apertures
            for lo,hi,_,_,_ in voids:
                for station in (lo,hi):
                    c=station+dot(sub(start,origin),direction)
                    key=round(direction[0],9),round(direction[1],9),round(c,7)
                    planes[key]=(direction,c)
        if not planes:
            fragments=(polygon,)
        else:
            fragments=[tuple(sub(p,origin) for p in tri) for tri,_ in triangles(polygon)]
            for n,c in planes.values():
                parts=[]
                for ring in fragments:
                    span=[dot(p,n)-c for p in ring]
                    if min(span)<-EPS and max(span)>EPS:
                        parts.extend(_clip(ring,axis,offset,EPS) for axis,offset in ((n,c),(mul(n,-1.),-c)))
                    else:
                        parts.append(ring)
                fragments=parts
            fragments=tuple(tuple(add(p,origin) for p in ring) for ring in fragments if abs(_area2(ring))>EPS**2)
        borders={}
        for ring in fragments:
            center=(tuple(math.fsum(p[i] for p in ring)/len(ring) for i in range(2))
                    if planes else _interior_point(ring,EPS))
            active=self.surfaces_at(center)
            height=max(active,key=lambda s:s.z(center)).z if active else lambda _:self.datum
            if apertures:
                station=dot(sub(center,start),direction)
                if any(l<station<r and lo-EPS<=height(center)<=hi+EPS for l,r,lo,hi,_ in voids):
                    continue
            bottom=tuple((*p,min(head,height(p))) for p in ring)
            if min(p[2] for p in bottom)>=head-EPS:
                continue
            drawing.surface(tuple(reversed(bottom)) if _area2(ring)>0. else bottom,structural=True)
            for a,b in _edges(bottom):
                a,b=sorted((a,b),key=lambda p:p[:2])
                key=tuple(tuple(round(v,7) for v in sub(p[:2],origin)) for p in (a,b))
                other=borders.get(key)
                if other is None:
                    borders[key]=(a,b)
                elif max(abs(a[2]-other[0][2]),abs(b[2]-other[1][2]))>EPS:
                    c,d=other
                    drawing.surface((a,b,d,c),structural=True,masonry='wall')
                    drawing.line(a,c,joint=True)
                    drawing.line(b,d,joint=True)


def for_source(source,factor,base,holes=None):
    if not any(slab.grade!=Grade() for slab in source.slabs):
        return None
    if holes is None:
        holes=getattr(source,'holes',getattr(source,'slab_openings',()))
    return Support(source.slabs,holes,factor,base)


def draw_walls(document,source,drawing,factor,base,top,support,*,footprints=None,library=None):
    from .annotations import unit_factor
    from .axis_walls import _corner_miter_polygons
    from .elevation_carpentry import Library
    from .elevations import _opening_levels
    from .facade_elevations import _wall_openings
    from .isometric import _wall

    if footprints is None:
        footprints=_corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',1e-7))
    library=library if library is not None else Library()
    unit=unit_factor(document)
    for wall,ring in zip(source.walls,footprints):
        head=top if wall.height_m is None else base+wall.height_m
        openings=[(station,info,low*unit,high*unit) for station,info in _wall_openings(source.scene,wall.wall_id)
                  for low,high in (_opening_levels(document,info),)]
        _wall(drawing,wall,ring,openings,factor,base,base,head,library,support=support,flush=True)


def section_pieces(support,cut,runs,head,gaps):
    """Clip trapezoidal wall cuts by horizontal and vertical opening edges."""
    for a,b in runs:
        for s,t,y,Y in support.runs(cut.point(a),cut.point(b)):
            left,right=a+(b-a)*s,a+(b-a)*t
            events={left,right}
            relevant=[]
            for l,r,lo,hi in gaps:
                l,r=max(l,left),min(r,right)
                if r-l>EPS:
                    relevant.append((l,r,lo,hi))
                    events.update((l,r))
            for z in (head,*(v for _,_,lo,hi in relevant for v in (lo,hi))):
                if (y-z)*(Y-z)<0.:
                    events.add(left+(right-left)*(z-y)/(Y-y))
            def at(x):
                return y+(Y-y)*(x-left)/(right-left)
            events=sorted(events)
            from .planar_geometry import subtract
            for l,r in zip(events,events[1:]):
                if r-l<=EPS:
                    continue
                middle=(l+r)/2
                bottom=at(middle)
                voids=[(lo,hi) for a,b,lo,hi in relevant if a<middle<b]
                for lo,hi in subtract([(bottom,head)] if head-bottom>EPS else [],voids):
                    if abs(lo-bottom)<=EPS:
                        yield l,r,at(l),at(r),hi,hi
                    else:
                        yield l,r,lo,lo,hi,hi
