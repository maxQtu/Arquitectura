# SPDX-License-Identifier: GPL-3.0-or-later
"""Mixed selected-eave roof: pitched facade bands and a horizontal deck.

For supporting eaves the continuous top is min(min(up planes), max(deck,
return planes)). Concave rings are decomposed only for exact clipping. For
reentrant eaves the finite weighted wavefront supplies local domains; their
profiles must close continuously. Artificial coplanar seams are suppressed.
A separate continuous soffit uses the independently specified deck thickness.
All stored parameters are metric; rings remain in native drawing units.
"""
from .textos import _t
from dataclasses import dataclass, replace
from functools import lru_cache
import math
from time import monotonic
from .roofs import (RoofFace, RoofNode, RoofGeometry, _edges, _dot, _sub,
                    _cross, _at, _area2, _clip, _clean, _centroid, _contains,
                    slope_annotation, _interior_point, _point_segment_distance, _simple)
from .roof_openings import cuts, clip_roof, clip_segment, validate_holes
from .selected_roof_geometry import normalized_outline, offset_outline

MARK='MIXED_ROOF_V1'

@dataclass(frozen=True)
class Mixed:
    deck_rise: float=.30        # structural top above nominal eave top (m)
    deck_depth: float=.30       # vertical slab thickness (m)
    pavement: float=.05         # vertical finish (m)
    # Per physical perimeter side: ridge run, return percentage, eave rise.
    edges: tuple=()
    tile_depth: float=.10
    returns: tuple=()            # vertical drop at eave; 0 = full-depth edge


def default(n):
    return Mixed(edges=((4.27,40.,0.),)*n)


def edge_tags(config,i):
    return [(1000,MARK)]+[(1040,float(v)) for v in
        (config.deck_rise,config.deck_depth,config.pavement,config.tile_depth,*config.edges[i],config.returns[i] if config.returns else 0.)]


def read_edge(tags):
    hits=[i for i,t in enumerate(tags) if t.code==1000 and t.value==MARK]
    if not hits:return None
    i=hits[0];data=tags[i+1:i+9]
    if len(hits)!=1 or len(data)!=8 or any(t.code!=1040 for t in data):
        raise ValueError('Datos de cubierta mixta incompletos.')
    return tuple(float(t.value) for t in data)


def from_edges(rows):
    if all(r is None for r in rows):return None
    if any(r is None for r in rows) or len({r[:4] for r in rows})!=1:
        raise ValueError('Datos de cubierta mixta incoherentes.')
    return Mixed(*rows[0][:3],tuple(r[4:7] for r in rows),rows[0][3],tuple(r[7] for r in rows) if any(r[7] for r in rows) else ())


def _clip_le(poly,a,b,eps):
    """Keep where affine plane a <= b."""
    n=(a[0]-b[0],a[1]-b[1]);c=b[2]-a[2];size=math.hypot(*n)
    if size<=eps:return poly if c>=-eps else ()
    return _clip(poly,tuple(x/size for x in n),c/size,eps)


def _height(plane,p):return _dot(plane[:2],p)+plane[2]


def _cells(local,up,down,eps):
    up=tuple(dict.fromkeys(up));down=tuple(dict.fromkeys(down))
    cells=[]
    for i,asc in enumerate(up):
        p=local
        for k,other in enumerate(up):
            if k!=i:p=_clip_le(p,asc,other,eps)
        if len(p)<3:continue
        for j,desc in enumerate(down):
            q=p
            for k,other in enumerate(down):
                if k!=j:q=_clip_le(q,other,desc,eps)
            if len(q)<3:continue
            sides=((asc,q),) if asc==desc else ((asc,_clip_le(q,asc,desc,eps)),(desc,_clip_le(q,desc,asc,eps)))
            for plane,r in sides:
                if len(r)>=3 and _area2(r)>eps**2*64:
                    cells.append((plane,r))
    return cells


