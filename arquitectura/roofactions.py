# SPDX-License-Identifier: GPL-3.0-or-later
"""Create independent native roof linework and optional paper-sized labels."""
from __future__ import annotations

from copy import deepcopy
import math

from ezdxf.entities import Line, MText

from core.commands import Command
from . import actions, annotations as annotation_data
from .roof_types import geometry as roof_geometry
from .textactions import TextStyleResource


ROOF_LAYER = "ARQ-CUBIERTAS"
ROOF_COLOR = 153
LABEL_LAYER, LABEL_COLOR = actions.LAYERS["label"]


def _check_layers(document, annotations):
    names = (ROOF_LAYER, LABEL_LAYER) if annotations else (ROOF_LAYER,)
    for name in names:
        if name in document.doc.layers and document.doc.layers.get(name).is_locked():
            raise ValueError("The roof destination layers must be unlocked.")


def _entities_in_drawing(drawing):
    for block in drawing.blocks:
        for entity in block:
            yield entity
            if entity.dxftype() == "INSERT":
                yield from entity.attribs


def _color_state(layer):
    """Presence matters: no true color is different from explicit RGB black."""
    return {name: deepcopy(layer.dxf.get(name)) for name in ("color", "true_color")
            if layer.dxf.hasattr(name)}


def _write_color_state(layer, state):
    for name in ("color", "true_color"):
        if name in state:
            layer.dxf.set(name, state[name])
        else:
            layer.dxf.discard(name)


def _restore_color_state(layer, state):
    current = _color_state(layer)
    try:
        _write_color_state(layer, state)
    except Exception:
        _write_color_state(layer, current)
        raise


def _apply_roof_color(layer):
    previous = _color_state(layer)
    try:
        # Layer.color preserves the negative on/off sign in DXF code 62.
        # An RGB override would otherwise hide the requested ACI color.
        layer.color = ROOF_COLOR
        layer.dxf.discard("true_color")
    except Exception:
        _write_color_state(layer, previous)
        raise
    return previous


class _Resources:
    def __init__(self, annotations):
        self.annotations = annotations
        self.text_style = TextStyleResource() if annotations else None
        self.layers = []
        self.appid = False
        self.roof_layer = None
        self.roof_color = None
        self.opening_factor = None
        self.opening_linetype_created = False

    def create(self, document):
        drawing = document.doc
        self.layers, self.appid = [], False
        self.roof_layer = self.roof_color = None
        self.opening_linetype_created = False
        if self.opening_factor is not None:
            from .slab_openings import LINETYPE
            if LINETYPE not in drawing.linetypes:
                self.opening_linetype_created = True
                f=self.opening_factor
                drawing.linetypes.new(LINETYPE,dxfattribs={'description':'Hueco de forjado - discontinuo','pattern':[.25/f,.15/f,-.10/f]})
        specifications = [(ROOF_LAYER, ROOF_COLOR)]
        if self.annotations:
            specifications.append((LABEL_LAYER, LABEL_COLOR))
        for name, color in specifications:
            if name not in drawing.layers:
                # Remember the intended creation before calling ezdxf: a
                # binding method can insert an object and then raise.
                self.layers.append(name)
                drawing.layers.add(name, color=color, lineweight=actions.LAYER_LINEWEIGHTS.get(name, -3))
        for name, _color in specifications:
            if name in drawing.layers:
                actions.apply_architecture_layer_lineweight(drawing, name)
        if ROOF_LAYER not in self.layers:
            self.roof_layer = drawing.layers.get(ROOF_LAYER)
            # Capture before any write, including a setter that writes and
            # then raises. Creation failure and normal undo share this state.
            self.roof_color = _color_state(self.roof_layer)
            _apply_roof_color(self.roof_layer)
        if not self.annotations:
            return None
        self.appid = annotation_data.APPID not in drawing.appids
        if self.appid:
            drawing.appids.add(annotation_data.APPID)
        return self.text_style.create(document)

    def check_color_target(self, document):
        if self.roof_layer is not None and (
                ROOF_LAYER not in document.doc.layers
                or document.doc.layers.get(ROOF_LAYER) is not self.roof_layer):
            raise ValueError("The roof layer is missing or has been replaced.")

    def undo(self, document):
        drawing = document.doc
        self.check_color_target(document)
        if self.roof_layer is not None:
            _restore_color_state(self.roof_layer, self.roof_color)
        if self.text_style is not None:
            self.text_style.undo(document)
        if self.appid:
            annotation_data.remove_unused_appid(document)
        used = {str(e.dxf.get("layer", "0")).casefold()
                for e in _entities_in_drawing(drawing)}
        used.add(str(drawing.header.get("$CLAYER", "0")).casefold())
        for name in reversed(self.layers):
            if name in drawing.layers and name.casefold() not in used:
                drawing.layers.remove(name)
        if self.opening_linetype_created:
            from .slab_openings import LINETYPE
            if LINETYPE in drawing.linetypes and not any(str(e.dxf.get('linetype','BYLAYER')).casefold()==LINETYPE.casefold() for e in _entities_in_drawing(drawing)) and not any(str(layer.dxf.get('linetype','CONTINUOUS')).casefold()==LINETYPE.casefold() for layer in drawing.layers):
                drawing.linetypes.remove(LINETYPE)


