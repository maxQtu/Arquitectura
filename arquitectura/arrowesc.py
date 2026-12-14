# SPDX-License-Identifier: GPL-3.0-or-later
"""Scale-aware outlined and filled arrow annotations."""
from __future__ import annotations

import math

from core.commands import Command
from core import actions as cad_actions
from ezdxf.entities import Line, Solid

from .annotations import working_scale, unit_factor


ARROW_LENGTH_MM = 4.0
ARROW_HALF_WIDTH_MM = 3.0
ARROW_SHAFT_HALF_WIDTH_MM = 0.9
SYMBOL_LAYER = "ARQ-SIMBOLOS"
SYMBOL_COLOR = 1


def _point(value):
    try:
        x, y = float(value[0]), float(value[1])
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError("Choose two valid points for the scale arrow.") from exc
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError("Choose two valid points for the scale arrow.")
    return (x, y)


def _paper_units(document, millimetres):
    factor = unit_factor(document)
    if not math.isfinite(factor) or factor <= 0:
        factor = 1.0
    return float(millimetres) / 1000.0 * working_scale(document) / factor


def arrow_geometry(document, start, end):
    start, end = _point(start), _point(end)
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if not math.isfinite(length) or length <= 1e-9:
        raise ValueError("The scale arrow start and end points must be different.")
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    head_len = _paper_units(document, ARROW_LENGTH_MM)
    half = _paper_units(document, ARROW_HALF_WIDTH_MM)
    radius = 0.0
    back = (end[0] - ux * head_len, end[1] - uy * head_len)
    left = (back[0] + nx * half, back[1] + ny * half)
    right = (back[0] - nx * half, back[1] - ny * half)
    segments = (
        (start, end),
        (end, left),
        (left, right),
        (right, end),
    )
    return start, end, radius, segments


def filled_arrow_polygons(document, start, end):
    """Return a wide arrow shaft and triangular head in DXF SOLID vertex order.

    Both shapes are ordinary SOLIDs, deliberately not HATCH: hiding the
    drawing's hatch patterns must not hide architectural annotation arrows.
    """
    start, end = _point(start), _point(end)
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if not math.isfinite(length) or length <= 1e-9:
        raise ValueError("The scale arrow start and end points must be different.")
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    # Limit the printed head size on short arrows: the head cannot pass
    # the start point and the rectangular shaft remains visible.
    head_length = min(_paper_units(document, ARROW_LENGTH_MM), length * 0.45)
    half_head = min(_paper_units(document, ARROW_HALF_WIDTH_MM), length * 0.35)
    half_shaft = min(_paper_units(document, ARROW_SHAFT_HALF_WIDTH_MM), half_head / 3.0)
    if not all(math.isfinite(x) and x > 0 for x in
               (head_length, half_head, half_shaft)):
        raise ValueError("The scale arrow dimensions are invalid.")

    back = (end[0] - ux * head_length, end[1] - uy * head_length)

    def offset(point, half):
        return (point[0] + nx * half, point[1] + ny * half), (
            point[0] - nx * half, point[1] - ny * half)

    shaft_left_start, shaft_right_start = offset(start, half_shaft)
    shaft_left_end, shaft_right_end = offset(back, half_shaft)
    head_left, head_right = offset(back, half_head)
    # DXF SOLID order is 0 -> 1 -> 3 -> 2 for a quadrilateral.
    shaft = (shaft_left_start, shaft_right_start,
             shaft_left_end, shaft_right_end)
    head = (head_left, end, head_right, head_right)
    return shaft, head


def filled_arrow_entities(document, start, end):
    """Construct detached SOLID entities, shared by insertion and preview."""
    return tuple(Solid.new(dxfattribs={
        'vtx0': points[0], 'vtx1': points[1],
        'vtx2': points[2], 'vtx3': points[3],
    }) for points in filled_arrow_polygons(document, start, end))