def _convex_parts(ring,eps):
    """Partition a simple CCW polygon into convex pieces by ear clipping.

    This is only an integration aid: diagonal seams are removed afterwards.
    No dependency on an optional geometry library, and no changing pitches.
    """
    ring=_clean(tuple(ring),eps*2)
    if len(ring)<3:raise ValueError('Contorno mixto degenerado.')
    def turn(a,b,c):return _cross(_sub(b,a),_sub(c,b))
    if all(turn(ring[i-1],a,b)>eps**2 for i,(a,b) in enumerate(_edges(ring))):return (ring,)
    result=[];vertices=list(ring)
    while len(vertices)>3:
        found=False
        for i,b in enumerate(vertices):
            a,c=vertices[i-1],vertices[(i+1)%len(vertices)]
            if turn(a,b,c)<=eps**2*64:continue
            triangle=(a,b,c)
            if any(_contains(triangle,p,eps*4) for j,p in enumerate(vertices) if j not in ((i-1)%len(vertices),i,(i+1)%len(vertices))):continue
            result.append(triangle);vertices.pop(i);found=True;break
        if not found:raise ValueError('No se puede descomponer el contorno mixto sin alterar sus aristas. Revisa lados muy cortos.')
    result.append(tuple(vertices))
    if any(_area2(r)<=eps**2*16 for r in result) or abs(math.fsum(_area2(r) for r in result)-_area2(ring))>eps*64:
        raise ValueError('La descomposicion de la cubierta mixta no cierra.')
    return tuple(result)


def _profile_cells(parts,up,down,eps,returns=None):
    """Exact affine clipping, including the horizontal cuts of the soffit."""
    parts=[(poly,tuple(up)) for poly in parts]
    for i,H in (returns or {}).items():
        U=up[i];new=[]
        for poly,planes in parts:
            for plane,ring in ((U,_clip_le(poly,H,U,eps)),(H,_clip_le(poly,U,H,eps))):
                if len(ring)>=3 and _area2(ring)>eps**2*64:
                    new.append((ring,planes[:i]+(plane,)+planes[i+1:]))
        parts=new
    return [row for poly,planes in parts for row in _cells(poly,planes,down,eps)]


