# SPDX-License-Identifier: GPL-3.0-or-later
"""Equally spaced native points on a transversal between two LINE entities."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re

from ezdxf.entities import Point

from core import actions as cad_actions
from core.commands import Command
from .actions import _check_modelspace
from .geometry import point2
from . import linework


_SELECT = "Select a straight LINE as a division reference."
_RANGE = "Division geometry exceeds the supported numeric range."
_COUNT = "Enter a whole number of equal parts from 2 to 1000."
_POSITION = "Choose a division position within the common span of both lines."


def number_of_parts(value):
    if isinstance(value, bool):
        raise ValueError(_COUNT)
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"\+?[0-9]+", value.strip()):
        try:
            number = int(value)
        except ValueError as exc:
            raise ValueError(_COUNT) from exc
    else:
        raise ValueError(_COUNT)
    if not 2 <= number <= 1000:
        raise ValueError(_COUNT)
    return number


def _point(value):
    try:
        if isinstance(value[0], bool) or isinstance(value[1], bool):
            raise ValueError("A point needs two finite coordinates.")
        result = point2(value)
        if len(value) > 2:
            try:
                z = float(value[2])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("Division points must lie in the XY plane (Z = 0).") from exc
            if isinstance(value[2], bool) or not math.isfinite(z) or abs(z) > 1e-9:
                raise ValueError("Division points must lie in the XY plane (Z = 0).")
        return result
    except (TypeError, IndexError, KeyError, OverflowError) as exc:
        raise ValueError("A point needs two finite coordinates.") from exc


def reference_geometry(entity):
    if entity is None or not getattr(entity, "is_alive", False) or entity.dxftype() != "LINE":
        raise ValueError(_SELECT)
    first, last = _point(entity.dxf.start), _point(entity.dxf.end)
    thickness = float(entity.dxf.get("thickness", 0))
    if not math.isfinite(thickness) or abs(thickness) > 1e-9:
        raise ValueError("Division reference lines must have zero DXF extrusion thickness.")
    length = math.dist(first, last)
    epsilon = linework._epsilon((first, last), length)
    if not math.isfinite(length) or length <= epsilon:
        raise ValueError("Division reference lines must have nonzero length.")
    axis = (last[0] - first[0]) / length, (last[1] - first[1]) / length
    return {"start": first, "end": last, "length": length, "axis": axis,
            "normal": (-axis[1], axis[0]), "epsilon": epsilon}


def reference_info(document, entity):
    """Read a Model-space reference without requiring its layer to be editable."""
    _check_modelspace(document)
    if (entity is None or not getattr(entity, "is_alive", False)
            or entity.doc is not document.doc
            or entity.dxf.get("owner") != document.doc.modelspace().block_record_handle):
        raise ValueError("Select entities in the current Model space.")
    return reference_geometry(entity)


def _local(origin, point, axis, normal):
    try:
        delta = tuple(point[i] - origin[i] for i in (0, 1))
        result = tuple(math.fsum(delta[i] * direction[i] for i in (0, 1))
                       for direction in (axis, normal))
    except (ArithmeticError, ValueError) as exc:
        raise ValueError(_RANGE) from exc
    if not all(math.isfinite(value) for value in result):
        raise ValueError(_RANGE)
    return result


def reference_pair(first, second):
    """Validate a pair with a unique perpendicular transversal and shared span."""
    if first is second:
        raise ValueError("Select two different lines for the division.")
    a, b = reference_geometry(first), reference_geometry(second)
    c = _local(a["start"], b["start"], a["axis"], a["normal"])
    d = _local(a["start"], b["end"], a["axis"], a["normal"])
    epsilon = linework._epsilon((a["start"], a["end"], b["start"], b["end"]),
                                 max(a["length"], b["length"]))
    if abs(d[0] - c[0]) <= epsilon:
        raise ValueError("The second line must not be perpendicular to the first division reference.")
    if max(abs(c[1]), abs(d[1])) <= epsilon:
        raise ValueError("Coincident lines cannot enclose a division distance.")
    limits = max(0., min(c[0], d[0])), min(a["length"], max(c[0], d[0]))
    if limits[0] > limits[1] + epsilon:
        raise ValueError("The division reference segments have no common projected span.")
    return a, b, c, d, limits, epsilon


@dataclass(frozen=True)
class DivisionGeometry:
    start: tuple
    end: tuple
    points: tuple
    parts: int
    distance: float
    spacing: float


def division_geometry(first, second, position, parts):
    """Return N-1 interior points; the chosen row is normal to the first LINE."""
    parts = number_of_parts(parts)
    position = _point(position)
    a, b, c, d, limits, epsilon = reference_pair(first, second)
    station = _local(a["start"], position, a["axis"], a["normal"])[0]
    if station < limits[0] - epsilon or station > limits[1] + epsilon:
        raise ValueError(_POSITION)
    station = max(limits[0], min(limits[1], station))
    parameter = (station - c[0]) / (d[0] - c[0])
    if not -1e-9 <= parameter <= 1 + 1e-9:
        raise ValueError(_POSITION)
    parameter = max(0., min(1., parameter))
    try:
        start = tuple(math.fsum((a["start"][i], a["axis"][i] * station)) for i in (0, 1))
        end = tuple(math.fsum((b["start"][i], (b["end"][i] - b["start"][i]) * parameter))
                    for i in (0, 1))
        delta = tuple(end[i] - start[i] for i in (0, 1))
        distance = math.hypot(*delta)
        spacing = distance / parts
        points = tuple(tuple(math.fsum((start[i], delta[i] * (index / parts))) for i in (0, 1))
                       for index in range(1, parts))
    except (ArithmeticError, ValueError) as exc:
        raise ValueError(_RANGE) from exc
    if not all(math.isfinite(value) for point in (start, *points, end) for value in point):
        raise ValueError(_RANGE)
    if not math.isfinite(distance) or spacing <= epsilon:
        raise ValueError("The division spacing is too small at this drawing scale.")
    for before, after in zip((start, *points), (*points, end)):
        measured = math.dist(before, after)
        if measured <= epsilon or abs(measured - spacing) > epsilon * 4:
            raise ValueError(_RANGE)
    return DivisionGeometry(start, end, points, parts, distance, spacing)


def check_drawing_layer(document, name=None):
    name = document.doc.header.get("$CLAYER", "0") if name is None else name
    if name not in document.doc.layers:
        raise ValueError("The current layer does not exist.")
    if document.doc.layers.get(name).is_locked():
        raise ValueError("The division point layer is locked.")
    return name


class AddDivisionCommand(Command):
    """Create the complete point row atomically and preserve handles on redo."""

    name = "Divide between lines"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, first, second, position, parts):
        reference_info(document, first)
        reference_info(document, second)
        self.geometry = division_geometry(first, second, position, parts)
        self._drawing = document.doc
        self.references = first, second
        self._signatures = tuple(linework._signature(entity, self._drawing.dxfversion)
                                 for entity in self.references)
        self.layer = check_drawing_layer(document)
        self.space(document)
        self.entities = tuple(Point.new(dxfattribs={"location": point}) for point in self.geometry.points)
        for entity in self.entities:
            cad_actions.dress_new_entity(document, entity, self.layer)
        self._applied = self._ever_applied = False

    def _check_drawing(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Create the division in its original Model drawing.")

    def do(self, document):
        self._check_drawing(document)
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        if not self._ever_applied:
            for entity, signature in zip(self.references, self._signatures):
                reference_info(document, entity)
                if not linework._tags_equal(signature, linework._signature(entity, self._drawing.dxfversion)):
                    raise ValueError("The selected geometry changed before the operation was applied.")
        check_drawing_layer(document, self.layer)
        for entity in self.entities:
            if (not entity.is_alive or entity.dxf.get("owner") is not None
                    or entity.doc not in (None, self._drawing)):
                raise ValueError("The division points are unavailable for this operation.")
            handle = entity.dxf.handle
            if handle is not None and self._drawing.entitydb.get(handle) is not entity:
                raise ValueError("The division points are unavailable for this operation.")
        before = tuple((entity.doc, entity.dxfattribs()) for entity in self.entities)
        dirty, revision = document.dirty, document.revision
        placed = []
        try:
            for entity in self.entities:
                placed.append(entity)
                self._space.add_entity(entity)
        except Exception:
            for entity in reversed(placed):
                if entity.is_alive and entity.dxf.get("owner") == self._space.block_record_handle:
                    self._space.unlink_entity(entity)
            for entity, (old_doc, attributes) in zip(self.entities, before):
                if old_doc is None and entity.doc is self._drawing:
                    self._drawing.entitydb.discard(entity)
                    entity.doc = None
                for key in tuple(entity.dxfattribs()):
                    if key not in attributes:
                        entity.dxf.discard(key)
                entity.dxf.update(attributes)
            document.dirty, document.revision = dirty, revision
            raise
        self._applied = self._ever_applied = True
        self.removed_handles = []
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        self._check_drawing(document)
        for entity in self.entities:
            if (not entity.is_alive or entity.doc is not self._drawing
                    or entity.dxf.get("owner") != self._space.block_record_handle):
                raise ValueError("The division points are unavailable for this operation.")
        dirty, revision = document.dirty, document.revision
        removed = []
        try:
            for entity in reversed(self.entities):
                removed.append(entity)
                self._space.unlink_entity(entity)
        except Exception:
            for entity in reversed(removed):
                if entity.is_alive and entity.dxf.get("owner") is None:
                    self._space.add_entity(entity)
            document.dirty, document.revision = dirty, revision
            raise
        self.removed_handles = [entity.dxf.handle for entity in self.entities]
        self._applied = False
        document.dirty = True


def add_division(document, first, second, position, parts):
    return AddDivisionCommand(document, first, second, position, parts)