class AddScaleArrowCommand(Command):
    name = "Scale arrow"
    needs_regen = True

    def __init__(self, document, start, end):
        if getattr(document, "edit_block", None) is not None or getattr(document, "active_layout", None) is not None:
            raise ValueError("Scale arrows must be created in Model space.")
        self._drawing = document.doc
        self.layer = SYMBOL_LAYER
        if self.layer in document.doc.layers and document.doc.layers.get(self.layer).is_locked():
            raise ValueError("Layer ARQ-SIMBOLOS is locked.")
        self._layer_created = False
        self._layer_previous = None
        self.entities = self._make_entities(document, start, end)
        for entity in self.entities:
            cad_actions.dress_new_entity(document, entity, self.layer)
            entity.dxf.layer = self.layer
            entity.dxf.color = 256  # ByLayer: ARQ-SIMBOLOS controls the red appearance.
            if entity.dxf.hasattr("true_color"):
                entity.dxf.discard("true_color")
        self.space(document)
        self._applied = False

    def _make_entities(self, document, start, end):
        _start, _end, _radius, segments = arrow_geometry(document, start, end)
        return tuple(Line.new(dxfattribs={"start": a, "end": b})
                     for a, b in segments)

    def do(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Create the scale arrow in its original drawing.")
        if self._applied:
            raise ValueError("This scale arrow is already applied.")
        space = self.space(document)
        placed = []
        layer = None
        try:
            if self.layer not in document.doc.layers:
                layer = document.doc.layers.add(self.layer, color=SYMBOL_COLOR)
                self._layer_created = True
            else:
                layer = document.doc.layers.get(self.layer)
                if layer.is_locked():
                    raise ValueError("Layer ARQ-SIMBOLOS is locked.")
                self._layer_previous = (layer.dxf.get("color"), layer.dxf.get("true_color") if layer.dxf.hasattr("true_color") else None, layer.dxf.hasattr("true_color"))
                layer.color = SYMBOL_COLOR
                if layer.dxf.hasattr("true_color"):
                    layer.dxf.discard("true_color")
            for entity in self.entities:
                placed.append(entity)
                space.add_entity(entity)
        except Exception:
            for entity in reversed(placed):
                if entity.is_alive and entity.dxf.get("owner") == space.block_record_handle:
                    space.unlink_entity(entity)
            if self._layer_created and self.layer in document.doc.layers:
                document.doc.layers.remove(self.layer)
                self._layer_created = False
            elif self._layer_previous is not None and layer is not None:
                old_color, old_true, had_true = self._layer_previous
                layer.dxf.color = old_color
                if had_true:
                    layer.dxf.true_color = old_true
                elif layer.dxf.hasattr("true_color"):
                    layer.dxf.discard("true_color")
            raise
        self._applied = True
        self.removed_handles = []
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        space = self.space(document)
        handles = []
        for entity in reversed(self.entities):
            if entity.is_alive and entity.dxf.get("owner") == space.block_record_handle:
                handles.append(entity.dxf.handle)
                space.unlink_entity(entity)
        self.removed_handles = [h for h in handles if h]
        if self._layer_created and self.layer in document.doc.layers:
            # Remove only the resource introduced by this command and only when unused.
            used = any(e.dxf.get("layer", "0") == self.layer for block in document.doc.blocks for e in block)
            if not used and document.doc.header.get("$CLAYER", "0") != self.layer:
                document.doc.layers.remove(self.layer)
            self._layer_created = False
        elif self._layer_previous is not None and self.layer in document.doc.layers:
            layer = document.doc.layers.get(self.layer)
            old_color, old_true, had_true = self._layer_previous
            layer.dxf.color = old_color
            if had_true:
                layer.dxf.true_color = old_true
            elif layer.dxf.hasattr("true_color"):
                layer.dxf.discard("true_color")
        self._applied = False
        document.dirty = True


class AddFilledScaleArrowCommand(AddScaleArrowCommand):
    """Filled arrow sharing the scale, layer and undo semantics of the outline."""
    name = "Filled scale arrow"

    def _make_entities(self, document, start, end):
        return filled_arrow_entities(document, start, end)
