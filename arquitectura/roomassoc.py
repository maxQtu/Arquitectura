# SPDX-License-Identifier: GPL-3.0-or-later
"""Derived room labels linked to current native room-boundary geometry.

The polygon and MTEXT have reciprocal XDATA handles.  COPY keeps XDATA as-is,
so a one-way pointer must never make a copied label follow its source room.
Only exact source-of-copy pairs in one supplied native COPY group are rebound.
Planning is read-only; the caller may wait for autosave before applying changes.
"""
from __future__ import annotations

from dataclasses import dataclass
import copy
import math
import re
import numbers
import uuid

from . import actions
from .geometry import positive


@dataclass(frozen=True)
class RoomChange:
    entity: object
    text: str | None
    tags: tuple
    old_text: str | None
    old_tags: tuple


@dataclass
class RoomUpdatePlan:
    changes: tuple[RoomChange, ...]
    statuses: dict[str, str]
    warnings: tuple[str, ...]
    _checks: tuple
    _drawing: object

    @property
    def changed_entities(self):
        return tuple(change.entity for change in self.changes)


def _tags(entity):
    try:
        return tuple((tag.code, tag.value) for tag in entity.get_xdata(actions.APPID))
    except Exception:
        return ()


def _reference(tags):
    handles = [str(value) for code, value in tags if code == 1005]
    return handles[0] if len(handles) == 1 else None


def _payload_tags(data, old, reference=None):
    extra = [(code, value) for code, value in old if code != 1000
             and (reference is None or code != 1005)]
    if reference is not None:
        extra.append((1005, reference))
    return tuple(actions._tags(data) + extra)


def _locked(drawing, entity):
    name = entity.dxf.get("layer", "0")
    return name in drawing.layers and drawing.layers.get(name).is_locked()


def _fingerprint(entity):
    state = (entity.dxftype(), entity.dxf.get("owner"), entity.dxf.get("layer", "0"), _tags(entity))
    if entity.dxftype() == "LWPOLYLINE":
        return _stable(state + (tuple(map(tuple, entity.get_points("xyseb"))), bool(entity.closed),
                        float(entity.dxf.get("elevation", 0)),
                        tuple(entity.dxf.get("extrusion", (0, 0, 1)))))
    if entity.dxftype() == "POLYLINE":
        # Legacy 2D POLYLINE stores its geometry in separate VERTEX entities.
        # A header-only fingerprint would miss edits to positions or bulges.
        vertices = tuple((vertex.dxf.get("handle"), vertex.dxf.get("owner"),
                          tuple(vertex.dxf.location), vertex.dxf.get("bulge", 0),
                          vertex.dxf.get("flags", 0), vertex.dxf.get("start_width", 0),
                          vertex.dxf.get("end_width", 0), vertex.dxf.get("tangent", 0))
                         for vertex in entity.vertices)
        return _stable(state + (entity.dxf.get("flags", 0),
                               entity.dxf.get("smooth_type", 0),
                               tuple(entity.dxf.get("elevation", (0, 0, 0))),
                               tuple(entity.dxf.get("extrusion", (0, 0, 1))), vertices))
    if entity.dxftype() == "MTEXT":
        return state + (entity.text,)
    return state


def _stable(value):
    if isinstance(value, (tuple, list)):
        return tuple(_stable(item) for item in value)
    if isinstance(value, numbers.Real) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else "+Inf" if value > 0 else "-Inf"
    return value


