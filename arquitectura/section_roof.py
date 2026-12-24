# SPDX-License-Identifier: GPL-3.0-or-later
"""Roof contours and protruding shunts in a vertical architectural section."""
from .axis_walls import _corner_miter_polygons
from .intelligent_stairs import outline
from .isometric import _Drawing, _lerp, _roof
from .roof_detail import COPING_DRIP, COPING_HIGH, COPING_LOW, COPING_OVERHANG, SECTION_ROOF_DEPTH
from .roof_shunt_geometry import exposed_span, project_shunts
from .roofs import _point_segment_distance
from .section_visibility import clip_segment_x
from .planar_geometry import EPS, edges, intersect, intervals, merge, subtract
from .slab_elevations import merge_horizontal_at
from .special_walls import is_shunt, shunt_levels


TERRACE_FINISH = .25


def cut_coping(cut,a,b,factor,top,exterior,terrace):
    """Coping profile with a drip at each exposed face and fall to the terrace."""
    ends=[]
    for station,direction in ((a,-1),(b,1)):
        point=cut.point(station,factor)
        outside=min(_point_segment_distance(point,p,q) for p,q in edges(exterior))*factor
        inside=min(_point_segment_distance(point,p,q) for p,q in edges(terrace))*factor
        height=top+COPING_LOW+(COPING_HIGH-COPING_LOW)*inside/(outside+inside)
        ends.append((station+direction*COPING_OVERHANG if min(outside,inside)<=EPS else station,height))
    (left,left_z),(right,right_z)=ends
    # Extend the slope from the masonry faces to the overhanging ends.
    slope=(right_z-left_z)/(b-a)
    left_z+=slope*(left-a)
    right_z+=slope*(right-b)
    drip=top-COPING_DRIP
    profile=((a,drip),(left,drip),(left,left_z),(right,right_z),(right,drip),(b,drip))
    return list(zip(profile,profile[1:])), ((left,drip),(right,drip),(right,right_z),(left,left_z))


def cut_shunts(source,cut,factor,base,roof_profile,roof_shell):
    """Return shaft linework, protruding cut solids and roof penetrations."""
    pieces=[]
    penetrations=[]
    top_edges={}
    marks={}
    covered=merge((a[0],b[0]) for a,b in roof_shell)
    footprints=_corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',EPS))
    for wall,polygon in zip(source.walls,footprints):
        if not is_shunt(wall) or wall.height_m is None:
            continue
        top=base+wall.height_m
        for left,right in intervals(cut,polygon,factor):
            run=[(left,right)]
            visible=[(a,b,base,base) for a,b in subtract(run,covered)]
            for (x,z),(X,Z) in roof_shell:
                for a,b in intersect(run,[(x,X)]):
                    slope=(Z-z)/(X-x)
                    span=exposed_span(a,b,z+(a-x)*slope,z+(b-x)*slope,top)
                    if span:
                        visible.append(span)
            for a,b,z,Z in visible:
                pieces.append((a,b,z,Z,top))
                top_edges.setdefault(top,[]).append((a,b))
                for height in shunt_levels(wall,base,top):
                    span=exposed_span(a,b,z,Z,height)
                    if span:
                        marks.setdefault(height,[]).append(span[:2])
            # When the shaft reaches the upper surface, cut both edges of
            # the roofing there. Keep the under-roof space free of shaft lines.
            for a,b in intersect(run,covered):
                penetrations.extend(intersect([(a,b)],[(u,v) for u,v,_,_ in visible]))
    # Only vertical ends and the shaft head form the cut outline. The roof
    # stops at the masonry, so there is no diagonal through the shunt.
    if roof_profile:
        lines=[(a,b) for a,b in outline(pieces) if abs(a[0]-b[0])<=EPS]
        lines.extend(((a,level),(b,level)) for level,runs in top_edges.items() for a,b in merge(runs))
    else:
        lines=outline(pieces)
    lines.extend(((a,level),(b,level)) for level,runs in marks.items() for a,b in merge(runs))
    solids=[((a,z),(b,Z),(b,t),(a,t)) for a,b,z,Z,t in pieces]
    return lines,solids,merge(penetrations)


