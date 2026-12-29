# SPDX-License-Identifier: GPL-3.0-or-later
"""Reciprocal depth masking of native facade linework by roofs and petos.

Native facade symbols are preserved if untouched. The facade renderer has
already chosen the visible face per storey, but discarded its depth. Recover
support from the actual projected floor envelope, not from a global 2D mask.
All geometric predicates in this module use metric projected coordinates.
"""
from dataclasses import replace
import hashlib
import math
from .isometric import _Drawing, _prism, _wall, _bounds, _overlap, _lerp
from .planar_geometry import merge, subtract, intersect
from .intelligent_stairs import positive_range
from .roof_openings import cuts
from .axis_walls import _corner_miter_polygons
from .slab_grades import draw as draw_slab
from .level_roofs import draw_additional,draw_level_roof
from .railing_peto import draw as draw_peto
from .railings import RailSymbol

EPS=1e-7


def _projector(u,d):
    return lambda p:(p[0]*u[0]+p[1]*u[1],p[0]*d[0]+p[1]*d[1],p[2])


def masks_by_level(sources,uf,u,d,*,roof_supports=None,peto_masks=None,rail_support=True):
    """Depth planes of building supports and the opaque roof/peto parts."""
    project=_projector(u,d);supports=[];rail_supports=[];occluders=[];datum=0.
    for i,source in enumerate(sources):
        f=source.factor*uf;depth=source.slab_depth_m
        base=datum+depth;top=base+source.height_m
        scale=lambda ring:tuple((x*f,y*f) for x,y in ring)
        building=_Drawing(project);rails=_Drawing(project);roof=_Drawing(project)
        if source.roof is None:
            from .wall_slab_support import for_source
            support=for_source(source,f,base)
            for wall,ring in zip(source.walls,_corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',EPS))):
                low=datum if not source.slabs and (wall.height_m is None or wall.next_slab) else base
                high=top if wall.height_m is None else base+wall.height_m
                if high>low:
                    if support:_wall(building,wall,ring,(),f,low,base,high,None,support=support)
                    else:_prism(building,scale(ring),low,high)
            for p in source.pillars:
                ring=p.points if not p.circular else tuple((p.center[0]+p.radius*math.cos(j*math.tau/64),p.center[1]+p.radius*math.sin(j*math.tau/64)) for j in range(64))
                _prism(building,scale(ring),base,top)
        for slab in source.slabs:
            draw_slab(building,slab,f,base)
        if source.roof is not None:
            from .roof_rims import wall_faces
            walls=wall_faces(sources[i-1],sources[i-1].factor/source.factor) if i else ()
            draw_level_roof(roof,source.roof,f,base,depth,bool(source.slabs),wall_edges=walls)
        if roof_supports is not None:roof_supports.append(tuple(roof.masks))
        for r in source.roofs:draw_additional(roof,sources,i,r,f,base,depth)
        occluders.extend(roof.masks)
        from .section_visibility import railing_components
        for rail in source.railings:
            if rail.kind=='peto':
                solid=_Drawing(project);draw_peto(solid,rail,f,base)
                occluders.extend(solid.masks);rails.masks.extend(solid.masks)
                if peto_masks is not None:peto_masks.extend(solid.masks)
        if rail_support:
            for _,poly,lo,hi,kind,_tops in railing_components(source.railings,f):
                _prism(rails,poly,base+lo,base+hi,structural=False)
        supports.append(tuple(building.masks));rail_supports.append(tuple(rails.masks))
        datum=top
    return tuple(supports),tuple(rail_supports),tuple(occluders)


def _hits(a,b,masks,*,support=False):
    bounds=_bounds((a,b));out=[]
    for ring,origin,depth,grad,bb,holes,_,_ in masks:
        if not _overlap((bounds[0]-EPS,bounds[1]+EPS,bounds[2]-EPS,bounds[3]+EPS),bb):continue
        stations=cuts(a,b,(ring,*holes),EPS)
        v=depth+sum((x-o)*k for x,o,k in zip(a,origin,grad))
        slope=sum((y-x)*k for x,y,k in zip(a,b,grad))
        for l,r in zip(stations,stations[1:]):
            if r-l>EPS and _Drawing._inside(_lerp(a,b,(l+r)/2),ring,holes):out.append((l,r,v,slope))
    return out


def clip_line(line,supports,masks,uf):
    a,b=tuple(tuple(v*uf for v in p) for p in line)
    if math.dist(a,b)<=EPS:return [line]
    occluders=_hits(a,b,masks)
    if not occluders:return [line]
    faces=_hits(a,b,supports)
    if not faces:return [line] # never guess a depth for unsupported CAD strokes
    covered=[];visible=[]
    for l,r,depth,slope in faces:
        hidden=[]
        for L,R,D,S in occluders:
            hidden.extend(positive_range(max(l,L),min(r,R),D-depth-EPS*4,S-slope))
        covered.extend(hidden)
        visible.extend(subtract([(l,r)],hidden))
    hidden=subtract(merge(covered),visible)
    if not hidden:return [line]
    return [(_lerp(*line,l),_lerp(*line,r)) for l,r in subtract([(0.,1.)],hidden)]


def clip_at_depth(line,depth_at,masks,uf,datum_m=0.):
    """Clip a stroke at its own affine depth, before merging projections.

    ``depth_at`` takes the horizontal coordinate in output drawing units;
    ``datum_m`` adds the level/railing base to the local vertical coordinate.
    Unlike clip_line, no unrelated support may make a hidden stroke visible.
    """
    if not masks:return [line]
    a,b=tuple((p[0]*uf,p[1]*uf+datum_m) for p in line)
    if math.dist(a,b)<=EPS:return [line]
    z,Z=(depth_at(p[0])*uf for p in line)
    hidden=[]
    for l,r,D,S in _hits(a,b,masks):
        hidden.extend(positive_range(l,r,D-z-EPS*4,S-(Z-z)))
    if not hidden:return [line]
    return [(_lerp(*line,l),_lerp(*line,r)) for l,r in subtract([(0.,1.)],hidden)]


def visible_pane(pane,depth_at,masks,uf,datum_m):
    """Keep exact full-width visible strips of a rectangular glass hatch.

    A nonrectangular remainder uses only clipped original outline strokes;
    do not retain an opaque rectangle across the hidden region. Critical
    heights include projected boundaries and crossings of the depth planes.
    """
    l,b,r,t=pane
    if not masks:return (pane,),()
    x,X=l*uf,r*uf;z,Z=b*uf+datum_m,t*uf+datum_m
    box=(x,X,z,Z);zs={z,Z};active=[]
    from .roofs import _edges
    for mask in masks:
        ring,origin,dep,grad,bb,holes,nearest,_=mask
        if not _overlap(box,bb) or nearest<=min(depth_at(l),depth_at(r))*uf+4*EPS:continue
        active.append(mask)
        def delta(p):
            return dep+sum((v-o)*k for v,o,k in zip(p,origin,grad))-depth_at(p[0]/uf)*uf-4*EPS
        def add(h):
            if z<h<Z:zs.add(h)
        for boundary in (ring,*holes):
            for a,c in _edges(boundary):
                add(a[1]);da,dc=delta(a),delta(c)
                if da*dc<0.:add(a[1]+(c[1]-a[1])*da/(da-dc))
                if abs(a[0]-c[0])>EPS:
                    for u in (x,X):
                        s=(u-a[0])/(c[0]-a[0])
                        if 0.<s<1.:add(a[1]+(c[1]-a[1])*s)
        for u in (x,X):
            da,dc=delta((u,z)),delta((u,Z))
            if da*dc<0.:add(z+(Z-z)*da/(da-dc))
    if not active:return (pane,),()
    levels=sorted(zs);runs=[];changed=False
    for low,high in zip(levels,levels[1:]):
        if high-low<=EPS:continue
        y=((low+high)/2-datum_m)/uf
        line=((l,y),(r,y))
        if clip_at_depth(line,depth_at,active,uf,datum_m)==[line]:
            runs.append((low,high))
        else:changed=True
    if not changed:return (pane,),()
    corners=((l,b),(r,b),(r,t),(l,t))
    strokes=tuple(part for line in zip(corners,corners[1:]+corners[:1])
                  for part in clip_at_depth(line,depth_at,active,uf,datum_m))
    return tuple((l,(lo-datum_m)/uf,r,(hi-datum_m)/uf) for lo,hi in merge(runs)),strokes


def clip_block(block,supports,masks,uf,*,depth_at=None,datum_m=0.):
    sx,sy,_=block.scales
    def transform(p):return (block.x+p[0]*sx,block.y+p[1]*sy)
    def local(p):return ((p[0]-block.x)/sx,(p[1]-block.y)/sy)
    def clip(strokes):
        out=[];changed=False
        for a,b in strokes:
            line=(transform(a),transform(b))
            parts=(clip_line(line,supports,masks,uf) if depth_at is None else
                   clip_at_depth(line,depth_at,masks,uf,datum_m))
            if parts==[line]:out.append((a,b))
            else:changed=True;out.extend((local(p),local(q)) for p,q in parts)
        return tuple(out),changed
    symbol=block.symbol
    if isinstance(symbol,RailSymbol):
        strokes,c=clip(symbol.strokes);fine,C=clip(symbol.fine)
        # A partial solid hatch cannot be represented by the old rectangular
        # glass schema. Keep intact panes; for an affected pane, retain the
        # exact surviving outline instead of a hatch covering the roof.
        panes=[];panes_changed=False
        for l,b,r,t in symbol.glass:
            corners=((l,b),(r,b),(r,t),(l,t))
            outline=tuple(zip(corners,corners[1:]+corners[:1]))
            # Test pane edges plus interior witness lines at all relevant
            # mask vertex heights, to detect a roof wholly inside the pane.
            x0,x1=sorted((transform((l,b))[0]*uf,transform((r,t))[0]*uf))
            z0,z1=sorted((transform((l,b))[1]*uf+datum_m,transform((r,t))[1]*uf+datum_m))
            zs={b,t,(b+t)/2}
            for ring,_,_,_,bb,*_ in masks:
                if not _overlap((x0,x1,z0,z1),bb):continue
                for _,z in ring:
                    q=((z-datum_m)/uf-block.y)/sy
                    if b<q<t:zs.add(q)
            levels=sorted(zs);ys=levels+[(p+q)/2 for p,q in zip(levels,levels[1:])]
            _,changed=clip(outline+tuple(((l,y),(r,y)) for y in ys))
            if changed:
                panes_changed=True
                extra,_=clip(outline);strokes+=extra
            else:panes.append((l,b,r,t))
        if not(c or C or panes_changed):return block
        if not(strokes or fine or panes):return None
        data=(strokes,fine,tuple(panes));new=replace(symbol,strokes=strokes,fine=fine,glass=tuple(panes))
    else:
        strokes,changed=clip(tuple(symbol.segments()))
        if not changed:return block
        if not strokes:return None
        data=strokes;new=replace(symbol,shapes=tuple((ab,False) for ab in strokes))
    name=symbol.name+'_OC_'+hashlib.sha256(repr(data).encode('ascii')).hexdigest()[:16]
    return replace(block,symbol=replace(new,name=name))
