# SPDX-License-Identifier: GPL-3.0-or-later
"""Develop the four straight interior faces of a patio at a common datum."""
from dataclasses import dataclass
import math

from ezdxf.entities import LWPolyline, Polyline, Text
from ezdxf.enums import TextEntityAlignment
from ezdxf.math import Vec3
from ezdxf.render.linetypes import LineTypeRenderer

from .annotations import text_height, unit_factor
from .axis_walls import _corner_miter_polygons
from .elevation_carpentry import Library
from .elevations import ELEVATION_COLOR, ELEVATION_LAYER, _opening_levels
from .facade_elevations import _wall_openings
from .flush_junctions import trim
from .intelligent_stairs import quad
from .isometric import _wall, draw_railing_components
from .railing_peto import cells as peto_cells, draw as draw_peto
from .roofs import _contains
from .section_roof import _BehindCut
from .section_visibility import clip_segment_x, railing_components
from .sections import AddSection, Cut, EPS, LABEL_LAYER, dot, edges, scale, source_extra, sub
from .slabs import projection_layers

KIND = 'Alzado de patio'
SEPARATOR = 'ARQ-ALZADOS-PATIOS-SEPARADORES'
DASHED = 'ARQ-PATIO-DISCONTINUO'
PATTERN = (.30, -.18)
ALIGN = .003
INSET = .05
FACADE_SETBACK = .20


def _footprints(source):
    return _corner_miter_polygons(source.walls,getattr(source.scene,'tolerance',EPS))


def _railing_footprints(rail,factor):
    if rail.kind=='peto':
        return tuple(poly for poly,_,_,cap in peto_cells(rail,factor) if not cap)
    from .railing_curves import bay_points

    points=rail.view_points or (bay_points(rail.points,rail.bulges,rail.spacing_m/factor)
                                if any(rail.bulges) else rail.points)
    return tuple(quad(scale(a,factor),scale(b,factor),rail.width_m)
                 for a,b in zip(points,points[1:]) if math.dist(a,b)*factor>EPS)


def patio_border(source, point, unit):
    """Trace the void, using full wall footprints so openings stay closed in plan."""
    from .roomdetect import _trace
    from .roomgeometry import room_boundary_geometry

    factor = source.factor*unit
    rings = [tuple(scale(p,factor) for p in ring) for ring in _footprints(source)]
    rings.extend(poly for rail in source.railings for poly in _railing_footprints(rail,factor))
    if not rings or any(_contains(ring,point,EPS) for ring in rings):
        raise ValueError('Marca un punto libre dentro del patio.')
    boundary = []
    for ring in rings:
        outline = LWPolyline.new()
        outline.set_points([sub(p,point) for p in ring])
        outline.closed = True
        boundary.append(outline)
    try:
        rows = _trace(boundary,point)
    except ValueError as exc:
        raise ValueError('No se encuentra un contorno cerrado en ese nivel.') from exc
    geometry = room_boundary_geometry([(x,y) for x,y,_ in rows],[b for _,_,b in rows])
    if not geometry.contains((0.,0.)):
        raise ValueError('Marca un punto libre dentro del patio.')
    if any(geometry.bulges):
        raise ValueError('El patio debe tener cuatro lados rectos.')
    pts = geometry.points
    # The boundary graph inserts nodes at door jamb stations and wall joins.
    corners = []
    for i,p in enumerate(pts):
        a,b = pts[i-1],pts[(i+1)%len(pts)]
        u,v = sub(p,a),sub(b,p)
        if abs(u[0]*v[1]-u[1]*v[0]) > EPS*math.dist(a,b) or dot(u,v)<0.:
            corners.append((p[0]+point[0],p[1]+point[1]))
    if len(corners)!=4:
        raise ValueError('El patio debe tener cuatro lados rectos.')
    # The traced face is counterclockwise. Walk clockwise so the drawing
    # station increases from left to right when looking out of the patio.
    ring = tuple(reversed(corners))
    start = min(range(4),key=lambda i:(round(ring[i][1],6),ring[i][0]))
    return ring[start:]+ring[:start]


def _edge_runs(cut, ring, allowance=ALIGN, setback=0.):
    out = []
    for a,b in edges(ring):
        x,y = cut.xy(a)
        X,Y = cut.xy(b)
        if (min(y,Y)>=INSET-allowance and max(y,Y)<=INSET+allowance+setback
                and abs(Y-y)<=allowance):
            lo,hi = sorted((x,X))
            if min(hi,cut.length)-max(lo,0.) > EPS:
                out.append((a,b))
    return out