def boundary_geometry(entity):
    """Validate a native closed 2D polyline and measure its exact WCS edges.

    Legacy POLYLINE vertices are read in their original order. Curve/spline
    fitting is excluded because its control vertices are not exact line/arc
    boundaries; ordinary circular bulges are supported in both DXF types.
    """
    kind = entity.dxftype()
    if kind == "LWPOLYLINE":
        closed = entity.closed
    elif kind == "POLYLINE" and entity.is_2d_polyline:
        closed = entity.is_closed
        if (entity.dxf.get("flags", 0) & (2 | 4)
                or entity.dxf.get("smooth_type", 0)
                or any(vertex.dxf.get("flags", 0) & (1 | 2 | 8 | 16 | 32 | 64 | 128)
                       for vertex in entity.vertices)):
            raise ValueError("Fitted or spline polylines cannot be used as exact room boundaries.")
        elevation = entity.dxf.get("elevation", (0, 0, 0))
        if (not all(math.isfinite(float(value)) for value in elevation)
                or abs(elevation[2]) > 1e-9
                or any(not all(math.isfinite(float(value)) for value in vertex.dxf.location)
                       or abs(vertex.dxf.location.z) > 1e-9 for vertex in entity.vertices)):
            raise ValueError("A room boundary must lie in the XY plane.")
    else:
        raise ValueError("A room boundary must be a closed 2D polyline.")
    if not closed:
        raise ValueError("A room boundary must be a closed polyline.")
    normal = entity.dxf.get("extrusion", (0, 0, 1))
    if (not all(math.isfinite(float(v)) for v in normal)
            or abs(normal[0]) > 1e-9 or abs(normal[1]) > 1e-9
            or abs(normal[2]) <= 1e-12):
        raise ValueError("A room boundary must lie in the XY plane.")
    # Check the OCS normal before requesting WCS points: an invalid zero
    # normal must not reach ezdxf's OCS normalization.
    if kind == "LWPOLYLINE":
        points = list(entity.vertices_in_wcs())
        bulges = [float(point[4]) for point in entity.get_points("xyseb")]
    else:
        points = list(entity.points_in_wcs())
        bulges = [float(vertex.dxf.get("bulge", 0)) for vertex in entity.vertices]
    if any(not math.isfinite(point.z) or abs(point.z) > 1e-9 for point in points):
        raise ValueError("A room boundary must lie in the XY plane.")
    from .roomgeometry import room_boundary_geometry

    # A negative Z normal reflects XY orientation. The points are already
    # WCS, so reversing bulge signs preserves the actual circular boundary.
    sign = 1 if normal[2] >= 0 else -1
    return room_boundary_geometry(points, [bulge * sign for bulge in bulges])


def _measure(entity, data, *, gross=False, geometry=None):
    factor = data.get("metres_per_unit")
    if isinstance(factor, bool):
        raise ValueError("Metres per drawing unit must be finite and greater than zero.")
    factor = positive(factor, "Metres per drawing unit")
    area = (geometry if geometry is not None else boundary_geometry(entity)).area
    result = area * factor * factor
    if not gross:
        excluded=float(data.get("stair_deduction_m2",0.))
        if not math.isfinite(excluded) or excluded<0:raise ValueError("Descuento de escaleras no válido.")
        result=max(0.,result-excluded)
    if not math.isfinite(result):
        raise ValueError("Room measurements exceed the supported numeric range.")
    return result


def _name_prefix(entity, fallback):
    """Keep the author's MTEXT name/formatting; only replace the derived row."""
    text = entity.text
    prefix, separator, last = text.rpartition(r"\P")
    row = last.strip()
    measured = (row.startswith("S =")  # Earlier drawings are upgraded on refresh.
                or re.fullmatch(r"\d+(?:[.,]\d+)?\s+m²", row) is not None
                or row in ("— (contorno no válido)", "— (sin vínculo)"))
    if separator and measured:
        return prefix
    # Native editing may leave just a new name, or keep the usual two rows
    # while formatting the measurement. Preserve the first paragraph as name.
    if r"\P" in text:
        return text.split(r"\P", 1)[0]
    return text if text.strip() else actions._room_name_mtext(fallback)


