# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent roofs on ordinary storeys, in a shared metric level datum.

The legacy terminal roof path stays unchanged. Additional roofs are not storeys;
no additional rise is inserted into the sequence of floor levels.
"""
import math
from dataclasses import dataclass
from .building_defaults import DEFAULT_SLAB_M
from .axis_walls import _corner_miter_polygons
from .annotations import unit_factor
from .roof_detail import TILE_DEPTH
from .roofs import _edges


@dataclass(frozen=True)
class Placement:
    base: float
    depth: float
    separate_slab: bool
    support: object
    current_ceiling: bool=False


def placement(sources,i,roof,base,depth):
    """One metric datum for every view. Keep the final roof and old DXFs unchanged.

    Ceiling placement references the nominal full-height walls, not the
    current floor slab. Offsets do not change the level sequence.
    """
    from .independent_views import is_placed,lower_for_roof
    source=sources[i]; placed=is_placed(source)
    previous=lower_for_roof(sources,i,roof,base,depth) if placed else (sources[i-1] if i else None)
    if source.roof is not None:
        return Placement(base,depth,bool(source.slabs),previous)
    mode,offset=roof.level_mode,roof.level_offset_m
    if mode=="ceiling":
        following=sources[i+1] if not placed and i+1<len(sources) else None
        roof_depth=roof.inclined_slab_m or (following.slab_depth_m if following else source.slab_m or DEFAULT_SLAB_M)
        return Placement(base+source.height_m+roof_depth+offset,roof_depth,False,source,True)
    if offset:
        roof_depth=roof.inclined_slab_m or depth or source.slab_m or DEFAULT_SLAB_M
        return Placement(base+offset,roof_depth,False,previous)
    return Placement(base,depth,bool(source.slabs),previous)


def joins_ceiling(roof):
    """Only a sloping structural slab seated on the current wall heads."""
    return roof.level_mode=="ceiling" and roof.level_offset_m==0. and roof.inclined_slab_m>0.


def draw_additional(drawing,sources,i,roof,factor,base,depth,*,elevation_finish=False):
    from .roof_rims import wall_faces
    source=sources[i]; pos=placement(sources,i,roof,base,depth)
    walls=wall_faces(pos.support,pos.support.factor/source.factor) if pos.support is not None else ()
    draw_level_roof(drawing,roof,factor,pos.base,pos.depth,pos.separate_slab,wall_edges=walls,elevation_finish=elevation_finish)
    if pos.current_ceiling and joins_ceiling(roof):
        from .roof_support import RoofSoffit,add_extensions
        add_extensions(drawing,source,factor,RoofSoffit(roof,factor),base+source.height_m)
    return pos


def draw_level_roof(drawing,roof,factor,base,depth,separate_slab,*,wall_edges=(),elevation_finish=False,finish_edges=None,extra_holes=()):
    """Use native roof planes and metric thickness at the floor's upper datum."""
    from .isometric import _roof, _prism
    g=roof.geometry
    holes=tuple(dict.fromkeys((*g.holes,*extra_holes)))
    if roof.inclined_slab_m:
        _roof(drawing,roof,factor,base,0.,True,holes,wall_edges=wall_edges)
        return
    def scaled(ring): return tuple((p[0]*factor,p[1]*factor) for p in ring)
    if not separate_slab and depth>0.:
        from .roof_slab_edges import draw_support
        draw_support(drawing,roof,factor,base,depth,holes)
    if roof.peto is not None:
        # Even a terrace without a parapet has a footprint at this level.
        drawing.surface(tuple((*p,base) for p in scaled(g.points)),
                        tuple(tuple((*p,base) for p in scaled(h)) for h in holes),outline=True)
        _roof(drawing,roof,factor,base,0.,True,holes)
        return
    # The upper roof planes include the same 10 cm tile build-up as sections.
    # Retain the lower roof edges and true gable faces; the visibility solver
    # removes the parts behind the upper surface.
    _roof(drawing,roof,factor,base,0.,True,holes,lower_inner=not elevation_finish)
    from .roof_openings import cuts,roof_net_segments
    lower_lines=drawing.lines
    if finish_edges is not None:drawing.lines=finish_edges
    for face in g.faces:
        def upper(p):
            h=g.face_height(face,p)
            return p[0]*factor,p[1]*factor,base+TILE_DEPTH+h*factor
        drawing.surface(tuple(map(upper,face.points)),tuple(tuple(map(upper,h)) for h in holes))
    for a,b in roof_net_segments(g):
        drawing.line((a[0]*factor,a[1]*factor,base+TILE_DEPTH+g.height_at(a)*factor),
                     (b[0]*factor,b[1]*factor,base+TILE_DEPTH+g.height_at(b)*factor))
    from .isometric import _lerp
    faces=tuple(face.points for face in g.faces)
    for ring in (g.eaves,*holes):
        for a,b in _edges(ring):
            stations=cuts(a,b,faces,g.epsilon*8)
            for l,r in zip(stations,stations[1:]):
                p,q=_lerp(a,b,l),_lerp(a,b,r)
                x,y=p[0]*factor,p[1]*factor
                X,Y=q[0]*factor,q[1]*factor
                z,Z=base+g.height_at(p)*factor,base+g.height_at(q)*factor
                drawing.surface(((x,y,z),(X,Y,Z),(X,Y,Z+TILE_DEPTH),(x,y,z+TILE_DEPTH)))
                if finish_edges is None:drawing.line((x,y,z),(X,Y,Z))
                drawing.line((x,y,z+TILE_DEPTH),(X,Y,Z+TILE_DEPTH))
            x,y=a[0]*factor,a[1]*factor; z=base+g.height_at(a)*factor
            drawing.line((x,y,z),(x,y,z+TILE_DEPTH))
    if finish_edges is not None:drawing.lines=lower_lines


