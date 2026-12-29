# SPDX-License-Identifier: GPL-3.0-or-later
"""Finite vertical architectural cuts in shared source coordinates (metres).
No 3D model, new dependency or write to an XREF is needed. The output is native
DXF linework; cut material and projected/detail linework have separate layers.
"""
from dataclasses import dataclass, replace
import math
from core.commands import Command
from ezdxf.entities import Line, Text, Hatch
from ezdxf.enums import TextEntityAlignment
from .actions import _check_modelspace, LAYERS as ARCH_LAYERS, LAYER_LINEWEIGHTS
from .annotations import text_height, unit_factor
from .layercolors import LAYER_COLORS
from .railings import LAYER as RAILING_LAYER
from .handrails import LAYER as HANDRAIL_LAYER
from .ceilings import LAYER as CEILING_LAYER
from .axis_walls import _corner_miter_polygons
from .facade_elevations import _wall_openings
from .elevations import _opening_levels
from .roofs import _contains, _point_segment_distance
from .special_walls import SHUNT_LAYER, is_shunt, shunt_levels
from .roof_detail import (
    LAYER as ROOF_DETAIL, COLOR as ROOF_COLOR, LINEWEIGHT as ROOF_WEIGHT,
    HATCH_LAYER as ROOF_HATCH, divider_stations, palomero_stations, section_detail, inclined_section_shell,
)

from .planar_geometry import EPS, dot, sub, scale, edges, Cut, merge, subtract, intersect, intervals, rectangle_union
from .section_legacy import MASS, MASS_COLOR, TRACE, upgrade_section_mass_color

CUT='ARQ-SECCIONES'
DETAIL='ARQ-SECCIONES-DETALLES'
BACK='ARQ-SECCIONES-FONDO'
TERRAIN='ARQ-SECCIONES-TERRENO'
TERRAIN_LINETYPE='ARQ-TERRENO-DISCONTINUO'
TERRAIN_DASH_M=.15
TERRAIN_GAP_M=.10
NOTE_APPID='INGECAD_ARCH_SECTION_STAIR_NOTE'
LABEL_LAYER, LABEL_COLOR = ARCH_LAYERS['label']
LAYERS={CUT:(LAYER_COLORS[CUT],35),MASS:(MASS_COLOR,0),DETAIL:(153,18),BACK:(9,13),TRACE:(1,18),TERRAIN:(9,13),
        RAILING_LAYER:(153,18),HANDRAIL_LAYER:(153,18),CEILING_LAYER:(153,18),
        LABEL_LAYER:(LABEL_COLOR,LAYER_LINEWEIGHTS[LABEL_LAYER]),ROOF_DETAIL:(ROOF_COLOR,ROOF_WEIGHT),
        ROOF_HATCH:(9,9),SHUNT_LAYER:(LAYER_COLORS[SHUNT_LAYER],25)}















def _roof_cut(cut, outline, factor):
    """Complete the roof spans already touched by the finite section."""
    if not any(_contains(outline,cut.point(t,factor),EPS/factor,strict=True)
               for t in (0.,cut.length)):
        return cut,0.
    stations=[cut.xy(p,factor)[0] for p in outline]
    start,end=min(0.,min(stations)),max(cut.length,max(stations))
    expanded=Cut(cut.point(start,1.),cut.point(end,1.),cut.side)
    left,right=0.,cut.length
    for a,b in intervals(expanded,outline,factor):
        a,b=a+start,b+start
        if a+EPS<0.<b-EPS:
            left=a
        if a+EPS<cut.length<b-EPS:
            right=b
    if left==0. and right==cut.length:
        return cut,0.
    return Cut(cut.point(left,1.),cut.point(right,1.),cut.side),left


def clip_band(cut,wall,station,width,f):
    u=scale(sub(wall.end,wall.start),1/math.dist(wall.start,wall.end))
    length=math.dist(wall.start,wall.end)*f
    a=dot(sub(cut.a,scale(wall.start,f)),u); k=dot(cut.u,u)
    low,hi=station*length-width*f/2,station*length+width*f/2
    if abs(k)<1e-10:return [(0,cut.length)] if low+EPS<a<hi-EPS else []
    x,X=sorted(((low-a)/k,(hi-a)/k));return [(max(0.,x),min(cut.length,X))] if min(cut.length,X)-max(0.,x)>EPS else []




def opening_geometry(document,source,cut,f,base,top,rects,detail,clipped_detail,carpentry_cuts,shunt_cut,shunt_rects,
                     section_library=None,*,support=None,supported_pieces=None):
    from .section_carpentry import garage_section, hinged_door_section, window_section
    from .carpentry_models import apertures, side_window, VANO_STYLE
    from .doorstyles import GARAGE_STYLES

    footprints=_corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',1e-7))
    for wall,poly in zip(source.walls,footprints):
        runs=intervals(cut,poly,f)
        if not runs:continue
        wall_top=top if wall.height_m is None else base+wall.height_m
        gaps=[]
        for station,info in _wall_openings(source.scene,wall.wall_id):
            datum=support.opening_base(wall,station,info['width'],f) if support else base
            low,hi=_opening_levels(document,info);low=datum+low*unit_factor(document);hi=min(wall_top,datum+hi*unit_factor(document))
            if hi-low<=EPS:continue
            adjacent=side_window(info)
            if adjacent:
                length=math.dist(wall.start,wall.end)
                center=length*station
                half=info['width']/2.
                zones=apertures(info,(center-half)*f,(center+half)*f,low,hi,1.)
                for i,(left,right,z,Z) in enumerate(zones):
                    if right-left<=EPS or Z-z<=EPS:continue
                    position=(left+right)/(2.*length*f)
                    band=clip_band(cut,wall,position,(right-left)/f,f)
                    for a,b in intersect(runs,band):
                        gaps.append((a,b,z,Z))
                        carpentry_cuts.setdefault((wall.wall_id,station),[]).append((a,b,z,Z))
                        if i:
                            profile=window_section(cut,wall,dict(info,window_style=adjacent,frame_depth=None,
                                                                 side_window=True),f,z,Z,(a,b))
                        else:
                            profile=section_library.profile(cut,wall,info,f,z,Z,(a,b)) if section_library is not None else None
                            if profile is None:
                                profile=hinged_door_section(cut,wall,position,info,f,z,Z,(a,b))
                        if profile:
                            clipped_detail.extend(profile)
                continue
            band=clip_band(cut,wall,station,info['width'],f)
            openings=intersect(runs,band)
            gaps.extend((a,b,low,hi) for a,b in openings)
            if info.get("window_style") == VANO_STYLE:
                continue
            if openings and info['kind']=='window':
                carpentry_cuts[wall.wall_id,station]=[(a,b,low,hi) for a,b in openings]
            if openings and section_library is not None:
                profiles=[section_library.profile(cut,wall,info,f,low,hi,(a,b),extension_span=band[0])
                          for a,b in openings]
                if all(profile is not None for profile in profiles):
                    for (a,b),profile in zip(openings,profiles):
                        clipped_detail.extend(profile)
                        if info['kind']=='door':
                            carpentry_cuts.setdefault((wall.wall_id,station),[]).append((a,b,low,hi))
                    continue
            if openings and info.get('door_style') in GARAGE_STYLES:
                profile=garage_section(cut,wall,info['side'],f,low,hi,band[0])
                if profile is not None:
                    clipped_detail.extend(profile)
                    continue
            for a,b in openings:
                if info['kind']=='window':
                    glazing=window_section(cut,wall,info,f,low,hi,(a,b))
                    if glazing is not None:
                        clipped_detail.extend(glazing)
                        continue
                else:
                    profile=hinged_door_section(cut,wall,station,info,f,low,hi,(a,b))
                    if profile:
                        clipped_detail.extend(profile)
                        carpentry_cuts.setdefault((wall.wall_id,station),[]).append((a,b,low,hi))
                        continue
                # Sectioned opening: lintel and sill are actual masonry edges;
                # schematic frame/glass only, not a scaled elevation block.
                mid=(a+b)/2; frame=min(.04,(b-a)/3,(hi-low)/4)
                def profile(z,Z):
                    l,r=mid-frame,mid+frame
                    detail.extend([((l,z),(r,z)),((r,z),(r,Z)),((r,Z),(l,Z)),((l,Z),(l,z))])
                profile(hi-frame,hi)
                if info['kind']=='window':
                    profile(low,low+frame)
                    half=min(.006,frame/3)
                    for x in (mid-half,mid+half):detail.append(((x,low+frame),(x,hi-frame)))
                else:
                    # Provisional closed-leaf symbol; no sill on a door.
                    half=min(.0175,frame/2)
                    for x in (mid-half,mid+half):detail.append(((x,low),(x,hi-frame)))
        levels=sorted({base,wall_top,*[v for _,_,a,b in gaps for v in (max(base,a),min(wall_top,b))]})
        material=shunt_rects if is_shunt(wall) else rects
        for z in shunt_levels(wall,base,wall_top):
            shunt_cut.extend(((a,z),(b,z)) for a,b in subtract(runs,[(a,b) for a,b,c,d in gaps if c<=z<=d]))
        if support:
            from .wall_slab_support import section_pieces
            supported_pieces.extend(section_pieces(support,cut,runs,wall_top,gaps))
            continue
        for lo,hi in zip(levels,levels[1:]):
            z=(lo+hi)/2
            for a,b in subtract(runs,[(a,b) for a,b,c,d in gaps if c<z<d]):material.append((a,b,lo,hi))
    return footprints


def pillar_intervals(cut,p,f):
    if not p.circular:return intervals(cut,p.points,f)
    x,y=cut.xy(p.center,f);r=p.radius*f
    if abs(y)>=r-EPS:return []
    delta=math.sqrt(max(0.,r*r-y*y));return intersect([(0,cut.length)],[(x-delta,x+delta)])


def source_extra(document,source):
    from core import xrefs
    from .slab_openings import read_openings
    entity=document.doc.entitydb.get(source.key)
    child=xrefs.referenced_for_insert(document,entity) if entity is not None and xrefs.is_xref_insert(entity) else None
    if child is None:raise ValueError('No se encuentra la referencia de sección: '+source.name)
    return tuple(read_openings(child)),child


