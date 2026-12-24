# SPDX-License-Identifier: GPL-3.0-or-later
"""Solid fills and centre axes derived from native pillar outlines.

Only the outline is a pillar. Its three details have reciprocal XDATA handles
and a shared identity, so a copied detail never follows an unrelated outline.
Planning is read-only; applying runs behind the caller's autosave barrier.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import uuid

from ezdxf.entities import Hatch, Line
from ezdxf.lldxf.tagwriter import TagCollector

from .pillars import (APPID, PILLAR_LAYER, PILLAR_COLOR, PILLAR_AXIS_COLOR, PILLAR_AXIS_LINETYPE,
                      PILLAR_AXIS_PATTERN, pillar_data)


ROLES = ("fill", "axis-x", "axis-y")
_FILL_HANDLES = "_arquitectura_pillar_fill_handles"


def _tags(entity):
    try:
        return tuple((tag.code, tag.value) for tag in entity.get_xdata(APPID))
    except Exception:
        return ()


def _record(entity):
    try:
        data = json.loads("".join(str(value) for code, value in _tags(entity) if code == 1000))
        return data if isinstance(data, dict) and data.get("schema") == 2 else None
    except (ValueError, TypeError):
        return None


def detail_data(entity):
    if entity is None or not getattr(entity, "is_alive", False):
        return None
    data = _record(entity)
    if not data:
        return None
    role = data.get("role")
    expected_type = {"fill": "pillar-fill", "axis-x": "pillar-axis", "axis-y": "pillar-axis"}.get(role)
    if data.get("type") != expected_type:
        return None
    if role == "fill":
        # HATCH is the current print-safe pillar mask; legacy WIPEOUT is
        # accepted so the refresh plan can migrate existing drawings.
        return data if entity.dxftype() in ("HATCH", "WIPEOUT") else None
    return data if entity.dxftype() == "LINE" else None


def _references(entity):
    return tuple(str(value) for code, value in _tags(entity) if code == 1005)


def _set_record(entity, data, references):
    # Preserve non-pointer extension tags belonging to this application.
    extra = [(code, value) for code, value in _tags(entity) if code not in (1000, 1005)]
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    entity.set_xdata(APPID, [(1000, text)] + extra
                     + [(1005, other.dxf.handle) for other in references])


def _locked(drawing, entity):
    name = entity.dxf.get("layer", "0")
    return name in drawing.layers and drawing.layers.get(name).is_locked()


def _fingerprint(entity):
    # str also stabilises NaN; an invalid outline must not refresh endlessly.
    return tuple((tag.code, str(tag.value)) for tag in TagCollector.dxftags(entity))


def _normal(entity):
    normal = entity.dxf.get("extrusion", (0, 0, 1))
    if (not all(math.isfinite(float(v)) for v in normal)
            or abs(normal[0]) > 1e-9 or abs(normal[1]) > 1e-9
            or abs(normal[2]) <= 1e-12):
        raise ValueError("A pillar outline must lie in the XY plane.")
    return 1 if normal[2] > 0 else -1


def _clipped_axis(geometry, center, direction):
    """Keep the cross in the interior interval containing its centre.

    Intersect the real straight/circular boundary, not its bounding box:
    an edited trapezoid or concave pillar must not leave an axis outside.
    The boundary's normalized frame also handles large survey coordinates.
    """
    from .roomgeometry import _circle_line, _cross, _dot, _sub

    local = geometry._local(center)
    distances = []
    for edge in geometry._edges:
        if edge.bulge:
            hits = (point for point in _circle_line(edge, local, direction)
                    if edge.on_support(point))
        else:
            denominator = _cross(direction, edge.d)
            if abs(denominator) <= 1e-13 * edge.length:
                continue
            distance = _cross(_sub(edge.a, local), edge.d) / denominator
            point = (local[0] + distance*direction[0], local[1] + distance*direction[1])
            hits = (point,) if edge.on(point) else ()
        distances.extend(_dot(_sub(point, local), direction) for point in hits)
    negative = [distance for distance in distances if distance < 0]
    positive = [distance for distance in distances if distance > 0]
    if not negative or not positive:
        raise ValueError("The pillar outline is invalid.")
    return tuple((center[0] + distance*geometry._scale*direction[0],
                  center[1] + distance*geometry._scale*direction[1])
                 for distance in (max(negative), min(positive)))


def detail_geometry(outline):
    """Return exact fill geometry and two cross segments ending on its border."""
    data = pillar_data(outline)
    if not data:
        raise ValueError("Select an Architecture pillar outline.")
    sign = _normal(outline)
    if outline.dxftype() == "CIRCLE":
        point = outline.ocs().to_wcs(outline.dxf.center)
        radius = float(outline.dxf.radius)
        if (not all(math.isfinite(float(v)) for v in point) or abs(point.z) > 1e-9
                or not math.isfinite(radius) or radius <= 0):
            raise ValueError("The pillar outline is invalid.")
        cx, cy = float(point.x), float(point.y)
        arm = radius
        axes = (((cx-arm, cy), (cx+arm, cy)), ((cx, cy-arm), (cx, cy+arm)))
        result = {"circle": ((cx, cy), radius), "axes": axes}
    else:
        if not outline.closed:
            raise ValueError("The pillar outline must be closed.")
        points = tuple(tuple(point) for point in outline.vertices_in_wcs())
        if any(not math.isfinite(p[2]) or abs(p[2]) > 1e-9 for p in points):
            raise ValueError("A pillar outline must lie in the XY plane.")
        bulges = tuple(float(v[4]) * sign for v in outline.get_points("xyseb"))
        from .roomgeometry import room_boundary_geometry

        geometry = room_boundary_geometry(points, bulges)
        points, bulges = geometry.points, geometry.bulges
        # For the normal rectangular outline this is its geometric centre.
        # A native edit can make the outline concave with a centroid outside;
        # use an interior point then, so both arms stay inside the pillar.
        center = geometry.interior_point()
        dx, dy = points[1][0]-points[0][0], points[1][1]-points[0][1]
        length = math.hypot(dx, dy)
        if length <= 0 or not math.isfinite(length):
            raise ValueError("The pillar outline is invalid.")
        u = (dx/length, dy/length)
        v = (-u[1], u[0])
        axes = tuple(_clipped_axis(geometry, center, direction) for direction in (u, v))
        result = {"points": points, "bulges": bulges, "axes": axes}
    if any(not math.isfinite(value) for segment in result["axes"]
           for point in segment for value in point):
        raise ValueError("Pillar geometry exceeds the supported numeric range.")
    return result


def _detail_template(role, geometry, current=None):
    attributes = {"layer": PILLAR_LAYER}
    if role == "fill":
        # IngeCAD's PDF pipeline does not reliably render WIPEOUT entities.
        # Use an absolute-white SOLID hatch instead: with draw order above the
        # model geometry it behaves as a print-safe background mask, hiding
        # walls/lines behind the pillar while leaving the outline and axes on top.
        entity = Hatch.new(dxfattribs=attributes) if current is None or current.dxftype() != "HATCH" else current.copy()
        entity.dxf.extrusion = (0, 0, 1)
        entity.set_solid_fill(color=250)
        entity.dxf.discard("true_color")
        entity.dxf.elevation = (0, 0, 0)
        entity.dxf.associative = 0
        entity.paths.clear()
        if "circle" in geometry:
            center, radius = geometry["circle"]
            entity.paths.add_edge_path(flags=1).add_arc(center, radius, 0, 360, ccw=True)
        else:
            entity.paths.add_polyline_path(
                [(x, y, b) for (x, y), b in zip(geometry["points"], geometry["bulges"])],
                is_closed=True, flags=1)
    else:
        entity = Line.new(dxfattribs=attributes) if current is None else current.copy()
        entity.dxf.color = PILLAR_AXIS_COLOR
        entity.dxf.linetype = PILLAR_AXIS_LINETYPE
        # Derived axes use ACI color 9 (Alfonso's standard), with a
        # dedicated dashed linetype. A saved RGB override would otherwise
        # conceal that indexed color.
        entity.dxf.discard("true_color")
        # LINE coordinates are already WCS. A default extrusion is omitted
        # by the DXF writer; leaving it absent avoids a false update on open.
        entity.dxf.discard("extrusion")
        a, b = geometry["axes"][0 if role == "axis-x" else 1]
        entity.dxf.start, entity.dxf.end = (*a, 0), (*b, 0)
    return entity


def make_details(outline):
    geometry = detail_geometry(outline)
    return tuple(_detail_template(role, geometry) for role in ROLES)


def bind_details(outline, details, identifier=None):
    identifier = identifier or uuid.uuid4().hex
    data = dict(pillar_data(outline))
    data.update(pillar_id=identifier, associative=True)
    _set_record(outline, data, details)
    for role, entity in zip(ROLES, details):
        data = {"schema": 2, "type": "pillar-fill" if role == "fill" else "pillar-axis",
                "role": role, "pillar_id": identifier}
        _set_record(entity, data, (outline,))


def _restore(entity, snapshot):
    from core.actions import _restore_entity

    _restore_entity(entity, snapshot)
    tags = _tags(snapshot)
    if tags:
        entity.set_xdata(APPID, tags)
    elif entity.has_xdata(APPID):
        entity.discard_xdata(APPID)


def _linked_details(drawing, outline):
    refs = _references(outline)
    data = pillar_data(outline)
    identifier = data.get("pillar_id") if data else None
    if not identifier or len(refs) != 3 or len(set(refs)) != 3:
        return None
    details = tuple(drawing.entitydb.get(handle) for handle in refs)
    for role, entity in zip(ROLES, details):
        info = detail_data(entity)
        if (not info or info.get("role") != role or info.get("pillar_id") != identifier
                or _references(entity) != (outline.dxf.handle,)
                or entity.dxf.get("owner") not in (None, drawing.modelspace().block_record_handle)):
            return None
    return details


@dataclass(frozen=True)
class PillarChange:
    entity: object
    operation: str
    template: object | None = None
    data: dict | None = None
    references: tuple = ()


@dataclass
class PillarUpdatePlan:
    changes: tuple[PillarChange, ...]
    statuses: dict[str, str]
    warnings: tuple[str, ...]
    _checks: tuple
    _drawing: object

    @property
    def changed_entities(self):
        return tuple(dict.fromkeys(change.entity for change in self.changes if change.entity is not None))


def pillar_update_plan(document, copy_groups=(), *, _candidates=None):
    drawing = document.doc
    model = drawing.modelspace()
    owner = model.block_record_handle
    candidates = model if _candidates is None else _candidates.tagged(APPID)
    present = [entity for entity in candidates if entity.has_xdata(APPID)
               and entity.dxf.get("owner") == owner]
    outlines = [entity for entity in present if pillar_data(entity)]
    helpers = [entity for entity in present if detail_data(entity)]
    checked = {id(entity): entity for entity in outlines+helpers}
    groups = [tuple(entity for entity in group if entity is not None and entity.is_alive
                    and entity.dxf.get("owner") == owner) for group in copy_groups]
    group_for = {id(entity): group for group in groups for entity in group}
    changes, statuses, assigned = [], {}, set()
    order = dict(model.get_redraw_order())
    for handle in getattr(drawing, _FILL_HANDLES, ()):
        entity = drawing.entitydb.get(handle)
        if handle in order and (entity is None or not entity.is_alive
                                or entity.dxf.get("owner") != owner):
            changes.append(PillarChange(None, "order-remove", data={"handle": handle}))

    for outline in outlines:
        handle = outline.dxf.handle
        linked = _linked_details(drawing, outline)
        if linked:
            for entity in linked:
                checked[id(entity)] = entity
                assigned.add(id(entity))
        if _locked(drawing, outline) or (linked and any(_locked(drawing, e) for e in linked)):
            # A broken reciprocal link must not make helper entities on an
            # unlocked layer disappear while their source layer is locked.
            assigned.update(id(entity) for entity in helpers
                            if _references(entity) == (handle,))
            statuses[handle] = "locked"
            continue
        try:
            geometry = detail_geometry(outline)
        except (ValueError, TypeError, ArithmeticError, AttributeError, IndexError):
            statuses[handle] = "invalid"
            if linked:
                for entity in linked:
                    if entity.dxf.get("owner") == owner:
                        changes.append(PillarChange(entity, "detach"))
            continue
        # Keep the visible pillar outline synchronized with the current
        # architectural standard when existing pillars are refreshed.
        if outline.dxf.get("color", 256) != PILLAR_COLOR or outline.dxf.hasattr("true_color"):
            desired_outline = outline.copy()
            desired_outline.dxf.color = PILLAR_COLOR
            desired_outline.dxf.discard("true_color")
            changes.append(PillarChange(outline, "update", desired_outline,
                                        dict(pillar_data(outline)), _references(outline)))

        if not linked:
            layer = drawing.layers.get(PILLAR_LAYER) if PILLAR_LAYER in drawing.layers else None
            if layer is not None and layer.is_locked():
                statuses[handle] = "locked"
                continue
            # Reuse only exact copied source details in the same native COPY
            # group. A copied outline alone receives its own three details.
            source = getattr(outline, "source_of_copy", None)
            source_details = _linked_details(drawing, source) if source is not None and pillar_data(source) else None
            copied = []
            for role, source_detail in zip(ROLES, source_details or (None,)*3):
                candidates = [e for e in group_for.get(id(outline), ())
                              if source_detail is not None
                              and getattr(e, "source_of_copy", None) is source_detail
                              and detail_data(e) and detail_data(e)["role"] == role]
                copied.append(candidates[0] if len(candidates) == 1 else None)
            if any(e is not None and _locked(drawing, e) for e in copied):
                statuses[handle] = "locked"
                assigned.update(id(e) for e in copied if e is not None)
                continue
            details = tuple(e if e is not None else _detail_template(role, geometry)
                            for role, e in zip(ROLES, copied))
            identifier = uuid.uuid4().hex
            data = dict(pillar_data(outline))
            data.update(pillar_id=identifier, associative=True)
            changes.append(PillarChange(outline, "update", data=data, references=details))
        else:
            details = linked
            identifier = pillar_data(outline)["pillar_id"]
            if details[0].dxftype() == "WIPEOUT":
                # IngeCAD PDF export does not reliably mask WIPEOUT entities.
                # Upgrade them to a print-safe white SOLID hatch while keeping
                # the existing axes and pillar identity.
                details = (_detail_template("fill", geometry), details[1], details[2])
                data = dict(pillar_data(outline))
                data.update(pillar_id=identifier, associative=True)
                changes.append(PillarChange(outline, "update", data=data, references=details))
        for role, entity in zip(ROLES, details):
            assigned.add(id(entity))
            is_new = entity.doc is None
            if not is_new:
                checked[id(entity)] = entity
                if entity.dxf.get("owner") not in (None, owner):
                    statuses[handle] = "invalid"
                    break
            desired = _detail_template(role, geometry, None if is_new else entity)
            data = {"schema": 2, "type": "pillar-fill" if role == "fill" else "pillar-axis",
                    "role": role, "pillar_id": identifier}
            # The outline already has a handle, allowing read-only equality
            # checks on desired templates; additions gain handles on apply.
            _set_record(desired, data, (outline,))
            operation = "add" if is_new else "attach" if entity.dxf.get("owner") is None else "update"
            changed = is_new or operation == "attach" or _fingerprint(desired) != _fingerprint_without_identity(entity)
            if changed:
                changes.append(PillarChange(entity, operation, desired, data, (outline,)))
            desired_sort = {"fill": "FFFFF0", "axis-x": "FFFFF2", "axis-y": "FFFFF3"}[role]
            if is_new or order.get(entity.dxf.handle) != desired_sort:
                changes.append(PillarChange(entity, "order", data={"sort": desired_sort}))
        else:
            if order.get(outline.dxf.handle) != "FFFFF1":
                changes.append(PillarChange(outline, "order", data={"sort": "FFFFF1"}))
            statuses[handle] = "valid"

    for entity in helpers:
        if id(entity) not in assigned:
            if _locked(drawing, entity):
                statuses[entity.dxf.handle] = "locked"
            else:
                changes.append(PillarChange(entity, "detach"))
    warnings = []
    if "locked" in statuses.values():
        warnings.append("A pillar or its details are on a locked layer and could not be updated.")
    if "invalid" in statuses.values():
        warnings.append("A pillar outline is invalid; its fill and axes are hidden until it is corrected.")
    checks = tuple((entity, _fingerprint(entity)) for entity in checked.values())
    return PillarUpdatePlan(tuple(changes), statuses, tuple(warnings), checks, drawing)


def _fingerprint_without_identity(entity):
    return _fingerprint(entity.copy())


def apply_pillar_updates(document, plan):
    if document.doc is not plan._drawing or any(
            not entity.is_alive or _fingerprint(entity) != expected
            for entity, expected in plan._checks):
        raise ValueError("Pillar geometry changed before its details could be updated.")
    if any(change.entity is not None and _locked(document.doc, change.entity) for change in plan.changes):
        raise ValueError("A pillar layer became locked before updating its details.")
    if not plan.changes:
        return ()
    drawing, model = document.doc, document.doc.modelspace()
    dirty = document.dirty
    old_order = dict(model.get_redraw_order())
    snapshots = {id(c.entity): (c.entity, c.entity.copy(), c.entity.dxf.get("owner"))
                 for c in plan.changes if c.entity is not None and c.operation != "add" and c.entity.doc is not None}
    new_entities = [c.entity for c in plan.changes if c.operation == "add"]
    created_layer = created_appid = False
    try:
        if APPID not in drawing.appids:
            drawing.appids.add(APPID)
            created_appid = True
        if any(c.operation == "add" for c in plan.changes) and PILLAR_LAYER not in drawing.layers:
            drawing.layers.add(PILLAR_LAYER, color=PILLAR_COLOR)
            created_layer = True
        elif PILLAR_LAYER in drawing.layers:
            layer = drawing.layers.get(PILLAR_LAYER)
            layer.color = PILLAR_COLOR
            if layer.dxf.hasattr("true_color"):
                layer.dxf.discard("true_color")
        if PILLAR_AXIS_LINETYPE not in drawing.linetypes:
            drawing.linetypes.add(
                PILLAR_AXIS_LINETYPE,
                pattern=list(PILLAR_AXIS_PATTERN),
                description="Architecture pillar axis dashed line",
            )
        # Assign all new handles before setting reciprocal references.
        for change in plan.changes:
            if change.operation in ("add", "attach"):
                model.add_entity(change.entity)
        for change in plan.changes:
            if change.operation == "detach":
                model.unlink_entity(change.entity)
            elif change.operation not in ("order", "order-remove"):
                if change.template is not None:
                    _restore(change.entity, change.template)
                if change.data is not None:
                    _set_record(change.entity, change.data, change.references)
        order = dict(old_order)
        for change in plan.changes:
            if change.operation == "order":
                order[change.entity.dxf.handle] = (change.data or {}).get("sort", "FFFFF0")
            elif change.operation == "detach":
                order.pop(change.entity.dxf.handle, None)
            elif change.operation == "order-remove":
                order.pop(change.data["handle"], None)
        if order != old_order:
            model.set_redraw_order(order)
    except Exception:
        for entity in new_entities:
            if entity.is_alive:
                if entity.dxf.get("owner") == model.block_record_handle:
                    model.delete_entity(entity)
                elif entity.doc is drawing:
                    drawing.entitydb.delete_entity(entity)
                else:
                    entity.destroy()
        for entity, snapshot, owner in snapshots.values():
            if owner == model.block_record_handle and entity.dxf.get("owner") is None:
                model.add_entity(entity)
            elif owner is None and entity.dxf.get("owner") == model.block_record_handle:
                model.unlink_entity(entity)
            _restore(entity, snapshot)
        if dict(model.get_redraw_order()) != old_order:
            model.set_redraw_order(old_order)
        if created_layer:
            drawing.layers.remove(PILLAR_LAYER)
        if created_appid:
            drawing.appids.remove(APPID)
        document.dirty = dirty
        raise
    document.dirty = True
    setattr(drawing, _FILL_HANDLES, {e.dxf.handle for e in model
                                   if detail_data(e) and detail_data(e)["role"] == "fill"})
    return plan.changed_entities


def refresh_pillars(document, copy_groups=()):
    plan = pillar_update_plan(document, copy_groups=copy_groups)
    apply_pillar_updates(document, plan)
    return plan