@dataclass(frozen=True)
class PatioElevation:
    lines: tuple
    contours: tuple
    labels: tuple
    label_point: tuple
    unit: float
    label: str = 'PATIO'
    stair_notes: tuple = ()


def build_patio(document, sources, point, level, *, ground=0):
    unit = unit_factor(document)
    index = level+ground
    if not 0<=index<len(sources) or sources[index].roof is not None:
        raise ValueError('La planta elegida para el patio ya no está en el Gestor de niveles.')
    border = patio_border(sources[index],point,unit)
    panels = []
    library = Library()
    from .managed_zones import load_zoned_building
    building=load_zoned_building(document,sources)
    if building is not None:sources=building.sources
    else:
        from .wall_top import resolve_stacked
        sources=resolve_stacked(sources)
    depths = [s.slab_depth_m if i or ground or s.slabs else 0. for i,s in enumerate(sources)]
    z = -sum(depths[:ground+1])-sum(s.height_m for s in sources[:ground])
    from .slab_returns import with_returns
    levels = []
    for source,depth in zip(sources,depths):
        factor = source.factor*unit
        if building is not None:z=source.base_m-depth
        base = z+depth
        top = base+source.height_m
        footprints = _footprints(source)
        holes=source.holes if building is not None else source_extra(document,source)[0] if source.slabs else ()
        railings=tuple(railing_components(source.railings,factor))
        levels.append((source,factor,z,base,top,footprints,holes,railings))
        z = top

    for a,b in edges(border):
        initial = Cut(a,b)
        inward = scale(initial.n,-INSET)
        cut = Cut((a[0]+inward[0],a[1]+inward[1]),(b[0]+inward[0],b[1]+inward[1]))
        drawing = _BehindCut(cut)
        drawing.capture_contacts = True

        def on_patio_face(ring):
            return bool(_edge_runs(cut,ring,.04))

        for i,(source,factor,datum,base,top,footprints,holes,railings) in enumerate(levels):
            from .wall_slab_support import for_source
            support=for_source(source,factor,base,holes)
            has_wall = False
            for wall,poly in zip(source.walls,footprints):
                if not _edge_runs(cut,tuple(scale(p,factor) for p in poly),setback=FACADE_SETBACK):
                    continue
                has_wall = True
                openings = [(station,info,lo*unit,hi*unit) for station,info in _wall_openings(source.scene,wall.wall_id)
                            for lo,hi in [_opening_levels(document,info)]]
                head = top if wall.height_m is None else base+wall.height_m
                low = base if source.slabs or (wall.height_m is not None and not wall.next_slab) else datum
                _wall(drawing,wall,poly,openings,factor,low,base,head,library,support=support,flush=True)
            petos = tuple(rail for rail in source.railings if rail.kind=='peto')
            for rail in petos:
                draw_peto(drawing,rail,factor,base,include=on_patio_face)
            face_railings=(part for part in railings
                           if _edge_runs(cut,part[1],setback=FACADE_SETBACK))
            draw_railing_components(drawing,face_railings,base,capsule_ends=True)
            # The slab of the finished ground level lies entirely below
            # 0.00. A face closed by a parapet at grade starts at its base.
            if (abs(base)<=EPS if building is not None else i==ground) and source.slabs and not has_wall and any(
                not cap and on_patio_face(poly) for rail in petos
                for poly,_,_,cap in peto_cells(rail,factor)
            ):
                continue
            for slab in with_returns(source.slabs,factor,holes):
                from .slab_grades import heights
                for top_ring,ring,lo,hi in projection_layers(slab,factor):
                    low,high=heights(slab,factor,base,lo,hi)
                    bottom_z=low if callable(low) else lambda _:low
                    top_z=high if callable(high) else lambda _:high
                    # Chamfered edge: face between lower and upper outlines.
                    pairs=tuple(zip(edges(tuple(scale(p,factor) for p in ring)),
                                    edges(tuple(scale(p,factor) for p in top_ring))))
                    for (p,q),(P,Q) in pairs:
                        if _edge_runs(cut,(p,q),setback=FACADE_SETBACK) or _edge_runs(cut,(P,Q),setback=FACADE_SETBACK):
                            drawing.surface(((*p,bottom_z(p)),(*q,bottom_z(q)),(*Q,top_z(Q)),(*P,top_z(P))),
                                            outline=True,structural=True,flush=True,masonry='slab')
                    for rim in (h for h in holes if all(_contains(ring,p,EPS) for p in h)):
                        for p,q in _edge_runs(cut,tuple(scale(p,factor) for p in rim),setback=FACADE_SETBACK):
                            drawing.surface(((*p,bottom_z(p)),(*q,bottom_z(q)),(*q,top_z(q)),(*p,top_z(p))),
                                            outline=True,structural=True,flush=True,masonry='slab')
        lines = tuple(piece for line in drawing.visible() for piece in clip_segment_x(line,0.,cut.length))
        panels.append((cut.length,lines))
    if any(not lines for _,lines in panels):
        raise ValueError('El patio no tiene geometría proyectable en las cuatro caras.')

    all_z = [p[1] for _,lines in panels for line in lines for p in line]
    bottom,top = min(all_z),max(all_z)
    gap=.7
    face_labels=[]
    out=[]
    contours=[]
    x=0.
    font=text_height(document,text_type='body')
    face_z=bottom/unit-max(.2/unit,font*.9)
    for i,(width,lines) in enumerate(panels,1):
        heights=[p[1] for line in lines for p in line]
        low,high=min(heights),max(heights)
        outline=((0.,low),(width,low),(width,high),(0.,high))
        sides=tuple(edges(outline))
        contours.append(tuple(((x+u)/unit,z/unit) for u,z in outline))
        for line in lines:
            for (u,z),(v,w) in trim(line,sides,EPS):
                out.append((((x+u)/unit,z/unit),((x+v)/unit,w/unit),ELEVATION_LAYER))
        face_labels.append((f'Cara {i}',((x+width/2)/unit,face_z)))
        x+=width
        if i<len(panels):
            station=(x+gap/2)/unit
            out.append(((station,(bottom-.15)/unit),(station,(top+.15)/unit),SEPARATOR))
            x+=gap
    title_z=face_z-1.6*max(font,text_height(document,text_type='heading'))
    return PatioElevation(tuple(out),tuple(contours),tuple(face_labels),(x/(2*unit),title_z),unit)