def _attributes(layer):
    return {"layer": layer, "color": 256, "linetype": "BYLAYER", "lineweight": -1}


def _line(segment):
    first, last = segment
    return Line.new(dxfattribs={**_attributes(ROOF_LAYER), "start": first, "end": last})


def _text_rotation(edge):
    first, last = edge
    angle = math.degrees(math.atan2(last[1] - first[1], last[0] - first[0])) % 360.
    if 90. < angle <= 270.:
        angle = (angle + 180.) % 360.
    return angle


def _snapshot(entity):
    return entity.doc, deepcopy(entity.dxfattribs()), deepcopy(entity.xdata)


def _restore_detached(drawing, entity, saved):
    old_doc, attributes, xdata = saved
    if old_doc is None and entity.doc is drawing:
        drawing.entitydb.discard(entity)
        entity.doc = None
    for key in tuple(entity.dxfattribs()):
        if key not in attributes:
            entity.dxf.discard(key)
    entity.dxf.update(attributes)
    entity.xdata = deepcopy(xdata)


class AddSlopedRoofCommand(Command):
    """One atomic insertion, with all native entity identities retained."""

    name = "Sloped roof"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, points, *, overhang=0., slope_percent=30.,
                 annotations=True, metres_per_unit=None, roof_type=4, direction=None, inclined_slab_m=0.,
                 holes=None, hatch=False, eave_slopes=None, level_mode="floor", level_offset_m=0., edge_profiles=(), inclined_edge_profiles=(), openings=None, mixed=None, straight_gable=False, tile_pattern=False):
        actions._check_modelspace(document)
        if not isinstance(annotations, bool):
            raise ValueError("Choose whether to draw roof slope arrows and labels.")
        _check_layers(document, annotations)
        from .roof_openings import INCLINED_SLAB,document_holes,hole_tags
        from .roof_plan_detail import DETAIL, HATCH, TILE_PATTERN, plan_detail
        hatch=hatch or tile_pattern
        points=tuple(points)
        from .selected_roof_holes import checked as checked_openings, cutout_rings, courtyards, slab_rings, support_only, tags as opening_tags
        if openings is not None and eave_slopes is None:
            raise ValueError("Los huecos propios requieren una cubierta por aleros.")
        self.openings=checked_openings(points,openings,inclined_slab_m)
        if self.openings is not None:
            holes=cutout_rings(self.openings)
        elif holes is None:
            holes=document_holes(document,points)
        if mixed is not None and self.openings is None:
            from .selected_roof_holes import Opening
            self.openings=checked_openings(points,tuple(Opening(h) for h in holes),inclined_slab_m)
        self.eave_slopes = None if eave_slopes is None else tuple(eave_slopes)
        from .selected_roof_dxf import LEVEL, validate_level
        level_mode,level_offset_m=validate_level(level_mode,level_offset_m)
        if straight_gable and (self.eave_slopes is None or mixed is not None):
            raise ValueError("Los dos faldones rectos requieren dos aleros y un forjado plano o inclinado.")
        if mixed is not None and (self.eave_slopes is None or not inclined_slab_m):
            raise ValueError("La cubierta mixta requiere aleros seleccionados y un espesor inclinado positivo.")
        if self.eave_slopes is None:
            self.geometry = roof_geometry(points, overhang=overhang, slope_percent=slope_percent,
                                          roof_type=roof_type, direction=direction, holes=holes)
        else:
            from .selected_roof_geometry import geometry
            from uuid import uuid4
            if direction is not None:
                raise ValueError('La dirección de los faldones se define al seleccionar los aleros.')
            if mixed is None:
                self.geometry = geometry(points, self.eave_slopes, holes=holes, overhang=overhang, courtyards=courtyards(self.openings), straight_gable=straight_gable)
            else:
                from .mixed_roof import geometry as mixed_geometry, soffit
                self.geometry = mixed_geometry(points,self.eave_slopes,mixed,annotation_data.unit_factor(document,metres_per_unit),inclined_slab_m,holes=holes,overhang=overhang,courtyards=courtyards(self.openings))
                soffit(self.geometry)
            self.roof_id = uuid4().hex
        self.annotations = annotations
        self.metres_per_unit = annotation_data.unit_factor(document, metres_per_unit)
        from .roof_slab_edges import checked as checked_edges, MARK as EDGE_MARK
        if (edge_profiles or inclined_edge_profiles) and self.eave_slopes is None:
            raise ValueError("Los bordes por tramo requieren una cubierta por aleros.")
        self.edge_profiles = checked_edges(self.geometry,edge_profiles,self.metres_per_unit,
                                           holes=None if self.openings is None else slab_rings(self.openings))
        from .inclined_slab_edges import checked as checked_inclined, profile_tags as inclined_profile_tags
        self.inclined_edge_profiles = checked_inclined(self.geometry,inclined_edge_profiles,self.metres_per_unit,inclined_slab_m)
        from .roof_hole_edges import checked as checked_hole_edges
        checked_hole_edges(self.geometry,self.openings,self.metres_per_unit,inclined_slab_m,self.inclined_edge_profiles)
        self._drawing = document.doc
        self.space(document)
        self._resources = _Resources(annotations)
        self._applied = self._ever_applied = False
        self.removed_handles = []

        eaves = self.geometry.eaves
        self.outline = tuple(_line((eaves[index], eaves[(index + 1) % len(eaves)]))
                             for index in range(len(eaves)))
        from .roof_elevations import APPID
        if not math.isfinite(inclined_slab_m) or not 0.<=inclined_slab_m<=2.:
            raise ValueError('Espesor de forjado inclinado entre 0 y 2 m.')
        for index,entity in enumerate(self.outline):
            tags = [(1000, "SLOPED"), (1070, roof_type), (1070, index)]
            if roof_type in (1, 2, 3):
                tags.append((1070, self.geometry.faces[-1 if roof_type == 3 else 0].index))
            tags.extend([(1040, self.geometry.slope_percent), (1040, self.geometry.overhang), (1011, (*self.geometry.points[index], 0.0))])
            if index==0: tags.extend(hole_tags(self.geometry.holes))
            if inclined_slab_m: tags.extend(((1000,INCLINED_SLAB),(1040,inclined_slab_m)))
            tags.extend(((1000,DETAIL),(1040,self.metres_per_unit)))
            if hatch:
                tags.append((1000,HATCH))
            if self.eave_slopes is not None:
                tags = [(1000, 'SELECTED_V1'), (1000, self.roof_id), (1070, index),
                        (1040, self.eave_slopes[index])]
                # 1011 is transformed together with its own perimeter edge.
                # Store support before HOLE_V1 (the legacy hole reader consumes 1011 after it).
                if self.geometry.overhang:
                    from .selected_roof_dxf import SUPPORT
                    tags.extend(((1000,SUPPORT),(1011,(*self.geometry.points[index],0.))))
                if straight_gable:
                    from .selected_roof_dxf import STRAIGHT_GABLE
                    tags.append((1000,STRAIGHT_GABLE))
                if index==0:
                    tags.extend(hole_tags(self.geometry.holes) if self.openings is None else opening_tags(self.openings))
                if inclined_slab_m: tags.extend(((1000,INCLINED_SLAB),(1040,inclined_slab_m)))
                tags.extend(((1000,DETAIL),(1040,self.metres_per_unit)))
                if hatch: tags.append((1000,HATCH))
            if tile_pattern:tags.append((1000,TILE_PATTERN))
            if mixed is not None:
                from .mixed_roof import edge_tags
                tags.extend(edge_tags(mixed,index))
            if level_mode!="floor" or level_offset_m:
                tags.extend(((1000,LEVEL),(1000,level_mode),(1040,level_offset_m)))
            if self.edge_profiles and self.edge_profiles[index] is not None:
                steps,setback=self.edge_profiles[index]
                tags.extend(((1000,EDGE_MARK),(1070,steps),(1040,setback)))
            if self.inclined_edge_profiles and self.inclined_edge_profiles[index] is not None:
                tags.extend(inclined_profile_tags(self.inclined_edge_profiles[index]))
            entity.set_xdata(APPID, tags)
        from .roofs import _edges
        self.lines = tuple(_line(segment) for segment in self.geometry.inner_segments + tuple(ab for ring in self.geometry.holes for ab in _edges(ring)))
        self.arrows = tuple(_line(segment) for segment in self.geometry.arrow_segments) if annotations else ()
        texts = []
        if annotations:
            height = annotation_data.text_height(document, self.metres_per_unit, text_type="body")
            for face in self.geometry.faces:
                if mixed is not None and self.geometry.face_slope(face)==0:
                    continue
                label = "TEJA CERAMICA\\PPTE: " + format(self.geometry.face_slope(face), ".12g").replace(".", ",") + " %"
                text = MText.new(dxfattribs={
                    **_attributes(LABEL_LAYER), "insert": face.label_point,
                    "char_height": height, "attachment_point": 5, "width": 0.,
                    "rotation": _text_rotation(face.edge),
                })
                text.text = label
                annotation_data.annotate_text(text, metres_per_unit=self.metres_per_unit, text_type="body")
                texts.append(text)
        self.texts = tuple(texts)
        trims,strokes=plan_detail(self.geometry,self.metres_per_unit,hatch=hatch,annotations=annotations,
                                  label_height=height if annotations else 0.,tile_pattern=tile_pattern)
        self.detail=tuple(_line(segment) for segment in trims+strokes)
        for line in self.detail[len(trims):]:
            line.dxf.color=9
            line.dxf.lineweight=9
        # Slab-only boundaries and optional crosses are plan annotations;
        # never part of the roof face graph or spatial projections.
        from .slab_openings import opening_diagonals, LINETYPE
        self.opening_support = tuple(_line(ab) for ring in support_only(self.openings or ()) for ab in _edges(ring))
        self.opening_crosses = tuple(_line(ab) for o in self.openings or () if o.crosses for ab in opening_diagonals(o.ring))
        if self.opening_support or self.opening_crosses:
            self._resources.opening_factor=self.metres_per_unit
        for line in self.opening_support + self.opening_crosses:
            line.dxf.color=9
            line.dxf.lineweight=9
            line.dxf.linetype=LINETYPE
        self.entities = self.outline + self.lines + self.arrows + self.texts + self.detail + self.opening_support + self.opening_crosses
        if self.eave_slopes is not None:
            for role, entities in (('structure',self.lines),('arrow',self.arrows),('label',self.texts),('detail',self.detail),
                                   ('opening_support',self.opening_support),('opening_cross',self.opening_crosses)):
                for entity in entities:
                    entity.set_xdata(APPID,[(1000,'SELECTED_PART_V1'),(1000,self.roof_id),(1000,role)])

    def _check_drawing(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Create the roof in its original Model drawing.")

    def _check_detached(self):
        for entity in self.entities:
            if (not entity.is_alive or entity.dxf.get("owner") is not None
                    or entity.doc not in (None, self._drawing)):
                raise ValueError("The roof entities are unavailable for this operation.")
            handle = entity.dxf.get("handle")
            if handle is not None and self._drawing.entitydb.get(handle) is not entity:
                raise ValueError("The roof entities are unavailable for this operation.")

    def do(self, document):
        self._check_drawing(document)
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        if not self._ever_applied:
            actions._check_modelspace(document)
            if document.current_space() is not self._space:
                raise ValueError("Create the roof in its original Model drawing.")
        _check_layers(document, self.annotations)
        self._check_detached()
        saved = tuple(_snapshot(entity) for entity in self.entities)
        dirty, revision = document.dirty, document.revision
        placed = []
        try:
            from .roof_elevations import APPID
            if APPID not in self._drawing.appids:
                self._drawing.appids.new(APPID)
            style = self._resources.create(document)
            if self.annotations:
                height = annotation_data.text_height(document, self.metres_per_unit, text_type="body")
                for text in self.texts:
                    text.dxf.style = style
                    text.dxf.char_height = height
            for entity in self.entities:
                placed.append(entity)
                self._space.add_entity(entity)
            if self.detail:
                from .roof_plan_detail import APPID as DETAIL_APPID
                if DETAIL_APPID not in self._drawing.appids:
                    self._drawing.appids.new(DETAIL_APPID)
                for line in self.detail:
                    line.set_xdata(DETAIL_APPID,[(1005,self.outline[0].dxf.handle)])
            from .axis_scene_dxf import read_scene
            from .roof_plan import sync_roof_plan
            sync_roof_plan(self._drawing,read_scene(self._drawing))
        except Exception:
            for entity in reversed(placed):
                if (entity.is_alive and entity.doc is self._drawing
                        and entity.dxf.get("owner") == self._space.block_record_handle):
                    self._space.unlink_entity(entity)
            for entity, state in zip(self.entities, saved):
                _restore_detached(self._drawing, entity, state)
            self._resources.undo(document)
            document._dirty, document.revision = dirty, revision
            raise
        self._applied = self._ever_applied = True
        self.removed_handles = []
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        self._check_drawing(document)
        self._resources.check_color_target(document)
        for entity in self.entities:
            if (not entity.is_alive or entity.doc is not self._drawing
                    or entity.dxf.get("owner") != self._space.block_record_handle):
                raise ValueError("The roof entities are unavailable for this operation.")
        removed = []
        dirty, revision = document.dirty, document.revision
        try:
            for entity in reversed(self.entities):
                removed.append(entity)
                self._space.unlink_entity(entity)
            self._resources.undo(document)
            from .axis_scene_dxf import read_scene
            from .roof_plan import sync_roof_plan
            sync_roof_plan(self._drawing,read_scene(self._drawing))
        except Exception:
            for entity in reversed(removed):
                if entity.is_alive and entity.dxf.get("owner") is None:
                    self._space.add_entity(entity)
            document._dirty, document.revision = dirty, revision
            raise
        self.removed_handles = [entity.dxf.handle for entity in self.entities]
        self._applied = False
        document.dirty = True


def add_sloped_roof(document, points, *, overhang=0., slope_percent=30.,
                    annotations=True, metres_per_unit=None, roof_type=4, direction=None, inclined_slab_m=0.,
                    hatch=False):
    """Prepare a standalone 2D roof; the source footprint is never adopted."""
    return AddSlopedRoofCommand(
        document, points, overhang=overhang, slope_percent=slope_percent,
        annotations=annotations, metres_per_unit=metres_per_unit, roof_type=roof_type, direction=direction,
        inclined_slab_m=inclined_slab_m, hatch=hatch,
    )


class UpdateRoofLayerColorCommand(Command):
    """Set only an existing roof layer's displayed color, with exact undo."""

    name = "Update roof layer color"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document):
        if document is None or getattr(document, "doc", None) is None:
            raise ValueError("Open a drawing first.")
        if ROOF_LAYER not in document.doc.layers:
            raise ValueError("The roof layer does not exist.")
        self._drawing = document.doc
        self.layer = document.doc.layers.get(ROOF_LAYER)
        if self.layer.is_locked():
            raise ValueError("The roof layer is locked.")
        self._previous = None
        self._applied = False

    def _check_target(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Update the roof layer color in its original drawing.")
        if (ROOF_LAYER not in self._drawing.layers
                or self._drawing.layers.get(ROOF_LAYER) is not self.layer):
            raise ValueError("The roof layer is missing or has been replaced.")

    def do(self, document):
        self._check_target(document)
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        if self.layer.is_locked():
            raise ValueError("The roof layer is locked.")
        dirty, revision = document.dirty, document.revision
        try:
            previous = _apply_roof_color(self.layer)
        except Exception:
            document._dirty, document.revision = dirty, revision
            raise
        self._previous = previous
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        self._check_target(document)
        dirty, revision = document.dirty, document.revision
        try:
            _restore_color_state(self.layer, self._previous)
        except Exception:
            document._dirty, document.revision = dirty, revision
            raise
        self._applied = False
        document.dirty = True


def update_roof_layer_color(document):
    """Return a color-only command, or None if no existing layer needs it.

    Missing layers are never created; locked layers are rejected. Visibility,
    printing, line properties and the drawing entities stay intact.
    """
    if document is None or getattr(document, "doc", None) is None:
        raise ValueError("Open a drawing first.")
    if ROOF_LAYER not in document.doc.layers:
        return None
    layer = document.doc.layers.get(ROOF_LAYER)
    if layer.is_locked():
        raise ValueError("The roof layer is locked.")
    if abs(layer.dxf.color) == ROOF_COLOR and not layer.dxf.hasattr("true_color"):
        return None
    return UpdateRoofLayerColorCommand(document)


# Backward-compatible Python entry points, without a second visible tool.
AddHippedRoofCommand = AddSlopedRoofCommand
add_hipped_roof = add_sloped_roof
