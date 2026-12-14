# SPDX-License-Identifier: GPL-3.0-or-later
"""Weighted planar roofs on convex and concave footprints.

A zero entry in slopes denotes an unselected perimeter side (gable/rake),
not a horizontal roof plane. Eave levels are common and the footprint is
independent of the original polyline. All lengths are drawing units.
"""
from dataclasses import replace
import math
from .roofs import (RoofFace, RoofNode, RoofGeometry, _point, _area2, _clean,
                    _simple, _edges, _dot, _sub, _cross, _clip, _centroid,
                    slope_annotation, roof_geometry, MAX_ROOF_VERTICES, _contains)


def normalized_outline(points):
    points = tuple(_point(p) for p in points)
    if len(points)>1 and points[0]==points[-1]: points=points[:-1]
    if len(points)<3: raise ValueError('Selecciona una polilínea cerrada de al menos tres lados.')
    origin=points[0]
    scale=max(max(p[k] for p in points)-min(p[k] for p in points) for k in (0,1))
    if not math.isfinite(scale*scale) or scale<=0: raise ValueError('Contorno no válido.')
    eps=max(1e-10,max(math.ulp(x) for p in points for x in p)*8/scale)
    if eps>1e-4: raise ValueError('Precisión insuficiente para calcular la cubierta.')
    local=tuple(tuple((p[k]-origin[k])/scale for k in (0,1)) for p in points)
    if any(math.dist(a,b)<=eps*8 for a,b in _edges(local)):
        raise ValueError('El contorno contiene lados demasiado pequeños.')
    if _area2(local)<0: local=(local[0],)+tuple(reversed(local[1:]))
    local=_clean(local,eps*2)
    if not 3<=len(local)<=MAX_ROOF_VERTICES: raise ValueError('El contorno debe tener de 3 a 128 lados efectivos.')
    _simple(local,eps,'El contorno debe ser un polígono simple sin cruces.')
    def world(p): return tuple(math.fsum((origin[k],p[k]*scale)) for k in (0,1))
    return tuple(world(p) for p in local)


def offset_outline(points, overhang):
    """Uniform outward, mitered offset preserving every effective side index.

    No roof solver is run to obtain the offset. A topology change is an error,
    never an implicit merge of drainage sides or closure of a courtyard.
    """
    points=normalized_outline(points)
    overhang=float(overhang)
    if not math.isfinite(overhang) or overhang<0:
        raise ValueError('El vuelo debe ser finito y mayor o igual que cero.')
    if not overhang: return points
    origin=points[0]
    scale=max(max(p[k] for p in points)-min(p[k] for p in points) for k in (0,1))
    eps=max(1e-10,max(math.ulp(v) for p in points for v in p)*8/scale)
    local=tuple(tuple((p[k]-origin[k])/scale for k in (0,1)) for p in points)
    normals=[]; constants=[]
    message='El vuelo cierra un entrante o altera los lados de la cubierta. Reduce el vuelo.'
    for a,b in _edges(local):
        dx,dy=_sub(b,a); length=math.hypot(dx,dy)
        n=(-dy/length,dx/length); normals.append(n); constants.append(_dot(n,a)-overhang/scale)
    ring=[]
    for i,n in enumerate(normals):
        prev=normals[i-1]; c,d=constants[i-1],constants[i]; det=_cross(prev,n)
        if abs(det)<=eps: raise ValueError(message)
        ring.append(((c*n[1]-prev[1]*d)/det,(prev[0]*d-c*n[0])/det))
    ring=tuple(ring)
    if any(not math.isfinite(v) for p in ring for v in p): raise ValueError(message)
    eps=max(eps,max(abs(v) for p in ring for v in p)*1e-10)
    if any(_dot(_sub(b,a),_sub(q,p))<=eps*eps for (a,b),(p,q) in zip(_edges(local),_edges(ring))):
        raise ValueError(message)
    _simple(ring,eps,message)
    if any(not _contains(ring,p,eps*8) for p in local): raise ValueError(message)
    world=tuple(tuple(math.fsum((origin[k],p[k]*scale)) for k in (0,1)) for p in ring)
    clean=normalized_outline(world)
    tol=max(16*max(math.ulp(v) for p in world for v in p),eps*scale*8)
    if len(clean)!=len(points) or any(math.dist(a,b)>tol for a,b in zip(world,clean)):
        raise ValueError(message)
    # A nonzero flight must survive rounding in drawing coordinates; otherwise
    # it cannot be faithfully restored from the native DXF lines and support.
    distances=tuple(_dot(n,_sub(a,p)) for n,(a,b),(p,q) in zip(normals,_edges(points),_edges(clean)))
    if min(distances)<=0 or max(abs(v-overhang) for v in distances)>tol:
        raise ValueError('El vuelo es demasiado pequeño para la precisión del dibujo.')
    return clean


