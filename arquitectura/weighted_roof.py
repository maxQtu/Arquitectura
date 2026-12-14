# SPDX-License-Identifier: GPL-3.0-or-later
"""Weighted inward wavefront for simple straight-sided roof footprints.

The moving line of eave i is n_i . p = c_i + h / pitch_i.
Unselected sides are stationary (gable boundaries). Sweep the actual finite
front segments, not infinite planes: a reflex corner can hit another edge
and split the remaining polygon. Each swept strip belongs to its eave.
Regularize the front at simultaneous contacts, then assemble and verify the
planar roof graph. No extra dependencies. Fail closed on ambiguous events.
All coordinates are normalized by the caller; h is normalized height.
"""
from collections import defaultdict
import math
from time import monotonic
from .roofs import (_area2, _at, _contains, _cross, _dot, _edges,
                    _point_segment_distance, _simple, _sub, _centroid, _interior_point,
                    slope_annotation, RoofFace, RoofNode, RoofGeometry)
from .geometry import _segments_intersect

_ERROR = ('No se pudo resolver con seguridad la cubierta con entrantes y estas pendientes. '
          'Revisa los aleros o simplifica el contorno. No se ha modificado la cubierta.')


def _fail(reason=None):
    raise ValueError((reason + " " if reason else "") + _ERROR)


class _Points:
    def __init__(self, eps):
        self.eps = eps
        self.points = []
        self.cells = defaultdict(list)

    def add(self, p):
        if not all(math.isfinite(x) and abs(x) < 1e5 for x in p):
            _fail()
        x,y = (math.floor(v/self.eps) for v in p)
        for i in range(x-1,x+2):
            for j in range(y-1,y+2):
                for k in self.cells[i,j]:
                    if math.dist(p,self.points[k]) <= self.eps:
                        return k
        k = len(self.points)
        if k >= 6000: _fail()
        self.points.append(p)
        self.cells[x,y].append(k)
        return k


def _split(a, b, points, eps):
    """Split at all known junctions, returning oriented pairs of node ids."""
    p,q=points[a],points[b]
    v=_sub(q,p); length=math.hypot(*v)
    if length <= eps: return ()
    candidates=[(0.,a),(1.,b)]
    lo=tuple(min(x,y)-eps for x,y in zip(p,q)); hi=tuple(max(x,y)+eps for x,y in zip(p,q))
    for i,r in enumerate(points):
        if i in (a,b) or not (lo[0]<=r[0]<=hi[0] and lo[1]<=r[1]<=hi[1]): continue
        delta=_sub(r,p); t=_dot(delta,v)/(length*length)
        if eps/length<t<1-eps/length and abs(_cross(delta,v))<=eps*length:
            candidates.append((t,i))
    ids=[i for _,i in sorted(candidates)]
    return tuple(zip(ids,ids[1:]))


def _cycles(arcs, points):
    """Directed boundary graph with interior to the left, split at contacts."""
    out=defaultdict(list); incoming=defaultdict(list)
    for a,b in arcs:
        out[a].append(b); incoming[b].append(a)
    if set(out)!=set(incoming) or any(len(out[v])!=len(incoming[v]) for v in out): _fail()
    following={}
    for v,ends in out.items():
        for a in incoming[v]:
            u=_sub(points[a],points[v]); theta=math.atan2(u[1],u[0])
            def turn(b):
                w=_sub(points[b],points[v]); return (theta-math.atan2(w[1],w[0]))%math.tau
            b=min(ends,key=turn)
            following[a,v]=(v,b)
    if len(set(following.values()))!=len(arcs): _fail()
    remaining=set(arcs); rings=[]
    while remaining:
        first=min(remaining); cur=first; ring=[]
        while cur in remaining:
            remaining.remove(cur); ring.append(cur); cur=following[cur]
        if cur!=first: _fail()
        rings.append(ring)
    return rings