def _back_faces(document,source,cut,f,base,top,footprints,library=None,*,carpentry_cuts=None):
    from .elevation_carpentry import HINGED_SINGLE, door_face_details, door_mirrored
    from .carpentry_models import apertures, VANO_STYLE
    """Nearest uncut wall/pillar faces on viewing side, in cut coordinates."""
    from .automatic_elevations import Edge,_front_spans,wall_bands,wall_band_lines
    from .stair_railings import wall_faces
    from .section_visibility import clip_segment_x
    es=[];wallmap={w.wall_id:w for w in source.walls}
    def add(poly,key,pillar=False,circular=False):
        # Clip each original face to the viewing half-plane; crossed
        # material itself will be removed from the background in 2D.
        p=tuple(cut.xy(v,f) for v in poly)
        if max(y*cut.side for x,y in p)<=EPS:return
        for i,((a,c),(b,d)) in enumerate(edges(p)):
            if max(c*cut.side,d*cut.side)<=EPS:continue
            if c*cut.side<0.:a,c=a+(b-a)*(-c)/(d-c),0.
            elif d*cut.side<0.:b,d=a+(b-a)*(-c)/(d-c),0.
            if abs(a-b)<=EPS:continue
            if a>b:a,b,c,d=b,a,d,c
            lo,hi=max(0.,a),min(cut.length,b)
            if hi-lo<=EPS:continue
            dep=lambda x:-(c+(d-c)*(x-a)/(b-a))*cut.side
            es.append(Edge(lo,hi,dep(lo),dep(hi),key,not pillar and not circular and i in (0,2),pillar,circular))
    from .axis_walls import AxisWall
    for w,p in zip(source.walls,footprints):add(p,w.wall_id,circular=not isinstance(w,AxisWall))
    for p in source.pillars:
        poly=tuple((p.center[0]+p.radius*(cut.u[0]*math.cos(i*math.tau/64)+cut.n[0]*math.sin(i*math.tau/64)),p.center[1]+p.radius*(cut.u[1]*math.cos(i*math.tau/64)+cut.n[1]*math.sin(i*math.tau/64))) for i in range(64)) if p.circular else p.points
        add(poly,p.key,True,p.circular)
    tops={w.wall_id:base+w.height_m for w in source.walls if w.height_m is not None}
    tops.update((key,base+height) for key,height in getattr(source,'pillar_heights',()))
    if tops:
        bands=list(wall_bands(es,base,top,tops,EPS))
        out=wall_band_lines(bands,EPS)
    else:
        spans=_front_spans(es,EPS)
        bands=[(base,top,spans)]
        out=[]
        for a,b in merge((a,b) for a,b,e in spans):
            out.extend([((a,base),(b,base)),((a,top),(b,top)),((a,base),(a,top)),((b,base),(b,top))])
        for (a,b,e),(c,d,g) in zip(spans,spans[1:]):
            if abs(b-c)<=EPS and not(e.circular and g.circular and e.wall==g.wall) and (abs(e.depth(b)-g.depth(c))>EPS or abs(e.slope-g.slope)>1e-6):
                out.append(((b,base),(b,top)))
    opening_lines=[]
    openings=[]
    for band_low,band_high,spans in bands:
        for a,b,e in spans:
            if not e.face or e.wall not in wallmap:continue
            w=wallmap[e.wall]
            for station,info in _wall_openings(source.scene,w.wall_id):
                u=scale(sub(w.end,w.start),1/math.dist(w.start,w.end)); center=(w.start[0]+(w.end[0]-w.start[0])*station,w.start[1]+(w.end[1]-w.start[1])*station)
                # Project actual near face, accounting for oblique wall thickness.
                x,y=cut.xy(center,f);dx=dot(u,cut.u)*info['width']*f/2
                v=(-u[1],u[0]);off=1 if dot(v,cut.n)*cut.side<0 else -1
                x+=off*dot(v,cut.u)*w.thickness*f/2
                left,right=sorted((x-dx,x+dx));lo,hi=max(a,left),min(b,right)
                z,Z=_opening_levels(document,info);z=base+z*unit_factor(document);Z=min(tops.get(w.wall_id,top),base+Z*unit_factor(document))
                if hi-lo<=EPS or min(Z,band_high)-max(z,band_low)<=EPS:continue
                for l,r,low,high in apertures(info,left,right,z,Z,1.,reversed_axis=dx<0.,
                                               along=abs(dot(u,cut.u))):
                    if min(r,hi)-max(l,lo)>EPS and min(high,band_high)-max(low,band_low)>EPS:
                        openings.append((max(l,lo),min(r,hi),max(low,band_low),min(high,band_high)))
                if carpentry_cuts and (w.wall_id,station) in carpentry_cuts:
                    continue
                width=info['width']*f
                mirror=info.get('door_style') in HINGED_SINGLE and door_mirrored(info,dx<0.)
                from .custom_carpentry import place_info
                placement=place_info(library,info,0.,z,width,Z-z,1.,mirror=mirror,reversed_axis=dx<0.)
                if placement is not None:
                    # Fit the block at true opening width before projecting the
                    # oblique face; foreshortening also applies to the profiles.
                    k=(right-left)/width
                    strokes=[((left+a[0]*k,a[1]),(left+b[0]*k,b[1])) for a,b in placement.segments()]
                else:
                    # Interior doors and unassigned types retain a simple frame;
                    # never invent a detailed cut profile before a section symbol
                    # has been supplied. No jamb at an artificial visibility cut.
                    strokes=[((left,z),(right,z)),((left,Z),(right,Z)),((left,z),(left,Z)),((right,z),(right,Z))]
                    if info.get("window_style") != VANO_STYLE:
                        inset=min(.04,(right-left)/4,(Z-z)/4)
                        l,r=left+inset,right-inset;bottom=z+inset if info['kind']=='window' else z
                        strokes.extend([((l,bottom),(r,bottom)),((l,Z-inset),(r,Z-inset)),((l,bottom),(l,Z-inset)),((r,bottom),(r,Z-inset))])
                        style=info.get('window_style',info.get('door_style','')).lower()
                        for k in ((1/3,2/3) if 'triple' in style else ((.5,) if 'double' in style or 'sliding' in style else ())):
                            pos=left+(right-left)*k;strokes.append(((pos,bottom),(pos,Z-inset)))
                        strokes.extend(door_face_details(info,left,right,z,Z,dx<0.))
                if info.get('shutter') and info['kind']=='window':
                    # Roller shutter box above the window, seen from inside.
                    from .window_shutters import HEIGHT_M as SHUTTER_H
                    top_box=Z+SHUTTER_H*f
                    strokes.extend([((left,top_box),(right,top_box)),
                                    ((left,Z),(left,top_box)),((right,Z),(right,top_box))])
                for line in strokes:
                    for p,q in clip_segment_x(line,lo,hi):
                        swapped=((p[1],p[0]),(q[1],q[0]))
                        opening_lines.extend(((a[1],a[0]),(b[1],b[0]))
                                   for a,b in clip_segment_x(swapped,band_low,band_high))
    faces=[face for low,high,spans in bands for face in wall_faces(spans,low,high)]
    extended={w.wall_id for w in source.walls if w.next_slab}
    return out,_front_spans([e for e in es if e.wall not in tops or e.wall in extended],EPS),faces,bands,openings,opening_lines


def hide_line(line,rects):
    """Clip a projected horizontal/vertical line to the uncovered intervals."""
    a,b=line
    if abs(a[1]-b[1])<EPS:
        y=a[1];return [((x,y),(X,y)) for x,X in subtract([tuple(sorted((a[0],b[0])))],[(l,r) for l,r,z,Z in rects if z-EPS<=y<=Z+EPS])]
    if abs(a[0]-b[0])<EPS:
        x=a[0];return [((x,y),(x,Y)) for y,Y in subtract([tuple(sorted((a[1],b[1])))],[(z,Z) for l,r,z,Z in rects if l-EPS<=x<=r+EPS])]
    return [line]


def _shunt_marks(source,bands,base,top):
    marks={w.wall_id:shunt_levels(w,base,top if w.height_m is None else base+w.height_m)
           for w in source.walls}
    return [((a,z),(b,z)) for low,high,runs in bands for a,b,edge in runs
            for z in marks.get(edge.wall,()) if low<=z<high]


def _clip_window_background(line, windows):
    a,b=line
    if abs(a[0]-b[0])>EPS:
        return [line]
    x=a[0]
    return hide_line(line,[box for box in windows if box[0]+EPS<x<box[1]-EPS])


def rail_cut(source,cut,f,base):
    out=[]
    for rail in source.railings:
        for a,b in zip(rail.points,rail.points[1:]):
            a,b=scale(a,f),scale(b,f);d=sub(b,a);l=math.hypot(*d)
            if l<EPS:continue
            n=scale((-d[1],d[0]),rail.width_m/(2*l))
            poly=((a[0]+n[0],a[1]+n[1]),(b[0]+n[0],b[1]+n[1]),(b[0]-n[0],b[1]-n[1]),(a[0]-n[0],a[1]-n[1]))
            for x,X in intervals(cut,poly):
                low=base+rail.base_m; z=low+rail.height_m
                out.extend([((x,low),(x,z)),((X,low),(X,z)),((x,z),(X,z))])
    return out


@dataclass(frozen=True)
class StairNote:
    point: tuple
    lines: tuple
    width: float
    height: float
    text_height: float
    key: tuple=()

    def frame(self):
        x,y=self.point
        w,h=self.width/2,self.height/2
        return tuple(edges(((x-w,y-h),(x+w,y-h),(x+w,y+h),(x-w,y+h))))


def stair_note(stair,f,rise,cut,shown,height):
    from .intelligent_stairs import riser_count
    from .spiral_stairs import SpiralStair

    if isinstance(stair,SpiralStair):
        count = stair.settings.steps
        depths = {round(length*100,1) for length in stair.walking_treads_m(f)}
        rail_height = stair.settings.railing_height_m if stair.settings.railing_kind!='none' else 0.
        suffix = ('(Huella por el eje)',)
    else:
        count = riser_count(stair)
        depths = {round(math.dist(stair.point(a),stair.point(b))*f*100/n,1)
                  for a,b,n,_ in stair.flights if n}
        rise = stair.rise_m or rise
        rail_height=stair.railing_height_m if stair.railing_side!="none" or stair.handrail_side!="none" else 0.
        suffix = ()

    def cm(value):
        return f'{value:.1f}'.removesuffix('.0').replace('.',',')

    first = f'{count} peldaño' if count==1 else f'{count} peldaños'
    values = sorted(depths)
    # A nonuniformly scaled caracol can have a range of walking lengths.
    tread = f'{cm(values[0])}–{cm(values[-1])}' if suffix and len(values)>1 else ' / '.join(map(cm,values))
    lines = (first,f'{tread} × {cm(rise*100/count)} cm',*suffix)
    xs = [cut.project(p[0]) for line in shown for p in line]
    top = max(p[1] for line in shown for p in line)
    frame_height = height*(1.96+1.28*(len(lines)-1))
    return StairNote(((min(xs)+max(xs))/2,top+rail_height+.11+frame_height/2),lines,
                     height*(.68*max(map(len,lines))+1.33),frame_height,height)


@dataclass(frozen=True)
class RoofCallout:
    """One scalable construction callout in section view coordinates."""
    text: str
    target: tuple
    anchor: tuple  # bottom-left corner of the fitted text frame
    width: float
    height: float
    text_height: float

    def frame(self):
        x,y=self.anchor
        return tuple(edges(((x,y),(x+self.width,y),
                            (x+self.width,y+self.height),(x,y+self.height))))


def _slope_label(slope_percent):
    value=f'{float(slope_percent):.2f}'.rstrip('0').rstrip('.').replace('.',',')
    return f'TEJA CERAMICA PTE={value}%'


def roof_section_callouts(segments,base,*,inclined,text_height,dividers=()):
    """Callouts for the cut roof profile, staggered above the slope.

    ``segments`` are ((x,z),(x,z),slope_percent) in final section view
    coordinates (metres), so a reversed cut is already mirrored.  A roof
    on a flat slab names every layer of the palomero build-up; an inclined
    (or mixed) slab only names the tile and its pitch.  The falling slope
    (the right-hand side of the sheet) is preferred: its profile drops
    away under the frames.  Labels read top to bottom in construction
    order (tile, bardo, palomero, insulation), stepping right and down
    as their targets step down the slope, so the leaders fan out
    without crossing.  On a rising slope the profile climbs under the
    frames, so each frame clears the highest profile point across its
    whole width.
    Every offset is a multiple of the paper text height, so the layout
    holds at any drawing scale.
    """
    h=float(text_height)
    if not math.isfinite(h) or h<=0:
        return ()
    candidates=[]
    for a,b,slope in segments:
        if slope is None or float(slope)<=EPS:
            continue
        a,b=sorted((tuple(a),tuple(b)))
        length=b[0]-a[0]
        if length<.6 or abs(b[1]-a[1])<.05:
            continue
        rising=b[1]>a[1]
        # Prefer the falling (right-hand) slope, where the labels can
        # step outwards without the profile invading their frames; a
        # much longer rising slope still wins over a falling fragment.
        score=length*(1. if rising else 1.6)-.2*abs(min(a[1],b[1])-base)
        candidates.append((score,a,b,float(slope)))
    if not candidates:
        return ()
    _score,a,b,slope=max(candidates,key=lambda item:item[0])
    rising=b[1]>a[1]

    def profile_y(x):
        return a[1]+(b[1]-a[1])*(x-a[0])/(b[0]-a[0])

    def station(fraction,minimum_height=0.):
        x=a[0]+(b[0]-a[0])*fraction
        # Bardo/palomero targets need chamber height under the slope;
        # walk uphill until there is some, without leaving the segment.
        if profile_y(x)-base<minimum_height:
            high=b if rising else a
            if high[1]-base>minimum_height:
                needed=a[0]+(minimum_height+base-a[1])*(b[0]-a[0])/(b[1]-a[1])
                x=min(max(needed,a[0]+.05*(b[0]-a[0])),b[0]-.05*(b[0]-a[0]))
        return x

    if inclined:
        specs=((_slope_label(slope),station(.35),.05),)
    else:
        specs=((_slope_label(slope),station(.18),.05),
               ('BARDO CERAMICO',station(.38,.22),-.025),
               ('TABIQUE PALOMERO',station(.58,.32),None),
               ('AISLAMIENTO TERMICO',station(.78),None))
    pending=[]
    for index,(text,x,dy) in enumerate(specs):
        if text=='TABIQUE PALOMERO':
            near=[d for d in dividers if a[0]+EPS<d<b[0]-EPS
                  and profile_y(d)-base>.2]
            if near:
                x=min(near,key=lambda d:abs(d-x))
                target=(x,base+min(.35,(profile_y(x)-base)*.55))
            else:
                target=(x,max(base+.03,profile_y(x)-.07))
        elif text=='AISLAMIENTO TERMICO':
            target=(x,base+.015)
        else:
            target=(x,profile_y(x)+dy)
        width=h*(.68*len(text)+1.33)
        height=h*1.6
        anchor_x=target[0]+2.2*h
        if pending:
            anchor_x=max(anchor_x,pending[-1][2]+5.*h)
        # Sit just above the tile skin like the reference detail, clear
        # of the profile across the whole frame width: on the falling
        # slope the highest point under the frame is its left corner,
        # on a rising slope it is wherever the frame ends over the roof.
        span=(min(max(anchor_x,a[0]),b[0]),
              min(max(anchor_x+width,a[0]),b[0]))
        clearance_y=max(profile_y(span[0]),profile_y(span[1]))+.10+1.6*h
        pending.append((text,target,anchor_x,clearance_y,width,height))
    # Stack in construction order from the top: tile first, insulation
    # last.  Assign heights bottom-up so the lowest frame still clears
    # the profile and every frame above it is separated by more than a
    # frame height; targets and anchors both step rightwards, which
    # keeps the leaders from crossing.
    callouts=[None]*len(pending)
    next_y=None
    for index in range(len(pending)-1,-1,-1):
        text,target,anchor_x,clearance_y,width,height=pending[index]
        anchor_y=clearance_y
        if next_y is not None:
            anchor_y=max(anchor_y,next_y+2.4*h)
        next_y=anchor_y
        callouts[index]=RoofCallout(text,target,(anchor_x,anchor_y),
                                    width,height,h)
    return tuple(callouts)