def room_update_plan(document, copy_groups=(), *, _candidates=None, refresh_stairs=False):
    """Plan current Model-space label updates without changing DXF state.

    ``copy_groups`` contains each completed native COPY command's current
    ``copies`` list.  A complete source pair is rebound inside that group,
    including newly recreated entities after redo.  An isolated copied label
    remains unlinked.  Legacy one-way labels are adopted only when unique.
    ``statuses`` maps label handles to valid/invalid/unlinked/locked.
    """
    drawing = document.doc
    model = drawing.modelspace()
    owner = model.block_record_handle
    # Most imported plan entities have no architectural data. Avoid parsing
    # absent XDATA through an exception for every line after each CAD edit.
    candidates = model if _candidates is None else _candidates.tagged(actions.APPID)
    entities = {e.dxf.handle: e for e in candidates if e.is_alive
                and e.dxf.get("owner") == owner and e.has_xdata(actions.APPID)}
    records = {}
    originals = {}
    for handle, entity in entities.items():
        data = actions._data(entity)
        if data and data.get("type") in ("room", "room-label"):
            records[handle] = copy.deepcopy(data)
            originals[handle] = _tags(entity)
    tags = dict(originals)
    labels = {h: entities[h] for h, d in records.items()
              if d.get("type") == "room-label" and entities[h].dxftype() == "MTEXT"}
    boundaries = {h: entities[h] for h, d in records.items() if d.get("type") == "room"}
    groups = [tuple(e for e in group if e is not None and e.is_alive
                    and e.dxf.get("owner") == owner and e.dxf.handle in records)
              for group in copy_groups]
    copied_handles = {e.dxf.handle for group in groups for e in group}
    legacy_pairs = {}

    def pair_valid(boundary_handle, label_handle):
        if boundary_handle not in boundaries or label_handle not in labels:
            return False
        a, b = records[boundary_handle], records[label_handle]
        room_id = a.get("room_id")
        return bool(isinstance(room_id, str) and room_id and room_id == b.get("room_id")
                    and a.get("associative") is True and b.get("associative") is True
                    and _reference(tags[boundary_handle]) == label_handle
                    and _reference(tags[label_handle]) == boundary_handle)

    def bind(boundary_handle, label_handle):
        if any(_locked(drawing, entities[h]) for h in (boundary_handle, label_handle)):
            return False
        identifier = uuid.uuid4().hex
        for handle, other in ((boundary_handle, label_handle), (label_handle, boundary_handle)):
            records[handle].update(associative=True, room_id=identifier)
            tags[handle] = _payload_tags(records[handle], tags[handle], other)
        return True

    # Older releases already pointed from the label to its polygon. Unique
    # links may be upgraded. Multiple labels with the same old pointer are
    # ambiguous, even if one happens to sit nearer the polygon's centroid.
    incoming = {}
    for handle in labels:
        if handle not in copied_handles:
            incoming.setdefault(_reference(tags[handle]), []).append(handle)
    for boundary_handle, boundary in boundaries.items():
        if boundary_handle in copied_handles:
            continue
        data = records[boundary_handle]
        if data.get("room_id") or data.get("associative") or _reference(tags[boundary_handle]):
            continue
        candidates = incoming.get(boundary_handle, ())
        if len(candidates) != 1:
            continue
        label_handle = candidates[0]
        if records[label_handle].get("room_id") or records[label_handle].get("associative"):
            continue
        legacy_pairs[label_handle] = boundary_handle
        bind(boundary_handle, label_handle)

    for group in groups:
        mapping = {}
        for entity in group:
            source = getattr(entity, "source_of_copy", None)
            if source is not None and getattr(source, "is_alive", False):
                mapping.setdefault(source.dxf.handle, []).append(entity.dxf.handle)
        for boundary_handle in (e.dxf.handle for e in group if e.dxf.handle in boundaries):
            current_label = _reference(tags[boundary_handle])
            if pair_valid(boundary_handle, current_label):
                continue
            source = getattr(entities[boundary_handle], "source_of_copy", None)
            if source is None:
                continue
            source_handle = source.dxf.handle
            if source_handle not in records or len(mapping.get(source_handle, ())) != 1:
                continue
            source_label = _reference(tags[source_handle])
            if not pair_valid(source_handle, source_label):
                continue
            candidates = mapping.get(source_label, ())
            if len(candidates) == 1 and candidates[0] in labels:
                bind(boundary_handle, candidates[0])

    texts = {}
    statuses = {}
    stair_inventories={}
    for label_handle, label in labels.items():
        boundary_handle = _reference(tags[label_handle])
        linked = pair_valid(boundary_handle, label_handle) or (
            label_handle in legacy_pairs and legacy_pairs[label_handle] == boundary_handle)
        data = records.get(boundary_handle, {})
        prefix = _name_prefix(label, data.get("label", "Estancia"))
        area = None
        if not linked:
            state, row = "unlinked", "— (sin vínculo)"
        else:
            try:
                boundary=boundaries[boundary_handle]
                geometry=boundary_geometry(boundary)
                if refresh_stairs or "stair_deduction_m2" in data:
                    from .room_stair_deductions import deduction, footprints, geometry_key
                    key=geometry_key(geometry)
                    if refresh_stairs or key!=data.get("stair_boundary_key"):
                        factor=positive(data.get("metres_per_unit"),"Metres per drawing unit")
                        if factor not in stair_inventories:stair_inventories[factor]=footprints(document,factor)
                        data["stair_deduction_m2"]=deduction(geometry,factor,stair_inventories[factor])
                        data["stair_boundary_key"]=key
                area = _measure(boundary, data, geometry=geometry)
            except (ValueError, TypeError, ArithmeticError, KeyError, AttributeError):
                state, row = "invalid", "— (contorno no válido)"
            else:
                state, row = "valid", f"{area:.2f} m²"
            data["area_m2"] = area
            data.pop("perimeter_m", None)
            tags[boundary_handle] = _payload_tags(data, tags[boundary_handle])
        texts[label_handle] = prefix + r"\P" + row
        needs_label_change = (texts[label_handle] != label.text
                              or tags[label_handle] != originals[label_handle])
        statuses[label_handle] = ("locked" if _locked(drawing, label)
                                  and needs_label_change else state)

    changes = []
    for handle, entity in entities.items():
        if handle not in records or _locked(drawing, entity):
            continue
        text = texts.get(handle)
        old_text = entity.text if entity.dxftype() == "MTEXT" else None
        if (text is not None and text != old_text) or tags[handle] != originals[handle]:
            changes.append(RoomChange(entity, text, tags[handle], old_text, originals[handle]))
    warnings = []
    if "locked" in statuses.values():
        warnings.append("A room label is on a locked layer and could not be updated.")
    if "invalid" in statuses.values():
        warnings.append("A room boundary is invalid; its label shows no area until it is corrected.")
    if "unlinked" in statuses.values():
        warnings.append("A room label has no unique boundary link and shows no area.")
    checks = tuple((entities[h], _fingerprint(entities[h])) for h in records)
    return RoomUpdatePlan(tuple(changes), statuses, tuple(warnings), checks, drawing)


def apply_room_updates(document, plan):
    """Apply a read-only plan atomically, without adding an undo step.

    Labels are derived state: normal undo restores the native polygon and a
    later refresh derives the matching area.  No entity position is changed.
    """
    if document.doc is not plan._drawing or any(
            not entity.is_alive or _fingerprint(entity) != expected
            for entity, expected in plan._checks):
        raise ValueError("Room geometry changed before its label could be updated.")
    if any(_locked(document.doc, change.entity) for change in plan.changes):
        raise ValueError("A room label or boundary layer became locked before updating.")
    dirty = document.dirty
    applied = []
    try:
        for change in plan.changes:
            applied.append(change)
            if change.text is not None:
                change.entity.text = change.text
            change.entity.set_xdata(actions.APPID, change.tags)
    except Exception:
        for change in reversed(applied):
            if change.old_text is not None:
                change.entity.text = change.old_text
            change.entity.set_xdata(actions.APPID, change.old_tags)
        document.dirty = dirty
        raise
    if plan.changes:
        document.dirty = True
    return plan.changed_entities


def refresh_rooms(document, copy_groups=()):
    plan = room_update_plan(document, copy_groups=copy_groups)
    apply_room_updates(document, plan)
    return plan