def _regularize(segments, eps, normals, constants, rates, time, *, allow_holes=False):
    """Cancel opposite coincident parts of a collapsing wavefront.

    At an edge/split event the remaining front is a collection of oriented
    cycles. At a simultaneous contact, follow the interior-left boundary.
    A zero-area component leaves no active edges.
    """
    pool=_Points(eps)
    indexed=[(pool.add(a),pool.add(b),i) for a,b,i in segments]
    arcs={}
    for a,b,i in indexed:
        if a==b: continue
        for x,y in _split(a,b,pool.points,eps*2):
            if (y,x) in arcs: del arcs[y,x]
            elif (x,y) in arcs: _fail()
            else: arcs[x,y]=i
    rings=[]
    for ring in _cycles(arcs,pool.points):
        ids=[a for a,b in ring]
        pts=tuple(pool.points[i] for i in ids)
        if len(pts)<3 or (abs(_area2(pts)) if allow_holes else _area2(pts))<=eps*eps*16: _fail()
        if len(set(ids))!=len(ids): _fail()
        _simple(tuple(reversed(pts)) if allow_holes and _area2(pts)<0 else pts,eps,_ERROR)
        owners=[]
        for ab in ring:
            i=arcs[ab]
            if not owners or owners[-1]!=i: owners.append(i)
        if len(owners)>1 and owners[0]==owners[-1]: owners.pop()
        # Two fronts with the same inward normal can become adjacent when
        # the edge between them collapses. At the event they lie on the
        # same supporting line; the faster front reaches the remaining
        # material first and sweeps the merged segment from then on. The
        # old strips retain their own planes up to the exact event, making
        # a continuous (possibly horizontal) change of pitch there.
        changed=True
        while changed and len(owners)>=3:
            changed=False
            for k,i in enumerate(owners):
                j=owners[(k+1)%len(owners)]
                if math.dist(normals[i],normals[j])>1e-12: continue
                if abs(constants[i]+rates[i]*time-constants[j]-rates[j]*time)>eps/4: _fail()
                keep=max((i,j),key=lambda q:(rates[q],-q))
                if k==len(owners)-1:
                    owners[0]=keep; owners.pop()
                else:
                    owners[k:k+2]=[keep]
                changed=True; break
        if len(owners)<3: _fail()
        rings.append(tuple(owners))
    return rings


