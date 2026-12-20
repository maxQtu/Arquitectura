# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit 2D drafting helpers. No spatial model, links or observers."""
from __future__ import annotations
from .textos import _t

from dataclasses import dataclass
import math

from core.commands import Command
from ezdxf.math import Matrix44
from ezdxf.entities import Line

from . import helplines
from .actions import _check_modelspace
from .dimensions import _point
from .dimension_chains import Axis, ordered_points
from .opening_levels import validate_levels

GUIDE_LAYER = 'ARQ-LINEAS DE AYUDA - FACHADAS'
GUIDE_APPID = 'INGECAD_ARQ_ELEV_GUIDE'
GUIDE_MARKER = 'ELEVATION_2D_V1'
ELEV_LAYER = 'ARQ-ALZADO-2D'
OPEN_LAYER = 'ARQ-CARPINTERIAS-ALZADO-2D'
MAX_GUIDES = 501


def projection_stations(axis, points):
    return tuple(axis.coordinates(p)[0] for p in ordered_points(axis, points))


def projection_placements(axis, stations, origin=None):
    """Direct perpendicular projection, or developed horizontal elevation.

    In the developed case the supplied origin represents station zero and
    positive stations follow the order of the two facade-axis picks.
    """
    if origin is None:
        return tuple((axis.point(s), axis.n) for s in stations)
    x, y = _point(origin)
    return tuple(((x+s, y), (0., 1.)) for s in stations)


def level_placements(origin, values, factor):
    x, y = _point(origin)
    factor = float(factor)
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError('Unidades de dibujo no válidas.')
    values = tuple(float(v) for v in values)
    if not values or len(values)>MAX_GUIDES or not all(math.isfinite(v) for v in values):
        raise ValueError('Indica entre 1 y 501 cotas de nivel válidas.')
    return tuple(((x, y+v/factor), (1., 0.)) for v in sorted(set(values)))


def is_projection_guide(entity):
    if not helplines.is_help_entity(entity) or not entity.has_xdata(GUIDE_APPID):
        return False
    try:
        return tuple(t.value for t in entity.get_xdata(GUIDE_APPID)) == (GUIDE_MARKER,)
    except (ValueError, TypeError, AttributeError):
        return False


class ProjectionGuides(helplines._AddHelpLinesCommand):
    """Native guide batch in the existing facade guide group, marked for clear."""
    def __init__(self, document, placements):
        placements = tuple(placements)
        if not placements or len(placements)>MAX_GUIDES:
            raise ValueError('Selecciona entre 1 y 501 líneas de proyección.')
        super().__init__(document, placements, 'Auxiliares de alzado 2D', layer=GUIDE_LAYER)
        for entity in self.entities:
            entity.set_xdata(GUIDE_APPID, [(1000, GUIDE_MARKER)])

    def _ensure_resources(self, document):
        # Respect an explicitly printable existing group rather than silently
        # altering a user's layer. New/legacy guide groups use native defaults.
        drawing = document.doc
        if GUIDE_LAYER in drawing.layers:
            layer = drawing.layers.get(GUIDE_LAYER)
            if layer.has_xdata(helplines._HELP_PLOT_APPID) and layer.dxf.get('plot', 1):
                raise ValueError('Desactiva Imprimir en la capa de auxiliares de Fachadas.')
        super()._ensure_resources(document)
        if GUIDE_APPID not in drawing.appids:
            drawing.appids.add(GUIDE_APPID)


def clear_guides(document):
    _check_modelspace(document)
    entities = [e for e in document.doc.modelspace() if is_projection_guide(e)]
    return helplines.DeleteHelpLinesCommand(document, entities=entities) if entities else None


def _rectangle(x1, y1, x2, y2):
    return (((x1,y1),(x2,y1)), ((x2,y1),(x2,y2)),
            ((x2,y2),(x1,y2)), ((x1,y2),(x1,y1)))


