# SPDX-License-Identifier: GPL-3.0-or-later
"""Stepped perimeter of a mixed slab, preserving both original height skins.

Bands are fractions of the local thickness, including the independent flat
slab thickness. Clip each convex overlay cell against the same inset sides.
Only exterior risers, exposed ledges and the final soffit are rendered.
"""
from dataclasses import dataclass
from functools import lru_cache
from fractions import Fraction
import math
from .roofs import _edges,_clip,_area2,_dot,_sub,_cross,_contains
from .inclined_slab_edges import _clip_solid,EPS
from .mixed_roof import _convex_parts,soffit

@dataclass(frozen=True)
class Band:
    index:int
    patch:int
    faces:tuple


def _inset(ring,sides,offsets):
    out=ring
    for (a,n),off in zip(sides,offsets):
        out=_clip(out,(-n[0],-n[1]),-_dot(n,a)-off,EPS)
        if len(out)<3:return ()
    return out


@lru_cache(maxsize=24)
def mesh(g,profiles,factor,depth,wall_edges=(),holes=()):
    """Local metric solids; top and bottom share exact original XY partitions."""
    from .roof_openings import _overlap,cuts
    from .roofs import _at
    if not profiles or len(profiles)!=len(g.points):raise ValueError('Perfiles mixtos incompletos.')
    if any(p and p[0]==0 for p in profiles):raise ValueError('El retorno horizontal mixto se configura en sus parámetros de alero.')
    if any(p and drop for p,drop in zip(profiles,g.mixed.returns or (0.,)*len(profiles))):
        raise ValueError('Un mismo lado no admite simultáneamente escalonado y retorno horizontal.')
    if g.holes or any(_overlap(g.eaves,h,g.epsilon*8) for h in holes):
        raise ValueError('Por ahora el escalonado mixto requiere una cubierta sin huecos interiores.')
    origin=g.eaves[0]
    def local(p):return tuple((v-o)*factor for v,o in zip(p,origin))
    ring=tuple(map(local,g.eaves))
    if any(_cross(_sub(a,ring[i-1]),_sub(b,a))<=EPS**2 for i,(a,b) in enumerate(_edges(ring))):
        raise ValueError('Por ahora el escalonado mixto requiere un contorno convexo.')
    sides=[]
    for a,b in _edges(ring):
        dx,dy=_sub(b,a);L=math.hypot(dx,dy);sides.append((a,(-dy/L,dx/L)))
    effective=tuple(p or (1,0.) for p in profiles)
    levels=sorted({Fraction(k,n) for n,_ in effective for k in range(n+1)})
    offsets=[tuple(int((l+r)*n/2)*s for n,s in effective) for l,r in zip(levels,levels[1:])]
    footprint=_inset(ring,sides,offsets[-1])
    if not footprint or _area2(footprint)<=EPS**2:raise ValueError('Los escalones mixtos no caben en el forjado.')
    if g.overhang and not all(_contains(footprint,local(p),EPS*16) for p in g.points):
        raise ValueError('El remate invade el contorno de apoyo. Aumenta el vuelo o ajusta el perfil.')
    for a,b in wall_edges:
        a,b=local(a),local(b);v=_sub(b,a)
        ts=cuts(a,b,(ring,footprint),EPS)
        for l,r in zip(ts,ts[1:]):
            p=_at(a,v,(l+r)/2)
            if _contains(ring,p,EPS*8) and not _contains(footprint,p,EPS*8):
                raise ValueError('Un remate invade el apoyo de un muro. Aumenta el vuelo o ajusta el perfil.')
    low=soffit(g);patches=[]
    def world(p):return tuple(o+v/factor for o,v in zip(origin,p))
    for top in g.faces:
        for tr in _convex_parts(tuple(map(local,top.points)),EPS):
            for bottom in low.faces:
                for br in _convex_parts(tuple(map(local,bottom.points)),EPS):
                    q=tr
                    for a,b in _edges(br):
                        dx,dy=_sub(b,a);L=math.hypot(dx,dy)
                        if L<=EPS:continue
                        n=(dy/L,-dx/L);q=_clip(q,n,_dot(n,a),EPS)
                        if len(q)<3:break
                    if len(q)<3 or _area2(q)<=EPS**2*64:continue
                    def z(p,t):
                        v=world(p);A=g.face_height(top,v)*factor;B=low.face_height(bottom,v)*factor-depth
                        return (*p,A+(B-A)*float(t))
                    patches.append((q,tuple(tuple(z(p,t) for p in q) for t in levels)))
    cells=[]
    for j,(poly,rings) in enumerate(patches):
        for i,offs in enumerate(offsets):
            top,bottom=rings[i:i+2]
            faces=[('top',top),('bottom',bottom)]
            for k,(a,b) in enumerate(_edges(poly)):
                m=(k+1)%len(poly)
                side=next((s for s,(o,n) in enumerate(sides) if max(abs(_dot(_sub(p,o),n)) for p in (a,b))<=EPS*8),None)
                faces.append((('side',side) if side is not None else 'internal',(top[k],top[m],bottom[m],bottom[k])))
            faces=tuple(faces)
            for s,((a,n),off) in enumerate(zip(sides,offs)):
                faces=_clip_solid(faces,(-n[0],-n[1],0.),-_dot(n,a)-off,('side',s))
                if not faces:break
            if faces:
                # A setback can land exactly on an overlay partition. In
                # that case clipping does not create a new cap, so recover
                # the actual exposed side from its active inset plane.
                labeled=[]
                for key,face in faces:
                    if key not in ('top','bottom'):
                        side=next((k for k,((a,n),off) in enumerate(zip(sides,offs))
                                   if all(abs(_dot(_sub(p[:2],a),n)-off)<=EPS*8 for p in face)),None)
                        key=('side',side) if side is not None else 'internal'
                    labeled.append((key,face))
                cells.append(Band(i,j,tuple(labeled)))
    if not cells:raise ValueError('Los escalones eliminan el forjado mixto.')
    return origin,tuple(cells),len(offsets)