@dataclass(frozen=True)
class Section:
    lines: tuple # (a,b,layer), output drawing units, x starts at first actual geometry
    label: str
    label_point: tuple
    warnings: tuple=()
    stair_notes: tuple=()
    terrain_scale: float=1.
    mass_polygons: tuple=()
    roof_callouts: tuple=()


def _roof_peto_bodies(sources,cut,uf,depths,datum,placed):
    """Find real cut masonry at its own level, independent of source order.

    This is the same cut footprint and datum used by collect_petos and
    collect_roof. A coping, a projected parapet or a railing is not a wall
    at the end of the roof. Only needed for traditional tile shells.
    """
    from .railing_peto import section_geometry
    from .level_roofs import placement
    def flat_bodies(roof,f,base):
        if roof.peto is None or roof.peto*f<=EPS:return
        for outer,inner in roof.geometry.parapets:
            for a,b in subtract(intervals(cut,outer,f),intervals(cut,inner,f)):
                yield a,b,base,base+roof.peto*f
    z=datum
    for i,(s,depth) in enumerate(zip(sources,depths)):
        f=s.factor*uf
        if placed:z=s.base_m-depth
        base=z+depth
        for rail in s.railings:
            if rail.kind=='peto':
                body,_,_=section_geometry(rail,cut,f,base)
                yield from body
        if s.roof is not None:yield from flat_bodies(s.roof,f,base)
        for roof in s.roofs:
            if roof.peto is not None:
                pos=placement(sources,i,roof,base,depth)
                yield from flat_bodies(roof,f,pos.base)
        z=base+s.height_m


def _peto_supports_end(bodies,point,side,depth):
    """Only a cut face meeting the roof endpoint, with full height.

    No extension across a gap, no contact with a peto behind the cut,
    and no artificial closure at a short or elevated parapet.
    """
    x,z=point
    return any(abs(x-(a if side>0 else b))<=EPS and b-a>EPS
               and low<=z+EPS and high>=z+depth-EPS
               for a,b,low,high in bodies)