def _regions(local,up,down,eps,returns=None,*,cells=None):
    """Assemble real faces and crease graph, discarding artificial seams."""
    if cells is None:cells=_profile_cells((local,),up,down,eps,returns)
    deadline=monotonic()+3.
    if len(cells)>900:raise ValueError('Demasiados encuentros mixtos; reduce los aleros o simplifica el contorno.')
    def check_time():
        if monotonic()>deadline:raise ValueError('Encuentros mixtos demasiado complejos; revisa las pendientes y distancias.')
    rings=tuple(r for _,r in cells)
    if abs(math.fsum(_area2(r) for r in rings)-_area2(local))>eps*128:
        raise ValueError('La cubierta mixta no cierra su superficie.')
    # Snap only numerical copies of the same vertex. Split all T-junctions.
    vertices=[]
    def key(p):
        for k,q in enumerate(vertices):
            if math.dist(p,q)<=eps*16:return k
        vertices.append(p);return len(vertices)-1
    border={}
    for plane,r in cells:
        check_time()
        for a,b in _edges(r):
            for l,h in zip((ts:=cuts(a,b,rings,eps*4)),ts[1:]):
                if (h-l)*math.dist(a,b)<=eps*16:continue
                u,v=key(_at(a,_sub(b,a),l)),key(_at(a,_sub(b,a),h))
                if u==v:continue
                border.setdefault(tuple(sorted((u,v))),[]).append((plane,u,v))
    inner=[];directed={};boundary_lengths=[0.]*len(local)
    outer_edges=_edges(local)
    node_planes={}
    for (u,v),owners in border.items():
        for plane,a,b in owners:
            for k in (a,b):
                z=_height(plane,vertices[k]);old=node_planes.setdefault(k,z)
                if abs(old-z)>eps*128:raise ValueError("Encuentro discontinuo entre faldones mixtos. Revisa las cotas y pendientes de los aleros.")
        if len(owners)==2:
            if owners[0][1:]!=tuple(reversed(owners[1][1:])):raise ValueError("Superficies mixtas solapadas.")
            if owners[0][0]==owners[1][0]:continue
            if max(abs(_height(owners[0][0],vertices[k])-_height(owners[1][0],vertices[k])) for k in (u,v))>eps*128:
                raise ValueError('Encuentro discontinuo entre faldones mixtos.')
            inner.append((vertices[u],vertices[v]))
        elif len(owners)!=1:raise ValueError('Encuentro ambiguo en cubierta mixta.')
        else:
            a,b=vertices[u],vertices[v]
            match=next((i for i,edge in enumerate(outer_edges) if max(_point_segment_distance(p,*edge) for p in (a,b))<=eps*32),None)
            if match is None:raise ValueError('Una union interior de cubierta ha quedado abierta.')
            boundary_lengths[match]+=math.dist(a,b)
        for plane,a,b in owners:directed.setdefault(plane,[]).append((a,b))
    if any(abs(length-math.dist(*edge))>eps*256 for length,edge in zip(boundary_lengths,outer_edges)):
        raise ValueError('El contorno de la cubierta mixta no queda cubierto por completo.')
    result=[]
    from .weighted_roof import _cycles
    for plane,edges in directed.items():
        check_time()
        cycles=tuple(_clean(tuple(vertices[a] for a,b in ring),eps*8) for ring in _cycles(edges,vertices))
        if any(len(poly)<3 or abs(_area2(poly))<=eps**2*64 for poly in cycles):
            raise ValueError('Contorno mixto degenerado. Revisa los encuentros.')
        # A horizontal return all around the soffit may form an annulus.
        # RoofFace stores one simple ring. Keep its exact convex patches
        # instead of inventing a bridge or filling the interior island.
        # The crease graph above still excludes all coplanar patch seams.
        if any(_area2(poly)<0 for poly in cycles):
            result.extend((p,r) for p,r in cells if p==plane)
        else:
            for poly in cycles:
                _simple(poly,eps*8,'Contorno de faldon mixto no simple. Revisa los encuentros.')
                result.append((plane,poly))
    changed=True
    while changed:
        changed=False
        for i,(a,b) in enumerate(inner):
            for p,q in ((a,b),(b,a)):
                neighbors=[(j,d if c==p else c) for j,(c,d) in enumerate(inner) if j!=i and p in (c,d)]
                if len(neighbors)!=1:continue
                j,r=neighbors[0];u,v=_sub(q,p),_sub(r,p)
                if _dot(u,v)<0 and abs(_cross(u,v))<=eps*math.hypot(*u)*math.hypot(*v)*32:
                    inner=[ab for k,ab in enumerate(inner) if k not in (i,j)]+[(q,r)]
                    changed=True;break
            if changed:break
    return result,inner


