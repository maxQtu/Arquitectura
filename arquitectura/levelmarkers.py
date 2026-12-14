# SPDX-License-Identifier: GPL-3.0-or-later
"""Fixed-value architectural level markers on a selected horizontal datum.

Each marker is a native DXF INSERT containing a horizontal rule, an outlined
inverted triangle and an MTEXT label. The height is measured ONCE on insertion.
Moving, copying or mirroring the INSERT never re-measures the level.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import uuid

from core.commands import Command

from . import actions, annotations
from .geometry import point2
from .textactions import TextStyleResource

LAYER = "ARQ-COTAS"
DEFAULT_COLOR = 8
BLOCK_PREFIX = "ARQ_NIVEL_"
APPID = "INGECAD_ARQ_LEVEL"
MARKER = "scale-v1"
MAX_COORD = 1.0e10


def _point(point):
    p = point2(point)
    if any(abs(value) > MAX_COORD for value in p):
        raise ValueError("Las coordenadas de la cota de nivel son demasiado grandes.")
    return p


def horizontal_datum(document, entity):
    """Read an actual model-space horizontal LINE, not an XREF/block proxy."""
    actions._check_modelspace(document)
    space = document.current_space()
    if (entity is None or not getattr(entity, "is_alive", False)
            or entity.dxftype() != "LINE" or entity.doc is not document.doc
            or entity.dxf.get("owner") != space.block_record_handle
            or not entity.dxf.get("handle")
            or document.doc.entitydb.get(entity.dxf.handle) is not entity):
        raise ValueError("Selecciona una linea horizontal del dibujo actual.")
    start, end = entity.dxf.start, entity.dxf.end
    values = (float(start.x), float(start.y), float(start.z),
              float(end.x), float(end.y), float(end.z))
    if not all(math.isfinite(value) and abs(value) <= MAX_COORD for value in values):
        raise ValueError("La linea de referencia no tiene coordenadas validas.")
    dx = values[3] - values[0]
    dy = values[4] - values[1]
    if (abs(dx) <= 1e-9 or abs(dy) > max(1e-9, abs(dx) * 1e-8)
            or abs(values[2]) > 1e-8 or abs(values[5]) > 1e-8):
        raise ValueError("La referencia debe ser una LINE paralela al eje X.")
    return (values[1] + values[4]) / 2.0


def level_text(y, datum_y, metres_per_unit):
    """Format a frozen level in metres, with ±0.00 for the datum."""
    try:
        y, datum_y, factor = float(y), float(datum_y), float(metres_per_unit)
        metres = math.fsum((y, -datum_y)) * factor
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("No se puede medir la cota de nivel.") from exc
    if (not all(math.isfinite(value) for value in (y, datum_y, factor, metres))
            or factor <= 0.0 or abs(metres) >= MAX_COORD):
        raise ValueError("No se puede medir la cota de nivel.")
    if round(metres, 2) == 0:
        return "±0.00"
    return f"{metres:+.2f}"


def symbol_geometry(document, metres_per_unit):
    """Local coordinates for a marker whose triangle tip is at the clicked point.

    The outline is scaled in paper millimetres like ARCHTEXT and ARCHDIMENSION.
    There is intentionally no reference to the datum in the generated block.
    """
    return _symbol_geometry(_paper_units(document,metres_per_unit))


def _paper_units(document, factor):
    factor = annotations.metres_per_unit(document,factor)
    units = annotations.working_scale(document) / (1000.0 * factor)
    if not math.isfinite(units) or not 0 < units < MAX_COORD / 8:
        raise ValueError("La escala no permite crear una cota de nivel valida.")
    return units


def _symbol_geometry(units):
    # 9 mm top rule, 2.2 mm triangular width and 1.8 mm drop.
    left = (-1.1 * units, 1.8 * units)
    right = (8.0 * units, 1.8 * units)
    shoulders = ((-1.1 * units, 1.8 * units), (1.1 * units, 1.8 * units))
    tip = (0.0, 0.0)
    text_height = 2.25 * units
    # MTEXT attachment 1 is top-left; position above the horizontal rule.
    text_insert = (2.25 * units, 4.35 * units)
    return (left, right), ((shoulders[0], tip), (tip, shoulders[1])), text_insert, text_height


def _tags(entity):
    return tuple((tag.code,tag.value) for tag in entity.get_xdata(APPID)) if entity.has_xdata(APPID) else ()


def _scale_values(entity):
    return tuple(float(entity.dxf.get(axis,1.)) for axis in ("xscale","yscale","zscale"))


def _locked(drawing,entity):
    layer=entity.dxf.layer
    return layer in drawing.layers and drawing.layers.get(layer).is_locked()


def _legacy_units(drawing,name):
    """Recognize the exact native block geometry used before scale tagging."""
    suffix=name[len(BLOCK_PREFIX):]
    if len(suffix)!=32 or any(c not in "0123456789ABCDEF" for c in suffix.upper()):
        return None
    block=drawing.blocks.get(name)
    if block is None or len(block)!=4 or any(block.block.dxf.base_point):
        return None
    lines=list(block.query("LINE"))
    text=list(block.query("MTEXT"))
    if len(lines)!=3 or len(text)!=1:
        return None
    units=text[0].dxf.char_height/2.25
    if not math.isfinite(units) or units<=0.:
        return None
    rule,sides,position,_=_symbol_geometry(units)
    def near(a,b):
        return math.dist(tuple(a),(*b,0.))<=units*1e-7
    if not near(text[0].dxf.insert,position):
        return None
    if all(any((near(e.dxf.start,a) and near(e.dxf.end,b)) or
               (near(e.dxf.start,b) and near(e.dxf.end,a)) for e in lines)
           for a,b in (rule,*sides)):
        return units
    return None


@dataclass(frozen=True)
class LevelScaleChange:
    entity: object
    name: str
    layer: str
    old_scales: tuple
    old_tags: tuple
    scales: tuple
    tags: tuple


@dataclass
class LevelScalePlan:
    drawing: object
    scale: float
    changes: tuple
    warnings: tuple
    created_appid: bool = False


def level_scale_plan(document, *, legacy_scale=None, _candidates=None):
    drawing=document.doc
    scale=annotations.working_scale(document)
    from .tools import _scale_from_header
    default_factor=_scale_from_header(document)
    changes,warnings=[],[]
    candidates = drawing.modelspace().query("INSERT") if _candidates is None else _candidates.inserts()
    for entity in candidates:
        name=entity.dxf.name
        old_tags=_tags(entity)
        if old_tags:
            if len(old_tags)!=3 or old_tags[0]!=(1000,MARKER) or any(code!=1040 for code,_ in old_tags[1:]):
                continue
            factor,previous=(value for _,value in old_tags[1:])
        elif name.upper().startswith(BLOCK_PREFIX):
            previous=_legacy_units(drawing,name)
            if previous is None:
                continue
            factor=default_factor if default_factor is not None else (legacy_scale or scale)/(1000.*previous)
        else:
            continue
        if not math.isfinite(previous) or previous<=0.:
            continue
        try:
            target=_paper_units(document,factor)
        except ValueError:
            continue
        if old_tags and math.isclose(target,previous,rel_tol=1e-12):
            continue
        if _locked(drawing,entity):
            warnings.append("Hay cotas de nivel en capas bloqueadas que no se han podido ajustar a la escala.")
            continue
        old_scales=_scale_values(entity)
        new_scales=tuple(value*(target/previous) for value in old_scales)
        if not all(math.isfinite(value) and value!=0. for value in new_scales):
            continue
        changes.append(LevelScaleChange(entity,name,entity.dxf.layer,old_scales,old_tags,new_scales,
                                       ((1000,MARKER),(1040,factor),(1040,target))))
    return LevelScalePlan(drawing,scale,tuple(changes),tuple(dict.fromkeys(warnings)))


def _write_scale(entity,values,tags):
    for axis,value in zip(("xscale","yscale","zscale"),values):
        setattr(entity.dxf,axis,value)
    if tags:
        entity.set_xdata(APPID,tags)
    elif entity.has_xdata(APPID):
        entity.discard_xdata(APPID)


def _clean_appid(drawing):
    if APPID in drawing.appids and not any(
            entity.has_xdata(APPID) for block in drawing.blocks for entity in block):
        drawing.appids.remove(APPID)


def apply_level_scales(document,plan):
    drawing=document.doc
    owner=drawing.modelspace().block_record_handle
    if drawing is not plan.drawing or annotations.working_scale(document)!=plan.scale or any(
            not c.entity.is_alive or c.entity.dxf.get("owner")!=owner or c.entity.dxf.layer!=c.layer
            or c.entity.dxf.name!=c.name or _tags(c.entity)!=c.old_tags
            or _scale_values(c.entity)!=c.old_scales or _locked(drawing,c.entity) for c in plan.changes):
        raise ValueError("Las cotas de nivel han cambiado antes de ajustar su escala.")
    if not plan.changes:
        return ()
    applied=[]
    try:
        if APPID not in drawing.appids:
            drawing.appids.add(APPID)
            plan.created_appid=True
        for change in plan.changes:
            applied.append(change)
            _write_scale(change.entity,change.scales,change.tags)
    except Exception:
        for change in reversed(applied):
            _write_scale(change.entity,change.old_scales,change.old_tags)
        if plan.created_appid:
            _clean_appid(drawing)
        raise
    document.dirty=True
    return tuple(change.entity for change in applied)


def restore_level_scales(document,plan):
    for change in reversed(plan.changes):
        if change.entity.is_alive:
            _write_scale(change.entity,change.old_scales,change.old_tags)
    if plan.created_appid:
        _clean_appid(document.doc)


class AddLevelMarkerCommand(Command):
    """One independent Undo step per point, and a movable single INSERT."""
    name = "Cota de nivel"
    needs_regen = True
    touches_blocks = True

    def __init__(self, document, position, datum_y, metres_per_unit):
        actions._check_modelspace(document)
        self.position = _point(position)
        self.datum_y = float(datum_y)
        self.factor = annotations.metres_per_unit(document, metres_per_unit)
        self.label = level_text(self.position[1], self.datum_y, self.factor)
        self._paper_units = _paper_units(document,self.factor)
        self.geometry = _symbol_geometry(self._paper_units)
        self._drawing = document.doc
        self.block_name = BLOCK_PREFIX + uuid.uuid4().hex.upper()
        self.entity = None
        self._style = TextStyleResource()
        self._created_layer = False
        self._created_appid = False
        self._applied = False
        self.space(document)
        self._check_layer(document)

    @staticmethod
    def _check_layer(document):
        if LAYER in document.doc.layers and document.doc.layers.get(LAYER).is_locked():
            raise ValueError("La capa ARQ-COTAS esta bloqueada.")

    def _create_block(self, document, style):
        block = document.doc.blocks.new(self.block_name)
        # BYBLOCK inside the definition inherits the layer/color of the INSERT.
        attrs = {"layer": "0", "color": 0}
        rule, sides, text_insert, height = self.geometry
        block.add_line(*rule, dxfattribs=attrs)
        for start, end in sides:
            block.add_line(start, end, dxfattribs=attrs)
        block.add_mtext(self.label, dxfattribs={
            **attrs, "insert": text_insert, "char_height": height,
            "attachment_point": 1, "width": 0, "style": style,
        })

    def _clean_block(self, document):
        if self.block_name not in document.doc.blocks:
            return
        for block in document.doc.blocks:
            for entity in block:
                if entity.dxftype() == "INSERT" and entity.dxf.name == self.block_name:
                    return
        document.doc.blocks.delete_block(self.block_name, safe=False)

    def _clean_layer(self, document):
        if not self._created_layer or LAYER not in document.doc.layers:
            return
        if document.doc.header.get("$CLAYER", "0") == LAYER:
            return
        for block in document.doc.blocks:
            if any(entity.dxf.get("layer", "0") == LAYER for entity in block):
                return
        document.doc.layers.remove(LAYER)
        self._created_layer = False

    def do(self, document):
        if document.doc is not self._drawing or self._applied:
            raise ValueError("Esta cota ya esta insertada o pertenece a otro dibujo.")
        actions._check_modelspace(document)
        self._check_layer(document)
        space = self.space(document)
        old_dirty, old_revision = document.dirty, document.revision
        self._created_layer = False
        self._created_appid = APPID not in document.doc.appids
        try:
            if LAYER not in document.doc.layers:
                document.doc.layers.add(LAYER, color=DEFAULT_COLOR,
                                        lineweight=actions.LAYER_LINEWEIGHTS.get(LAYER, -3))
                self._created_layer = True
            style = self._style.create(document)
            if self.block_name not in document.doc.blocks:
                self._create_block(document, style)
            if self._created_appid:
                document.doc.appids.add(APPID)
            if self.entity is not None and self.entity.is_alive:
                space.add_entity(self.entity)
            else:
                self.entity = space.add_blockref(self.block_name, self.position,
                                                 dxfattribs={"layer": LAYER, "color": 256})
                self.entity.set_xdata(APPID,((1000,MARKER),(1040,self.factor),(1040,self._paper_units)))
        except Exception:
            if (self.entity is not None and self.entity.is_alive
                    and self.entity.dxf.get("owner") == space.block_record_handle):
                space.unlink_entity(self.entity)
            self._clean_block(document)
            if self._created_appid:
                _clean_appid(document.doc)
            self._style.undo(document)
            self._clean_layer(document)
            document.dirty, document.revision = old_dirty, old_revision
            raise
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        if document.doc is not self._drawing:
            raise ValueError("La cota pertenece a otro dibujo.")
        space = self.space(document)
        if (self.entity is None or not self.entity.is_alive
                or self.entity.dxf.get("owner") != space.block_record_handle):
            raise ValueError("La cota ya no esta disponible para deshacer.")
        self.removed_handles = [self.entity.dxf.handle]
        space.unlink_entity(self.entity)
        self._clean_block(document)
        if self._created_appid:
            _clean_appid(document.doc)
        self._style.undo(document)
        self._clean_layer(document)
        self._applied = False
        document.dirty = True
