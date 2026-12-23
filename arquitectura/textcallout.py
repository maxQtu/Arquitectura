# SPDX-License-Identifier: GPL-3.0-or-later
"""Linked Architecture text callouts: one leader, marker, MTEXT and fitted frame.

The callout is made of normal DXF entities. Cross-referenced XDATA prevents
an edited copy or unrelated polyline from ever resizing the original frame.
"""
from __future__ import annotations

import json
import math
import uuid

from ezdxf.entities import Circle, Line, LWPolyline, Solid
from ezdxf.tools.text_size import mtext_size
from core.commands import Command

from . import actions, annotations, textactions
from .geometry import point2

APPID = "INGECAD_ARQ_CALLOUT"
SCHEMA = 1
PADDING_RATIO = 0.30  # relative to ARCHTEXT's 2.25 mm on paper
DOT_RADIUS_RATIO = 0.09
DOT_SEGMENTS = 16  # small circular fan of DXF SOLIDs, no HATCH visibility dependency
MAX_BOX_SIZE = 1.0e9


def _point(value):
    result = point2(value)
    if not all(math.isfinite(float(n)) and abs(float(n)) < MAX_BOX_SIZE for n in result):
        raise ValueError("Los puntos de la llamada deben ser finitos y válidos.")
    return tuple(float(n) for n in result)


