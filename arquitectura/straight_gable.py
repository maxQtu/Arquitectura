# SPDX-License-Identifier: GPL-3.0-or-later
"""Two continuous planes trimmed by an irregular roof perimeter."""
import math

from .roofs import (RoofFace,RoofGeometry,RoofNode,_area2,_centroid,_clean,
                    _clip,_contains,_cross,_dot,_edges,_sub,slope_annotation)


def geometry(points,local,slopes,origin,scale,eps):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPainterPath,QPolygonF

    active=[]
    for i,((a,b),slope) in enumerate(zip(_edges(local),slopes)):
        if slope:
            dx,dy=_sub(b,a)
            length=math.hypot(dx,dy)
            n=(-dy/length,dx/length)
            active.append((i,n,_dot(n,a),slope/100.))
    if len(active)!=2:
        raise ValueError('Para dos faldones rectos, marca únicamente dos aleros opuestos.')
    (_,a,c,s),(_,b,d,t)=active
    if abs(_cross(a,b))>1e-6 or _dot(a,b)>=0.:
        raise ValueError('Para dos faldones rectos, marca dos aleros paralelos y opuestos.')
    normal=(s*a[0]-t*b[0],s*a[1]-t*b[1])
    limit=s*c-t*d
    length=math.hypot(*normal)
    normal=tuple(v/length for v in normal)
    limit/=length

    def path(ring):
        result=QPainterPath()
        result.addPolygon(QPolygonF([QPointF(*p) for p in ring]))
        result.closeSubpath()
        return result

    # Clipping the bounding rectangle first lets the boolean intersection
    # retain concavities instead of joining disconnected parts with fake edges.
    x,y=(min(p[k] for p in local)-1. for k in (0,1))
    X,Y=(max(p[k] for p in local)+1. for k in (0,1))
    window=((x,y),(X,y),(X,Y),(x,Y))
    outline=path(local)
    rings=[]
    for sign in (1.,-1.):
        half=_clip(window,tuple(sign*v for v in normal),sign*limit,eps)
        pieces=outline.intersected(path(half)).simplified().toSubpathPolygons()
        rings_here=[]
        for piece in pieces:
            ring=_clean(tuple((p.x(),p.y()) for p in piece)[:-1],eps*2)
            if len(ring)>=3 and abs(_area2(ring))>eps**2*16:
                rings_here.append(ring if _area2(ring)>0. else tuple(reversed(ring)))
        if len(rings_here)!=1:
            raise ValueError('La cumbrera debe dividir el contorno en dos faldones continuos.')
        rings.append(rings_here[0])
    if not math.isclose(sum(_area2(ring) for ring in rings),_area2(local),rel_tol=1e-8,abs_tol=eps*16):
        raise ValueError('Los dos faldones deben cubrir el contorno completo.')

    def world(p):
        return tuple(math.fsum((v,x*scale)) for v,x in zip(origin,p))

    def nominal(p):
        return min((_dot(n,p)-c)*s for _,n,c,s in active)*scale

    # The eaves used to orient the planes may be recessed. Set zero at
    # the lowest point of the trimmed perimeter, keeping the ridge fixed.
    offset=-min(nominal(p) for p in local)
    def height(p):
        return nominal(p)+offset

    ridges=[(p,q) for p,q in _edges(rings[0])
            if abs(_dot(normal,p)-limit)<=eps*16 and abs(_dot(normal,q)-limit)<=eps*16
            and _contains(local,tuple((a+b)/2 for a,b in zip(p,q)),eps*8,strict=True)]
    if not ridges:
        raise ValueError('Los aleros seleccionados deben producir una cumbrera interior.')
    faces=[]
    for (i,n,_,_),ring in zip(active,rings):
        arrow,label=slope_annotation(ring,n,eps)
        faces.append(RoofFace(i,tuple(map(world,ring)),(points[i],points[(i+1)%len(points)]),n,
                             world(_centroid(ring)),tuple((world(a),world(b)) for a,b in arrow),
                             world(label),slopes[i],offset))
    nodes=tuple(RoofNode(world(p),height(p)) for p in dict.fromkeys(p for ring in rings for p in ring))
    return RoofGeometry(points,points,tuple(faces),(),tuple((world(p),world(q)) for p,q in ridges),(),nodes,
                        tuple((height(p),height(q)) for p,q in ridges),max(n.height for n in nodes),0.,
                        next(s for s in slopes if s),eps*scale,origin,scale,
                        tuple(n for _,n,_,_ in active),tuple(c for _,_,c,_ in active),tuple(rings),(),slopes,
                        straight_gable=True)