def draw_body(drawing,g,profiles,factor,base,units,wall_edges=(),holes=()):
    origin,cells,n=mesh(g,profiles,factor*units,g.mixed_depth,tuple(wall_edges),tuple(holes))
    def world(r):return tuple((x/units+origin[0]*factor,y/units+origin[1]*factor,base+z/units) for x,y,z in r)
    by={(c.index,c.patch):c for c in cells}
    for c in cells:
        for key,ring in c.faces:
            if isinstance(key,tuple) and key[0]=='side':
                drawing.surface(world(ring),outline=True,structural=True,flush=True)
            elif key=='bottom':
                following=by.get((c.index+1,c.patch));hole=next((r for k,r in following.faces if k=='top'),()) if following else ()
                if hole and abs(abs(_area2(tuple(p[:2] for p in ring)))-abs(_area2(tuple(p[:2] for p in hole))))<=EPS**2*64:continue
                drawing.surface(world(ring),(world(hole),) if hole else (),structural=True)
                drawing.shell(world(ring),joint=True)
                if hole:drawing.shell(world(hole),joint=True)


def cut_body(g,profiles,cut,factor,base,holes=(),wall_edges=()):
    from .inclined_slab_edges import _section_polygon
    from .flush_junctions import cut_seams,trim
    origin,cells,_=mesh(g,profiles,factor,g.mixed_depth,tuple(wall_edges),tuple(holes))
    class Local:
        def world(self,cell,p,base=0.):return p[0]+origin[0]*factor,p[1]+origin[1]*factor,p[2]+base
    solids=tuple(p for c in cells if (p:=_section_polygon(Local(),c,cut,base)))
    seams=cut_seams(solids,solids)
    lines=tuple(ab for p in solids for line in _edges(p) for ab in trim(line,seams))
    return solids,lines