def build_section(document,sources,cut,label='A-A',background=True,*,extras=None,basements=0,terrain_m=None,mass_color=False):
    from .independent_views import is_placed, lower_for_roof, upper_roof_for
    from .intelligent_stairs import outline
    placed=bool(sources) and all(is_placed(s) for s in sources)
    if not sources or (not placed and (sources[0].roof is not None or any(s.roof is not None for s in sources[:-1]))):raise ValueError('Selecciona las plantas de abajo arriba y la cubierta al final.')
    if len({s.key for s in sources})!=len(sources):raise ValueError('Hay referencias repetidas.')
    from .facade_setup import MAX_BASEMENTS
    if not placed and (type(basements) is not int or not 0<=basements<=MAX_BASEMENTS or basements>=len(sources) or sources[basements].roof is not None):
        raise ValueError('Selecciona los niveles bajo rasante en orden ascendente y luego el Nivel 0.')
    if not placed:
        from .managed_zones import load_zoned_building
        building=load_zoned_building(document,sources)
        if building is not None:
            from .independent_views import build_project_section
            return build_project_section(document,building,cut,label,background,terrain_m=terrain_m,mass_color=mass_color)
        from .wall_top import resolve_stacked
        sources=resolve_stacked(sources)
    uf=unit_factor(document);rects=[];detail=[];back=[];rooflines=[];roof_finish=[];roof_hatch=[];warnings=[];z=0.;stairpieces=[];riserlines=[];slabpieces=[];junctions=[];clipped_detail=[];rail_rects=[];projected_slabs=[];projected_walls=[];projected_stairs=[];stair_rails=[];background_surfaces=[];wall_profiles=[];slab_profiles=[];fixed_rails=[];stairs_in_view=[];roof_callouts=[]
    inclined_slab_pieces=[]
    supported_walls=[]
    slab_projection=None
    has_inclined_slab=any(slab.grade.kind=='slope' for s in sources for slab in s.slabs)
    if background and has_inclined_slab:
        from .section_roof import _BehindCut
        slab_projection=_BehindCut(cut)
    from .section_visibility import rail_geometry,clip_outside,front_edges,visible_surface_line
    shunt_cut=[];shunt_rects=[]
    paved_hole_masks=[]
    roof_back=[];roof_solids=[];roof_screen=[];roof_chambers=[];terrace_fill=[];terrace_jambs=[]
    support_lines=[]; support_polys=[]; support_joints=[]; roof_contacts=()
    peto_cut_polys=[];peto_cap_polys=[];roof_cut_polys=[];tile_finish=[];tile_bottom=[]
    slab_cut_polys=[]
    ramp_runs=[]; ramp_cuts=[]; ramp_projections=[]; ramp_rails=[]; ramps_in_view={}; handrails=[]
    rail_cut_lines=[];rail_back_lines=[];handrail_cut_lines=[];handrail_back_lines=[];ceiling_lines=[];ceiling_back_lines=[];ceiling_fascia_lines=[];slab_top_back_lines=[]
    spiral_rails=[]
    from .section_roof import TERRACE_FINISH, cut_coping, cut_shunts, projection as roof_projection
    from .section_junctions import arrivals,transitions
    from .elevation_carpentry import Library
    from .automatic_elevations import _front_spans
    library=Library() if background else None
    from .section_block_library import SectionLibrary
    section_library=SectionLibrary()
    if section_library.warning: warnings.append(section_library.warning)
    if extras is None:extras=[source_extra(document,s) for s in sources]
    if len(extras)!=len(sources):raise ValueError('Datos de sección incompletos.')
    depths=[s.slab_depth_m if placed or i or s.slabs or basements else 0. for i,s in enumerate(sources)]
    if basements and not placed:
        z=-sum(depths[:basements+1])-sum(s.height_m for s in sources[:basements])
    first_datum=z
    has_traditional_roof=any(r.peto is None and not r.inclined_slab_m and r.geometry.mixed is None
                             for s in sources for r in ((s.roof,) if s.roof else ())+tuple(s.roofs))
    peto_bodies=tuple(_roof_peto_bodies(sources,cut,uf,depths,z,placed)) if has_traditional_roof else ()
    def stair_transform(p,z):
        x,y=cut.xy(p)
        return x,-y*cut.side,z

    additional_masks=();other_roofs=();contacts_by_key={}
    if background and placed and any(s.roof is not None or s.roofs or any(r.kind=="peto" for r in s.railings) for s in sources):
        from .section_roof import _BehindCut
        from .level_roofs import opaque_levels
        additional_masks=other_roofs=tuple(opaque_levels(_BehindCut(cut),sources,uf,depths,z,
                holes_by_level=[h for h,_ in extras],view_details=True,detail_document=document))
    if background and not placed and any(s.roofs or any(r.kind=="peto" for r in s.railings) for s in sources):
        from .section_roof import _BehindCut
        from .level_roofs import opaque_levels,additional_masks as roof_masks
        additional_masks=tuple(opaque_levels(_BehindCut(cut),sources,uf,depths,z,
                                               holes_by_level=[h for h,_ in extras]))
        other_roofs=roof_masks(_BehindCut(cut),sources,uf,depths,z,include_petos=True)
    if background and not placed and any(s.roof is not None and s.roof.inclined_slab_m and s.roof.openings is not None for s in sources):
        # Roof projections through a patio/cutout must still be hidden by
        # nearer physical wall faces and their inclined head extensions.
        from .section_roof import _BehindCut
        from .level_roofs import opaque_levels
        other_roofs=tuple(opaque_levels(_BehindCut(cut),sources,uf,depths,z,
            holes_by_level=[h for h,_ in extras],view_details=True,detail_document=document))

    def collect_petos(s,f,base):
        from .railing_peto import section_geometry,draw
        from .section_roof import _BehindCut
        from .section_visibility import clip_segment_x
        for rail in s.railings:
            if rail.kind!='peto':continue
            body,cap,solids=section_geometry(rail,cut,f,base)
            rects.extend(body);rooflines.extend(cap);roof_solids.extend(solids);peto_cap_polys.extend(solids)
            peto_cut_polys.extend(((a,c),(b,c),(b,d),(a,d)) for a,b,c,d in body)
            if background:
                drawing=_BehindCut(cut);draw(drawing,rail,f,base)
                lines=[part for line in drawing.visible() for part in clip_segment_x(line,0.,cut.length)]
                fixed_rails.append(('peto',lines,[m[:5] for m in drawing.masks]))

    def collect_roof(s,f,z,base,depth,holes,wall_edges,roof_contacts,*,additional=False):
        g=s.roof.geometry
        inclined=s.roof.inclined_slab_m
        from .inclined_slab_edges import active as stepped_inclined
        stepped=stepped_inclined(s.roof)
        from .roof_hole_edges import model as hole_model,cut_body as cut_hole_body
        remats=hole_model(g,s.roof.openings,f,inclined)
        from .selected_roof_holes import roof_holes,support_holes,vertical_holes
        managed=s.roof.openings is not None
        planholes=roof_holes(s.roof,holes) if managed else tuple(holes)+tuple(g.holes)
        slabholes=support_holes(s.roof,holes) if managed else planholes
        if managed and s.slabs:
            # Independently drawn slabs retain their own opening entities.
            slabholes=tuple(holes)
        outline=g.eaves if s.roof.peto is None else g.points
        if stepped and g.mixed is None:
            from .inclined_slab_edges import mesh
            from .roof_elevations import _hull
            solid=mesh(g,s.roof.inclined_edge_profiles,f,inclined,tuple(wall_edges),tuple(planholes))
            outline=_hull((*g.eaves,*solid.rim))
        working_cut,offset=_roof_cut(cut,outline,f) if s.roof.peto is None else (cut,0.)
        void=merge(ab for h in planholes for ab in intervals(working_cut,h,f))
        slabvoid=merge(ab for h in slabholes for ab in intervals(working_cut,h,f)) if managed else void
        slab_bands_here=[]; inferred_roof_slab=False; flat_terrace=()
        extra_masks=additional_masks if additional else other_roofs
        def shift_line(line):
            return tuple((x+offset,y) for x,y in line)

        if background:
            coping=[]
            lines,shafts=roof_projection(s,cut,f,base,holes,
                                         limits=(offset,offset+working_cut.length),coping=coping,
                                         wall_edges=wall_edges,extra_masks=extra_masks,flat_deck=additional)
            if s.roof.peto is None or (additional and s.roof.peto*f<=EPS):
                roof_back.extend(lines)
            roof_back.extend(coping)
            roof_back.extend(shafts)
        footprint=g.points if s.roof.peto is not None or s.roof.support_known else g.eaves
        if not s.slabs and depth and not inclined:
            if background and s.roof.peto is not None and s.roof.peto*f>EPS:
                slab_bands_here.append((footprint,z,base))
                inferred_roof_slab=True
            from .roof_slab_edges import support_layers, active as active_edges
            for top_ring,ring,lo,hi in support_layers(s.roof,f,depth):
                low,high=base-lo,base-hi
                if active_edges(s.roof) and background:
                    slab_bands_here.append((ring,low,high,top_ring))
                spans=subtract(intervals(working_cut,ring,f),slabvoid)
                for a,b in spans:
                    a,b=a+offset,b+offset
                    rects.append((a,b,low,high));slabpieces.append((a,b,low,low,high))
                if top_ring!=ring:
                    # Chamfer: the cut solid is the trapezoid between the
                    # inset lower outline and the eave outline, not just
                    # the rectangle of the lower outline.
                    top_spans=subtract(intervals(working_cut,top_ring,f),slabvoid)
                    if len(top_spans)==len(spans):
                        for (a,b),(c,d) in zip(spans,top_spans):
                            rooflines.append(((a+offset,low),(c+offset,high)))
                            rooflines.append(((b+offset,low),(d+offset,high)))
                            slab_cut_polys.append(((a+offset,low),(b+offset,low),
                                                   (d+offset,high),(c+offset,high)))
        if s.roof.peto is not None:
            marks,solids,_=cut_shunts(s,working_cut,f,base,(),())
            shunt_cut.extend(marks)
            roof_solids.extend(solids)
            height=s.roof.peto*f
            if additional and height<=EPS and (not depth or s.slabs):
                rooflines.extend(shift_line(((a,base),(b,base)))
                                 for a,b in subtract(intervals(working_cut,footprint,f),void))
            if height>EPS:
                parapets=g.parapets
                flat_terrace=subtract(intervals(cut,g.inner,f),void+[
                    span for outer,_ in parapets[1:] for span in intervals(cut,outer,f)])
                if background:
                    from .section_slabs import projection
                    from .slab_elevations import remove_horizontal_at
                    volumes=[(outer,inner,base,base+height) for outer,inner in parapets]
                    _,faces,bands=projection(cut,(),(),f,with_bands=True,parapets=volumes)
                    lines=remove_horizontal_at(lines,base+height,[(0.,cut.length)],EPS)
                    wall_profiles.append(((lines, bands, ()), faces))
                for index,(outer,inner) in enumerate(parapets):
                    exterior,terrace=(outer,inner) if index==0 else (inner,outer)
                    for a,b in subtract(intervals(cut,outer,f),intervals(cut,inner,f)):
                        rects.append((a,b,base,base+height))
                        peto_cut_polys.append(((a,base),(b,base),(b,base+height),(a,base+height)))
                        profile,solid=cut_coping(cut,a,b,f,base+height,exterior,terrace)
                        rooflines.extend(profile)
                        roof_solids.append(solid);peto_cap_polys.append(solid)
        else:
            # Each face is planar; use its own slope, not a projected ridge.
            profile=[];roof_profile=[];callout_segments=[]
            for face in g.faces:
                def h(t):return base+(g.face_height(face,working_cut.point(t,f)) if g.mixed is not None else max(0.,dot(sub(working_cut.point(t,f),face.edge[0]),face.normal))*g.face_slope(face)/100)*f
                spans=intervals(working_cut,face.points,f)
                profile.extend(((a,h(a)),(b,h(b))) for a,b in spans)
                roof_profile.extend(((a,h(a)),(b,h(b))) for a,b in subtract(spans,void))
                # Callouts live in final view coordinates: project the
                # station (a reversed cut mirrors x) before choosing the
                # slope, so labels always step rightwards on the sheet.
                for a,b in subtract(spans,void):
                    callout_segments.append((
                        (cut.project(a+offset),h(a)),
                        (cut.project(b+offset),h(b)),g.face_slope(face)))
            stations=palomero_stations(g,working_cut,f) if not inclined else ()
            dividers=divider_stations(profile,base,stations) if not inclined else ()
            roof_callouts.extend(roof_section_callouts(
                callout_segments,base,inclined=bool(inclined or g.mixed is not None),
                text_height=text_height(document,text_type='body')*uf,
                dividers=tuple(cut.project(d+offset) for d in stations+dividers)))
            eaves=tuple(t for span in intervals(working_cut,g.eaves,f) for t in span
                        if not _contains(g.eaves,working_cut.point(t,f),EPS/f,strict=True))
            hatch=[];shell=[];rim=[]
            slab_shell=()
            tile_profile=roof_profile
            stepped_solids=stepped_lines=()
            mixed_solids=mixed_sides=mixed_soffit=()
            if g.mixed is not None:
                from .mixed_roof import section as mixed_section
                mixed_solids,mixed_sides,mixed_soffit,tile_profile,mixed_finish_solids,mixed_finish_lines=mixed_section(s.roof,working_cut,f,base,planholes,wall_edges)
                shell.extend(mixed_finish_solids);rim.extend(mixed_finish_lines)
            elif stepped:
                from .inclined_slab_edges import section as stepped_section
                stepped_solids,stepped_lines,tile_profile=stepped_section(s.roof,working_cut,f,base,wall_edges,planholes)
                # In the common solid model the tile layer is the original
                # upper rim translated vertically, exactly as in 3D.
                eaves=()
            elif inclined:
                from .roof_rims import InclinedRims
                edges_for_cut=InclinedRims(g,planholes,inclined/f,wall_edges,vertical_holes=vertical_holes(s.roof))
                slab_shell=tuple(inclined_section_shell(roof_profile,inclined,
                    lambda t: edges_for_cut.free_edge(working_cut.point(t,f))))
                tile_profile=[(A,B) for (_,_,B,A),_,_ in slab_shell]
                # The 3D tile skin translates vertically above the actual slab
                # rim; do not apply a second perpendicular displacement.
                eaves=()
                if remats:
                    stepped_solids,stepped_lines=cut_hole_body(remats,tuple(p for p,_,_ in slab_shell),working_cut,base,tile_profile)
            finish=tuple(rim) if g.mixed is not None else section_detail(tile_profile,base,stations=stations+dividers,
                                  eaves=eaves,hatching=hatch,shell=shell,rim=rim,palomeros=not inclined,
                                  supported_end=(lambda p,side,depth: _peto_supports_end(peto_bodies,
                                      (p[0]+offset,p[1]),side,depth)) if peto_bodies and not inclined else None)
            lines,solids,penetrations=cut_shunts(s,working_cut,f,base,roof_profile,
                                                [(a,b) for _,_,b,a in shell])
            shunt_cut.extend(map(shift_line,lines))
            roof_solids.extend(tuple(shift_line(poly)) for poly in solids)
            screen_base=base-inclined if inclined else base
            openings=[((a,screen_base-EPS),(b,screen_base-EPS),(b,base+g.max_height*f+.2),
                       (a,base+g.max_height*f+.2)) for a,b in penetrations]
            tile_bottom.extend(shift_line(part) for line in tile_profile
                             for part in clip_outside(line,openings))
            if g.mixed is not None:
                from .roof_support import trim_section_soffit
                from .roofs import _clip
                rooflines.extend(shift_line(part) for line in (*mixed_sides,*trim_section_soffit(mixed_soffit,[(a-offset,b-offset) for a,b in roof_contacts])) for part in clip_outside(line,openings))
                for poly in mixed_solids:
                    for left,right in subtract([(min(p[0] for p in poly),max(p[0] for p in poly))],penetrations):
                        solid=_clip(_clip(poly,(-1.,0.),-left,EPS),(1.,0.),right,EPS)
                        if len(solid)>=3:
                            roof_solids.append(shift_line(solid));roof_cut_polys.append(shift_line(solid))
            elif stepped or remats:
                from .roofs import _clip
                rooflines.extend(shift_line(part) for line in stepped_lines for part in clip_outside(line,openings))
                for poly in stepped_solids:
                    if not penetrations:
                        roof_solids.append(shift_line(poly));roof_cut_polys.append(shift_line(poly))
                    else:
                        for left,right in subtract([(min(p[0] for p in poly),max(p[0] for p in poly))],penetrations):
                            solid=_clip(_clip(poly,(-1.,0.),-left,EPS),(1.,0.),right,EPS)
                            if len(solid)>=3:
                                roof_solids.append(shift_line(solid));roof_cut_polys.append(shift_line(solid))
            elif inclined:
                from .roof_support import trim_section_soffit
                from .roofs import _clip
                soffit_lines=trim_section_soffit(((a,b) for (a,b,_,_),_,_ in slab_shell),
                                                 [(a-offset,b-offset) for a,b in roof_contacts])
                rooflines.extend(shift_line(part) for line in soffit_lines
                                 for part in clip_outside(line,openings))
                for poly,first,last in slab_shell:
                    a,b,B,A=poly
                    for segment,visible in (((a,A),first),((b,B),last)):
                        if visible:
                            rooflines.extend(shift_line(p) for p in clip_outside(segment,openings))
                    x0,x1=min(p[0] for p in poly),max(p[0] for p in poly)
                    if not penetrations:
                        roof_solids.append(shift_line(poly))
                        roof_cut_polys.append(shift_line(poly))
                    else:
                        for left,right in subtract([(x0,x1)],penetrations):
                            solid=_clip(_clip(poly,(-1.,0.),-left,EPS),(1.,0.),right,EPS)
                            if len(solid)>=3:
                                roof_solids.append(shift_line(solid))
                                roof_cut_polys.append(shift_line(solid))
            tile_finish.extend(shift_line(part) for line in rim
                               for part in clip_outside(line,openings))
            roof_finish.extend(map(shift_line,finish[len(rim):]))
            roof_hatch.extend(map(shift_line,hatch))
            roof_solids.extend(shift_line(poly) for poly in shell)
            # A traditional roof section depicts the closed chamber of
            # palomeros with its own inset and hatch. Its silhouette must
            # also hide unrelated BACK strokes, not just projected roofs.
            # Use the actual cut runs (already split at every opening),
            # not the plan envelope. A structural inclined/mixed slab is
            # different: below its true soffit the interior remains visible.
            if not inclined and g.mixed is None:
                roof_chambers.extend(shift_line(((a[0],base),(b[0],base),b,a))
                    for a,b in roof_profile if b[0]-a[0]>EPS and max(a[1],b[1])>base+EPS)
            # Roof objects in projection only show above the cut profile.
            # Leave openings in the cutting plane free of this mask.
            if g.mixed is None and not remats:
                roof_screen.extend(shift_line(((a[0],screen_base),(b[0],screen_base),b,a))
                                   for a,b,_,_ in shell if max(a[1],b[1])>screen_base+EPS)
        if s.railings:
            spans=[];peto_height=0.
            if s.roof.peto is not None:
                peto_height=s.roof.peto*f
                # Only true parapet faces, not a false opaque face at the
                # cut plane. Include the inner rim for terraces.
                es=[]
                for poly in (ring for pair in g.parapets for ring in pair):
                    pp=tuple((x,y*cut.side) for x,y in (cut.xy(p,f) for p in poly))
                    for e in front_edges(pp,'peto'):
                        a,b=e.lo,e.hi;d,D=e.y0,e.y1
                        if min(d,D)>=-EPS:continue
                        if d>0.:a,d=a+(b-a)*d/(d-D),0.
                        elif D>0.:b,D=a+(b-a)*d/(d-D),0.
                        if b-a>EPS:es.append(type(e)(a,b,d,D,e.wall,False))
                spans=_front_spans(es,EPS)
            rd,rb,rr=rail_geometry(s,cut,f,base,spans,background,peto_height)
            rail_cut_lines.extend(rd);fixed_rails.extend(rb);rail_rects.extend(rr)
            collect_petos(s,f,base)
        return working_cut,offset,slabvoid,slabholes,slab_bands_here,inferred_roof_slab,flat_terrace,footprint

    def collect_terrace(s,g,f,base,depth,footprint,flat_terrace,slab_bands_here):
        if flat_terrace:
            supported=merge(span for poly,_,upper,*_ in slab_bands_here if abs(upper-base)<=EPS
                            for span in intervals(cut,poly,f))
            if not s.slabs and depth>EPS:
                supported=intervals(cut,footprint,f)
            finish=base+TERRACE_FINISH
            terrace_faces=(g.inner,)+tuple(outer for outer,_ in g.parapets[1:])
            jamb_top=min(finish,base+s.roof.peto*f)
            # An explicitly paved slab already owns the finished-floor datum.
            # Keep the old terrace finish only where no such slab is present.
            paved=merge(ab for slab in s.slabs if slab.pavement_m for ab in intervals(cut,slab.footprint,f))
            for a,b in subtract(intersect(flat_terrace,supported),paved):
                rects.append((a,b,base,finish))
                terrace_fill.append(((a,base),(b,base),(b,finish),(a,finish)))
                for station in (a,b):
                    point=cut.point(station,f)
                    if any(_point_segment_distance(point,p,q)*f<=EPS
                           for ring in terrace_faces for p,q in edges(ring)):
                        terrace_jambs.append(((station,base),(station,jamb_top)))

    for i,(s,(holes,child)) in enumerate(zip(sources,extras)):
        f=s.factor*uf; depth=depths[i]
        if placed:
            z=s.base_m-depth
            roof_contacts=contacts_by_key.get(s.key,())
        base=z+depth; top=base+s.height_m
        working_cut,offset=cut,0.
        slab_bands_here=[]
        inferred_roof_slab=False
        flat_terrace=()
        planholes=tuple(holes)
        void=merge(ab for h in planholes for ab in intervals(cut,h,f))
        if s.roof is not None:
            wall_edges=()
            if s.roof.inclined_slab_m:
                from .roof_rims import wall_faces
                support=lower_for_roof(sources,i,s.roof,base,depth) if placed else (sources[i-1] if i else None)
                if support is not None:wall_edges=wall_faces(support,support.factor/s.factor)
            working_cut,offset,void,planholes,slab_bands_here,inferred_roof_slab,flat_terrace,footprint=collect_roof(
                s,f,z,base,depth,holes,wall_edges,roof_contacts)
        else:
            first_rect=len(rects)
            carpentry_cuts={}
            from .wall_slab_support import for_source
            support=for_source(s,f,base,planholes)
            footprints=opening_geometry(document,s,cut,f,base,top,rects,detail,clipped_detail,
                                        carpentry_cuts,shunt_cut,shunt_rects,section_library,
                                        support=support,supported_pieces=supported_walls)
            pillar_runs=[ab for p in s.pillars for ab in pillar_intervals(cut,p,f)]
            from .level_connections import pillar_top
            rects.extend((a,b,base,pillar_top(s,p,base,top)) for p in s.pillars for a,b in pillar_intervals(cut,p,f))
            next_roof=upper_roof_for(sources,i)
            soffit=None
            if next_roof and next_roof.roof and next_roof.roof.inclined_slab_m:
                from .roof_support import RoofSoffit,section_extensions
                soffit=RoofSoffit(next_roof.roof,next_roof.factor*uf)
                wall_runs=[ab for wall,poly in zip(s.walls,footprints) if wall.height_m is None
                           for ab in intervals(cut,poly,f)]
                profiles=tuple(soffit.section(cut,merge(wall_runs+pillar_runs),top))
                below=merge((a,b) for a,b,_,head in rects[first_rect:] if abs(head-top)<=EPS)
                joins=intersect(below,merge((a,b) for a,b,_,_ in profiles))
                roof_contacts=merge(joins+[(a,b) for a,b,za,zb in profiles if max(za,zb)>top+EPS])
                if placed:contacts_by_key[next_roof.key]=roof_contacts
                support_joints.append((top,joins))
                support_lines.extend(section_extensions(profiles,top,joins))
                support_polys.extend(((a,top),(b,top),(b,zb),(a,za))
                                     for a,b,za,zb in profiles if max(za,zb)>top+EPS)
            if not s.slabs and depth:
                # Legacy fallback: the same conventional slab band between
                # exterior wall cuts, but subtract true intelligent openings.
                runs=merge(ab for wall,poly in zip(s.walls,footprints) if wall.height_m is None or wall.next_slab
                           for ab in intervals(cut,poly,f))
                if getattr(s,'adjusted_walls',()):
                    runs=merge(runs+[ab for wall,poly in zip(s.walls,footprints) if wall.wall_id in s.adjusted_walls for ab in intervals(cut,poly,f)])
                if runs:
                    for a,b in subtract([(runs[0][0],runs[-1][1])],void):
                        rects.append((a,b,z,base));slabpieces.append((a,b,z,z,base))
                    warnings.append('Forjado supletorio: dibuja un forjado inteligente para obtener su perímetro exacto.')
            spans=[]
            if background:
                if support:
                    from .section_roof import _BehindCut
                    from .section_visibility import clip_segment_x
                    from .wall_slab_support import draw_walls
                    actual=_BehindCut(cut)
                    draw_walls(document,s,actual,f,base,top,support,footprints=footprints,library=library)
                    projected=tuple(part for line in actual.visible()
                                    for part in clip_segment_x(line,0.,cut.length))
                    _,spans,_,_,_,_=_back_faces(document,s,cut,f,base,top,footprints,library)
                    pillars=replace(s,walls=())
                    pillar_lines,_,pillar_faces,bands,openings,opening_lines=_back_faces(
                        document,pillars,cut,f,base,top,())
                    faces=[*(mask[:5] for mask in actual.masks),*pillar_faces]
                    projected=(*projected,*pillar_lines)
                else:
                    projected,spans,faces,bands,openings,opening_lines=_back_faces(
                        document,s,cut,f,base,top,footprints,library,carpentry_cuts=carpentry_cuts)
                if carpentry_cuts:
                    masks=[box for boxes in carpentry_cuts.values() for box in boxes]
                    # Keep the actual cut jambs and the mounted profiles. A
                    # wall edge in projection must not bisect the glazed cut.
                    projected=[part for line in projected for part in _clip_window_background(line,masks)]
                if soffit is not None:
                    from .roof_detail import draw_inclined_roof
                    from .roof_support import add_extensions,support_keys
                    from .roof_rims import wall_faces
                    from .section_roof import _BehindCut
                    from .section_visibility import clip_segment_x
                    from .slab_elevations import remove_horizontal_at
                    raised=merge(soffit.raised_front(spans,
                        lambda x,y:tuple(a+x*u-y*cut.side*n for a,u,n in zip(cut.a,cut.u,cut.n)),support_keys(s),EPS))
                    projected=remove_horizontal_at(projected,top,raised,EPS)
                    projection=_BehindCut(cut)
                    draw_inclined_roof(projection,next_roof.roof,next_roof.factor*uf,top+next_roof.slab_depth_m,1.,
                                       wall_edges=wall_faces(s,s.factor/next_roof.factor))
                    projection.lines.clear()
                    add_extensions(projection,s,f,soffit,top)
                    projected=(*projected,*(part for line in projection.visible()
                                             for part in clip_segment_x(line,0.,cut.length)))
                wall_profiles.append(((projected,bands,openings),faces))
                background_surfaces.append((opening_lines,faces))
                projected_walls.extend(faces)
                strokes=_shunt_marks(s,bands,base,top)
                if strokes:
                    background_surfaces.append((strokes,faces))
            if s.railings:
                rd,rb,rr=rail_geometry(s,cut,f,base,spans,background,s.height_m)
                rail_cut_lines.extend(rd);fixed_rails.extend(rb);rail_rects.extend(rr)
                collect_petos(s,f,base)
            for ceiling in getattr(s,'ceilings',()):
                # False ceiling as a double line 2 cm apart (colour 153)
                # at its clear height, clipped to the outline and with
                # the stair hole discounted where the cut crosses it.
                # Where it ends at a slab opening (the discounted stair
                # hole, or an opening in the slab above) it turns up as
                # a vertical fascia to the top face of that slab, as in
                # Alfonso's detail; against a wall it just ends.
                # In projection behind the cut only the lower ceiling
                # line and the top slab line are drawn, never the full
                # double line again.
                zc=base+ceiling.clear_height_m(s.height_m)
                if zc<top+EPS:
                    depth_above=depths[i+1] if i+1<len(sources) else (s.slab_depth_m or 0.)
                    slab_top=top+depth_above
                    hole_spans=[]
                    for hole in getattr(ceiling,'holes',()) or ():
                        hole_spans.extend(intervals(cut,hole,f))
                    opening_spans=[]
                    if i+1<len(extras):
                        next_f=sources[i+1].factor*uf
                        for opening in extras[i+1][0] or ():
                            opening_spans.extend(intervals(cut,opening,next_f))
                    spans=intervals(cut,ceiling.points,f)
                    spans=subtract(spans,hole_spans)
                    for a,b in spans:
                        ceiling_lines.append(((a,zc),(b,zc)))
                        ceiling_lines.append(((a,zc+.02),(b,zc+.02)))
                        for x,outward in ((a,-1.),(b,1.)):
                            at_opening=any(abs(x-c)<=1e-6 or abs(x-d)<=1e-6
                                           for c,d in hole_spans+opening_spans)
                            if at_opening and slab_top>zc+EPS:
                                # 1 cm into the opening, as drawn in
                                # Alfonso's detail, so the fascia reads
                                # beside the slab face instead of on it.
                                fx=x+outward*.01
                                ceiling_fascia_lines.append(((fx,zc),(fx,slab_top)))
                    if background:
                        # X coverage of the ceiling behind the cut: the
                        # part beyond a stair hole still projects across
                        # the opening, so test each strip between vertex
                        # stations for ceiling material behind the plane.
                        def depth_intervals(ring,x):
                            ys=[]
                            pts=[cut.xy(v,f) for v in ring]
                            for (x0,y0),(x1,y1) in edges(pts):
                                if (x0<=x<x1) or (x1<=x<x0):
                                    ys.append(y0+(y1-y0)*(x-x0)/(x1-x0))
                            ys.sort()
                            return [(ys[k],ys[k+1]) for k in range(0,len(ys)-1,2)]
                        rings=[ceiling.points]+list(getattr(ceiling,'holes',()) or ())
                        stations={0.,cut.length}
                        for ring in rings:
                            for v in ring:
                                x,y=cut.xy(v,f)
                                if y*cut.side>=-EPS:
                                    stations.add(max(0.,min(cut.length,x)))
                            pts=[cut.xy(v,f) for v in ring]
                            for (x,y),(X,Y) in edges(pts):
                                if (y*cut.side<-EPS)!=(Y*cut.side<-EPS) and abs(Y-y)>EPS:
                                    stations.add(max(0.,min(cut.length,x+(X-x)*(-y)/(Y-y))))
                        stations=sorted(stations)
                        projected=[]
                        for a,b in zip(stations,stations[1:]):
                            if b-a<=EPS:continue
                            mid=(a+b)/2
                            inside=depth_intervals(ceiling.points,mid)
                            for hole in getattr(ceiling,'holes',()) or ():
                                inside=subtract(inside,depth_intervals(hole,mid))
                            if any(max(c*cut.side,d*cut.side)>EPS for c,d in inside):
                                projected.append((a,b))
                        projected=subtract(merge(projected),spans)
                        for a,b in projected:
                            ceiling_back_lines.append(((a,zc),(b,zc)))
                            if slab_top>zc+EPS:
                                slab_top_back_lines.append(((a,slab_top),(b,slab_top)))
            from .foundations import section_rectangles
            if placed or i==0:rects.extend(section_rectangles(s,cut,f,base))
            if s.ramps:
                from .section_ramps import section_runs
                ramp_runs.extend((s.key,f,*run) for run in section_runs(s.ramps,sources,depths,i,base))
            if s.spirals:
                from .spiral_stairs import projection, rise_for, section_pieces
                from .spiral_railings import rail_components
                spiral_rise = rise_for(sources, i)
                for spiral in s.spirals:
                    if spiral_rise<=0.:
                        continue
                    pieces = tuple(section_pieces(spiral,cut,f,base,spiral_rise))
                    stairpieces.extend(pieces)
                    index = len(projected_stairs) if background else None
                    stairs_in_view.append((s.key,spiral,f,spiral_rise,outline(pieces),index))
                    rails = tuple(rail_components(spiral, f, base, spiral_rise))
                    if rails:
                        spiral_rails.append(rails)
                    if background:
                        projected_stairs.append(projection(spiral, f, base, spiral_rise,
                                                           stair_transform, section=True))
            if s.stairs:
                from .intelligent_stairs import cut_geometry,section_risers
                floor_rise=s.height_m+depths[i+1] if not placed and i+1<len(sources) else 0.
                from .intelligent_stairs import projected_geometry
                from .stair_slab_levels import resolve
                for stair in s.stairs:
                    stair_base,rise=base,floor_rise
                    if stair.uses_slab_levels:
                        stair,stair_base=resolve(s,stair,f,base,planholes,floor_rise=rise)
                        rise=stair.rise_m
                    elif rise>0.:
                        stair=replace(stair,rise_m=0.)
                    if not (stair.rise_m or rise):
                        warnings.append('Escalera sin nivel superior: indica el desnivel en el catalogo.')
                        continue
                    pieces,landing_cuts=cut_geometry(stair,cut,f,stair_base,rise)
                    stairpieces.extend(pieces);junctions.append((pieces,tuple(arrivals(stair,cut,f,stair_base,rise))))
                    index = len(projected_stairs) if background else None
                    if background:
                        projected_stairs.append(projected_geometry((stair,),f,stair_base,rise,stair_transform,
                                                                   section=True,landing_cuts=landing_cuts))
                    stairs_in_view.append((s.key,stair,f,rise,outline(pieces),index))
                    riserlines.extend(section_risers(stair,cut,f,stair_base,rise))
                    if stair.railing_side!="none":
                        stair_rails.append((stair,f,stair_base,rise,landing_cuts))
                    if stair.handrail_side!="none":
                        from .handrails import WIDTH_M
                        from .stair_railings import paths
                        path=paths(stair,f,stair_base,rise,side=stair.handrail_side,inset_m=1.5*WIDTH_M)
                        handrails.append((tuple(path),stair.railing_height_m))
            if not placed and child is not None and i+1<len(sources):
                from .section_stairs import stair_section
                steps,notes=stair_section(child,cut,f,base,s.height_m+depths[i+1]);detail.extend(steps);warnings.extend(notes)
        if placed and s.roof is not None:
            from .foundations import section_rectangles
            rects.extend(section_rectangles(s,cut,f,base))
        from .slabs import projection_layers
        from .slab_returns import with_returns
        paved_bands=[]
        for poly,lo,hi in getattr(s,'closures',()):
            slab_bands_here.append((poly,lo,hi))
            rects.extend((a,b,lo,hi) for a,b in intervals(cut,poly,f))
        for slab in with_returns(s.slabs,f,planholes):
            if slab_projection is not None:
                from .slab_grades import draw as draw_slab
                draw_slab(slab_projection,slab,f,base,planholes,flush=True,unified=True)
            if slab.grade.kind=='slope':
                from .slab_grades import plane
                height=plane(slab)
                for a,b in subtract(intervals(working_cut,slab.footprint,f),void):
                    A=base+height(working_cut.point(a,f))
                    B=base+height(working_cut.point(b,f))
                    h=slab.total_depth_m
                    inclined_slab_pieces.append((a+offset,b+offset,A-h,B-h,A,B))
                continue
            for top_ring,poly,lower,upper in projection_layers(slab,f):
                band=(poly,base-lower,base-upper,top_ring)
                slab_bands_here.append(band)
                if slab.pavement_m:paved_bands.append(band)
                spans=subtract(intervals(working_cut,poly,f),void)
                for a,b in spans:
                    a,b=a+offset,b+offset
                    rects.append((a,b,base-lower,base-upper))
                    slabpieces.append((a,b,base-lower,base-lower,base-upper))
                if top_ring!=poly:
                    # Chamfered edge: cut solid follows the sloped face.
                    top_spans=subtract(intervals(working_cut,top_ring,f),void)
                    if len(top_spans)==len(spans):
                        for (a,b),(c,d) in zip(spans,top_spans):
                            slab_cut_polys.append(((a+offset,base-lower),
                                                   (b+offset,base-lower),
                                                   (d+offset,base-upper),
                                                   (c+offset,base-upper)))
        if flat_terrace:
            collect_terrace(s,s.roof.geometry,f,base,depth,footprint,flat_terrace,slab_bands_here)
        if background and slab_bands_here:
            from .section_slabs import projection
            lines,faces,bands=projection(cut,slab_bands_here,planholes,f,with_bands=True,
                paved_bands=paved_bands,hole_masks=paved_hole_masks)
            if inferred_roof_slab:
                lines=()
            slab_profiles.append(((lines if slab_projection is None else (),bands,()),faces))
            if not inferred_roof_slab:
                projected_slabs.extend(faces)
        if s.roofs:
            from .roof_rims import wall_faces
            from .level_roofs import placement,joins_ceiling
            for r in s.roofs:
                pos=placement(sources,i,r,base,depth)
                walls=wall_faces(pos.support,pos.support.factor/s.factor) if pos.support is not None else ()
                # Walls and railings of a mixed floor have already been drawn.
                # Do not reinterpret them as roof shafts or draw them twice.
                rs=replace(s,roof=r,roofs=(),walls=(),railings=(),slabs=s.slabs if pos.separate_slab else ())
                contacts=()
                if pos.current_ceiling and joins_ceiling(r):
                    from .roof_support import RoofSoffit,section_extensions,add_extensions
                    soffit=RoofSoffit(r,f)
                    wall_runs=[ab for wall,poly in zip(s.walls,footprints) if wall.height_m is None
                               for ab in intervals(cut,poly,f)]
                    profiles=tuple(soffit.section(cut,merge(wall_runs+pillar_runs),top))
                    below=merge((a,b) for a,b,_,head in rects[first_rect:] if abs(head-top)<=EPS)
                    joins=intersect(below,merge((a,b) for a,b,_,_ in profiles))
                    contacts=merge(joins+[(a,b) for a,b,za,zb in profiles if max(za,zb)>top+EPS])
                    support_joints.append((top,joins))
                    support_lines.extend(section_extensions(profiles,top,joins))
                    support_polys.extend(((a,top),(b,top),(b,zb),(a,za))
                                         for a,b,za,zb in profiles if max(za,zb)>top+EPS)
                    if background:
                        from .section_roof import _BehindCut
                        from .section_visibility import clip_segment_x
                        proj=_BehindCut(cut)
                        add_extensions(proj,s,f,soffit,top)
                        proj.masks.extend(additional_masks)
                        roof_back.extend(part for line in proj.visible() for part in clip_segment_x(line,0.,cut.length))
                _,_,_,rh,r_bands,inferred,terrace,foot=collect_roof(
                    rs,f,pos.base-pos.depth,pos.base,pos.depth,(),walls,contacts,additional=True)
                if terrace:
                    collect_terrace(rs,r.geometry,f,pos.base,pos.depth,foot,terrace,
                                    (slab_bands_here if pos.separate_slab else [])+r_bands)
                if background and r_bands:
                    from .section_slabs import projection
                    lines,faces,bands=projection(cut,r_bands,rh,f,with_bands=True)
                    from .roof_slab_edges import active as active_edges
                    slab_profiles.append(((lines if active_edges(r) else (),bands,()),faces))
                    if active_edges(r):projected_slabs.extend(faces)
        z=top
    if slab_projection is not None:
        from .section_visibility import clip_segment_x
        for ring,origin,depth,gradient,bb in projected_walls:
            nearest=max(depth+dot(sub(p,origin),gradient) for p in ring)
            slab_projection.masks.append((ring,origin,depth,gradient,bb,(),nearest,True))
        back.extend(part for line in slab_projection.visible()
                    for part in clip_segment_x(line,0.,cut.length))
    from .section_slabs import hide_flush_joints,hide_paved_hole_heads
    original_walls=[profile for profile,_ in wall_profiles]
    original_slabs=[profile for profile,_ in slab_profiles]
    profiles=hide_flush_joints(original_walls,original_slabs)
    for index,(lines,(profile,faces)) in enumerate(zip(profiles,wall_profiles+slab_profiles)):
        if index<len(wall_profiles) and paved_hole_masks:
            lines=hide_paved_hole_heads(lines,profile[1],faces,paved_hole_masks)
        background_surfaces.append((lines,faces))
    from .stair_railings import components,project_components,section_masks
    if ramp_runs:
        from .handrails import ramp_paths
        from .section_ramps import ramp_profile,seat_upper_contact,section_piece
        for key,f,ramp,z,levels,show_grade in ramp_runs:
            ramp=seat_upper_contact(ramp,cut,f,z,levels,slabpieces)
            pieces,projection,rails=ramp_profile(ramp,cut,f,z,stair_transform,background)
            ramp_cuts.append((tuple(map(section_piece,pieces)),levels))
            if pieces and show_grade:
                note_key=ramp.handle if ramp.grade_percent is not None else id(ramp)
                ramps_in_view.setdefault((key,note_key),(key,ramp,f,[]))[3].extend(pieces)
            if rails:
                ramp_rails.append(rails)
            if ramp.handrail_side!='none':
                polygon=tuple(scale(p,f) for p in ramp.corners)
                handrails.append((tuple(ramp_paths(ramp,polygon,z)),ramp.railing_height_m))
            ramp_projections.append(projection)
    ramp_material=[]; ramp_trim_masks={}
    if ramp_cuts:
        from .section_ramps import ramp_transitions,trim_lower_contact
        for index,(pieces,levels) in enumerate(ramp_cuts):
            removed=[]
            for piece in pieces:
                parts,mask=trim_lower_contact(piece,slabpieces,levels)
                ramp_material.extend(parts)
                ramp_material.extend(ramp_transitions(parts,slabpieces,levels))
                if mask:
                    removed.append(mask)
            if removed:
                ramp_trim_masks[len(projected_stairs)+index]=removed
    projections=projected_stairs+ramp_projections if background else projected_stairs
    stair_faces=tuple(face for _,faces,_ in projections for face in faces)
    railings=[tuple(components(stair,f,base,rise,cut=cut,landing_cuts=landing_cuts))
              for stair,f,base,rise,landing_cuts in stair_rails]
    railings.extend(ramp_rails)
    railings.extend(spiral_rails)
    railing_faces=[section_masks(railing,stair_transform,cut) for railing in railings] if background else []
    rail_masks=tuple(face for faces in railing_faces for face in faces)
    # Chain-link mesh is see-through: its face must not occlude the
    # fence posts (it hid their vertical edges when the cut crossed
    # the fence), any more than glass does.
    fixed_masks=tuple(face for kind,_,faces in fixed_rails if kind not in ('glass','mesh') for face in faces)
    masks=tuple(projected_slabs)+tuple(projected_walls)+fixed_masks
    projected_strokes=[]
    for index,geometry in enumerate(projections):
        from .intelligent_stairs import projected_lines
        other_stairs=tuple(face for j,(_,faces,_) in enumerate(projections) if j!=index for face in faces)
        strokes=projected_lines(geometry,masks+other_stairs+rail_masks,cut=cut)
        if index in ramp_trim_masks:
            strokes=[part for line in strokes for part in clip_outside(line,ramp_trim_masks[index])]
        projected_strokes.append(strokes)
        back.extend(strokes)
    for lines,faces in background_surfaces:
        back.extend(part for line in lines for part in visible_surface_line(line,faces,stair_faces+rail_masks+fixed_masks))
    for kind,lines,faces in fixed_rails:
        target=back if kind=='peto' else rail_back_lines
        target.extend(part for line in lines for part in visible_surface_line(
            line,faces,stair_faces+rail_masks+fixed_masks+tuple(projected_walls)))
    stair_masks=masks+stair_faces
    for index,railing in enumerate(railings):
        other_rails=tuple(face for j,faces in enumerate(railing_faces) if j!=index for face in faces)
        rd,rb=project_components(railing,stair_transform,stair_masks+other_rails,cut,background)
        rail_cut_lines.extend(rd);rail_back_lines.extend(rb)
    if handrails:
        from .handrails import project as project_handrails
        for path,height in handrails:
            rd,rb=project_handrails(path,height,stair_transform,stair_masks+rail_masks,cut=cut,background=background)
            handrail_cut_lines.extend(rd);handrail_back_lines.extend(rb)
    for pieces,ends in junctions:
        stairpieces.extend(transitions(pieces,slabpieces+pieces,ends))
    if stairpieces or ramp_material or inclined_slab_pieces or supported_walls:
        from .intelligent_stairs import hide_cut_line
        material=stairpieces+[(a,b,c,c,d) for a,b,c,d in rects if b-a>EPS and d-c>EPS]
        cutlines=outline(material+ramp_material+inclined_slab_pieces+supported_walls)
        # End risers are only visible outside the combined stair/slab material.
        inclined_polys=tuple(((a,z),(b,Z),(b,T),(a,t)) for a,b,z,Z,t,T in inclined_slab_pieces+supported_walls)
        cutlines.extend(piece for line in riserlines for ab in hide_cut_line(line,material)
                        for piece in clip_outside(ab,inclined_polys))

    else:
        cutlines=rectangle_union(rects)+riserlines
    if slab_cut_polys:
        # Chamfer trapezoids: drop the rectangle's vertical edge that
        # falls inside the sloped face and close with the trapezoid.
        cutlines=[part for line in cutlines
                  for part in clip_outside(line,slab_cut_polys)]
        cutlines.extend(edge for poly in slab_cut_polys for edge in edges(poly))
    if support_joints:
        from .slab_elevations import remove_horizontal_at
        for height,runs in support_joints:
            cutlines=remove_horizontal_at(cutlines,height,runs,EPS)
        cutlines=[*cutlines,*support_lines]
    # The tile/finish ends against actual cut masonry, not the nominal eave datum.
    peto_material=peto_cut_polys+peto_cap_polys
    rooflines.extend(part for line in tile_bottom for part in clip_outside(line,peto_material))
    roof_finish.extend(part for line in tile_finish for part in clip_outside(line,peto_material))
    cutlines.extend(part for line in rooflines for part in clip_outside(line,terrace_fill))
    # Keep the slab contact and the inside face of the parapet legible
    # within the finish, where they are not covered by another roof solid.
    cutlines.extend(part for a,b,_,_ in terrace_fill for part in clip_outside((a,b),roof_solids))
    cutlines.extend(part for line in terrace_jambs for part in clip_outside(line,roof_solids))
    # Also clip diagonal strokes of detailed carpentry against actual cut
    # solids; clipping previously handled only axis-aligned rectangles.
    polys=[((a,c),(b,d),(b,t),(a,t)) for a,b,c,d,t in stairpieces]
    polys.extend(((a,c),(b,c),(b,d),(a,d)) for a,b,c,d in rects+shunt_rects)
    polys.extend(slab_cut_polys)
    polys.extend(support_polys)
    polys.extend(((a,z),(b,Z),(b,T),(a,t)) for a,b,z,Z,t,T in ramp_material)
    polys.extend(((a,z),(b,Z),(b,T),(a,t)) for a,b,z,Z,t,T in inclined_slab_pieces+supported_walls)
    if peto_cut_polys or roof_cut_polys:
        from .flush_junctions import cut_seams,trim
        # Only union the cut material, not tile/terrace finish or background.
        joins=cut_seams(peto_cut_polys+roof_cut_polys,polys+roof_cut_polys)
        if joins:cutlines=[ab for line in cutlines for ab in trim(line,joins)]
    if terrace_fill:
        detail=[part for line in detail for part in clip_outside(line,terrace_fill)]
    detail.extend(ab for line in clipped_detail for ab in clip_outside(line,polys))
    rail_polys=[((a,c),(b,c),(b,d),(a,d)) for a,b,c,d in rail_rects]
    background_masks=polys+rail_polys+roof_solids+roof_chambers
    roof_background_masks=background_masks+roof_screen
    back=[ab for line in back for ab in clip_outside(line,background_masks)]
    visible_rails=[ab for line in rail_cut_lines for ab in clip_outside(line,polys)]
    visible_rails.extend(ab for line in rail_back_lines for ab in clip_outside(line,background_masks))
    visible_handrails=[ab for line in handrail_cut_lines for ab in clip_outside(line,polys)]
    visible_handrails.extend(ab for line in handrail_back_lines for ab in clip_outside(line,background_masks))
    visible_ceilings=[ab for line in ceiling_lines for ab in clip_outside(line,polys)]
    visible_ceilings.extend(ab for line in ceiling_back_lines for ab in clip_outside(line,background_masks))
    # El remate va pegado a la cara del hueco: no se recorta contra la
    # masa del forjado/escalera, que lo partía en dos trozos (dev.125).
    visible_ceilings.extend(ceiling_fascia_lines)
    # Sin duplicados coincidentes: la proyección de un techo no repite
    # el tramo ya dibujado en corte ni el de otro techo a la misma cota.
    merged=[];by_axis={}
    for (x0,z0),(x1,z1) in visible_ceilings:
        if abs(z0-z1)<=EPS:
            by_axis.setdefault(('h',round(z0,7)),[]).append((min(x0,x1),max(x0,x1)))
        elif abs(x0-x1)<=EPS:
            by_axis.setdefault(('v',round(x0,7)),[]).append((min(z0,z1),max(z0,z1)))
        else:
            merged.append(((x0,z0),(x1,z1)))
    for (kind,at),spans in by_axis.items():
        for a,b in merge(spans):
            merged.append(((a,at),(b,at)) if kind=='h' else ((at,a),(at,b)))
    visible_ceilings=merged
    back.extend(ab for line in slab_top_back_lines for ab in clip_outside(line,background_masks))
    back.extend(ab for line in roof_back for ab in clip_outside(line,roof_background_masks))
    if background:
        from .view_details import details as spatial_details
        from .section_roof import _BehindCut
        from .section_visibility import clip_segment_x
        seams=[]
        contacts,tiles=spatial_details(document,_BehindCut(cut),sources,uf,depths,first_datum,
                                       holes_by_level=[h for h,_ in extras],seams_out=seams)
        back.extend(ab for line in contacts for part in clip_segment_x(line,0.,cut.length)
                    for ab in clip_outside(part,background_masks))
        roof_hatch.extend(ab for line in tiles for part in clip_segment_x(line,0.,cut.length)
                          for ab in clip_outside(part,roof_background_masks))
        if seams:
            from .flush_junctions import MASONRY_ALIGNMENT_M,trim
            back=[ab for line in back for ab in trim(line,seams,MASONRY_ALIGNMENT_M)]
    shunt_cut.extend(rectangle_union(shunt_rects))
    if terrace_fill:
        shunt_cut=[part for line in shunt_cut for part in clip_outside(line,terrace_fill)]
    if not (cutlines or detail or shunt_rects or roof_solids or visible_rails or visible_handrails or visible_ceilings):
        raise ValueError('La línea no corta ningún elemento arquitectónico reconocido.')
    # Cut lines take precedence over coincident detail/background segments.
    raw=[];seen=set()
    for layer,lines in ((CUT,cutlines),(DETAIL,detail),(SHUNT_LAYER,shunt_cut),
                        (RAILING_LAYER,visible_rails),(HANDRAIL_LAYER,visible_handrails),(CEILING_LAYER,visible_ceilings),
                        (ROOF_DETAIL,roof_finish),(ROOF_HATCH,roof_hatch),(BACK,back)):
        for a,b in lines:
            if math.dist(a,b)<=EPS:continue
            a=(cut.project(a[0]),a[1]);b=(cut.project(b[0]),b[1]);key=tuple(sorted(tuple(round(v,7) for v in p) for p in (a,b)))
            if key in seen:continue
            seen.add(key);raw.append((a,b,layer))
    lo=min(p[0] for a,b,l in raw for p in (a,b));hi=max(p[0] for a,b,l in raw for p in (a,b));bottom=min(p[1] for a,b,l in raw for p in (a,b))
    lines=tuple((((a[0]-lo)/uf,a[1]/uf),((b[0]-lo)/uf,b[1]/uf),layer) for a,b,layer in raw)
    if terrain_m is not None:
        # With basements the section already places the finished ground floor at 0.00.
        terrain_z = terrain_m + (0. if placed or basements else depths[0])
        lines += (((-1./uf,terrain_z/uf),((hi-lo+1.)/uf,terrain_z/uf),TERRAIN),)
        bottom = min(bottom,terrain_z)
    notes=[]
    for source_key,stair,f,rise,cut_strokes,index in stairs_in_view:
        shown=list(cut_strokes)
        if index is not None:
            shown.extend(part for line in projected_strokes[index]
                         for part in clip_outside(line,background_masks))
        if not shown:
            continue
        note=stair_note(stair,f,rise,cut,shown,text_height(document,text_type='body')*uf)
        x,y=note.point
        while any(abs(x-prev.point[0])<(note.width+prev.width)/2+.08
                  and abs(y-prev.point[1])<(note.height+prev.height)/2+.08 for prev in notes):
            y+=note.height+.08
        notes.append(replace(note,point=(x,y),key=(source_key,stair.handle)))
    for source_key,ramp,f,pieces in ramps_in_view.values():
        from .ramprun import grade_label
        left,right,far_right,far_left=ramp.corners
        start=tuple((a+b)/2 for a,b in zip(left,far_left))
        end=tuple((a+b)/2 for a,b in zip(right,far_right))
        percent=ramp.grade_percent
        grade=grade_label(100.*ramp.rise_m/(math.dist(start,end)*f) if percent is None else percent)
        height=text_height(document,text_type='body')*uf
        xs=[cut.project(p[0]) for poly in pieces for p in poly]
        top=max(p[1] for poly in pieces for p in poly)
        rail=ramp.railing_height_m if ramp.railing_side!='none' or ramp.handrail_side!='none' else 0.
        width=height*(.68*len(grade)+1.33)
        x,y=(min(xs)+max(xs))/2,top+rail+.11+height
        while any(abs(x-prev.point[0])<(width+prev.width)/2+.08
                  and abs(y-prev.point[1])<height+prev.height/2+.08 for prev in notes):
            y+=height*2+.08
        notes.append(StairNote((x,y),(grade,),width,height*2.,height,(source_key,ramp.handle)))
    # Roof callouts step clear of stair/ramp notes and of each other
    # (several roofs can be cut by the same section), keeping each
    # staircase in construction order from the top: tile first,
    # insulation last, stepping rightwards and downwards.
    placed_callouts=[]
    for callout in roof_callouts:
        x,y=callout.anchor
        def overlaps():
            boxes=[(n.point[0]-n.width/2,n.point[1]-n.height/2,
                    n.point[0]+n.width/2,n.point[1]+n.height/2) for n in notes]
            boxes.extend((c.anchor[0],c.anchor[1],c.anchor[0]+c.width,
                          c.anchor[1]+c.height) for c in placed_callouts)
            return any(x<right+.08 and left<x+callout.width+.08
                       and y<top+.08 and bottom<y+callout.height+.08
                       for left,bottom,right,top in boxes)
        def staircase_start():
            start=len(placed_callouts)
            current=callout
            while start:
                previous=placed_callouts[start-1]
                if not (current.anchor[0]>previous.anchor[0]
                        and current.target[0]>previous.target[0]):
                    break
                start-=1
                current=previous
            return start
        while True:
            if placed_callouts:
                previous=placed_callouts[-1]
                if (x>previous.anchor[0]
                        and callout.target[0]>previous.target[0]
                        and y>previous.anchor[1]-callout.height):
                    y=previous.anchor[1]-callout.height
                    continue
            if overlaps():
                # Lift the whole staircase, not just this frame, so
                # clearing a note never breaks the top-to-bottom order
                # or makes the leaders cross.
                delta=callout.height+.08
                y+=delta
                for index in range(staircase_start(),len(placed_callouts)):
                    placed=placed_callouts[index]
                    placed_callouts[index]=replace(
                        placed,anchor=(placed.anchor[0],
                                       placed.anchor[1]+delta))
                continue
            break
        placed_callouts.append(replace(callout,anchor=(x,y)))
    roof_callouts=tuple(replace(
        callout,target=((callout.target[0]-lo)/uf,callout.target[1]/uf),
        anchor=((callout.anchor[0]-lo)/uf,callout.anchor[1]/uf),
        width=callout.width/uf,height=callout.height/uf,
        text_height=callout.text_height/uf) for callout in placed_callouts)
    notes=tuple(replace(note,point=((note.point[0]-lo)/uf,note.point[1]/uf),
                        width=note.width/uf,height=note.height/uf,text_height=note.text_height/uf) for note in notes)
    label_gap=max(.55,text_height(document,text_type='heading')*uf/2+.20)
    # Use the same physical cut pieces as the visibility engine. Do not fill
    # projected silhouettes, roof_screen, glazing or annotation boxes.
    mass_polygons=()
    if mass_color:
        from .wall_fill import _clean
        regions=[]; keys=set()
        for poly in polys+rail_polys+roof_solids+terrace_fill:
            ring=_clean(poly,EPS)
            if not ring:continue
            # Rotate/reverse canonical key so duplicate slab/stair pieces
            # do not create coincident hatches. Opaque overlaps are harmless.
            key=tuple(sorted(tuple(round(v,7) for v in p) for p in ring))
            if key in keys:continue
            keys.add(key)
            regions.append(tuple(((cut.project(x)-lo)/uf,y/uf) for x,y in ring))
        mass_polygons=tuple(regions)
    return Section(lines,str(label).strip() or 'A-A',((hi-lo)/(2*uf),(bottom-label_gap)/uf),
                   tuple(dict.fromkeys(warnings)),notes,terrain_scale=1./uf,
                   mass_polygons=mass_polygons,roof_callouts=roof_callouts)


