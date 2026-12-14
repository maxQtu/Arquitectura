# SPDX-License-Identifier: GPL-3.0-or-later
"""Virtual splits of plain slabs at an offset-zone perimeter."""
from collections import defaultdict
from dataclasses import replace
import math

from .level_zones import area, intersection_area
from .roof_openings import cuts
from .roofs import _area2, _contains, _edges
from .slabs import polygon


def _rings(edges, points):
    following=defaultdict(list)
    incoming=defaultdict(int)
    for a,b in edges:
        following[a].append(b)
        incoming[b]+=1
    if any(len(row)!=1 or incoming[node]!=1 for node,row in following.items()):
        raise ValueError('El corte del forjado tiene un vértice ambiguo.')
    unused=set(edges)
    rings=[]
    while unused:
        a,b=min(unused)
        ring=[points[a]]
        unused.remove((a,b))
        while b!=a:
            ring.append(points[b])
            c,=following[b]
            unused.remove((b,c))
            b=c
        rings.append((tuple(ring),_area2(ring)>0.))
    return rings


def _partition(slab,zone):
    """Boundary segments of both parts, including retained interior voids."""
    origin=slab[0]
    scale=max(math.dist(a,b) for a,b in _edges(slab))
    def normalized(ring):return tuple(((x-origin[0])/scale,(y-origin[1])/scale) for x,y in ring)
    a,b=normalized(slab),normalized(zone)
    eps=max(1e-9,16*max(math.ulp(v) for p in (*slab,*zone) for v in p)/scale)
    points={}
    boundaries=[set(),set()]

    def node(p):
        # Merge arithmetic roundoff when the same intersection is reached
        # from opposite operands. Keep the original intersection geometry.
        key=tuple(round(v/eps) for v in p)
        for dx in (-1,0,1):
            for dy in (-1,0,1):
                other=key[0]+dx,key[1]+dy
                if other in points and math.dist(p,points[other])<=1.5*eps:
                    return other
        points[key]=p
        return key

    def sides(p):
        inside=_contains(a,p,eps,strict=True)
        in_zone=_contains(b,p,eps,strict=True)
        return inside and not in_zone,inside and in_zone

    for ring,other in ((a,b),(b,a)):
        for p,q in _edges(ring):
            dx,dy=q[0]-p[0],q[1]-p[1]
            length=math.hypot(dx,dy)
            if length<=eps:continue
            stations=cuts(p,q,(other,),eps)
            nx,ny=-dy*4*eps/length,dx*4*eps/length
            for lo,hi in zip(stations,stations[1:]):
                if (hi-lo)*length<=eps:continue
                t=(lo+hi)/2
                x,y=p[0]+t*dx,p[1]+t*dy
                left=sides((x+nx,y+ny));right=sides((x-nx,y-ny))
                if left==right:continue
                first=node((p[0]+lo*dx,p[1]+lo*dy))
                last=node((p[0]+hi*dx,p[1]+hi*dy))
                if first==last:continue
                for boundary,l,r in zip(boundaries,left,right):
                    if l!=r:boundary.add((first,last) if l else (last,first))

    def pieces(boundary,expected):
        solids=[];holes=[]
        for ring,exterior in _rings(boundary,points):
            part=polygon(tuple((origin[0]+x*scale,origin[1]+y*scale) for x,y in ring))
            (solids if exterior else holes).append(part)
        tolerance=max(area(slab)*1e-8,scale*scale*eps*16)
        if abs(sum(map(area,solids))-sum(map(area,holes))-expected)>tolerance or not solids:
            raise ValueError('No se pudo conservar el contorno completo del forjado al cortarlo.')
        return solids,holes

    inside=intersection_area(slab,zone)
    return pieces(boundaries[0],area(slab)-inside),pieces(boundaries[1],inside)


def split_slab(slab,regions,fallback,from_host):
    from .level_connections import plain_slab
    if not plain_slab(slab):
        raise ValueError('Separa el forjado curvo o con bordes especiales en un contorno por cota.')
    base=[slab.points];base_holes=[];result=[]
    for level,ring in regions:
        zone=polygon(tuple(from_host(p) for p in ring))
        remaining=[]
        for part in base:
            size=area(part);overlap=intersection_area(part,zone)
            tol=max(1e-12,size*1e-9)
            if overlap<=tol:
                remaining.append(part)
            elif size-overlap<=tol:
                result.append((level,replace(slab,points=part),()))
            else:
                outside,inside=_partition(part,zone)
                border,holes=outside
                remaining.extend(border);base_holes.extend(holes)
                shapes,voids=inside
                result.extend((level,replace(slab,points=p),tuple(h for h in voids if intersection_area(p,h)>=area(h)*(1-1e-8))) for p in shapes)
        base=remaining
    result.extend((fallback,replace(slab,points=p),tuple(h for h in base_holes if intersection_area(p,h)>=area(h)*(1-1e-8))) for p in base)
    return tuple(result)
