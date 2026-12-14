# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-side internal slab rims. Top hole and drainage graph stay unchanged.

The void enlarges towards the underside, never into the nominal opening.
Convex depth bands are constructed in local metric XY and fractional depth,
then evaluated on the exact affine top/soffit overlay. The same bands cut
sections and provide the spatial reveals, ledges and occlusion masks.
"""
from dataclasses import dataclass
from functools import lru_cache
import math
from .roofs import _edges, _dot, _sub, _cross, _area2, _clip, _contains, _at
from .roof_openings import cuts, validate_holes
from .inclined_slab_edges import _clip_solid, _clip_ring, _section_polygon, RETURN, EPS
from .mixed_roof import _convex_parts


def active(roof):
    return any(o.edge_profiles for o in (roof.openings or ()))


def normals(ring):
    out=[]
    for a,b in _edges(ring):
        x,y=_sub(b,a);L=math.hypot(x,y)
        n=y/L,-x/L
        out.append((n,_dot(n,a)))
    return tuple(out)


def area(poly):
    return abs(_area2(poly)) if len(poly)>=3 else 0.


def intersect(a,b):
    for n,c in normals(b):
        a=_clip(a,n,c,EPS)
        if area(a)<=EPS**2*64:return ()
    return a


def difference(a,b):
    """Disjoint convex pieces of a minus a convex mask (both CCW)."""
    if not intersect(a,b):return (a,)
    out=[]
    for n,c in normals(b):
        q=_clip(a,(-n[0],-n[1]),-c,EPS)
        if area(q)>EPS**2*64:out.append(q)
        a=_clip(a,n,c,EPS)
        if area(a)<=EPS**2*64:break
    return tuple(out)


def expanded(sides,offsets):
    ring=[]
    for i,((n,c),off) in enumerate(zip(sides,offsets)):
        m,b=sides[i-1];d=_cross(m,n)
        if abs(d)<=EPS:raise ValueError('El remate del hueco requiere lados consecutivos no colineales.')
        A=b+offsets[i-1];B=c+off
        ring.append(((A*n[1]-B*m[1])/d,(B*m[0]-A*n[0])/d))
    if any(_dot(n,p)>c+off+EPS*16 for p in ring for (n,c),off in zip(sides,offsets)) or any(math.dist(a,b)<=EPS*16 for a,b in _edges(tuple(ring))):
        raise ValueError('Los retranqueos del hueco no conservan sus lados. Reduce el remate.')
    return tuple(ring)


@dataclass(frozen=True)
class Patch:
    ring: tuple
    top: tuple
    low: tuple

    def height(self,p,depth):
        return _dot(self.top[:2],p)+self.top[2]+depth*(_dot(_sub(self.low[:2],self.top[:2]),p)+self.low[2]-self.top[2])

    def world(self,p):
        return p[0],p[1],self.height(p[:2],p[2])


@dataclass(frozen=True)
class VoidCell:
    faces: tuple


@dataclass(frozen=True)
class Model:
    origin: tuple  # metric, same origin for both skins
    factor: float
    lower: tuple  # (original ring, enlarged ring), source units
    surfaces: tuple  # local metric XYZ
    cells: tuple

    def bottom_holes(self,holes):
        # Hole winding may differ in the patio solver; match by containment
        # of its vertices rather than requiring identical starting vertex.
        from .roofs import _point_segment_distance
        eps=EPS*32/self.factor
        def replacement(r):
            for a,b in self.lower:
                if len(r)==len(a) and all(min(_point_segment_distance(p,*ab) for ab in _edges(a))<=eps for p in r):return b
            return r
        return tuple(replacement(r) for r in holes)

    def owns(self,ring):
        return self.bottom_holes((ring,))!=(ring,)

    def draw(self,drawing,base,units):
        for poly in self.surfaces:
            ring=tuple(((x+self.origin[0])/units,(y+self.origin[1])/units,base+z/units) for x,y,z in poly)
            drawing.surface(ring,outline=True,structural=True,flush=True)

    def cut_voids(self,cut,base):
        origin=self.origin
        class World:
            def world(self,cell,p,base=0.):return p[0]+origin[0],p[1]+origin[1],base+p[2]
        return tuple(p for c in self.cells if (p:=_section_polygon(World(),c,cut,base)))

    def raise_runs(self,a,b,runs,depth,units=1.):
        """The actual underside along a supporting wall, including ledges.

        Runs and XY use output units; the void solver works in metres.
        The extra void is contiguous from the old soffit upwards, so its
        upper envelope is the new underside, with exact break stations.
        """
        from .planar_geometry import Cut
        a=tuple(v*units for v in a);b=tuple(v*units for v in b)
        L=math.dist(a,b)
        if L<.001:return tuple(runs)
        if not any(all(max(a[k],b[k])>=min(p[k]*self.factor for p in r)-EPS and
                           min(a[k],b[k])<=max(p[k]*self.factor for p in r)+EPS for k in (0,1)) for _,r in self.lower):
            return tuple(runs)
        voids=self.cut_voids(Cut(a,b),depth)
        if not voids:return tuple(runs)
        edges=[]
        for poly in voids:
            for p,q in _edges(poly):
                x,z=p[0]/L,p[1]/units;X,Z=q[0]/L,q[1]/units
                if abs(X-x)*L<=EPS:continue
                if X<x:x,X,z,Z=X,x,Z,z
                m=(Z-z)/(X-x);edges.append((x,X,m,z-m*x))
        result=[]
        for l,r,z,Z in runs:
            m=(Z-z)/(r-l);lines=[(l,r,m,z-m*l)]
            lines.extend(e for e in edges if e[0]<r and e[1]>l)
            stations={l,r}
            stations.update(max(l,min(r,t)) for e in lines for t in e[:2])
            for i,(a,b,m,c) in enumerate(lines):
                for A,B,M,C in lines[:i]:
                    if abs(m-M)<=EPS:continue
                    t=(C-c)/(m-M)
                    if max(a,A,l)<t<min(b,B,r):stations.add(t)
            ts=sorted(stations)
            for u,v in zip(ts,ts[1:]):
                if (v-u)*L<=EPS:continue
                mid=(u+v)/2.
                _,_,m,c=max((e for e in lines if e[0]-EPS<=mid<=e[1]+EPS),key=lambda e:e[2]*mid+e[3])
                result.append((u,v,m*u+c,m*v+c))
        return tuple(result)


def _clip_surface(poly,patch):
    for n,c in normals(patch.ring):
        poly,_=_clip_ring(poly,(*n,0.),c)
        if len(poly)<3:return ()
    ring=tuple(patch.world(p) for p in poly)
    # Retain vertical faces, not just polygons with a positive plan area.
    a=ring[0];u=tuple(tuple(v-w for v,w in zip(p,a)) for p in ring[1:]);
    from .inclined_slab_edges import _cross3
    if not any(math.hypot(*_cross3(p,q))>EPS**2*64 for p,q in zip(u,u[1:])):return ()
    return ring


def _patches(g,low,local,source,factor,depth):
    def plane(model,f,drop):
        gx,gy=(v*model.face_slope(f)/100. for v in f.normal)
        return gx,gy,model.face_height(f,source((0.,0.)))*factor-drop
    def parts(model,drop):
        for f in model.faces:
            p=plane(model,f,drop)
            for r in _convex_parts(tuple(map(local,f.points)),EPS):yield r,p
    top=tuple(parts(g,0.))
    if low==g:
        return tuple(Patch(r,p,(p[0],p[1],p[2]-depth)) for r,p in top)
    bottom=tuple(parts(low,depth));result=[]
    for r,p in top:
        for s,q in bottom:
            if (t:=intersect(r,s)):result.append(Patch(t,p,q))
    return tuple(result)


@lru_cache(maxsize=24)
def model(g,openings,factor,depth):
    rows=tuple(o for o in (openings or ()) if o.edge_profiles)
    if not rows:return None
    if not math.isfinite(factor) or factor<=0 or depth<=0:raise ValueError('Remate de hueco: unidades o espesor no validos.')
    from .mixed_roof import soffit
    low=soffit(g) if g.mixed is not None else g
    origin=g.points[0]
    def local(p):return tuple((v-o)*factor for v,o in zip(p,origin))
    def source(p):return tuple(o+v/factor for o,v in zip(origin,p))
    patches=_patches(g,low,local,source,factor,depth)
    lower=[];surfaces=[];cells=[]
    for o in rows:
        ring=tuple(map(local,o.ring));sides=normals(ring)
        if any(_cross(_sub(a,ring[i-1]),_sub(b,a))<=EPS**2 for i,(a,b) in enumerate(_edges(ring))):
            raise ValueError('Por ahora los tipos especiales de borde requieren un hueco convexo de lados rectos.')
        profiles=o.edge_profiles;rates=[];levels={0.,1.}
        # Returns need a positive, constant transverse pitch along the side.
        # This allows ordinary sloping cutouts as well as draining patios.
        for i,((a,b),p) in enumerate(zip(_edges(ring),profiles)):
            if p is None:rates.append(0.);continue
            n,value=p
            if n!=RETURN:
                levels.update(k/n for k in range(1,n));rates.append(0.);continue
            normal,_=sides[i];stations=cuts(a,b,tuple(patch.ring for patch in patches),EPS)
            slopes=[]
            for l,r in zip(stations,stations[1:]):
                point=_at(a,_sub(b,a),(l+r)/2.)
                witness=_at(point,normal,EPS*64)
                hits=[patch for patch in patches if _contains(patch.ring,witness,EPS*8)]
                if not hits:raise ValueError('No se encuentra el faldon junto al retorno del hueco.')
                slopes.extend(_dot(patch.top[:2],normal) for patch in hits)
            if not slopes or min(slopes)<=EPS or max(slopes)-min(slopes)>EPS*16:
                raise ValueError('El retorno del hueco requiere pendiente constante que suba hacia el material del forjado.')
            if value>=depth-EPS:raise ValueError('El descuelgue del retorno debe ser menor que el espesor inclinado.')
            # A return must not cross a ridge or change transverse pitch
            # before reaching the nominal soffit. Miters outside this strip
            # are handled by the adjacent side profiles.
            width=(depth-value)/min(slopes)
            strip=(a,_at(a,normal,width),_at(b,normal,width),b)
            for patch in patches:
                if intersect(strip,patch.ring) and abs(_dot(patch.top[:2],normal)-min(slopes))>EPS*16:
                    raise ValueError('El retorno del hueco atraviesa un cambio de pendiente. Reduce su ancho o usa escalonado.')
            levels.add(value/depth);rates.append(depth/min(slopes))
        levels=sorted(levels)
        def offsets(t,mid):
            return tuple(0. if p is None else max(0.,rate*(t-p[1]/depth)) if p[0]==RETURN else int(mid*p[0])*p[1] for p,rate in zip(profiles,rates))
        bands=tuple((a,b,expanded(sides,offsets(a,(a+b)/2)),expanded(sides,offsets(b,(a+b)/2))) for a,b in zip(levels,levels[1:]))
        bottom=bands[-1][3]
        # The return mapping is affine only for constant actual thickness.
        # Check the whole local enlarged hole footprint, not remote faces.
        near=[]
        for patch in patches:
            if any(max(p[k] for p in bottom)<min(p[k] for p in patch.ring)-EPS or
                   max(p[k] for p in patch.ring)<min(p[k] for p in bottom)-EPS for k in (0,1)):continue
            near.append(patch)
            q=intersect(bottom,patch.ring)
            if any(rates) and q and any(abs(patch.height(p,0.)-patch.height(p,1.)-depth)>EPS*32 for p in q):
                raise ValueError('El retorno del hueco requiere espesor vertical constante en su entorno. Usa escalonado en una transicion de intrados.')
        if not near:raise ValueError('El hueco no tiene forjado a su alrededor.')
        lower.append((o.ring,tuple(map(source,bottom))))
        previous=None
        for a,b,upper,lower_ring in bands:
            top=tuple((*p,a) for p in upper);bot=tuple((*p,b) for p in lower_ring)
            lateral=tuple((top[i],top[(i+1)%len(top)],bot[(i+1)%len(bot)],bot[i]) for i in range(len(top)))
            faces=(('top',top),('bottom',bot))+tuple(('side',r) for r in lateral)
            for patch in near:
                for face in lateral:
                    if (q:=_clip_surface(face,patch)):surfaces.append(q)
                if previous is not None:
                    if area(upper)-area(previous)>EPS**2*64:
                        # Material of the upper band exposed at the underside.
                        q=intersect(upper,patch.ring)
                        if q:
                            for poly in difference(q,previous):
                                surfaces.append(tuple(patch.world((*p,a)) for p in poly))
                clipped=faces
                for n,c in normals(patch.ring):
                    clipped=_clip_solid(clipped,(*n,0.),c,'patch')
                    if not clipped:break
                # Keep only the extra void beyond the nominal opening.
                # This makes a wall exactly on the opening boundary meet
                # the first riser, rather than the top of an absent slab.
                for n,c in sides:
                    if not clipped:break
                    part=_clip_solid(clipped,(-n[0],-n[1],0.),-c,'nominal')
                    if part:cells.append(VoidCell(tuple((k,tuple(patch.world(p) for p in r)) for k,r in part)))
                    clipped=_clip_solid(clipped,(*n,0.),c,'nominal')
            previous=lower_ring
    result=Model(tuple(v*factor for v in origin),factor,tuple(lower),tuple(surfaces),tuple(cells))
    # This also rules out overlap with unprofiled holes and adjacent remats,
    # excessive miters, and cutting through the nominal support perimeter.
    validate_holes(g.points,result.bottom_holes(g.holes))
    return result


def checked(g,openings,factor,depth,profiles=()):
    if any(o.edge_profiles for o in (openings or ())) and profiles:
        raise ValueError('Los remates exteriores especiales todavia no se combinan con huecos interiores.')
    return model(g,openings,factor,depth)


def cut_body(m,solids,cut,base,top_lines):
    """Subtract the exact same voids used in projection, keeping true edges."""
    from .flush_junctions import cut_seams,trim
    solids=tuple(p if _area2(p)>0 else tuple(reversed(p)) for p in solids)
    for void in m.cut_voids(cut,base):
        if _area2(void)<0:void=tuple(reversed(void))
        solids=tuple(part for poly in solids for part in difference(poly,void))
    seams=cut_seams(solids,solids)
    lines=tuple(ab for p in solids for line in _edges(p) for ab in trim(line,(*seams,*top_lines)))
    return solids,lines