def geometry(points,slopes,config,factor,depth,*,holes=(),overhang=0.,courtyards=(),bottom=False):
    points=tuple(points);slopes=tuple(map(float,slopes));holes=tuple(holes)
    if not isinstance(config,Mixed) or len(config.edges)!=len(points) or len(slopes)!=len(points):
        raise ValueError('Configura los parámetros de todos los aleros mixtos.')
    if courtyards:raise ValueError('Los patios con aleros interiores en cubierta mixta se incorporarán en otra fase.')
    if not math.isfinite(factor) or factor<=0 or not .001<=depth<=2 or not .001<=config.deck_depth<=2 or not .001<=config.pavement<=.5 or not .001<=config.tile_depth<=.5 or not 0<=config.deck_rise<=20:
        raise ValueError('Espesores o cota de pavimento no válidos.')
    if config.returns and len(config.returns)!=len(points):raise ValueError("Configura el canto horizontal por cada alero.")
    if sum(s>0 for s in slopes)>8:raise ValueError("Cubierta mixta: máximo ocho aleros seleccionados.")
    if not any(slopes) or any(not math.isfinite(s) or s<0 or s>300 or 0<s<.1 for s in slopes):raise ValueError('Marca aleros con pendientes entre 0,1 y 300 %.')
    eaves=offset_outline(points,overhang);origin=eaves[0]
    scale=max(max(p[k] for p in eaves)-min(p[k] for p in eaves) for k in (0,1))
    local=tuple(tuple((p[k]-origin[k])/scale for k in (0,1)) for p in eaves)
    eps=max(1e-10,max(math.ulp(x) for p in eaves for x in p)*8/scale)
    if len(eaves)>24:raise ValueError('Cubierta mixta: maximo 24 lados efectivos.')
    convex=all(_cross(_sub(a,local[i-1]),_sub(b,a))>eps for i,(a,b) in enumerate(_edges(local)))
    if len(points)!=len(eaves) or any(math.dist(a,b)>eps*scale*16 for a,b in zip(points,normalized_outline(points))):
        raise ValueError('Vuelve a seleccionar los aleros en el contorno normalizado.')
    if not math.isfinite(overhang) or overhang<0:raise ValueError('Vuelo no válido.')
    holes=validate_holes(points,holes)
    metric=scale*factor
    rise=config.deck_rise+(depth-config.deck_depth if bottom else 0.)
    if rise<0:raise ValueError('La cara inferior del pavimento quedaría bajo la cota libre de arranque.')
    flat=(0.,0.,rise/metric)
    up=[];down=[flat];returns={};profiles={};metadata={flat:(-1,(1.,0.),eaves[:2],0.,rise/factor)}
    def register(plane,info):
        # Coincident planes on separate physical sides may legitimately merge
        # at a concavity. They retain their individual DXF edge parameters.
        if not convex:
            existing=next((p for p in metadata if max(abs(x-y) for x,y in zip(p,plane))<=eps*4),None)
            if existing is not None:return existing
        elif plane in metadata:raise ValueError('Aleros mixtos con planos duplicados.')
        metadata[plane]=info;return plane
    for i,((a,b),s,values) in enumerate(zip(_edges(local),slopes,config.edges)):
        if len(values)!=3 or any(not math.isfinite(v) for v in values):raise ValueError('Parámetros de alero no válidos.')
        run,r,offset=values
        drop=config.returns[i] if config.returns else 0.
        if not math.isfinite(drop) or drop<0 or (s and drop and not .001<=drop<depth):raise ValueError(_t('Alero {a0}: descuelgue horizontal inferior al espesor inclinado.', a0=i + 1))
        if not s:continue
        if not .001<=run<=1000 or not .1<=r<=300 or not 0<=offset<=20 or offset+s/100*run<=config.deck_rise+1e-8:
            raise ValueError(_t('Alero {a0}: la cumbrera debe quedar por encima del pavimento.', a0=i + 1))
        dx,dy=_sub(b,a);length=math.hypot(dx,dy);n=(-dy/length,dx/length);c=_dot(n,a)
        U=(n[0]*s/100,n[1]*s/100,offset/metric-s/100*c)
        D=(-n[0]*r/100,-n[1]*r/100,(offset+(s+r)/100*run)/metric+r/100*c)
        edge=(eaves[i],eaves[(i+1)%len(eaves)])
        U=register(U,(i,n,edge,s,offset/factor))
        D=register(D,(i,(-n[0],-n[1]),edge,r,(offset+(s+r)/100*run)/factor))
        H=None
        if bottom and drop:
            h=offset+depth-drop;H=(0.,0.,h/metric)
            if H not in metadata:metadata[H]=(i,n,edge,0.,h/factor)
            returns[len(up)]=H
        profiles[i]=(U,D,H)
        up.append(U);down.append(D)
    for i,(U,D,H) in profiles.items():
        for j,(other,other_d,other_h) in profiles.items():
            if i<j and other==U and (other_d,other_h)!=(D,H):
                raise ValueError(_t('Aleros {a0} y {a1}: los perfiles sobre un mismo plano deben coincidir.', a0=i + 1, a1=j + 1))
    # The original envelope is valid even in a concave outline when every
    # selected eave is a supporting line. Clip over convex pieces of that
    # outline, not over the convex hull. If an eave is reentrant, its infinite
    # plane would reach behind the eave and create negative heights. In that
    # case use the finite weighted wavefront faces as its influence domains.
    local_fronts=not convex and any(min(_height(U,p)-config.edges[i][2]/metric for p in local)<-eps*32 for i,(U,D,H) in profiles.items())
    if local_fronts:
        from .weighted_roof import solve
        _,_,domains,_,_,_,_,tol=solve(local,slopes,eps)
        cells=[]
        for i,ring in domains:
            U,D,H=profiles[i]
            cells.extend(_profile_cells(_convex_parts(ring,max(eps,tol/8)),(U,),(flat,D),eps,{0:H} if H is not None else None))
        regions,inner=_regions(local,up,down,eps,returns,cells=cells)
    elif not convex:
        cells=_profile_cells(_convex_parts(local,eps),up,down,eps,returns)
        regions,inner=_regions(local,up,down,eps,returns,cells=cells)
    else:
        regions,inner=_regions(local,up,down,eps,returns)
    if not any(p==flat for p,_ in regions):raise ValueError('No queda superficie plana. Reduce la distancia a cumbrera o aumenta la pendiente de retorno.')
    def effective(i,p):return max(_height(up[i],p),_height(returns[i],p)) if i in returns else _height(up[i],p)
    def value(p):
        if not local_fronts:return min(min(effective(i,p) for i in range(len(up))),max(_height(d,p) for d in down))
        heights=[_height(plane,p) for plane,ring in regions if _contains(ring,p,eps*32)]
        if not heights or max(heights)-min(heights)>eps*128:
            raise ValueError('Encuentro discontinuo de perfiles en el entrante. Ajusta las cumbreras, retornos o cotas de los aleros.')
        return math.fsum(heights)/len(heights)
    for plane,ring in regions:
        if any(abs(_height(plane,p)-value(p))>eps*128 for p in ring):raise ValueError('Alturas de cubierta mixta incompatibles.')
    for U in up:
        if not any(p==U for p,_ in regions):raise ValueError('Un alero queda anulado por los restantes.')
    # Enforce the requested eave elevation along the full selected side. This
    # rejects incompatible different heights at adjoining facade corners.
    for j,(i,(U,D,H)) in enumerate(profiles.items()):
        a,b=local[i],local[(i+1)%len(local)]
        stations=cuts(a,b,tuple(r for _,r in regions),eps*4)
        samples=(*stations,*((l+r)/2 for l,r in zip(stations,stations[1:])))
        if not bottom and any(abs(value(p)-effective(j,p))>eps*128 for p in (_at(a,_sub(b,a),t) for t in samples)):
            raise ValueError(_t('Alero {a0}: las cotas de los aleros se contradicen en el encuentro.', a0=i + 1))
    def world(p):return tuple(origin[k]+p[k]*scale for k in (0,1))
    faces=[];normals=[];constants=[];polys=[];nodes={}
    for plane,ring in regions:
        i,n,edge,pitch,h=metadata[plane]
        if pitch:
            try:arrow,label=slope_annotation(ring,n,eps)
            except ValueError:
                # A concave region may not have room for the default arrow.
                label=_interior_point(ring,eps);radius=min(_point_segment_distance(label,*ab) for ab in _edges(ring))*.6
                v=(-n[1],n[0])
                def pt(x,y):return _at(_at(label,n,x*radius),v,y*radius)
                arrow=_edges(tuple(pt(x,y) for x,y in ((-1,0),(-.2,.35),(-.2,.13),(.15,.13),(.15,-.13),(-.2,-.13),(-.2,-.35))))
                label=pt(.8,0)
        else:arrow,label=(),_interior_point(ring,eps)
        faces.append(RoofFace(i,tuple(map(world,ring)),edge,n,world(_centroid(ring)),tuple((world(a),world(b)) for a,b in arrow),world(label),pitch,h))
        normals.append(n);constants.append(_dot(n,tuple((edge[0][k]-origin[k])/scale for k in (0,1))));polys.append(ring)
        for p in ring:nodes[world(p)]=RoofNode(world(p),value(p)*scale)
    ridges=tuple((world(a),world(b)) for a,b in inner)
    g=RoofGeometry(points,eaves,tuple(faces),(),ridges,(),tuple(nodes.values()),(),max(n.height for n in nodes.values()),overhang,next(s for s in slopes if s),eps*scale,origin,scale,tuple(normals),tuple(constants),tuple(polys),(),slopes,mixed=config,mixed_factor=factor,mixed_depth=depth)
    return clip_roof(g,holes)