def additional_masks(drawing,sources,uf,depths,datum=0.,*,include_petos=False):
    """Only additional roofs, in the same metric datum as native views."""
    for i,(source,depth) in enumerate(zip(sources,depths)):
        from .independent_views import base_for
        base=base_for(source,datum,depth)
        for roof in source.roofs:
            draw_additional(drawing,sources,i,roof,source.factor*uf,base,depth)
        if include_petos:
            from .railing_peto import draw
            for rail in source.railings:
                if rail.kind=="peto":draw(drawing,rail,source.factor*uf,base)
        datum=base+source.height_m
    drawing.lines.clear()
    return tuple(drawing.masks)


def local_masks(masks,x0,y0,z0,scale):
    """Convert metric projection masks into a roof's local x/depth/z units."""
    def point(p): return ((p[0]-x0)/scale,(p[1]-z0)/scale)
    out=[]
    for ring,origin,dep,gradient,bb,holes,nearest,structural in masks:
        outer=tuple(map(point,ring)); xs,ys=zip(*outer)
        out.append((outer,point(origin),(dep-y0)/scale,gradient,
                    (min(xs),max(xs),min(ys),max(ys)),
                    tuple(tuple(map(point,h)) for h in holes),(nearest-y0)/scale,structural))
    return tuple(out)