class _BehindCut(_Drawing):
    """Submit spatial geometry to the visibility solver only behind the cut."""

    def __init__(self,cut):
        self.cut=cut
        super().__init__(self._projection)

    def _projection(self,point):
        x,y=self.cut.xy(point[:2])
        return x,-y*self.cut.side,point[2]

    def line(self,a,b,*,joint=False):
        da,db=self.project(a)[1],self.project(b)[1]
        if min(da,db)>=-EPS:
            return
        if da>0.:
            a=_lerp(a,b,da/(da-db))
        elif db>0.:
            b=_lerp(a,b,da/(da-db))
        super().line(a,b,joint=joint)

    def _clip_ring(self,ring):
        points=[]
        for a,b in edges(ring):
            da,db=self.project(a)[1],self.project(b)[1]
            if da<=0.:
                points.append(a)
            if (da<0.<db) or (db<0.<da):
                points.append(_lerp(a,b,da/(da-db)))
        return tuple(points)

    def surface(self,ring,holes=(),*,outline=False,structural=False,flush=False,masonry=None):
        if outline:
            self.shell(ring,joint=structural)
            for hole in holes:
                self.shell(hole)
        rim=self._clip_ring(ring)
        if len(rim)>=3:
            voids=tuple(h for ring in holes if len(h:=self._clip_ring(ring))>=3)
            super().surface(rim,voids,structural=structural,flush=flush,masonry=masonry)


def projection(source,cut,factor,base,holes=(),*,limits=None,coping=None,wall_edges=(),extra_masks=(),flat_deck=False):
    """Return depth-tested roof and shaft linework in section coordinates."""
    drawing=_BehindCut(cut)
    roof=source.roof
    if roof.inclined_slab_m:
        _roof(drawing,roof,factor,base,0.,True,holes,wall_edges=wall_edges)
    elif roof.peto is None and (flat_deck or (roof.openings is not None and roof.geometry.holes)):
        from .level_roofs import draw_level_roof
        draw_level_roof(drawing,roof,factor,base,0.,True,wall_edges=wall_edges)
    elif roof.peto is None:
        _roof(drawing,roof,factor,base+SECTION_ROOF_DEPTH,0.,True,holes)
        # The top of the projected roof sits on a fascia at its low perimeter.
        for a,b in edges(roof.geometry.eaves):
            def point(p,z):
                return p[0]*factor,p[1]*factor,z
            drawing.surface((point(a,base),point(b,base),
                             point(b,base+SECTION_ROOF_DEPTH),point(a,base+SECTION_ROOF_DEPTH)))
            drawing.line(point(a,base),point(b,base))
            # Tile trim end cap at each eave corner: without it the
            # projected fascia was open at the corner (the cut profile
            # already closes with its perpendicular cap).
            drawing.line(point(a,base),point(a,base+SECTION_ROOF_DEPTH))
    else:
        _roof(drawing,roof,factor,base,0.,True,holes)
        if flat_deck and roof.peto*factor<=EPS:
            for ring in (roof.geometry.points,*roof.geometry.holes):
                for a,b in edges(ring):
                    drawing.line((a[0]*factor,a[1]*factor,base),(b[0]*factor,b[1]*factor,base))
    edges_in_roof=drawing.lines
    drawing.lines={}
    if coping is not None and roof.peto is not None and roof.peto*factor>EPS:
        head=base+roof.peto*factor
        for index,(outer,inner) in enumerate(roof.geometry.parapets):
            exterior,terrace=(outer,inner) if index==0 else (inner,outer)
            for ring,height in ((exterior,COPING_HIGH),(terrace,COPING_LOW)):
                low,high=head-COPING_DRIP,head+height
                for a,b in edges(ring):
                    p,q=tuple(v*factor for v in a),tuple(v*factor for v in b)
                    drawing.surface(((*p,low),(*q,low),(*q,high),(*p,high)))
                    drawing.line((*p,low),(*q,low))
                    drawing.line((*p,high),(*q,high))
    coping_edges=drawing.lines
    drawing.lines={}
    project_shunts(drawing,source,factor,base,holes,roof_depth=SECTION_ROOF_DEPTH)
    drawing.masks.extend(extra_masks)
    bounds=limits or (0.,cut.length)

    def visible():
        return [part for line in drawing.visible() for part in clip_segment_x(line,*bounds)]

    shunts=visible()
    levels={a[1] for a,b in shunts if abs(a[1]-b[1])<=EPS}
    for height in sorted(levels):
        shunts=merge_horizontal_at(shunts,height,EPS)
    if coping is not None:
        drawing.lines=coping_edges
        coping.extend(visible())
    drawing.lines=edges_in_roof
    return visible(),shunts