def opening_segments(left, right, sill, height, factor, kind='window', leaves=2):
    """Jambs define width, first point defines floor; physical heights in m.

    These are intentionally schematic 2D symbols, not catalogue solids.
    """
    left, right = _point(left), _point(right)
    sill, height = validate_levels(sill, height)
    factor=float(factor)
    if sill is None or not math.isfinite(factor) or factor<=0:
        raise ValueError('Indica la altura y el antepecho en metros.')
    if kind not in ('door','window','opening') or leaves not in (1,2):
        raise ValueError('Tipo de alzado no válido.')
    x1,x2=sorted((left[0],right[0])); y1=left[1]+sill/factor; y2=y1+height/factor
    if x2-x1 <= max(1e-6/factor, 4*max(math.ulp(x1),math.ulp(x2))) or y2<=y1:
        raise ValueError('Indica dos jambas distintas.')
    segments=list(_rectangle(x1,y1,x2,y2))
    if kind!='opening':
        inset=min(.045/factor,(x2-x1)/6,(y2-y1)/6)
        segments.extend(_rectangle(x1+inset,y1+inset,x2-inset,y2-inset))
        if leaves==2:
            mid=(x1+x2)/2
            segments.append(((mid,y1+inset),(mid,y2-inset)))
        if kind=='door':
            y=y1+(y2-y1)*.45
            x=x2-(x2-x1)*.18
            segments.append(((x,y),(x+(x2-x1)*.08,y)))
    return tuple(segments)


def slab_segments(first, second, thickness, factor, above=False):
    a,b=_point(first),_point(second)
    thickness=float(thickness); factor=float(factor)
    if not math.isfinite(thickness) or not math.isfinite(factor) or thickness<=0 or factor<=0:
        raise ValueError('Indica un canto de forjado positivo en metros.')
    x1,x2=sorted((a[0],b[0])); other=a[1]+thickness/factor*(1 if above else -1)
    if x2-x1<=max(1e-6/factor,4*max(math.ulp(x1),math.ulp(x2))) or other==a[1]:
        raise ValueError('Indica dos extremos horizontales distintos.')
    return _rectangle(x1,min(a[1],other),x2,max(a[1],other))


class ElevationLines(Command):
    """Atomic native LINE batch on a printable layer; pinned modelspace."""
    name='Dibujo de alzado 2D'
    allowed_layers=(ELEV_LAYER, OPEN_LAYER)
    needs_regen=True
    touches_blocks=False

    def __init__(self, document, segments, layer=ELEV_LAYER):
        _check_modelspace(document)
        if layer not in self.allowed_layers:
            raise ValueError('Capa de alzado inválida.')
        self._drawing=document.doc
        self.layer=layer
        self.space(document)
        self._check_layer(document)
        self.entities=[]
        for a,b in segments:
            a,b=_point(a),_point(b)
            if a==b:
                raise ValueError('Segmento de alzado nulo.')
            entity=Line.new(dxfattribs={'start':a,'end':b,'layer':layer,
                            'color':256,'linetype':'BYLAYER','lineweight':-1})
            self.entities.append(entity)
        if not self.entities:
            raise ValueError('No hay geometría de alzado.')
        self._created_layer=False
        self._applied=False
        self._executed=False

    def _check_layer(self, document):
        if self.layer in document.doc.layers:
            layer=document.doc.layers.get(self.layer)
            if layer.is_locked() or layer.is_off() or layer.is_frozen():
                raise ValueError(_t('Capa no editable: {a0}.', a0=self.layer))

    def _release_layer(self, document):
        if self._created_layer and self.layer in document.doc.layers:
            if (document.doc.header.get('$CLAYER','0').casefold()!=self.layer.casefold()
                    and not any(e.dxf.get('layer','0').casefold()==self.layer.casefold()
                                for block in document.doc.blocks for e in block)):
                document.doc.layers.remove(self.layer)
                self._created_layer=False

    def do(self, document):
        if document.doc is not self._drawing or self._applied:
            raise ValueError('La operación pertenece a otro dibujo o ya está aplicada.')
        if not self._executed:
            _check_modelspace(document)
        self._check_layer(document)
        space=self.space(document)
        if any(not e.is_alive or e.dxf.get('owner') is not None or e.doc not in (None,self._drawing)
               for e in self.entities):
            raise ValueError('La geometría ya no está disponible.')
        added=[]
        try:
            if self.layer not in document.doc.layers:
                document.doc.layers.add(self.layer,color=7,plot=True)
                self._created_layer=True
            for e in self.entities:
                space.add_entity(e);added.append(e)
        except Exception:
            for e in reversed(added):space.unlink_entity(e)
            self._release_layer(document)
            raise
        self._executed=self._applied=True
        document.dirty=True

    def undo(self, document):
        if not self._applied:return
        if document.doc is not self._drawing:
            raise ValueError('La operación pertenece a otro dibujo.')
        space=self.space(document)
        if any(not e.is_alive or e.dxf.get('owner')!=space.block_record_handle for e in self.entities):
            raise ValueError('La geometría ya no está disponible.')
        removed=[]
        try:
            for e in self.entities:
                space.unlink_entity(e);removed.append(e)
        except Exception:
            for e in removed:space.add_entity(e)
            raise
        self.removed_handles=[e.dxf.handle for e in self.entities]
        self._release_layer(document)
        self._applied=False
        document.dirty=True