@lru_cache(maxsize=24)
def soffit(g):
    if g.mixed.deck_depth==g.mixed_depth and not any(g.mixed.returns):return g
    low=geometry(g.points,g.eave_slopes,g.mixed,g.mixed_factor,g.mixed_depth,holes=g.holes,overhang=g.overhang,bottom=True)
    # Both skins are affine on their overlay. Vertices of that overlay
    # suffice to rule out zero or negative thickness anywhere (not merely
    # along a test section). Include intersections between both graphs.
    eps=g.epsilon*16
    def height(model,p):
        heights=[model.face_height(f,p) for f in model.faces if _contains(f.points,p,eps)]
        if not heights or max(heights)-min(heights)>eps*16:raise ValueError('Intradós mixto discontinuo.')
        return math.fsum(heights)/len(heights)
    for model,other in ((g,low),(low,g)):
        rings=tuple(f.points for f in other.faces)
        for a,b in (*_edges(model.eaves),*model.inner_segments):
            for t in cuts(a,b,rings,eps):
                p=_at(a,_sub(b,a),t)
                if (height(g,p)-height(low,p))*g.mixed_factor+g.mixed_depth<=1e-8:
                    raise ValueError('El intradós mixto alcanza la cara superior. Revisa espesores o retornos.')
    return low


