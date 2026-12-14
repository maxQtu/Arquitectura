# SPDX-License-Identifier: GPL-3.0-or-later
"""Native solid HATCH associated with a closed editable LWPOLYLINE.

The outline and HATCH carry reciprocal XDATA references.  The normal CAD
edit signal regenerates the HATCH from the outline; the native ERASE reactor
removes the corresponding hatch in the same undo record. Both are persisted
in DXF and remain recognizable after a reopen.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import uuid

from core.commands import Command
from ezdxf.entities import Hatch, LWPolyline

from .actions import APPID, _check_modelspace

TYPE_BOUNDARY = "solid-polygon-boundary"
TYPE_FILL = "solid-polygon-hatch"
FILL_LAYER = "ARQ-TRAMAS"
OUTLINE_COLOR = 190
HATCH_COLOR = 51


def record(entity):
    if entity is None or not getattr(entity, "is_alive", False):
        return None
    try:
        data = json.loads("".join(str(t.value) for t in entity.get_xdata(APPID) if t.code == 1000))
    except (ValueError, AttributeError, TypeError, KeyError):
        return None
    return data if isinstance(data, dict) and data.get("type") in (TYPE_BOUNDARY, TYPE_FILL) else None


def reference(entity):
    try:
        refs = [str(t.value) for t in entity.get_xdata(APPID) if t.code == 1005]
    except (ValueError, AttributeError, TypeError, KeyError):
        return None
    return refs[0] if len(refs) == 1 else None


def bind(outline, hatch, identifier=None):
    identifier = identifier or uuid.uuid4().hex
    for entity, kind, linked in ((outline, TYPE_BOUNDARY, hatch), (hatch, TYPE_FILL, outline)):
        data = {"type": kind, "schema": 1, "polygon_id": identifier}
        entity.set_xdata(APPID, [(1000, json.dumps(data, separators=(",", ":"))), (1005, linked.dxf.handle)])


def vertices(points):
    result = []
    for point in points:
        if len(point) < 2:
            raise ValueError("Selecciona puntos válidos para el polígono.")
        x, y = float(point[0]), float(point[1])
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError("El polígono contiene coordenadas no válidas.")
        if result and math.dist((x, y), result[-1]) < 1e-10:
            continue
        result.append((x, y))
    if len(result) > 2 and math.dist(result[0], result[-1]) < 1e-10:
        result.pop()
    if len(result) < 3 or len(result) > 1000:
        raise ValueError("El polígono necesita entre 3 y 1000 vértices.")
    from .roomgeometry import room_boundary_geometry
    room_boundary_geometry(result, [0.0] * len(result))
    return tuple(result)


def hatch_shape(outline):
    """Return verified XY paths for a native closed 2D polyline.

    Both lightweight and classic DXF 2D polylines are supported; curved
    segments remain exact bulges, never tessellated into artificial chords.
    """
    kind = outline.dxftype()
    if kind == "LWPOLYLINE":
        if not outline.closed:
            raise ValueError("El contorno debe ser una polilínea cerrada.")
        elevation = outline.dxf.get("elevation", 0)
        pts = [(float(x), float(y), float(b)) for x, y, _s, _e, b
               in outline.get_points("xyseb")]
        coords = (float(elevation),)
    elif kind == "POLYLINE":
        if not outline.is_2d_polyline or not outline.is_closed:
            raise ValueError("Selecciona una polilínea 2D cerrada.")
        elevation = outline.dxf.get("elevation", (0, 0, 0))
        coords = tuple(float(v) for v in elevation)
        pts = []
        for vertex in outline.vertices:
            location = vertex.dxf.location
            xyz = tuple(float(v) for v in location)
            if len(xyz) != 3 or not all(math.isfinite(v) for v in xyz) or abs(xyz[2]) > 1e-9:
                raise ValueError("El contorno debe estar en Z=0.")
            pts.append((xyz[0], xyz[1], float(vertex.dxf.get("bulge", 0))))
    else:
        raise ValueError("Selecciona una polilínea 2D cerrada.")

    normal = outline.dxf.get("extrusion", (0, 0, 1))
    if any(abs(float(normal[i]) - (1 if i == 2 else 0)) > 1e-9 for i in range(3)):
        raise ValueError("El contorno debe estar en el plano XY con extrusión positiva.")
    if any(not math.isfinite(v) or abs(v) > 1e-9 for v in coords):
        raise ValueError("El contorno debe estar en Z=0.")
    if len(pts) < 3:
        raise ValueError("El contorno necesita 3 vértices.")
    if any(not math.isfinite(v) for point in pts for v in point):
        raise ValueError("El contorno contiene coordenadas inválidas.")
    from .roomgeometry import room_boundary_geometry
    room_boundary_geometry([(x, y) for x, y, _ in pts], [b for _, _, b in pts])
    return tuple(pts)


def fill_geometry(hatch, shape):
    hatch.set_solid_fill(color=int(hatch.dxf.get("color", 7)))
    hatch.dxf.associative = 1
    hatch.dxf.elevation = (0, 0, 0)
    hatch.dxf.extrusion = (0, 0, 1)
    hatch.paths.clear()
    hatch.paths.add_polyline_path(shape, is_closed=True, flags=1)


def pair(drawing, outline, *, owner=None):
    meta = record(outline)
    if not meta or meta.get("type") != TYPE_BOUNDARY:
        return None
    target = drawing.entitydb.get(reference(outline))
    other = record(target)
    if (target is None or not target.is_alive or target.dxftype() != "HATCH"
            or other is None or other.get("type") != TYPE_FILL
            or meta.get("polygon_id") != other.get("polygon_id")
            or reference(target) != outline.dxf.get("handle")):
        return None
    if owner is not None and target.dxf.get("owner") != owner:
        return None
    return target


def _normalise_circular_boundary(points, bulges):
    """Represent an exact full circle using four real quarter-circle DXF arcs.

    The room tracer deliberately returns a two-vertex/semicircle outline for
    an isolated CIRCLE.  DXF HATCH and the editable polyline helper require
    at least three vertices; approximate chord subdivisions would change the
    true radius and area.  Two equal signed half-arcs instead become four
    exact quarter-arcs with bulge tan(pi/8).
    """
    if len(points) != 2 or len(bulges) != 2:
        return points, bulges
    first, opposite = points
    try:
        x0, y0 = (float(v) for v in first[:2])
        x1, y1 = (float(v) for v in opposite[:2])
        b0, b1 = (float(v) for v in bulges)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("El contorno circular no es válido.") from exc
    if (not all(math.isfinite(v) for v in (x0, y0, x1, y1, b0, b1))
            or math.hypot(x1-x0, y1-y0) <= 1e-10
            or abs(abs(b0) - 1) > 1e-9 or abs(b1-b0) > 1e-9):
        raise ValueError("El círculo debe estar cerrado y contener dos semicírculos válidos.")
    cx, cy = (x0+x1)*.5, (y0+y1)*.5
    vx, vy = x0-cx, y0-cy
    sign = 1 if b0 > 0 else -1
    quarter_a = (cx-sign*vy, cy+sign*vx)
    quarter_b = (cx+sign*vy, cy-sign*vx)
    return ((x0,y0), quarter_a, (x1,y1), quarter_b), (math.copysign(math.tan(math.pi/8), b0),)*4


class AddSolidPolygon(Command):
    name = "Polígono de relleno"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, points, *, color=HATCH_COLOR, bulges=None):
        _check_modelspace(document)
        self.drawing = document.doc
        if bulges is not None:
            points, bulges = _normalise_circular_boundary(points, bulges)
        self.points = vertices(points) if bulges is None else tuple(
            (float(point[0]), float(point[1])) for point in points
        )
        if bulges is not None:
            if len(self.points) < 3 or len(self.points) > 1000 or len(bulges) != len(self.points):
                raise ValueError("El contorno necesita entre 3 y 1000 vértices y un arco por lado.")
            from .roomgeometry import room_boundary_geometry
            room_boundary_geometry(self.points, bulges)
        self.color = int(color)
        self.outline = LWPolyline.new(dxfattribs={"layer": FILL_LAYER, "color": OUTLINE_COLOR})
        if bulges is None:
            self.outline.set_points(self.points, format="xy")
        else:
            self.outline.set_points(
                [(x, y, float(b)) for (x, y), b in zip(self.points, bulges)],
                format="xyb",
            )
        self.outline.closed = True
        self.hatch = Hatch.new(dxfattribs={"layer": FILL_LAYER, "color": self.color})
        fill_geometry(self.hatch, hatch_shape(self.outline))
        self._applied = False

    @property
    def entities(self):
        return self.outline, self.hatch

    def do(self, document):
        if document.doc is not self.drawing:
            raise ValueError("El dibujo ha cambiado.")
        _check_modelspace(document)
        if self._applied:
            raise ValueError("El polígono ya se ha creado.")
        space = document.doc.modelspace()
        created_appid = APPID not in document.doc.appids
        created_layer = FILL_LAYER not in document.doc.layers
        if created_appid:
            document.doc.appids.add(APPID)
        if created_layer:
            document.doc.layers.add(FILL_LAYER, color=OUTLINE_COLOR)
        try:
            # The fill is inserted FIRST, then its visible editable outline.
            for entity in (self.hatch, self.outline):
                if entity.dxf.get("owner") != space.block_record_handle:
                    space.add_entity(entity)
            bind(self.outline, self.hatch)
            self.hatch.paths.paths[0].source_boundary_objects = [self.outline.dxf.handle]
        except Exception:
            for entity in (self.outline, self.hatch):
                if entity.is_alive and entity.dxf.get("owner") == space.block_record_handle:
                    space.unlink_entity(entity)
            if created_layer and FILL_LAYER in document.doc.layers:
                document.doc.layers.remove(FILL_LAYER)
            if created_appid and APPID in document.doc.appids:
                document.doc.appids.remove(APPID)
            raise
        self._applied = True
        document.dirty = True
        document.revision += 1

    def undo(self, document):
        if not self._applied:
            return
        space = document.doc.modelspace()
        self.removed_handles = [e.dxf.handle for e in self.entities if e.is_alive]
        for entity in self.entities:
            if entity.is_alive and entity.dxf.get("owner") == space.block_record_handle:
                space.unlink_entity(entity)
        self._applied = False
        document.dirty = True
        document.revision += 1


class FillExistingPolygon(Command):
    """Fill an existing closed LWPOLYLINE without duplicating its contour.

    The source retains its original layer, color, and geometry.  Its reciprocal
    XDATA link makes the new HATCH follow edits by the existing room watcher.
    """

    name = "Relleno de polígono existente"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, outline):
        _check_modelspace(document)
        self.drawing = document.doc
        self.outline = outline
        model = self.drawing.modelspace()
        if (outline is None or not getattr(outline, "is_alive", False)
                or outline.doc is not self.drawing
                or outline.dxf.get("owner") != model.block_record_handle):
            raise ValueError("Selecciona un polígono cerrado del espacio Modelo actual.")
        if outline.dxftype() not in ("LWPOLYLINE", "POLYLINE"):
            raise ValueError("Selecciona una polilínea cerrada 2D.")
        if _locked(self.drawing, outline):
            raise ValueError("La capa del polígono está bloqueada.")
        if outline.has_xdata(APPID):
            raise ValueError("Este polígono ya tiene datos de Arquitectura; no se añadirá otro relleno.")
        if FILL_LAYER in self.drawing.layers and self.drawing.layers.get(FILL_LAYER).is_locked():
            raise ValueError("La capa ARQ-TRAMAS está bloqueada.")

        # Validates closedness, arc bulges, XY plane and polygon self-intersections.
        self.shape = hatch_shape(outline)
        self.hatch = Hatch.new(dxfattribs={"layer": FILL_LAYER, "color": HATCH_COLOR})
        fill_geometry(self.hatch, self.shape)
        self.identifier = uuid.uuid4().hex
        self._applied = False

    @property
    def entities(self):
        return (self.hatch,)

    def do(self, document):
        if document.doc is not self.drawing or self._applied:
            raise ValueError("No se puede rellenar el polígono en este dibujo.")
        _check_modelspace(document)
        model = self.drawing.modelspace()
        if (not self.outline.is_alive or self.outline.dxf.get("owner") != model.block_record_handle
                or self.outline.has_xdata(APPID)):
            raise ValueError("El polígono ha cambiado o ya tiene un relleno vinculado.")
        if _locked(self.drawing, self.outline):
            raise ValueError("La capa del polígono está bloqueada.")
        if hatch_shape(self.outline) != self.shape:
            raise ValueError("El contorno del polígono ha cambiado: selecciónalo de nuevo.")
        if FILL_LAYER in self.drawing.layers and self.drawing.layers.get(FILL_LAYER).is_locked():
            raise ValueError("La capa ARQ-TRAMAS está bloqueada.")
        new_appid = APPID not in self.drawing.appids
        new_layer = FILL_LAYER not in self.drawing.layers
        try:
            if new_appid:
                self.drawing.appids.add(APPID)
            if new_layer:
                self.drawing.layers.add(FILL_LAYER, color=OUTLINE_COLOR)
            if self.hatch.dxf.get("owner") != model.block_record_handle:
                model.add_entity(self.hatch)
            bind(self.outline, self.hatch, identifier=self.identifier)
            self.hatch.paths.paths[0].source_boundary_objects = [self.outline.dxf.handle]
        except Exception:
            # Restore the selected source exactly as it was before the click.
            if self.outline.has_xdata(APPID):
                self.outline.discard_xdata(APPID)
            if self.hatch.is_alive and self.hatch.dxf.get("owner") == model.block_record_handle:
                model.unlink_entity(self.hatch)
            if new_layer and FILL_LAYER in self.drawing.layers:
                self.drawing.layers.remove(FILL_LAYER)
            if new_appid and APPID in self.drawing.appids:
                self.drawing.appids.remove(APPID)
            raise
        self._applied = True
        document.dirty = True
        document.revision += 1

    def undo(self, document):
        if not self._applied:
            return
        model = document.doc.modelspace()
        if pair(self.drawing, self.outline, owner=model.block_record_handle) is self.hatch:
            self.outline.discard_xdata(APPID)
        if self.hatch.is_alive and self.hatch.dxf.get("owner") == model.block_record_handle:
            model.unlink_entity(self.hatch)
        self._applied = False
        document.dirty = True
        document.revision += 1


@dataclass(frozen=True)
class FillChange:
    hatch: object
    shape: tuple | None  # None means remove orphan hatch


@dataclass
class FillPlan:
    changes: tuple
    warnings: tuple = ()


def fill_update_plan(document, copy_groups=(), *, _candidates=None):
    """Detect edited outlines, orphan hatches, and exact native copied pairs."""
    drawing = document.doc
    model = drawing.modelspace()
    owner = model.block_record_handle
    candidates = model if _candidates is None else _candidates.tagged(APPID)
    items = tuple(e for e in candidates if e.is_alive and e.dxf.get("owner") == owner and e.has_xdata(APPID))
    outlines, hatches = [], []
    for e in items:
        data = record(e)
        if data and data.get("type") == TYPE_BOUNDARY:
            outlines.append(e)
        elif data and data.get("type") == TYPE_FILL:
            hatches.append(e)
    changes, claimed = [], set()
    for outline in outlines:
        linked = pair(drawing, outline, owner=owner)
        if linked is None or linked not in hatches:
            continue
        claimed.add(linked.dxf.handle)
        if _locked(drawing, outline) or _locked(drawing, linked):
            continue
        try:
            shape = hatch_shape(outline)
        except (ValueError, TypeError, ArithmeticError):
            continue
        path = linked.paths.paths[0] if len(linked.paths.paths) == 1 else None
        actual = tuple(tuple(p) for p in getattr(path, "vertices", ())) if path is not None else None
        if actual != shape or not getattr(path, "is_closed", False):
            changes.append(FillChange(linked, shape))
    for hatch in hatches:
        if hatch.dxf.handle in claimed or _locked(drawing, hatch):
            continue
        # Never delete copied helper merely because it still points at the
        # original boundary; a missing or moved paired source *is* orphaned.
        source = drawing.entitydb.get(reference(hatch))
        if source is None or not source.is_alive or source.dxf.get("owner") != owner:
            changes.append(FillChange(hatch, None))
    return FillPlan(tuple(changes))


def _locked(drawing, entity):
    name = entity.dxf.get("layer", "0")
    return name in drawing.layers and drawing.layers.get(name).is_locked()


def apply_fill_updates(document, plan):
    model = document.doc.modelspace()
    owner = model.block_record_handle
    changed = []
    for change in plan.changes:
        hatch = change.hatch
        if not hatch.is_alive or hatch.dxf.get("owner") != owner:
            continue
        if change.shape is None:
            model.unlink_entity(hatch)
        else:
            fill_geometry(hatch, change.shape)
            source = document.doc.entitydb.get(reference(hatch))
            if source is not None:
                hatch.paths.paths[0].source_boundary_objects = [source.dxf.handle]
            changed.append(hatch)
    if plan.changes:
        document.dirty = True
    return tuple(changed)


class _RemoveFill(Command):
    name = "Eliminar relleno asociado"
    needs_regen = True

    def __init__(self, hatches):
        self.hatches = tuple(hatches)
        self.removed_handles = []
        self._removed = ()

    def do(self, document):
        space = document.doc.modelspace()
        owner = space.block_record_handle
        self._removed = tuple(e for e in self.hatches if e.is_alive and e.dxf.get("owner") == owner)
        for e in self._removed:
            space.unlink_entity(e)
        self.removed_handles = [e.dxf.handle for e in self._removed]
        if self._removed:
            document.dirty = True

    def undo(self, document):
        space = document.doc.modelspace()
        for e in self._removed:
            if e.is_alive and e.dxf.get("owner") is None:
                space.add_entity(e)
        self.removed_handles = []
        if self._removed:
            document.dirty = True


class FillEraseReactor:
    """Native ERASE: remove the fill together with its erased outline."""

    def before(self, document):
        if document is None:
            return None
        drawing = document.doc
        if APPID not in drawing.appids:
            return None
        model = drawing.modelspace()
        pairs = []
        for entity in model:
            if not entity.has_xdata(APPID) or (record(entity) or {}).get("type") != TYPE_BOUNDARY:
                continue
            hatch = pair(drawing, entity, owner=model.block_record_handle)
            if hatch is not None:
                pairs.append((entity,hatch))
        return tuple(pairs)

    def react(self, document, state):
        if not state:
            return None
        model = document.doc.modelspace()
        owner = model.block_record_handle
        gone = [hatch for outline, hatch in state
                if outline.dxf.get("owner") != owner
                and hatch.is_alive and hatch.dxf.get("owner") == owner]
        return _RemoveFill(gone) if gone else None


FILL_ERASE_REACTOR = FillEraseReactor()