def solve(local, slopes, eps, *, holes=(), inner_slopes=()):
    """Return normals/constants and merged swept planar faces in local XY."""
    deadline=monotonic()+3.0
    # Keep numerical decisions relative to normalized spatial coordinates.
    tol=max(2e-9,eps*16)
    normals=[]; constants=[]; rates=[]; owners=[]
    rings=(local,)+tuple(holes)
    boundary=tuple(ab for ring in rings for ab in _edges(ring))
    slopes=tuple(slopes)+tuple(s for row in inner_slopes for s in row)
    for i,(a,b) in enumerate(boundary):
        dx,dy=_sub(b,a); length=math.hypot(dx,dy)
        n=(-dy/length,dx/length); c=_dot(n,a)
        rate=100./slopes[i] if slopes[i] else 0.
        # Distinct but coplanar eaves may join at a split. Canonicalize only
        # truly identical moving lines (and retain physical edge indices in DXF).
        same=next((j for j in owners if math.dist(n,normals[j])<=1e-12 and
                   abs(c-constants[j])<=tol/16 and rates[j]==rate),None)
        normals.append(n); constants.append(c); rates.append(rate)
        owners.append(i if same is None else same)
    def trajectory(i,j):
        a,b=normals[i],normals[j]; den=_cross(a,b)
        if abs(den)<max(1e-12,eps): _fail("Encuentro simultáneo de frentes paralelos con velocidades incompatibles.")
        def inter(c,d): return ((c*b[1]-a[1]*d)/den,(a[0]*d-c*b[0])/den)
        return inter(constants[i],constants[j]),inter(rates[i],rates[j])
    def check_time():
        if monotonic()>deadline: _fail()
    front=[]; start=0
    for ring in rings:
        front.append(tuple(owners[start:start+len(ring)])); start+=len(ring)
    time=0.; strips=defaultdict(list); step=0
    while front:
        step+=1; check_time()
        if step>len(boundary)*4: _fail()
        records=[]; next_time=math.inf
        for ring in front:
            tr=[trajectory(ring[k-1],i) for k,i in enumerate(ring)]
            pos=[_at(p,v,time) for p,v in tr]; vel=[v for p,v in tr]
            if len(pos)<3: _fail()
            records.append((ring,tr,pos,vel))
            # Edge collapses are roots of the signed length along the eave.
            for k,i in enumerate(ring):
                j=(k+1)%len(ring); n=normals[i]; d=(n[1],-n[0])
                length=_dot(_sub(pos[j],pos[k]),d); change=_dot(_sub(vel[j],vel[k]),d)
                if length < -tol: _fail()
                if change < -1e-12:
                    dt=-length/change
                    if dt>0 and dt*max(math.hypot(*vel[k]),math.hypot(*vel[j]),1.)>tol/8:
                        next_time=min(next_time,time+dt)
        # Vertex/edge contact across all moving loops, including growing
        # courtyards. On contact regularization joins/cancels common arcs.
        for ri,(ring,tr,pos,vel) in enumerate(records):
            check_time()
            for k,(p,v) in enumerate(zip(pos,vel)):
                for rj,(other,_,opos,ovel) in enumerate(records):
                    for j,i in enumerate(other):
                        if ri==rj and j in (k,(k-1)%len(ring)): continue
                        n=normals[i]; dist=_dot(n,p)-constants[i]-rates[i]*time
                        change=_dot(n,v)-rates[i]
                        if dist <= tol/8 or change >= -1e-12: continue
                        dt=-dist/change
                        if time+dt>next_time+tol: continue
                        hit=_at(p,v,dt); a=_at(opos[j],ovel[j],dt); b=_at(opos[(j+1)%len(other)],ovel[(j+1)%len(other)],dt)
                        d=(n[1],-n[0]); along=_dot(_sub(hit,a),d); length=_dot(_sub(b,a),d)
                        if -tol<=along<=length+tol:
                            next_time=min(next_time,time+dt)
        if not math.isfinite(next_time) or next_time<=time or next_time>10.: _fail("Queda una zona sin desagüe hacia los aleros marcados.")
        segments=[]
        for ring,tr,pos,vel in records:
            new=[_at(p,v,next_time) for p,v in tr]
            for k,i in enumerate(ring):
                j=(k+1)%len(ring); a,b=pos[k],pos[j]; c,d=new[j],new[k]
                if rates[i]:
                    poly=(a,b,c,d); area=_area2(poly)
                    if area < -tol*tol*16: _fail()
                    if area>tol*tol*4: strips[i].append(poly)
                segments.append((d,c,i))
        front=_regularize(segments,tol,normals,constants,rates,next_time,allow_holes=bool(holes))
        time=next_time
    # Assemble the swept strips into one or more simple faces for each
    # generating plane, dropping only artificial seams in that plane.
    pool=_Points(tol)
    for ring in rings:
        for p in ring: pool.add(p)
    indexed={i:[tuple(pool.add(p) for p in strip) for strip in polys] for i,polys in strips.items()}
    faces=[]
    for i,polys in sorted(indexed.items()):
        check_time(); arcs=set()
        for ids in polys:
            check_time()
            for a,b in _edges(ids):
                if a==b: continue
                for x,y in _split(a,b,pool.points,tol*2):
                    if (y,x) in arcs: arcs.remove((y,x))
                    elif (x,y) in arcs: _fail()
                    else: arcs.add((x,y))
        for ring in _cycles(arcs,pool.points):
            ids=tuple(a for a,b in ring); pts=tuple(pool.points[k] for k in ids)
            if len(ids)<3 or len(set(ids))!=len(ids) or _area2(pts)<=tol*tol*16: _fail()
            # Preserve collinear junctions until the whole graph is verified.
            _simple(pts,tol,_ERROR)
            faces.append((i,ids))
    # Event instants introduce intermediate points on a straight crease.
    # Remove degree-two collinear vertices jointly on both adjoining faces;
    # keep every actual eave corner and every topological junction.
    neighbours=defaultdict(set)
    for i,ids in faces:
        for a,b in _edges(ids):
            neighbours[a].add(b); neighbours[b].add(a)
    redundant=set()
    for k,near in neighbours.items():
        if k<len(boundary) or len(near)!=2: continue
        a,b=sorted(near); p,q,r=(pool.points[j] for j in (a,k,b))
        if _dot(_sub(q,p),_sub(r,q))>0 and _point_segment_distance(q,p,r)<=tol/4:
            redundant.add(k)
    faces=[(i,tuple(k for k in ids if k not in redundant)) for i,ids in faces]
    return _validate(local,slopes,normals,constants,faces,pool.points,tol,check_time,holes=holes)