def finish_depth(g,face):return g.mixed.tile_depth if g.face_slope(face)>0 else g.mixed.pavement


def _runs(g,a,b):
    eps=g.epsilon*8;rings=tuple(f.points for f in g.faces)
    for l,r in zip((ts:=cuts(a,b,rings,eps)),ts[1:]):
        p,q=_at(a,_sub(b,a),l),_at(a,_sub(b,a),r)
        m=_at(p,_sub(q,p),.5)
        face=next((f for f in g.faces if _contains(f.points,m,eps)),None)
        if face is not None:yield p,q,face


def draw(drawing,roof,factor,base,units,holes,wall_edges=()):
    """Common top/soffit/finish solid for every spatial projection."""
    g=roof.geometry;low=soffit(g);depth=roof.inclined_slab_m/units
    from .roof_hole_edges import model as hole_model
    remats=hole_model(g,roof.openings,factor*units,roof.inclined_slab_m)
    bottom_holes=remats.bottom_holes(holes) if remats else holes
    stepped=bool(roof.inclined_edge_profiles)
    if stepped:
        from .mixed_roof_edges import draw_body
        draw_body(drawing,g,roof.inclined_edge_profiles,factor,base,units,wall_edges,holes)
    def pt(p,z):return p[0]*factor,p[1]*factor,z
    def at(model,face,p,level):return pt(p,level+model.face_height(face,p)*factor)
    for model,level,is_top in ((low,base-depth,False),(g,base,True)):
        if stepped and not is_top:continue
        voids=holes if is_top else bottom_holes
        for face in model.faces:
            drawing.surface(tuple(at(model,face,p,level) for p in face.points),tuple(tuple(at(model,face,p,level) for p in h) for h in voids),structural=not is_top)
            if is_top:
                finish=base+finish_depth(g,face)/units
                drawing.surface(tuple(at(g,face,p,finish) for p in face.points),tuple(tuple(at(g,face,p,finish) for p in h) for h in holes))
        for a,b in model.inner_segments:
            for p,q in clip_segment(a,b,voids,g.epsilon*8):
                drawing.line(pt(p,level+model.height_at(p)*factor),pt(q,level+model.height_at(q)*factor),joint=not is_top)
                if is_top:
                    mid=_at(p,_sub(q,p),.5)
                    owners=[f for f in g.faces if _contains(f.points,mid,g.epsilon*8)]
                    finishes=sorted({finish_depth(g,f)/units for f in owners})
                    pairs=[]
                    for d in finishes:
                        pair=(pt(p,base+d+g.height_at(p)*factor),pt(q,base+d+g.height_at(q)*factor));drawing.line(*pair);pairs.append(pair)
                    if len(pairs)==2:drawing.surface((*pairs[0],*reversed(pairs[1])),outline=True)
    # Split the external/void side faces at both plane partitions, so all
    # vertical strips close even when the soffit/terrace junction is shifted.
    for ring in (g.eaves,*holes):
        special=bool(remats and remats.owns(ring))
        for a,b in _edges(ring):
            stations=cuts(a,b,tuple(f.points for f in (*g.faces,*low.faces)),g.epsilon*8)
            for l,r in zip(stations,stations[1:]):
                p,q=_at(a,_sub(b,a),l),_at(a,_sub(b,a),r);mid=_at(p,_sub(q,p),.5)
                face=next((f for f in g.faces if _contains(f.points,mid,g.epsilon*8)),None)
                if face is None:continue
                lower=tuple(pt(v,base-depth+low.height_at(v)*factor) for v in (p,q))
                upper=tuple(pt(v,base+g.height_at(v)*factor) for v in (p,q))
                finish=tuple(pt(v,base+g.height_at(v)*factor+finish_depth(g,face)/units) for v in (p,q))
                if not stepped and not special:
                    drawing.surface((*lower,*reversed(upper)),structural=True,flush=True)
                    drawing.line(*lower,joint=True)
                drawing.surface((*upper,*reversed(finish)))
                drawing.line(*upper);drawing.line(*finish)
                if l<=g.epsilon:
                    if not stepped and not special:drawing.line(lower[0],upper[0],joint=True)
                    drawing.line(upper[0],finish[0])
    if remats:remats.draw(drawing,base,units)
    

