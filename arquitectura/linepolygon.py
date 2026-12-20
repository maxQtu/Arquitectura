# SPDX-License-Identifier: GPL-3.0-or-later
"""Convert a closed chain of native LINE entities into one closed LWPOLYLINE."""
from __future__ import annotations
from .textos import _t

import math

from ezdxf.entities import LWPolyline
from core.commands import Command
from .actions import _check_modelspace


def _pt(value):
    return float(value[0]), float(value[1])


def _line_points(entity):
    if entity is None or not getattr(entity, "is_alive", False) or entity.dxftype() != "LINE":
        raise ValueError("Select only LINE entities that form one closed polygon.")
    a, b = _pt(entity.dxf.start), _pt(entity.dxf.end)
    if not all(math.isfinite(v) for p in (a, b) for v in p) or math.dist(a, b) <= 1e-12:
        raise ValueError("Selected lines must have finite nonzero length.")
    return a, b


def _tol(lines):
    lengths = [math.dist(*_line_points(e)) for e in lines]
    return max(1e-9, max(lengths, default=1.0) * 1e-8)


def _same(a, b, tol):
    return math.dist(a, b) <= tol


def ordered_vertices(lines):
    lines = tuple(lines)
    if len(lines) < 3:
        raise ValueError("Select at least three connected LINE entities.")
    tol = _tol(lines)
    remaining = list(lines)
    first = remaining.pop(0)
    a, b = _line_points(first)
    vertices = [a, b]
    current = b
    while remaining:
        matches = []
        for i, entity in enumerate(remaining):
            p, q = _line_points(entity)
            if _same(p, current, tol):
                matches.append((i, q))
            elif _same(q, current, tol):
                matches.append((i, p))
        if len(matches) != 1:
            raise ValueError("The selected lines must form one unbranched closed chain.")
        index, nxt = matches[0]
        remaining.pop(index)
        vertices.append(nxt)
        current = nxt
    if not _same(vertices[-1], vertices[0], tol):
        raise ValueError("The selected lines do not form a closed polygon.")
    vertices.pop()
    if len(vertices) < 3:
        raise ValueError("The selected lines do not form a valid polygon.")
    area2 = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(vertices, vertices[1:] + vertices[:1]))
    if abs(area2) <= tol * tol:
        raise ValueError("The selected lines form a zero-area polygon.")
    return tuple(vertices)


def _style(entity):
    attrs = {"layer": entity.dxf.get("layer", "0")}
    for key in ("color", "linetype", "lineweight", "ltscale", "true_color", "transparency"):
        try:
            value = entity.dxf.get(key)
        except Exception:
            continue
        if value is not None:
            attrs[key] = value
    return attrs


class LinesToPolygonCommand(Command):
    name = "Lines to polygon"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, lines):
        _check_modelspace(document)
        self.lines = tuple(lines)
        self.vertices = ordered_vertices(self.lines)
        model = document.doc.modelspace()
        for entity in self.lines:
            if entity.doc is not document.doc or entity.dxf.get("owner") != model.block_record_handle:
                raise ValueError("Select LINE entities from the current Model space.")
            layer = entity.dxf.get("layer", "0")
            if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
                raise ValueError(_t('Layer {a0} is locked.', a0=layer))
        self._drawing = document.doc
        self._space = model
        self.polyline = LWPolyline.new(dxfattribs=_style(self.lines[0]))
        self.polyline.set_points(self.vertices, format="xy")
        self.polyline.closed = True
        self._applied = False

    def do(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Create the polygon in its original drawing.")
        if self._applied:
            raise ValueError("This operation is already applied.")
        for entity in self.lines:
            if not entity.is_alive or entity.dxf.get("owner") != self._space.block_record_handle:
                raise ValueError("One of the selected lines is no longer available.")
        for entity in self.lines:
            self._space.unlink_entity(entity)
        self._space.add_entity(self.polyline)
        self._applied = True
        document.dirty = True
        document.revision += 1

    def undo(self, document):
        if not self._applied:
            return
        if self.polyline.is_alive and self.polyline.dxf.get("owner") == self._space.block_record_handle:
            self._space.unlink_entity(self.polyline)
        for entity in self.lines:
            if entity.is_alive and entity.dxf.get("owner") is None:
                self._space.add_entity(entity)
        self._applied = False
        document.dirty = True
        document.revision += 1


def lines_to_polygon(document, lines):
    return LinesToPolygonCommand(document, lines)
