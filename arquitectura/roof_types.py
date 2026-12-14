# SPDX-License-Identifier: GPL-3.0-or-later
"""Rectangular shed/gable/three-slope roofs on the native support outline."""
from dataclasses import replace
import math
from .roofs import roof_geometry as native_geometry, RoofFace, RoofNode, _clip, _edges, _dot, _centroid, _area2, slope_annotation


def geometry(points, *, overhang=0., slope_percent=30., roof_type=4, direction=None, active_edge=None, holes=()):
    base=native_geometry(points,overhang=overhang,slope_percent=slope_percent,holes=holes if roof_type==4 else ())
    if roof_type==4: return base
    if roof_type not in (1,2,3) or len(base.eaves)!=4 or any(abs(_dot(base._normals[i],base._normals[(i+1)%4]))>1e-7 for i in range(4)):
        raise ValueError('Las cubiertas de 1, 2 o 3 aguas requieren un rectangulo.')
    eaves=base.eaves
    # A direction is the outward/downhill side in drawing XY. For a gable
    # it selects the two opposite eaves; for three waters it selects the
    # third (hip) eave. Persist its actual index, not a compass direction,
    # so reconstruction remains stable for rotated or mirrored footprints.
    if active_edge is not None:
        if type(active_edge) is not int or not 0 <= active_edge < 4 or direction is not None:
            raise ValueError('Orientacion de cubierta no valida.')
        edge = active_edge
    elif direction is not None:
        try:
            dx, dy = (float(v) for v in direction)
            length = math.hypot(dx, dy)
            if not math.isfinite(length) or length <= 0:
                raise ValueError
            dx, dy = dx/length, dy/length
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError('Orientacion de cubierta no valida.') from exc
        # Pick the closest outward normal, with a consistent angular tie
        # break that does not depend on the order of the clicked corners.
        def score(i):
            nx, ny = base._normals[i]
            return round(-nx*dx-ny*dy, 12), round(-ny*dx+nx*dy, 12)
        edge = max(range(4), key=score)
    else:
        # Keep the old rule for roofs saved before dev110 and Python callers.
        start=max(range(4),key=lambda i:round(math.dist(eaves[i],eaves[(i+1)%4]),8))
        edge=(start+1)%4 if roof_type==3 else start
    active=(edge,) if roof_type==1 else (edge,(edge+2)%4) if roof_type==2 else ((edge-1)%4,(edge+1)%4,edge)
    local=tuple(tuple((p[k]-base._origin[k])/base._scale for k in (0,1)) for p in eaves)
    normals=tuple(base._normals[i] for i in active); constants=tuple(base._constants[i] for i in active)
    def world(p): return tuple(base._origin[k]+p[k]*base._scale for k in (0,1))
    def h(p): return max(0.,min(_dot(n,p)-c for n,c in zip(normals,constants)))*base._scale*slope_percent/100.
    faces=[]; local_faces=[]; inner={}; nodes={}
    for j,i in enumerate(active):
        n,c=normals[j],constants[j]; poly=local
        for k,(nn,cc) in enumerate(zip(normals,constants)):
            if k!=j: poly=_clip(poly,(n[0]-nn[0],n[1]-nn[1]),c-cc,1e-10)
        if len(poly)<3 or _area2(poly)<=1e-12: raise ValueError('Faldon degenerado.')
        local_faces.append(poly); center=_centroid(poly); mid=world(center)
        local_arrow,label=slope_annotation(poly,n,base.epsilon/base._scale)
        arrow=tuple((world(a),world(b)) for a,b in local_arrow)
        faces.append(RoofFace(i,tuple(world(p) for p in poly),(eaves[i],eaves[(i+1)%4]),n,mid,arrow,world(label)))
        for p in poly: nodes[tuple(round(x,10) for x in p)]=RoofNode(world(p),h(p))
        for a,b in _edges(poly):
            if any(abs(_dot(n0,a)-c0)<1e-8 and abs(_dot(n0,b)-c0)<1e-8 for n0,c0 in zip(base._normals,base._constants)): continue
            key=tuple(sorted((tuple(round(x,10) for x in a),tuple(round(x,10) for x in b))))
            inner[key]=(world(a),world(b))
    result=replace(base,faces=tuple(faces),hips=(),ridges=tuple(inner.values()),valleys=(),nodes=tuple(nodes.values()),ridge_levels=(),max_height=max(n.height for n in nodes.values()),_normals=normals,_constants=constants,_local_faces=tuple(local_faces))

    from .roof_openings import clip_roof
    return clip_roof(result,holes)


def from_polyline(document,entity,**kwargs):
    from .roofs import roof_polyline_points
    from .roof_openings import document_holes
    points=roof_polyline_points(document,entity)
    if "holes" not in kwargs: kwargs["holes"]=document_holes(document,points)
    return geometry(points,**kwargs)