def opaque_levels(drawing,sources,uf,depths,datum=0.,*,holes_by_level=None,view_details=False,
                  detail_document=None,placement_sources=None,flush_slabs=False):
    """Collect depth masks of the building for additional roof projections.

    Walls, slabs and pillars are opaque as in the standard exterior envelope.
    Existing floor linework and detailed symbols are left in the native renderer.
    """
    from .isometric import _prism, _roof, _wall
    from .slab_grades import draw as draw_slab
    from .wall_slab_support import for_source
    from .roof_rims import wall_faces
    detail_library=None
    placement_sources=sources if placement_sources is None else placement_sources
    for i,(source,depth) in enumerate(zip(sources,depths)):
        from .independent_views import base_for,is_placed,lower_for_roof,upper_roof_for
        f=source.factor*uf; base=base_for(source,datum,depth); top=base+source.height_m
        def scaled(ring): return tuple((p[0]*f,p[1]*f) for p in ring)
        holes=() if holes_by_level is None else holes_by_level[i]
        if source.roof is None:
            support=for_source(source,f,base,holes if holes_by_level is not None else None)
            for wall,poly in zip(source.walls,_corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',1e-7))):
                high=top if wall.height_m is None else base+wall.height_m
                continuous = wall.height_m is None or wall.next_slab or wall.wall_id in getattr(source,'adjusted_walls',())
                low=(base-depth if is_placed(source) else datum) if not source.slabs and continuous else base
                if high>low:
                    if view_details:
                        # Reuse actual apertures/reveals, so projected hatching
                        # and contact lines cannot be hidden by fictitious walls.
                        from .isometric import _wall
                        from .facade_elevations import _wall_openings
                        from .elevations import _opening_levels
                        from .elevation_carpentry import Library
                        if detail_library is None:detail_library=Library()
                        openings=[(station,info,lo*uf,hi*uf) for station,info in _wall_openings(source.scene,wall.wall_id)
                                  for lo,hi in [_opening_levels(detail_document,info)]]
                        _wall(drawing,wall,poly,openings,f,low,base,high,detail_library,support=support)
                    elif support:_wall(drawing,wall,poly,(),f,low,base,high,None,support=support)
                    else:_prism(drawing,scaled(poly),low,high)
            for pillar in source.pillars:
                ring=pillar.points
                if pillar.circular:
                    ring=tuple((pillar.center[0]+pillar.radius*math.cos(j*math.tau/48),
                                pillar.center[1]+pillar.radius*math.sin(j*math.tau/48)) for j in range(48))
                from .level_connections import pillar_top
                _prism(drawing,scaled(ring),base,pillar_top(source,pillar,base,top),smooth=pillar.circular)
            if view_details:
                following=upper_roof_for(sources,i)
                if following is not None and following.roof is not None and following.roof.inclined_slab_m:
                    from .roof_support import RoofSoffit,add_extensions
                    add_extensions(drawing,source,f,RoofSoffit(following.roof,following.factor*uf),top)
        for ring,lo,hi in getattr(source,'closures',()):_prism(drawing,scaled(ring),lo,hi)
        for slab in source.slabs:
            draw_slab(drawing,slab,f,base,holes,flush=flush_slabs)
        support=(lower_for_roof(sources,i,source.roof,base,depth) if source.roof is not None else None) if is_placed(source) else (sources[i-1] if i else None)
        walls=wall_faces(support,support.factor/source.factor) if support is not None else ()
        if source.roof is not None:
            # Include the 10 cm outer tile skin for selected roofs in the
            # depth masks, consistently with the elevation/section profiles.
            if (view_details or (source.roof.roof_type==5 and not source.walls and not source.slabs)) and source.roof.peto is None and not source.roof.inclined_slab_m:
                draw_level_roof(drawing,source.roof,f,base,depth,bool(source.slabs),wall_edges=walls,extra_holes=holes if is_placed(source) else ())
            else:
                _roof(drawing,source.roof,f,base,depth,bool(source.slabs),holes if is_placed(source) else source.roof.geometry.holes,wall_edges=walls)
        for roof in source.roofs:
            draw_additional(drawing,placement_sources,i,roof,f,base,depth)
        from .railing_peto import draw
        for rail in source.railings:
            if rail.kind=='peto':draw(drawing,rail,f,base)
        if view_details:
            from .roof_shunt_geometry import project_shunts
            if source.roof is not None and source.walls:
                project_shunts(drawing,source,f,base,holes,roof_depth=TILE_DEPTH if source.roof.peto is None else 0.)
        datum=top
    drawing.lines.clear()
    return drawing.masks


def elevation_roofs(document,sources,u,d):
    """Depth-test additional roof edges at their own storey, in output units."""
    from .isometric import _Drawing
    uf=unit_factor(document)
    def project(p): return (p[0]*u[0]+p[1]*u[1],p[0]*d[0]+p[1]*d[1],p[2])
    drawing=_Drawing(project)
    depths=[s.slab_depth_m if i or s.slabs else 0. for i,s in enumerate(sources)]
    opaque_levels(drawing,sources,uf,depths)
    datum=0.
    # Reuse the masks once per orientation. Adding roof strokes does not need
    # a second set of identical depth masks.
    masks=drawing.masks
    for i,(source,depth) in enumerate(zip(sources,depths)):
        from .independent_views import base_for
        base=base_for(source,datum,depth)
        for roof in source.roofs:
            drawing.masks=[]
            draw_additional(drawing,sources,i,roof,source.factor*uf,base,depth,elevation_finish=True)
        datum=base+source.height_m
    drawing.masks=masks
    return tuple(((a[0]/uf,a[1]/uf),(b[0]/uf,b[1]/uf)) for a,b in drawing.visible())
