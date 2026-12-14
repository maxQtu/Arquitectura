# SPDX-License-Identifier: GPL-3.0-or-later
"""Adopt an existing native polygon as an associated room, without replacing it."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import math
import uuid

from ezdxf.entities import MText
from ezdxf.lldxf.tagwriter import TagCollector

from core.commands import Command
from . import actions, annotations, roomassoc
from .geometry import point2


@dataclass(frozen=True)
class RoomPolylineInfo:
    geometry: object
    area: float
    center: tuple
    metres_per_unit: float

    @property
    def points(self):
        return self.geometry.points

    @property
    def bulges(self):
        return self.geometry.bulges


def _on_model(document, entity):
    return (entity is not None and getattr(entity, "is_alive", False)
            and entity.doc is document.doc
            and entity.dxf.get("owner") == document.doc.modelspace().block_record_handle)


def _check_source(document, entity):
    if not _on_model(document, entity):
        raise ValueError("Select an existing polyline in the current Model space.")
    actions._check_layers(document, ("label",), target=entity)
    # Other Architecture tools also use this APPID with different schemas.
    # Even unknown or malformed records must not be overwritten by adoption.
    if entity.has_xdata(actions.APPID):
        raise ValueError("The selected polyline already belongs to Architecture. Select an unassociated polygon.")


def _info(document, entity, metres_per_unit, label_point):
    _check_source(document, entity)
    geometry = roomassoc.boundary_geometry(entity)
    factor = annotations.metres_per_unit(document, metres_per_unit)
    area = geometry.area * factor * factor
    if not math.isfinite(area):
        raise ValueError("Room measurements exceed the supported numeric range.")
    center = geometry.interior_point() if label_point is None else point2(label_point)
    if not all(math.isfinite(c) for c in center):
        raise ValueError("The room label point must be finite.")
    # Fail before creating any resources when the current text settings or
    # drawing units would produce an invalid model-space height.
    annotations.text_height(document, factor, text_type="body")
    return RoomPolylineInfo(geometry, area, center, factor)


def polyline_room_info(document, entity, metres_per_unit=None, label_point=None):
    """Read-only validation, exact m² area and a strictly interior label point.

    Returns geometry with ``contains``/``preview_segments`` plus ordered WCS
    points and signed bulges. Known drawing units are used when no explicit
    factor is supplied; interactive callers ask for a factor in unitless files.
    """
    actions._check_modelspace(document)
    return _info(document, entity, metres_per_unit, label_point)


def _signature(entity, document):
    # Includes every VERTEX of a legacy POLYLINE and all foreign XDATA.
    # Ignore only native handles/owners, so an exact COPY restored by redo
    # can be identified through its source_of_copy and this complete shape.
    # Native transforms/undo can materialize absent attributes as their DXF
    # defaults (for example elevation=0 or extrusion=+Z). Exporting without
    # optional defaults compares their effective values, while retaining
    # every non-default property and foreign XDATA record.
    collector = TagCollector(dxfversion=document.doc.dxfversion, optional=False)
    entity.export_dxf(collector)
    return tuple((tag.code, tag.value) for tag in collector.tags
                 if tag.code not in (5, 330))


class AddRoomFromPolylineCommand(Command):
    name = "Create room from existing polygon"
    needs_regen = True

    def __init__(self, document, entity, label="Estancia", metres_per_unit=None,
                 label_point=None):
        info = polyline_room_info(document, entity, metres_per_unit, label_point)
        self.label = actions._room_name(label)
        self.entity = entity
        self.label_entity = None
        self.area = info.area
        self.center = info.center
        self.metres_per_unit = info.metres_per_unit
        self.points, self.bulges = info.points, info.bulges
        self.room_id = uuid.uuid4().hex
        self._label_point = None if label_point is None else info.center
        self._drawing = document.doc
        self._signature = _signature(entity, document)
        self._copy_source = getattr(entity, "source_of_copy", None)
        self._resources = actions._Resources()
        self._text_appid_created = False
        self._applied = self._ever_applied = False
        self.space(document)

    def _resolve(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Select an existing polyline in the current Model space.")
        entity = self.entity
        if not _on_model(document, entity):
            # Native COPY destroys clones on undo and recreates them on redo.
            # Recover only that exact copy lineage and a unique unchanged
            # shape; an unrelated overlapping polygon is never adopted.
            matches = []
            if self._ever_applied and self._copy_source is not None:
                matches = [candidate for candidate in self._space
                           if candidate.dxftype() in ("LWPOLYLINE", "POLYLINE")
                           and getattr(candidate, "source_of_copy", None) is self._copy_source
                           and _signature(candidate, document) == self._signature]
            if len(matches) != 1:
                raise ValueError("The original polygon is missing or cannot be identified unambiguously.")
            entity = matches[0]
        if _signature(entity, document) != self._signature:
            raise ValueError("The selected polygon changed before the room could be created.")
        info = _info(document, entity, self.metres_per_unit, self._label_point)
        return entity, info

    def _boundary_tags(self, area, label_handle):
        return actions._tags({
            "schema": 1, "type": "room", "label": self.label,
            "metres_per_unit": self.metres_per_unit, "area_m2": area,
            "associative": True, "room_id": self.room_id,
        }) + [(1005, label_handle)]

    def _label_tags(self, boundary_handle):
        return actions._tags({
            "schema": 1, "type": "room-label", "associative": True,
            "room_id": self.room_id,
        }) + [(1005, boundary_handle)]

    def do(self, document):
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        entity, info = self._resolve(document)
        height = annotations.text_height(document, self.metres_per_unit, text_type="body")
        space = self.space(document)
        dirty, revision = document.dirty, document.revision
        source_xdata = deepcopy(entity.xdata)
        label = self.label_entity
        reuse = label is not None and label.is_alive
        if reuse and (label.doc is not document.doc or label.dxf.get("owner") is not None):
            raise ValueError("The room label is already attached to a drawing.")
        label_state = (deepcopy(label.xdata), label.dxf.char_height) if reuse else None
        self._text_appid_created = False
        try:
            # The original contour keeps its layer. Only the label layer and
            # the two metadata APPIDs are needed by this operation.
            self._resources.create(document, ("label",))
            self._text_appid_created = annotations.APPID not in document.doc.appids
            if self._text_appid_created:
                document.doc.appids.add(annotations.APPID)
            if not reuse:
                label = MText.new(dxfattribs={
                    "insert": info.center, "char_height": height,
                    "attachment_point": 5, "layer": actions.LAYERS["label"][0],
                })
                label.text = actions._room_name_mtext(self.label) + rf"\P{info.area:.2f} m²"
            space.add_entity(label)
            label.dxf.char_height = height
            label.set_xdata(actions.APPID, self._label_tags(entity.dxf.handle))
            annotations.annotate_text(label, metres_per_unit=self.metres_per_unit, text_type="body")
            entity.set_xdata(actions.APPID, self._boundary_tags(info.area, label.dxf.handle))
        except Exception:
            # Restore XDATA directly: even a writer that fails after changing
            # the source record cannot leave an orphaned room association.
            entity.xdata = source_xdata
            if (label is not None and label.is_alive and label.doc is document.doc
                    and label.dxf.get("owner") == space.block_record_handle):
                if reuse:
                    space.unlink_entity(label)
                else:
                    space.delete_entity(label)
            if reuse:
                label.xdata, label.dxf.char_height = label_state
            self._resources.undo(document)
            if self._text_appid_created:
                annotations.remove_unused_appid(document)
            document.dirty = dirty
            document.revision = revision
            raise
        self.entity, self.label_entity = entity, label
        self.area, self.center = info.area, info.center
        self._applied = self._ever_applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        if document.doc is not self._drawing:
            raise ValueError("Select an existing polyline in the current Model space.")
        space = self.space(document)
        self.removed_handles = [self.label_entity.dxf.handle]
        space.unlink_entity(self.label_entity)
        # Do not restore an old copy of the polygon or its complete XDATA:
        # other applications' geometry/style/metadata changes must survive.
        if self.entity.is_alive:
            self.entity.discard_xdata(actions.APPID)
        self._resources.undo(document)
        if self._text_appid_created:
            annotations.remove_unused_appid(document)
        self._applied = False
        document.dirty = True


def add_room_from_polyline(document, entity, label="Estancia", metres_per_unit=None,
                           label_point=None):
    """Return one undoable association; the existing polygon stays in place."""
    return AddRoomFromPolylineCommand(document, entity, label, metres_per_unit, label_point)