@dataclass(frozen=True)
class OpeningReference:
    width:float  # host drawing units
    sill:float   # equivalent host physical metres
    height:float
    kind:str


def pick_opening(document, point, tolerance, host_factor):
    """Read explicit height metadata of the nearest tagged straight opening.

    Native source or attached (including nested) DXF; no symbol explosion.
    Width follows the placement scale, heights follow a uniform scale only.
    Ambiguous hits, missing heights, corner/custom/legacy untagged symbols
    are not guessed. The caller can draw these manually.
    """
    from .axis_scene_dxf import projection_opening_id, read_scene
    from .axis_walls import AxisWall
    from .dimension_xrefs import placed_drawings, visible, _segment_distance
    from .tools import _scale_from_header
    point=_point(point); tolerance=float(tolerance)
    if not math.isfinite(tolerance) or tolerance<0:
        raise ValueError('Tolerancia de selección inválida.')
    tolerance=max(tolerance,4*max(math.ulp(v) for v in point),1e-12)
    epsilon=max(tolerance*1e-7,4*max(math.ulp(v) for v in point))
    best=None;ambiguous=False
    def drawings():
        yield document,Matrix44(),()
        for e in document.doc.modelspace().query('INSERT'):
            yield from placed_drawings(document,e)
    for instance,(source,matrix,rules) in enumerate(drawings()):
        hidden=getattr(source,'_isolated_hidden',()) or ()
        for e in source.doc.modelspace().query('LINE'):
            if e.dxf.get('handle') in hidden or not e.has_xdata('INGECAD_ARCH_AXIS_VIEW'):
                continue
            ident=projection_opening_id(e)
            if not ident or not visible(source.doc,e,rules):continue
            a,b=matrix.transform(e.dxf.start),matrix.transform(e.dxf.end)
            if (abs(a.z)>1e-9 or abs(b.z)>1e-9
                    or not all(math.isfinite(v) for v in (*a,*b))):continue
            dist=_segment_distance(point,a,b)
            if dist>tolerance:continue
            key=instance,ident
            if best is None or dist<best[0]-epsilon:
                best=(dist,key,source,matrix,ident);ambiguous=False
            elif abs(dist-best[0])<=epsilon and key!=best[1]:ambiguous=True
    if best is None or ambiguous:
        raise ValueError('Selecciona un trazo inequívoco de una carpintería inteligente.')
    _,_,source,matrix,ident=best
    scene=read_scene(source.doc);opening=scene.openings.get(ident)
    if opening is None or opening.custom_model or opening.sill_m is None or opening.height_m is None:
        raise ValueError('No hay cotas de altura explícitas para este hueco. Usa Carpintería en alzado.')
    wall=next((w for w in scene.walls if w.wall_id==opening.wall_id),None)
    if not isinstance(wall,AxisWall):
        raise ValueError('Usa Carpintería en alzado para huecos especiales o curvos.')
    u=matrix.transform_direction((1,0,0));v=matrix.transform_direction((0,1,0))
    scale=u.magnitude
    if (scale<=0 or not math.isclose(scale,v.magnitude,rel_tol=1e-8,abs_tol=0)
            or abs(u.dot(v))>1e-8*scale*scale):
        raise ValueError('Escala no uniforme: introduce las medidas de alzado manualmente.')
    # Width is in source drawing units. Convert physical height through the
    # same uniform placement scale; this also handles mm -> m attachments.
    source_factor=host_factor if source is document else _scale_from_header(source)
    if source_factor is None:
        raise ValueError('El DXF emplazado no tiene unidades definidas. Usa Carpintería en alzado.')
    ratio=scale*host_factor/source_factor
    sill,height=opening.sill_m*ratio,opening.height_m*ratio
    validate_levels(sill,height)
    return OpeningReference(opening.width*scale,sill,height,opening.kind)