def _validate(local,slopes,normals,constants,faces,vertices,tol,check_time,*,holes=()):
    """Check full coverage, actual plane heights, incidence and graph planarity."""
    incidences=defaultdict(list); heights=defaultdict(list); area=0.
    boundary=tuple(ab for ring in (local,*holes) for ab in _edges(ring))
    def in_domain(p):
        return _contains(local,p,tol*4) and not any(_contains(r,p,tol*4,strict=True) for r in holes)
    for f,(i,ids) in enumerate(faces):
        ring=tuple(vertices[k] for k in ids); _simple(ring,tol,_ERROR); area+=_area2(ring)
        for a,b in _edges(ids): incidences[tuple(sorted((a,b)))].append((f,a,b))
        for k in ids:
            p=vertices[k]; h=(_dot(normals[i],p)-constants[i])*slopes[i]/100.
            if h < -tol*8 or not in_domain(p): _fail()
            heights[k].append(max(0.,h))
    if not faces or not math.isclose(area,_area2(local)+sum(_area2(r) for r in holes),rel_tol=2e-7,abs_tol=tol*max(8,len(boundary))*4): _fail()
    for values in heights.values():
        if max(values)-min(values)>tol*12: _fail("Los faldones no coinciden en altura. Un hastial interior puede requerir un encuentro adicional.")
    levels={k:math.fsum(v)/len(v) for k,v in heights.items()}
    if max(levels.values(),default=0.)<=tol: _fail()
    boundary_lengths=[0.]*len(boundary); hips=[]; ridges=[]; valleys=[]
    for (a,b),rows in incidences.items():
        p,q=vertices[a],vertices[b]; length=math.dist(p,q); mid=_at(p,_sub(q,p),.5)
        if length<=tol or not in_domain(mid): _fail()
        candidates=[j for j,(u,v) in enumerate(boundary) if
                    _point_segment_distance(p,u,v)<=tol*4 and _point_segment_distance(q,u,v)<=tol*4]
        if candidates:
            if len(rows)!=1 or len(candidates)!=1: _fail()
            j=candidates[0]; boundary_lengths[j]+=length
            if slopes[j] and max(levels[a],levels[b])>tol*12: _fail()
            continue
        if len(rows)!=2 or rows[0][1:]!=tuple(reversed(rows[1][1:])): _fail()
        f,a,b=rows[0]; g=rows[1][0]; i,j=faces[f][0],faces[g][0]
        u=_sub(vertices[b],vertices[a]); left=(-u[1]/length,u[0]/length)
        gradient=_sub(tuple(x*slopes[i]/100. for x in normals[i]),tuple(x*slopes[j]/100. for x in normals[j]))
        fold=_dot(gradient,left)
        if abs(fold)<1e-12: _fail() # coplanar strips should have been merged
        segment=(vertices[a],vertices[b])
        if fold>0: valleys.append(segment)
        elif min(levels[a],levels[b])<=tol*12: hips.append(segment)
        else: ridges.append(segment)
    if any(abs(length-math.dist(*edge))>tol*max(8,len(boundary)) for length,edge in zip(boundary_lengths,boundary)): _fail()
    graph=tuple(incidences)
    if len(heights)-len(graph)+len(faces)!=1-len(holes): _fail()
    for i,(a,b) in enumerate(graph):
        check_time()
        for c,d in graph[i+1:]:
            if len({a,b,c,d})<4: continue
            if _segments_intersect(vertices[a],vertices[b],vertices[c],vertices[d],tol): _fail()
    return normals,constants,tuple((i,tuple(vertices[k] for k in ids)) for i,ids in faces),tuple(hips),tuple(ridges),tuple(valleys),tuple((vertices[k],v) for k,v in levels.items()),tol


def geometry(points,local,slopes,origin,scale,eps,*,holes=(),inner_slopes=()):
    normals,constants,parts,hips,ridges,valleys,nodes,tol=solve(local,slopes,eps,holes=holes,inner_slopes=inner_slopes)
    outer_slopes=tuple(slopes)
    slopes=outer_slopes+tuple(s for row in inner_slopes for s in row)
    def world(p): return tuple(math.fsum((origin[k],p[k]*scale)) for k in (0,1))
    boundary=_edges(points)+tuple((world(a),world(b)) for ring in holes for a,b in _edges(ring))
    def lines(segments): return tuple((world(a),world(b)) for a,b in segments)
    faces=[]; rings=[]; ns=[]; cs=[]
    for i,ring in parts:
        try:
            arrow,label=slope_annotation(ring,normals[i],tol)
        except ValueError:
            # Keep annotation strictly in the face even on a narrow or
            # strongly concave patch. A disk about an interior point with
            # radius smaller than its boundary distance is entirely inside.
            center=_interior_point(ring,tol); n=normals[i]; v=(-n[1],n[0])
            size=min(_point_segment_distance(center,*ab) for ab in _edges(ring))*.6
            if size<=tol*16: _fail("Faldón demasiado pequeño para la precisión del dibujo.")
            def pt(x,y): return _at(_at(center,n,x*size),v,y*size)
            arrow=_edges(tuple(pt(x,y) for x,y in ((-1,0),(-.2,.35),(-.2,.13),(.15,.13),(.15,-.13),(-.2,-.13),(-.2,-.35))))
            label=pt(.8,0)
        faces.append(RoofFace(i,tuple(world(p) for p in ring),boundary[i],normals[i],world(_centroid(ring)),lines(arrow),world(label),slopes[i]))
        rings.append(ring); ns.append(normals[i]); cs.append(constants[i])
    levels=dict(nodes)
    return RoofGeometry(points,points,tuple(faces),lines(hips),lines(ridges),lines(valleys),
                        tuple(RoofNode(world(p),h*scale) for p,h in nodes),
                        tuple((levels[a]*scale,levels[b]*scale) for a,b in ridges),
                        max(levels.values())*scale,0.,next(s for s in slopes if s),tol*scale,
                        origin,scale,tuple(ns),tuple(cs),tuple(rings),tuple(tuple(world(p) for p in reversed(r)) for r in holes),outer_slopes)