def geometry(points, slopes, *, holes=(), overhang=0., courtyards=(), straight_gable=False):
    """Slopes must correspond to the canonical, counter-clockwise perimeter."""
    holes=tuple(holes);courtyards=tuple(courtyards)
    points=tuple(_point(p) for p in points)
    canonical_points=normalized_outline(points)
    tolerance=max(1e-10*max(math.dist(a,b) for a,b in _edges(canonical_points)),
                  16*max(math.ulp(v) for p in points for v in p))
    if len(points)!=len(canonical_points) or any(math.dist(a,b)>tolerance for a,b in zip(points,canonical_points)):
        # Do not silently reassign pitches to different physical edges.
        raise ValueError('El contorno ha cambiado de orden; vuelve a seleccionar los aleros.')
    overhang=float(overhang)
    if not math.isfinite(overhang) or overhang<0:
        raise ValueError('El vuelo debe ser finito y mayor o igual que cero.')
    if overhang:
        from .roof_openings import validate_holes
        eaves=offset_outline(points,overhang)
        # Holes belong to the support footprint, not to the additional flight.
        if courtyards:validate_holes(points,tuple(r for r,_ in courtyards)+holes)
        else:holes=validate_holes(points,holes)
        result=geometry(eaves,slopes,holes=holes,courtyards=courtyards,straight_gable=straight_gable)
        return replace(result,points=points,overhang=overhang)
    slopes=tuple(float(s) for s in slopes)
    if len(slopes)!=len(points) or any(not math.isfinite(s) or s<0 or s>300 or 0<s<.1 for s in slopes) or not any(slopes):
        raise ValueError('Marca al menos un alero; pendientes entre 0,1 y 300 %.')
    origin=points[0]
    scale=max(max(p[k] for p in points)-min(p[k] for p in points) for k in (0,1))
    eps=max(1e-10,max(math.ulp(v) for p in points for v in p)*8/scale)
    local=tuple(tuple((p[k]-origin[k])/scale for k in (0,1)) for p in points)
    convex=all(_cross(_sub(a,local[i-1]),_sub(b,a))>0 for i,(a,b) in enumerate(_edges(local)))
    from .roof_openings import clip_roof
    if straight_gable:
        if courtyards:
            raise ValueError("En dos faldones rectos, los huecos interiores se recortan sin aleros propios.")
        from .straight_gable import geometry as gable
        return clip_roof(gable(points,local,slopes,origin,scale,eps),holes)
    if courtyards:
        from .roof_openings import validate_holes
        from .selected_roof_holes import align_slopes
        from .weighted_roof import geometry as weighted_geometry
        courtyards=tuple(courtyards)
        rings=validate_holes(points,tuple(r for r,_ in courtyards)+tuple(holes))
        patios=rings[:len(courtyards)]
        if len(points)+sum(len(r) for r in patios)>MAX_ROOF_VERTICES:
            raise ValueError('Máximo 128 lados efectivos entre perímetro y patios con aleros.')
        pitches=tuple(align_slopes(r,p,s) for (r,s),p in zip(courtyards,patios))
        # The front sweeps material to its left; holes must be clockwise.
        local_patios=tuple(tuple(tuple((p[k]-origin[k])/scale for k in (0,1)) for p in reversed(r)) for r in patios)
        inner_slopes=tuple(tuple(reversed(s[:-1]))+(s[-1],) for s in pitches)
        base=weighted_geometry(points,local,slopes,origin,scale,eps,holes=local_patios,inner_slopes=inner_slopes)
        return clip_roof(replace(base,holes=patios),rings[len(courtyards):])
    if not convex:
        if all(s>0 for s in slopes) and len(set(slopes))==1:
            try:
                base=roof_geometry(points,slope_percent=slopes[0])
            except ValueError:
                pass  # Some simultaneous native events can be resolved by the weighted solver.
            else:
                return clip_roof(replace(base,eave_slopes=slopes),holes)
        from .weighted_roof import geometry as weighted_geometry
        return clip_roof(weighted_geometry(points,local,slopes,origin,scale,eps),holes)
    def world(p): return tuple(math.fsum((origin[k],p[k]*scale)) for k in (0,1))
    active=[]; boundary=[]
    for i,(a,b) in enumerate(_edges(local)):
        dx,dy=_sub(b,a); length=math.hypot(dx,dy)
        n=(-dy/length,dx/length); c=_dot(n,a)
        boundary.append((n,c))
        if slopes[i]>0: active.append((i,n,c,slopes[i]/100.))
    def height(p): return max(0.,min((_dot(n,p)-c)*s for _,n,c,s in active))*scale
    vertices=[]; incidence={}; faces=[]; rings=[]; normals=[]; constants=[]
    def canonical(p):
        for k,q in enumerate(vertices):
            if math.dist(p,q)<=eps*8: return k
        vertices.append(p); return len(vertices)-1
    for i,n,c,s in active:
        poly=local
        for j,nn,cc,ss in active:
            if j==i: continue
            normal=(s*n[0]-ss*nn[0],s*n[1]-ss*nn[1]); const=s*c-ss*cc
            norm=math.hypot(*normal)
            if norm<=1e-15:
                raise ValueError('Dos aleros producen planos indistinguibles.')
            poly=_clip(poly,tuple(x/norm for x in normal),const/norm,eps)
            if len(poly)<3: raise ValueError('Un faldón ha quedado sin superficie.')
        ids=tuple(canonical(p) for p in poly)
        if len(set(ids))!=len(ids): raise ValueError('Un faldón es demasiado pequeño para la precisión del dibujo.')
        poly=tuple(vertices[k] for k in ids)
        if _area2(poly)<=eps*eps*16: raise ValueError('Faldón degenerado.')
        for p in poly:
            if abs((_dot(n,p)-c)*s*scale-height(p))>eps*scale*64:
                raise ValueError('Las alturas de los faldones no coinciden.')
        arrow,label=slope_annotation(poly,n,eps)
        rings.append(poly); normals.append(n); constants.append(c)
        faces.append(RoofFace(i,tuple(world(p) for p in poly),
                              (points[i],points[(i+1)%len(points)]),n,world(_centroid(poly)),
                              tuple((world(a),world(b)) for a,b in arrow),world(label),slopes[i]))
        for a,b in _edges(ids): incidence.setdefault(tuple(sorted((a,b))),[]).append(i)
    if abs(math.fsum(_area2(r) for r in rings)-_area2(local))>eps*max(64,len(local)*8):
        raise ValueError('Los faldones no cubren el contorno completo.')
    hips=[]; ridges=[]
    for (a,b),owners in incidence.items():
        p,q=vertices[a],vertices[b]
        if any(abs(_dot(n,p)-c)<=eps*16 and abs(_dot(n,q)-c)<=eps*16 for n,c in boundary): continue
        if len(owners)!=2: raise ValueError('No se pudo cerrar el encuentro entre faldones.')
        segment=(world(p),world(q))
        if min(height(p),height(q))<=eps*scale*16: hips.append(segment)
        else: ridges.append(segment)
    nodes=tuple(RoofNode(world(p),height(p)) for p in vertices)
    if not nodes or max(n.height for n in nodes)<=eps*scale:
        raise ValueError('La cubierta calculada no tiene altura suficiente.')
    result=RoofGeometry(points,points,tuple(faces),tuple(hips),tuple(ridges),(),nodes,
                        tuple(tuple(height(tuple((p[k]-origin[k])/scale for k in (0,1))) for p in ab) for ab in ridges),
                        max(n.height for n in nodes),0.,next(s for s in slopes if s),eps*scale,
                        origin,scale,tuple(normals),tuple(constants),tuple(rings),(),slopes)
    return clip_roof(result,holes)