def preview(section,point):
    x,y=point
    lines=[]
    for a,b,layer in section.lines:
        if layer==TERRAIN:
            from ezdxf.math import Vec3
            from ezdxf.render.linetypes import LineTypeRenderer
            pattern=(TERRAIN_DASH_M*section.terrain_scale,TERRAIN_GAP_M*section.terrain_scale)
            lines.extend(LineTypeRenderer(pattern).line_segment(Vec3(a),Vec3(b)))
        else:
            lines.append((a,b))
    lines.extend(line for note in section.stair_notes for line in note.frame())
    for callout in getattr(section,'roof_callouts',()):
        lines.append((callout.target,callout.anchor))
        lines.extend(callout.frame())
    return tuple(((a[0]+x,a[1]+y),(b[0]+x,b[1]+y)) for a,b in lines)


@dataclass(frozen=True)
class SectionTrace:
    origin: tuple
    lines: tuple
    texts: tuple

    def preview(self):
        x,y=self.origin
        return tuple(((a[0]+x,a[1]+y),(b[0]+x,b[1]+y)) for a,b in self.lines)


def trace_geometry(document,sources,cut,label,*,basements=0,trace_index=None):
    """Build one trace on the selected reference, defaulting to Nivel 0."""
    uf=unit_factor(document)
    names=label.split('-',1)
    first=names[0].strip() or label
    last=names[-1].strip() or first
    source=sources[basements if trace_index is None else trace_index]
    insert=document.doc.entitydb.get(source.key)
    if source.key!='LOCAL' and (insert is None or not insert.is_alive):
        raise ValueError('La referencia de la marca de sección ya no está disponible.')
    from ezdxf.math import Matrix44
    matrix=Matrix44() if source.key=='LOCAL' else insert.matrix44()
    factor=source.factor*uf
    a,b=(matrix.transform((x/factor,y/factor,0.)) for x,y in (cut.a,cut.b))
    look=matrix.transform_direction((*cut.n,0.))*cut.side
    norm=math.hypot(look.x,look.y)
    if norm<=EPS or math.hypot(b.x-a.x,b.y-a.y)*uf<=EPS:
        raise ValueError('La referencia no permite representar la traza: '+source.name)
    dx,dy=look.x/norm,look.y/norm
    start=(0.,0.)
    end=(b.x-a.x,b.y-a.y)
    lines=[(start,end)]
    texts=[]
    half=.15/uf
    for (x,y),name in zip((start,end),(first,last)):
        left=(x-dy*half,y+dx*half)
        right=(x+dy*half,y-dx*half)
        tip=(x+dx*.19/uf,y+dy*.19/uf)
        lines.extend(((left,right),(left,tip),(tip,right)))
        texts.append((name,(x+dx*.35/uf,y+dy*.35/uf),.17/uf))
    return SectionTrace((a.x,a.y),tuple(lines),tuple(texts))