def section(roof,cut,factor,base,holes,wall_edges=()):
    """Vertical section of the same two piecewise-affine skins and finish."""
    from .planar_geometry import intervals, subtract, merge, EPS
    g=roof.geometry;low=soffit(g)
    void=merge(s for h in holes for s in intervals(cut,h,factor))
    def profile(model,datum):
        out=[]
        for face in model.faces:
            for a,b in subtract(intervals(cut,face.points,factor),void):
                if b-a>EPS:out.append((a,b,datum+model.face_height(face,cut.point(a,factor))*factor,datum+model.face_height(face,cut.point(b,factor))*factor,face))
        # A cut coincident with a crease or a coplanar patch seam may have
        # overlapping intervals of different lengths. Split at every station,
        # choose one material span, then merge collinear compatible spans.
        stations=sorted({v for r in out for v in r[:2]});result=[]
        def at(row,x):
            a,b,z,Z,_=row
            return z+(Z-z)*(x-a)/(b-a)
        for a,b in zip(stations,stations[1:]):
            if b-a<=EPS:continue
            mid=(a+b)/2
            owners=[r for r in out if r[0]-EPS<=mid<=r[1]+EPS]
            if not owners:continue
            chosen=max(owners,key=lambda r:finish_depth(g,r[4]))
            z,Z=at(chosen,a),at(chosen,b);face=chosen[4]
            if any(max(abs(at(r,a)-z),abs(at(r,b)-Z))>EPS*32 for r in owners):
                raise ValueError('Perfil de sección mixta discontinuo.')
            if result:
                c,d,w,W,prev=result[-1]
                same_finish=model is low and model is not g or finish_depth(g,prev)==finish_depth(g,face)
                if abs(a-d)<=EPS and abs(z-W)<=EPS*8 and same_finish and abs((W-w)*(b-a)-(Z-z)*(d-c))<=EPS*8*max(b-a,d-c):
                    result[-1]=(c,b,w,Z,prev);continue
            result.append((a,b,z,Z,face))
        return tuple(result)
    top=profile(g,base);bottom=profile(low,base-roof.inclined_slab_m)
    lines=[];solids=[];finish_lines=[];finish_solids=[];profile_top=[];soffit_lines=[]
    for a,b,z,Z,face in top:
        h=finish_depth(g,face);A,B=(a,z),(b,Z);C,D=(a,z+h),(b,Z+h)
        profile_top.append((A,B));finish_lines.append((C,D));finish_solids.append((A,B,D,C))
    for i,(a,b,z,Z,face) in enumerate(top):
        h=finish_depth(g,face)
        if i==0 or abs(top[i-1][1]-a)>EPS:finish_lines.append(((a,z),(a,z+h)))
        elif abs(finish_depth(g,top[i-1][4])-h)>EPS:finish_lines.append(((a,z+finish_depth(g,top[i-1][4])),(a,z+h)))
        if i==len(top)-1 or abs(top[i+1][0]-b)>EPS:finish_lines.append(((b,Z),(b,Z+h)))
    for a,b,z,Z,_ in bottom:soffit_lines.append(((a,z),(b,Z)))
    stations=sorted({p for r in (*top,*bottom) for p in r[:2]})
    def span(rows,a,b):
        mid=(a+b)/2
        for l,r,z,Z,_ in rows:
            if l-EPS<=mid<=r+EPS:return tuple(z+(Z-z)*(p-l)/(r-l) for p in (a,b))
    for a,b in zip(stations,stations[1:]):
        if b-a<=EPS:continue
        upper,lower=span(top,a,b),span(bottom,a,b)
        if upper is None or lower is None:continue
        if min(u-l for u,l in zip(upper,lower))<=EPS:raise ValueError('Espesor mixto incompatible.')
        solids.append(((a,lower[0]),(b,lower[1]),(b,upper[1]),(a,upper[0])))
    for i,(a,b,B,A) in enumerate(solids):
        if i==0 or abs(solids[i-1][1][0]-a[0])>EPS:lines.append((a,A))
        if i==len(solids)-1 or abs(solids[i+1][0][0]-b[0])>EPS:lines.append((b,B))
    if roof.inclined_edge_profiles:
        from .mixed_roof_edges import cut_body
        solids,lines=cut_body(g,roof.inclined_edge_profiles,cut,factor,base,holes,wall_edges)
        from .flush_junctions import trim
        lines=tuple(ab for line in lines for ab in trim(line,profile_top))
        soffit_lines=()
    from .roof_hole_edges import model as hole_model,cut_body as cut_hole_body
    remats=hole_model(g,roof.openings,factor,roof.inclined_slab_m)
    if remats:
        solids,lines=cut_hole_body(remats,solids,cut,base,profile_top)
        soffit_lines=()
    return tuple(solids),tuple(lines),tuple(soffit_lines),tuple(profile_top),tuple(finish_solids),tuple(finish_lines)
