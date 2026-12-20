# SPDX-License-Identifier: GPL-3.0-or-later
"""Native 2D pillars with reversible creation and persistent classification.

The DXF geometry is authoritative: a rectangular pillar is an ordinary closed
LWPOLYLINE and a circular pillar is a CIRCLE. A print-safe white background mask and two centre
axes follow that outline through reciprocal links; no outline dimensions or
coordinates are stored in architectural metadata.
"""
from __future__ import annotations
from .textos import _t

import json
import math

from core.commands import Command

from . import actions
from .actions import _check_modelspace
from .geometry import point2


APPID = "INGECAD_ARCH"
PILLAR_LAYER = "ARQ-PILARES"
PILLAR_COLOR = 250
PILLAR_AXIS_LINETYPE = "ARQ-PILAR-EJE"
PILLAR_AXIS_PATTERN = (0.20, 0.10, -0.10)
_SCHEMA = 2


def _dimension(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Pillar dimensions must be finite and greater than zero.") from exc
    if isinstance(value, bool) or not math.isfinite(number) or number <= 0:
        raise ValueError("Pillar dimensions must be finite and greater than zero.")
    return number


def _angle(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Pillar angle must be finite.") from exc
    if isinstance(value, bool) or not math.isfinite(number):
        raise ValueError("Pillar angle must be finite.")
    return number % 360.0


def rectangular_points(point, width, depth, angle=0, anchor="center", mirror=False):
    """Four CCW vertices; ``corner`` means the local lower-left corner.

    ``mirror`` reflects the local rectangle across its width axis through the
    insertion point before applying rotation. With a corner anchor this flips
    the depth to the opposite side while keeping the insertion corner fixed.

    Angles are degrees counterclockwise from drawing X, around the supplied
    insertion point. All dimensions and coordinates are in drawing units.
    """
    x, y = point2(point)
    width, depth = _dimension(width), _dimension(depth)
    angle = _angle(angle)
    if anchor not in ("center", "corner"):
        raise ValueError("Pillar anchor must be center or corner.")
    left, bottom = (-width / 2, -depth / 2) if anchor == "center" else (0.0, 0.0)
    local = [(left, bottom), (left + width, bottom),
             (left + width, bottom + depth), (left, bottom + depth)]
    if mirror:
        local = [(px, -py) for px, py in local]
        # Reflection reverses winding; keep the polygon CCW for downstream
        # hatches and geometry consumers while retaining the insertion vertex.
        local = [local[0], *reversed(local[1:])]
    cosine, sine = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    points = [(x + cosine * px - sine * py, y + sine * px + cosine * py)
              for px, py in local]
    if (not all(math.isfinite(c) for p in points for c in p)
            or any(a == b for a, b in zip(points, points[1:] + points[:1]))):
        raise ValueError("Pillar geometry exceeds the supported numeric range.")
    return points


def _circle_geometry(point, diameter):
    center = point2(point)
    radius = _dimension(_dimension(diameter) / 2)
    if not all(math.isfinite(c + side * radius) for c in center for side in (-1, 1)):
        raise ValueError("Pillar geometry exceeds the supported numeric range.")
    return center, radius


def _check_layer(document):
    layers = document.doc.layers
    if PILLAR_LAYER in layers and layers.get(PILLAR_LAYER).is_locked():
        raise ValueError(_t('Layer {a0} is locked.', a0=PILLAR_LAYER))


def pillar_data(entity):
    """Read classification without imposing a managed-geometry constraint."""
    if entity is None or not getattr(entity, "is_alive", False):
        return None
    try:
        text = "".join(value for code, value in entity.get_xdata(APPID) if code == 1000)
        if len(text) > 4096:
            return None
        data = json.loads(text)
        if not isinstance(data, dict) or data.get("schema") != _SCHEMA or data.get("type") != "pillar":
            return None
        expected = {"rectangular": "LWPOLYLINE", "circular": "CIRCLE"}.get(data.get("shape"))
        return data if entity.dxftype() == expected else None
    except (AttributeError, ValueError, TypeError, KeyError):
        return None
    except Exception:
        # ezdxf raises DXFValueError when an entity has no XDATA for APPID.
        return None


def is_pillar(entity):
    return pillar_data(entity) is not None


class AddPillarCommand(Command):
    """Create an outline, background mask and two axes as one reversible operation."""

    needs_regen = True

    def __init__(self, document, shape, geometry):
        _check_modelspace(document)
        _check_layer(document)
        self.shape = shape
        self.geometry = geometry
        self.name = "Rectangular pillar" if shape == "rectangular" else "Circular pillar"
        self.entity = None
        self.details = ()
        self._old_draw_order = None
        self._created_layer = False
        self._created_appid = False
        self.space(document)

    @property
    def entities(self):
        return (() if self.entity is None else (self.entity,)) + tuple(self.details)

    def _make_entity(self):
        from ezdxf.entities import Circle, LWPolyline

        attributes = {"layer": PILLAR_LAYER, "color": PILLAR_COLOR}
        if self.shape == "rectangular":
            entity = LWPolyline.new(dxfattribs=attributes)
            entity.set_points(self.geometry, format="xy")
            entity.closed = True
        else:
            center, radius = self.geometry
            entity = Circle.new(dxfattribs={**attributes, "center": center, "radius": radius})
        payload = {"schema": _SCHEMA, "type": "pillar", "shape": self.shape}
        entity.set_xdata(APPID, [(1000, json.dumps(payload, separators=(",", ":")))])
        return entity

    def _create_resources(self, document):
        self._created_layer = False
        self._created_appid = False
        if APPID not in document.doc.appids:
            document.doc.appids.add(APPID)
            self._created_appid = True
        if PILLAR_LAYER not in document.doc.layers:
            document.doc.layers.add(PILLAR_LAYER, color=PILLAR_COLOR, lineweight=actions.LAYER_LINEWEIGHTS[PILLAR_LAYER])
            self._created_layer = True
        else:
            layer = document.doc.layers.get(PILLAR_LAYER)
            layer.color = PILLAR_COLOR
            if layer.dxf.hasattr("true_color"):
                layer.dxf.discard("true_color")
            actions.apply_architecture_layer_lineweight(document.doc, PILLAR_LAYER)
        if PILLAR_AXIS_LINETYPE not in document.doc.linetypes:
            document.doc.linetypes.add(
                PILLAR_AXIS_LINETYPE,
                pattern=list(PILLAR_AXIS_PATTERN),
                description="Architecture pillar axis dashed line",
            )

    def _remove_resources(self, document):
        placed = [entity for block in document.doc.blocks for entity in block]
        if self._created_layer and PILLAR_LAYER in document.doc.layers:
            used = any(entity.dxf.get("layer", "0") == PILLAR_LAYER for entity in placed)
            if not used and document.doc.header.get("$CLAYER", "0") != PILLAR_LAYER:
                document.doc.layers.remove(PILLAR_LAYER)
        if self._created_appid and APPID in document.doc.appids:
            if not any(entity.has_xdata(APPID) for entity in placed):
                document.doc.appids.remove(APPID)

    def do(self, document):
        from .pillarassoc import bind_details, make_details, _FILL_HANDLES

        _check_layer(document)
        space = self.space(document)
        dirty_before = document.dirty
        reused = self.entity is not None and self.entity.is_alive
        previous_order = dict(space.get_redraw_order())
        try:
            self._create_resources(document)
            if not reused:
                self.entity = self._make_entity()
                self.details = make_details(self.entity)
            space.add_entity(self.entity)
            for entity in self.details:
                space.add_entity(entity)
            if not reused:
                bind_details(self.entity, self.details)
            order = dict(previous_order)
            self._old_draw_order = {entity.dxf.handle: order.get(entity.dxf.handle)
                                    for entity in self.entities}
            # Keep the mask above ordinary model geometry, but the outline and
            # axes above the mask. High sort handles are drawn late/on top.
            order[self.details[0].dxf.handle] = "FFFFF0"
            order[self.entity.dxf.handle] = "FFFFF1"
            order[self.details[1].dxf.handle] = "FFFFF2"
            order[self.details[2].dxf.handle] = "FFFFF3"
            space.set_redraw_order(order)
        except Exception:
            for entity in self.entities:
                if entity is None or not entity.is_alive:
                    continue
                if entity.dxf.get("owner") == space.block_record_handle:
                    if reused:
                        space.unlink_entity(entity)
                    else:
                        space.delete_entity(entity)
                elif not reused:
                    if entity.doc is document.doc:
                        document.doc.entitydb.delete_entity(entity)
                    else:
                        entity.destroy()
            if not reused:
                self.entity = None
                self.details = ()
            if dict(space.get_redraw_order()) != previous_order:
                space.set_redraw_order(previous_order)
            self._remove_resources(document)
            document.dirty = dirty_before
            raise
        known = set(getattr(document.doc, _FILL_HANDLES, ()))
        known.add(self.details[0].dxf.handle)
        setattr(document.doc, _FILL_HANDLES, known)
        document.dirty = True

    def undo(self, document):
        space = self.space(document)
        self.removed_handles = [entity.dxf.handle for entity in self.entities if entity.is_alive]
        order = dict(space.get_redraw_order())
        for entity in self.entities:
            handle = entity.dxf.handle
            previous = (self._old_draw_order or {}).get(handle)
            if previous is None:
                order.pop(handle, None)
            else:
                order[handle] = previous
        if order != dict(space.get_redraw_order()):
            space.set_redraw_order(order)
        for entity in reversed(self.entities):
            if entity.is_alive and entity.dxf.get("owner") == space.block_record_handle:
                space.unlink_entity(entity)
        self._remove_resources(document)
        document.dirty = True


def add_rectangular_pillar(document, point, width, depth, angle=0, anchor="center", mirror=False):
    """Return an undoable command producing a closed native LWPOLYLINE."""
    points = rectangular_points(point, width, depth, angle, anchor, mirror)
    return AddPillarCommand(document, "rectangular", points)


def add_circular_pillar(document, point, diameter):
    """Return an undoable command producing a native CIRCLE."""
    return AddPillarCommand(document, "circular", _circle_geometry(point, diameter))