def next_section_label(document):
    prefix='SECCIÓN '
    names={t.dxf.text[len(prefix):].strip().casefold()
           for t in document.doc.modelspace().query('TEXT')
           if t.dxf.layer.upper() in (CUT,LABEL_LAYER) and t.dxf.text.startswith(prefix)}
    index=0
    while True:
        value=index+1
        letters=''
        while value:
            value,digit=divmod(value-1,26)
            letters=chr(65+digit)+letters
        label=f'{letters}-{letters}'
        if label.casefold() not in names:
            return label
        index+=1


def moved_stair_notes(entities, displacement=(0.,0.)):
    """Recover manually placed note positions by source and stair INSERT."""
    positions={}
    for entity in entities:
        if entity.dxftype()!='INSERT' or not entity.has_xdata(NOTE_APPID):
            continue
        tags=list(entity.get_xdata(NOTE_APPID))
        if tuple(tag.code for tag in tags)!=(1000,1000,1040,1040):
            continue
        source,stair,x,y=(tag.value for tag in tags)
        point=tuple(entity.dxf.insert)[:2]
        if (math.dist(point,(x,y))>EPS
                and math.dist(point,(x+displacement[0],y+displacement[1]))>EPS):
            positions[(source,stair)]=point
    return positions


class AddSection(Command):
    name='Crear sección automática';needs_regen=True;touches_blocks=True
    title_prefix='SECCIÓN '
    layer_styles=LAYERS
    def __init__(self,document,section,insertion,*,trace=None,note_positions=None):
        from .plan_blocks import AddPlanBlock
        _check_modelspace(document);self.drawing=document.doc;self.space(document)
        x,y=insertion;self.entities=[];self.created=set();self.applied=False
        # Solid native DXF hatches are inserted before cut outlines and text.
        # BYLAYER lets the user change the shade via the section mass layer.
        polygons=getattr(section,'mass_polygons',())
        if polygons and self.drawing.dxfversion<'AC1015':
            raise ValueError('La masa de color requiere DXF R2000 o posterior.')
        for ring in polygons:
            hatch=Hatch.new(dxfattribs={'layer':MASS,'color':256,'lineweight':-1})
            hatch.set_solid_fill(color=256)
            hatch.paths.add_polyline_path(tuple((a+x,b+y) for a,b in ring),is_closed=True,flags=1)
            self.entities.append(hatch)
        for a,b,layer in section.lines:
            color=LAYERS[CUT][0] if layer==ROOF_DETAIL else 9 if layer==ROOF_HATCH else 153 if layer==CEILING_LAYER else 256
            attrs={'start':(a[0]+x,a[1]+y,0),'end':(b[0]+x,b[1]+y,0),'layer':layer,'color':color,'lineweight':-1}
            if layer==TERRAIN:
                attrs.update(linetype=TERRAIN_LINETYPE,ltscale=section.terrain_scale)
            self.entities.append(Line.new(dxfattribs=attrs))
        self.placement_lines=(tuple(e for e in self.entities
                                    if e.dxftype()=='LINE' and e.dxf.layer!=TERRAIN),)
        text=Text.new(dxfattribs={'text':self.title_prefix+section.label,
                                  'height':text_height(document,text_type='heading'),'layer':LABEL_LAYER,'color':256})
        text.set_placement((section.label_point[0]+x,section.label_point[1]+y),align=TextEntityAlignment.MIDDLE_CENTER);self.entities.append(text)
        self.placement_titles=(text,)
        self._plain_entities=tuple(self.entities)
        self._blocks=[]
        if trace is not None:
            lines=[(a,b,{'layer':'0','color':0}) for a,b in trace.lines]
            command=AddPlanBlock(document,name='Traza de sección',prefix='ARQ_TRAZA_SECCION_',
                                 layer=TRACE,color=LAYERS[TRACE][0],origin=trace.origin,
                                 lines=lines,texts=trace.texts)
            self._blocks.append(command)
            self.entities.append(command.entity)
        positions=note_positions or {}
        for note in section.stair_notes:
            px,py=note.point
            automatic=(px+x,py+y)
            origin=positions.get(note.key,automatic)
            local=replace(note,point=(0.,0.))
            lines=[(a,b,{'layer':'0','color':0}) for a,b in local.frame()]
            middle = (len(note.lines)-1)/2
            texts=[(value,(0.,(middle-i)*note.text_height*1.28),note.text_height)
                   for i,value in enumerate(note.lines)]
            tags=[(1000,key) for key in note.key]+[(1040,v) for v in automatic]
            command=AddPlanBlock(document,name='Recuadro de escalera',prefix='ARQ_NOTA_ESCALERA_',
                                 layer=LABEL_LAYER,color=LABEL_COLOR,origin=origin,
                                 lines=lines,texts=texts,appid=NOTE_APPID,tags=tags)
            self._blocks.append(command)
            self.entities.append(command.entity)
        # Roof construction callouts reuse the scalable linked callout:
        # its MTEXT is tagged with the body paper height and its frame
        # refits when the drawing scale changes.
        from .textcallout import AddTextCalloutCommand
        self._callouts=[AddTextCalloutCommand(
            document,(callout.target[0]+x,callout.target[1]+y),
            (callout.anchor[0]+x,callout.anchor[1]+y),callout.text)
            for callout in getattr(section,'roof_callouts',())]
        self._callout_entities=()
        self.used={e.dxf.layer for e in self.entities}
        if self._callouts:
            self.used.add(LABEL_LAYER)
    def do(self,document):
        if document.doc is not self.drawing or self.applied:raise ValueError('Operación de sección no válida.')
        for layer in self.used:
            if layer in self.drawing.layers and self.drawing.layers.get(layer).is_locked():raise ValueError('Capa bloqueada: '+layer)
        added=[]
        blocks_added=[]
        callouts_added=[]
        try:
            if TERRAIN in self.used and TERRAIN_LINETYPE not in self.drawing.linetypes:
                self.drawing.linetypes.add(TERRAIN_LINETYPE,description='Terreno en sección',
                    pattern=[TERRAIN_DASH_M+TERRAIN_GAP_M,TERRAIN_DASH_M,-TERRAIN_GAP_M])
            for layer in self.used:
                if layer not in self.drawing.layers:
                    color,weight=self.layer_styles[layer];self.drawing.layers.add(layer,color=color,lineweight=weight);self.created.add(layer)
            for e in self._plain_entities:self._space.add_entity(e);added.append(e)
            for command in self._blocks:
                command.do(document)
                blocks_added.append(command)
            for command in self._callouts:
                command.do(document)
                callouts_added.append(command)
        except Exception:
            for command in reversed(callouts_added):command.undo(document)
            for command in reversed(blocks_added):command.undo(document)
            for e in reversed(added):self._space.unlink_entity(e)
            self.cleanup();raise
        # Refresh the entity list without duplicating on redo.
        self.entities=[e for e in self.entities
                       if e not in self._callout_entities]
        self._callout_entities=tuple(
            e for command in self._callouts for e in command.entities)
        self.entities.extend(self._callout_entities)
        self.applied=True;self.removed_handles=[];document.dirty=True
    def cleanup(self):
        for layer in tuple(self.created):
            if layer in self.drawing.layers and self.drawing.header.get('$CLAYER','0')!=layer and not any(e.dxf.get('layer','0')==layer for block in self.drawing.blocks for e in block):
                self.drawing.layers.remove(layer);self.created.discard(layer)
    def undo(self,document):
        if not self.applied:return
        if document.doc is not self.drawing:raise ValueError('Dibujo distinto.')
        self.removed_handles=[]
        for command in reversed(self._callouts):
            command.undo(document)
            self.removed_handles.extend(command.removed_handles)
        for command in reversed(self._blocks):
            command.undo(document)
            self.removed_handles.extend(command.removed_handles)
        for e in self._plain_entities:
            if e.is_alive and e.dxf.get('owner')==self._space.block_record_handle:self.removed_handles.append(e.dxf.handle);self._space.unlink_entity(e)
        self.cleanup();self.applied=False;document.dirty=True
