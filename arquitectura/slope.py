# SPDX-License-Identifier: GPL-3.0-or-later
"""A native ramp line with an exact percentage grade and a temporary reference."""
from __future__ import annotations

from dataclasses import dataclass
import math

from ezdxf.entities import Line

from core import actions as cad_actions
from core.commands import Command
from .actions import _check_modelspace
from .geometry import point2


_RANGE_ERROR = "Ramp slope geometry exceeds the supported numeric range."


def _number(value, message):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(message) from exc
    if isinstance(value, bool) or not math.isfinite(result):
        raise ValueError(message)
    return result


def _point(value):
    try:
        if isinstance(value[0], bool) or isinstance(value[1], bool):
            raise ValueError("A point needs two finite coordinates.")
        result = point2(value)
        if len(value) > 2:
            z = _number(value[2], "Ramp slope points must lie in the XY plane (Z = 0).")
            if abs(z) > 1e-9:
                raise ValueError("Ramp slope points must lie in the XY plane (Z = 0).")
        return result
    except (TypeError, IndexError, KeyError) as exc:
        raise ValueError("A point needs two finite coordinates.") from exc


def _axis(value):
    try:
        x, y = (_number(value[i], "The ramp reference axis needs two finite coordinates.")
                for i in (0, 1))
    except (TypeError, IndexError, KeyError) as exc:
        raise ValueError("The ramp reference axis needs two finite coordinates.") from exc
    length = math.hypot(x, y)
    if not math.isfinite(length) or length <= 0:
        raise ValueError("The ramp reference axis must have a nonzero finite length.")
    return x / length, y / length


def _grade_rise(run, percent):
    # frexp/ldexp avoids an overflowing run*percent intermediate and avoids
    # underflowing percent/100 when the final elevation is representable.
    run_m, run_e = math.frexp(run)
    pct_m, pct_e = math.frexp(percent)
    try:
        value = math.ldexp(run_m * pct_m / 100., run_e + pct_e)
    except OverflowError as exc:
        raise ValueError(_RANGE_ERROR) from exc
    if not math.isfinite(value) or (percent != 0 and value == 0):
        raise ValueError(_RANGE_ERROR)
    return value


def _endpoint(start, run, rise, axis):
    normal = -axis[1], axis[0]
    try:
        endpoint = tuple(math.fsum((start[i], axis[i] * run, normal[i] * rise))
                         for i in (0, 1))
        delta = tuple(endpoint[i] - start[i] for i in (0, 1))
        represented_run = math.fsum(delta[i] * axis[i] for i in (0, 1))
        represented_rise = math.fsum(delta[i] * normal[i] for i in (0, 1))
    except (OverflowError, ValueError) as exc:
        raise ValueError(_RANGE_ERROR) from exc
    if not all(math.isfinite(value) for value in (*endpoint, *delta, represented_run, represented_rise)):
        raise ValueError(_RANGE_ERROR)
    if represented_run == 0 or math.copysign(1, represented_run) != math.copysign(1, run):
        raise ValueError(_RANGE_ERROR)
    if rise != 0 and (represented_rise == 0 or math.copysign(1, represented_rise) != math.copysign(1, rise)):
        raise ValueError(_RANGE_ERROR)
    resolution = max(math.ulp(value) for value in (*start, *endpoint)) * 8
    if (not math.isclose(represented_run, run, rel_tol=1e-12, abs_tol=resolution)
            or not math.isclose(represented_rise, rise, rel_tol=1e-12, abs_tol=resolution)):
        raise ValueError(_RANGE_ERROR)
    return endpoint


@dataclass(frozen=True)
class SlopeGeometry:
    start: tuple
    baseline_end: tuple
    inclined_end: tuple
    baseline_run: float
    inclined_run: float
    slope_percent: float
    axis: tuple

    @property
    def segments(self):
        return ((self.start, self.inclined_end),)


def slope_geometry(start, baseline_run, slope_percent, *, inclined_run=None, axis=(1., 0.)):
    """An exact inclined segment, without creating entities.

    ``baseline_run`` selects the temporary reference length and left/right direction.
    ``inclined_run`` is the positive horizontal projection of the ramp line;
    its default is the reference length. Positive grades rise along the
    axis's positive perpendicular, even when the reference points left.
    """
    start, axis = _point(start), _axis(axis)
    baseline_run = _number(baseline_run, "The reference horizontal length must be finite and nonzero.")
    if baseline_run == 0:
        raise ValueError("The reference horizontal length must be finite and nonzero.")
    slope_percent = _number(slope_percent, "Enter a finite slope percentage.")
    if inclined_run is None:
        inclined_run = abs(baseline_run)
    inclined_run = _number(inclined_run, "The inclined horizontal length must be finite and greater than zero.")
    if inclined_run <= 0:
        raise ValueError("The inclined horizontal length must be finite and greater than zero.")
    signed_run = math.copysign(inclined_run, baseline_run)
    rise = _grade_rise(inclined_run, slope_percent)
    baseline_end = _endpoint(start, baseline_run, 0., axis)
    inclined_end = _endpoint(start, signed_run, rise, axis)
    return SlopeGeometry(start, baseline_end, inclined_end, baseline_run,
                         inclined_run, slope_percent, axis)


def _check_layer(document, name):
    if name not in document.doc.layers:
        raise ValueError("The ramp drawing layer no longer exists.")
    if document.doc.layers.get(name).is_locked():
        raise ValueError("The ramp drawing layer is locked.")


class AddSlopeCommand(Command):
    """Create the inclined native line, retaining its identity on undo."""

    name = "Ramp slope"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, start, baseline_run, slope_percent, *, inclined_run=None, axis=(1., 0.)):
        _check_modelspace(document)
        self.geometry = slope_geometry(start, baseline_run, slope_percent,
                                       inclined_run=inclined_run, axis=axis)
        self._drawing = document.doc
        self.layer = document.doc.header.get("$CLAYER", "0")
        _check_layer(document, self.layer)
        self.space(document)
        self.entities = tuple(Line.new(dxfattribs={"start": first, "end": last})
                              for first, last in self.geometry.segments)
        for entity in self.entities:
            cad_actions.dress_new_entity(document, entity, self.layer)
        self._applied = self._ever_applied = False

    def _check_drawing(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Create the ramp slope in its original Model drawing.")

    def do(self, document):
        self._check_drawing(document)
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        if not self._ever_applied:
            _check_modelspace(document)
        _check_layer(document, self.layer)
        for entity in self.entities:
            if (not entity.is_alive or entity.dxf.get("owner") is not None
                    or entity.doc not in (None, self._drawing)):
                raise ValueError("The ramp line is unavailable for this operation.")
            handle = entity.dxf.handle
            if handle is not None and self._drawing.entitydb.get(handle) is not entity:
                raise ValueError("The ramp line is unavailable for this operation.")
        before = tuple((entity.doc, entity.dxfattribs()) for entity in self.entities)
        dirty, revision = document.dirty, document.revision
        placed = []
        try:
            for entity in self.entities:
                # Binding can succeed and still raise before returning.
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
                raise ValueError("The ramp line is unavailable for this operation.")
        removed = []
        dirty, revision = document.dirty, document.revision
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


def add_slope(document, start, baseline_run, slope_percent, *, inclined_run=None, axis=(1., 0.)):
    return AddSlopeCommand(document, start, baseline_run, slope_percent,
                           inclined_run=inclined_run, axis=axis)