def preview_patio(view, point):
    x,y=point
    renderer=LineTypeRenderer(tuple(abs(n)/view.unit for n in PATTERN))
    for a,b,layer in view.lines:
        segments=renderer.line_segment(Vec3(a),Vec3(b)) if layer==SEPARATOR else ((a,b),)
        for p,q in segments:
            yield ((x+p[0],y+p[1]),(x+q[0],y+q[1]))
    for outline in view.contours:
        for a,b in edges(outline):
            yield ((x+a[0],y+a[1]),(x+b[0],y+b[1]))


class AddPatioElevations(AddSection):
    name = 'Crear alzado de patio'
    title_prefix = 'ALZADO DE '
    layer_styles = {**AddSection.layer_styles,ELEVATION_LAYER:(ELEVATION_COLOR,25),SEPARATOR:(7,50)}

    def __init__(self,document,view,insertion):
        super().__init__(document,view,insertion)
        x,y=insertion
        for entity in self.entities:
            if entity.dxf.layer==SEPARATOR:
                entity.dxf.linetype=DASHED
                entity.dxf.ltscale=1./view.unit
        attrs={'layer':ELEVATION_LAYER,'color':256,'linetype':'CONTINUOUS'}
        for outline in view.contours:
            points=[(x+u,y+v) for u,v in outline]
            if self.drawing.dxfversion<'AC1015':
                polyline=Polyline.new(dxfattribs=attrs)
                polyline.append_vertices(points)
                polyline.close()
            else:
                polyline=LWPolyline.new(dxfattribs=attrs)
                polyline.set_points(points,format='xy')
                polyline.closed=True
            self.entities.append(polyline)
        self.used.add(ELEVATION_LAYER)
        for label,(u,v) in view.labels:
            text=Text.new(dxfattribs={'text':label,'height':text_height(document,text_type='body'),
                                      'layer':LABEL_LAYER,'color':256})
            text.set_placement((x+u,y+v),align=TextEntityAlignment.MIDDLE_CENTER)
            self.entities.append(text)
        self._plain_entities=tuple(self.entities)
        self._created_linetype=False

    def do(self,document):
        if document.doc is self.drawing and DASHED not in self.drawing.linetypes:
            self.drawing.linetypes.add(DASHED,description='Separador discontinuo de caras de patio',
                                       pattern=[sum(map(abs,PATTERN)),*PATTERN])
            self._created_linetype=True
        try:
            super().do(document)
        except Exception:
            self._remove_linetype()
            raise

    def _remove_linetype(self):
        if (self._created_linetype and DASHED in self.drawing.linetypes
                and not any(e.dxf.get('linetype')==DASHED for space in self.drawing.blocks for e in space)
                and not any(layer.dxf.get('linetype')==DASHED for layer in self.drawing.layers)):
            self.drawing.linetypes.remove(DASHED)
            self._created_linetype=False

    def undo(self,document):
        super().undo(document)
        self._remove_linetype()