def _length(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _metadata(entity):
    if entity is None or not getattr(entity, "is_alive", False):
        return None
    try:
        value = json.loads("".join(v for k, v in entity.get_xdata(APPID) if k == 1000))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    except Exception:
        return None
    return value if (isinstance(value, dict) and value.get("schema") == SCHEMA) else None


def _tag(entity, payload):
    entity.set_xdata(APPID, [(1000, json.dumps({"schema": SCHEMA, **payload},
                                               separators=(",", ":"), ensure_ascii=True))])


def is_callout_text(entity):
    data = _metadata(entity)
    return bool(entity is not None and entity.dxftype() == "MTEXT" and data
                and data.get("role") == "text")


def _owner_entities(document, owner):
    for block in document.doc.blocks:
        if block.block_record_handle == owner:
            return tuple(block)
    return ()


def linked_frame(document, text):
    """Return the exact owning frame, or fail closed on stale/copied handles.

    Regenerating a view DXF imports the callout through xref loading,
    which renumbers every handle; the cross-referenced handles in the
    metadata then point nowhere.  In that case the frame is relocated
    by its unique id in the same space, and only when exactly one
    candidate carries it: a duplicated copy stays ambiguous and fails
    closed, so it can never resize the original frame.
    """
    if not is_callout_text(text) or text.doc is not document.doc:
        raise ValueError("Selecciona el texto de una llamada válida.")
    data = _metadata(text)
    frame = document.doc.entitydb.get(data.get("frame"))
    marker = _metadata(frame)
    if (frame is None or not frame.is_alive or frame.dxftype() != "LWPOLYLINE"
            or marker is None or marker.get("role") != "frame"
            or marker.get("text") != text.dxf.get("handle")
            or marker.get("uid") != data.get("uid")
            or frame.dxf.get("owner") != text.dxf.get("owner")
            or len(frame) != 4 or not frame.closed):
        candidates = [entity for entity in _owner_entities(
                          document, text.dxf.get("owner"))
                      if entity.dxftype() == "LWPOLYLINE"
                      and len(entity) == 4 and entity.closed
                      and (meta := _metadata(entity)) is not None
                      and meta.get("role") == "frame"
                      and meta.get("uid") == data.get("uid")]
        if len(candidates) != 1:
            raise ValueError("El marco de la llamada no está disponible o se copió por separado.")
        frame = candidates[0]
    layer = frame.dxf.get("layer", "0")
    if layer not in document.doc.layers or document.doc.layers.get(layer).is_locked():
        raise ValueError("La capa del recuadro no está disponible para editar.")
    return frame


def text_from_frame(document, frame):
    """Resolve only a verified frame/text pair for frame double-click editing."""
    data = _metadata(frame)
    if (frame is None or frame.dxftype() != "LWPOLYLINE" or data is None
            or data.get("role") != "frame"):
        return None
    text = document.doc.entitydb.get(data.get("text"))
    if text is None or not is_callout_text(text):
        # Handles renumbered by a view regeneration: relocate by uid.
        candidates = [entity for entity in _owner_entities(
                          document, frame.dxf.get("owner"))
                      if is_callout_text(entity)
                      and _metadata(entity).get("uid") == data.get("uid")]
        if len(candidates) != 1:
            return None
        text = candidates[0]
    try:
        return text if linked_frame(document, text) is frame else None
    except (ValueError, KeyError, AttributeError):
        return None


def _rendered_bounds(document, text):
    """Prefer canvas glyph bounds; fall back to ezdxf's MTEXT font metrics.

    The fallback is also needed in headless validation, without Qt. Neither
    approach modifies the drawing, nor rasterises text as a HATCH.
    """
    try:
        from .textalign import text_bounds
        bounds = text_bounds(document, text)
        if (len(bounds) == 4 and all(math.isfinite(v) for v in bounds)
                and bounds[2] > bounds[0] and bounds[3] > bounds[1]):
            return tuple(float(v) for v in bounds)
    except (ImportError, ValueError, RuntimeError, TypeError, AttributeError, OSError):
        pass
    size = mtext_size(text)
    width, height = float(size.total_width), float(size.total_height)
    pos = text.dxf.insert
    if not all(math.isfinite(v) and 0 < v < MAX_BOX_SIZE for v in (width, height)):
        raise ValueError("El texto no se puede medir para ajustar su marco.")
    # Attachment 1 is top-left; MTEXT grows toward the bottom and right.
    return float(pos.x), float(pos.y) - height, float(pos.x) + width, float(pos.y)


def frame_points(document, text, anchor):
    """Move text to a bottom-left padded inset; return fitted frame vertices."""
    anchor = _point(anchor)
    height = float(text.dxf.char_height)
    if not math.isfinite(height) or height <= 0:
        raise ValueError("La altura del texto debe ser mayor que cero.")
    pad = height * PADDING_RATIO
    left, bottom, right, top = _rendered_bounds(document, text)
    dx, dy = anchor[0] + pad - left, anchor[1] + pad - bottom
    pos = text.dxf.insert
    next_pos = (float(pos.x) + dx, float(pos.y) + dy, float(pos.z))
    box_right = right + dx + pad
    box_top = top + dy + pad
    if (not all(math.isfinite(v) and abs(v) < MAX_BOX_SIZE for v in (*next_pos, box_right, box_top))
            or box_right <= anchor[0] or box_top <= anchor[1]):
        raise ValueError("El texto sobrepasa las dimensiones admitidas.")
    text.dxf.insert = next_pos
    return ((anchor[0], anchor[1]), (box_right, anchor[1]),
            (box_right, box_top), (anchor[0], box_top))


def capture_frame(text, frame):
    return text.dxf.insert, tuple(tuple(p) for p in frame.get_points(format="xyseb"))


def restore_frame(text, frame, state):
    position, vertices = state
    text.dxf.insert = position
    frame.set_points(vertices, format="xyseb")
    frame.closed = True


def refit_callout(document, text):
    """Resize only the frame strictly linked to this text, using its corner."""
    frame = linked_frame(document, text)
    old = capture_frame(text, frame)
    try:
        anchor = _point(frame.get_points(format="xy")[0])
        frame.set_points(frame_points(document, text, anchor), format="xy")
        frame.closed = True
    except Exception:
        restore_frame(text, frame, old)
        raise
    return frame


def _filled_dot(center, radius, layer):
    """Create a print-safe black ACI-7 marker, without a HATCH entity.

    The existing CIRCLE remains an exact circular outline.  Triangular DXF
    SOLIDs fill the tiny disk, and remain visible with ARCHHATCHOFF enabled.
    """
    x, y = center
    nodes = [(x + radius*math.cos(i*math.tau/DOT_SEGMENTS),
              y + radius*math.sin(i*math.tau/DOT_SEGMENTS))
             for i in range(DOT_SEGMENTS)]
    triangles = []
    for index, a in enumerate(nodes):
        b = nodes[(index+1) % len(nodes)]
        triangles.append(Solid.new(dxfattribs={
            "vtx0": (x,y), "vtx1": a, "vtx2": b, "vtx3": b,
            "layer": layer, "color": 7,
        }))
    return tuple(triangles)


class AddTextCalloutCommand(Command):
    name = "Texto con llamada"
    needs_regen = True

    def __init__(self, document, start, end, content, *, metres_per_unit=None):
        actions._check_modelspace(document)
        actions._check_layers(document, ("label",))
        self._drawing = document.doc
        self.start, self.end = _point(start), _point(end)
        if _length(self.start, self.end) < 1e-9:
            raise ValueError("El inicio y el final de la llamada deben ser distintos.")
        factor = annotations.metres_per_unit(document, metres_per_unit)
        self.text_command = textactions.add_arch_text(
            document, (self.end[0] + 1.0, self.end[1] + 1.0),
            content, metres_per_unit=factor, text_type="body")
        self.space(document)
        self.uid = uuid.uuid4().hex
        self.frame = self.leader = self.marker = None
        self.marker_fill = ()
        self._appid_created = False
        self._applied = False

    @property
    def text(self):
        return self.text_command.entity

    @property
    def entities(self):
        if not self._applied:
            return ()
        return (self.text,self.leader,*self.marker_fill,self.marker,self.frame)

    def _ensure_appid(self, document):
        if APPID not in document.doc.appids:
            document.doc.appids.add(APPID)
            self._appid_created = True

    def _remove_appid_if_unused(self, document):
        if not self._appid_created or APPID not in document.doc.appids:
            return
        # XDATA of linked text/lines can be deleted only after ALL are detached.
        for block in document.doc.blocks:
            for entity in block:
                if getattr(entity, 'has_xdata', lambda appid: False)(APPID):
                    return
        document.doc.appids.remove(APPID)

    def _new_entities(self, document):
        height = float(self.text.dxf.char_height)
        layer = actions.LAYERS["label"][0]
        self.leader = Line.new(dxfattribs={
            "start": self.start, "end": self.end, "layer": layer, "color": 256})
        self.marker = Circle.new(dxfattribs={
            "center": self.start, "radius": height * DOT_RADIUS_RATIO,
            "layer": layer, "color": 7})
        self.marker_fill = _filled_dot(self.start, height * DOT_RADIUS_RATIO, layer)
        self.frame = LWPolyline.new(dxfattribs={"layer": layer, "color": 256})
        self.frame.closed = True

    def _write_tags(self):
        _tag(self.text, {"role": "text", "uid": self.uid,
                         "frame": self.frame.dxf.handle})
        _tag(self.frame, {"role": "frame", "uid": self.uid,
                          "text": self.text.dxf.handle})
        _tag(self.leader, {"role": "leader", "uid": self.uid,
                           "text": self.text.dxf.handle})
        _tag(self.marker, {"role": "marker", "uid": self.uid,
                           "text": self.text.dxf.handle})
        for fill in self.marker_fill:
            _tag(fill, {"role": "marker-fill", "uid": self.uid,
                        "text": self.text.dxf.handle})

    def do(self, document):
        if document.doc is not self._drawing or self._applied:
            raise ValueError("La llamada ya está colocada o pertenece a otro dibujo.")
        space = self.space(document)
        old_dirty, old_revision = document.dirty, document.revision
        added = []
        text_added = False
        try:
            self.text_command.do(document)
            text_added = True
            if self.frame is None:
                self._new_entities(document)
            self._ensure_appid(document)
            vertices = frame_points(document, self.text, self.end)
            self.frame.set_points(vertices, format="xy")
            self.frame.closed = True
            for entity in (self.leader, *self.marker_fill, self.marker, self.frame):
                space.add_entity(entity)
                added.append(entity)
            self._write_tags()
        except Exception:
            for entity in reversed(added):
                if entity.is_alive and entity.dxf.get('owner') == space.block_record_handle:
                    space.unlink_entity(entity)
            if text_added:
                self.text_command.undo(document)
            self._remove_appid_if_unused(document)
            document.dirty, document.revision = old_dirty, old_revision
            raise
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        if document.doc is not self._drawing:
            raise ValueError("La llamada pertenece a otro dibujo.")
        space = self.space(document)
        self.removed_handles = [self.text.dxf.handle, self.leader.dxf.handle,
                                self.marker.dxf.handle, self.frame.dxf.handle,
                                *(fill.dxf.handle for fill in self.marker_fill)]
        for entity in (self.frame, self.marker, *self.marker_fill, self.leader):
            if entity.is_alive and entity.dxf.get('owner') == space.block_record_handle:
                space.unlink_entity(entity)
        self.text_command.undo(document)
        self._remove_appid_if_unused(document)
        self._applied = False
        document.dirty = True
