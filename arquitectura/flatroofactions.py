# SPDX-License-Identifier: GPL-3.0-or-later
"""Transactional insertion of flat-roof and parapet contours."""
from __future__ import annotations
import math

from ezdxf.entities import Line

from core.commands import Command
from . import actions
from .annotations import unit_factor
from .flatroofs import flat_roof_geometry
from .roofactions import (ROOF_COLOR, ROOF_LAYER, _Resources, _check_layers,
                          _restore_detached, _snapshot)


class AddFlatRoofCommand(Command):
    """Keep all native entity identities and restore resources on failure."""

    name = "Flat roof"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, points, *, metres_per_unit=None, peto_m=1.0, holes=None):
        actions._check_modelspace(document)
        _check_layers(document, False)
        self.metres_per_unit = unit_factor(document, metres_per_unit)
        from .roof_openings import document_holes,hole_tags
        points=tuple(points)
        if not math.isfinite(peto_m) or not 0 <= peto_m <= 5:
            raise ValueError('Altura de peto entre 0 y 5 m.')
        if holes is None:
            holes=document_holes(document,points)
        self.geometry = flat_roof_geometry(points, metres_per_unit=self.metres_per_unit,
                                          holes=holes,hole_petos=peto_m>0)
        self._drawing = document.doc
        self.space(document)
        self._resources = _Resources(False)
        self._applied = self._ever_applied = False
        self.removed_handles = []
        def draw_ring(ring,color):
            return tuple(Line.new(dxfattribs={
                "layer": ROOF_LAYER, "color": color, "linetype": "CONTINUOUS",
                "lineweight": -1, "start": ring[index],
                "end": ring[(index + 1) % len(ring)],
            }) for index in range(len(ring)))
        colors=(ROOF_COLOR,ROOF_COLOR,8)
        self.outline,self.middle,self.inner=(draw_ring(ring,color) for ring,color in zip(self.geometry.contours,colors))
        hole_rings=(tuple((ring,color) for rings in self.geometry.hole_peto_contours for ring,color in zip(rings,colors))
                    if self.geometry.hole_peto_contours else tuple((ring,ROOF_COLOR) for ring in self.geometry.holes))
        self.hole_lines=tuple(line for ring,color in hole_rings for line in draw_ring(ring,color))
        self.entities = self.outline + self.middle + self.inner + self.hole_lines
        from .roof_elevations import APPID
        for index,entity in enumerate(self.outline):
            tags=[(1000, 'FLAT'), (1040, float(peto_m)/self.metres_per_unit)]
            if index==0:
                if self.geometry.hole_peto_contours:
                    tags.append((1000,'HOLE_PETO_V1'))
                tags.extend(hole_tags(self.geometry.holes))
            entity.set_xdata(APPID,tags)

    def _check_drawing(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Create the roof in its original Model drawing.")

    def _check_detached(self):
        for entity in self.entities:
            if (not entity.is_alive or entity.dxf.get("owner") is not None
                    or entity.doc not in (None, self._drawing)):
                raise ValueError("The roof entities are unavailable for this operation.")
            handle = entity.dxf.get("handle")
            if handle is not None and self._drawing.entitydb.get(handle) is not entity:
                raise ValueError("The roof entities are unavailable for this operation.")

    def do(self, document):
        self._check_drawing(document)
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        if not self._ever_applied:
            actions._check_modelspace(document)
            if document.current_space() is not self._space:
                raise ValueError("Create the roof in its original Model drawing.")
        _check_layers(document, False)
        self._check_detached()
        saved = tuple(_snapshot(entity) for entity in self.entities)
        dirty, revision = document.dirty, document.revision
        placed = []
        try:
            self._resources.create(document)
            from .roof_elevations import APPID
            if APPID not in self._drawing.appids: self._drawing.appids.new(APPID)
            for entity in self.entities:
                placed.append(entity)
                self._space.add_entity(entity)
        except Exception:
            for entity in reversed(placed):
                if (entity.is_alive and entity.doc is self._drawing
                        and entity.dxf.get("owner") == self._space.block_record_handle):
                    self._space.unlink_entity(entity)
            for entity, state in zip(self.entities, saved):
                _restore_detached(self._drawing, entity, state)
            self._resources.undo(document)
            document._dirty, document.revision = dirty, revision
            raise
        self._applied = self._ever_applied = True
        self.removed_handles = []
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        self._check_drawing(document)
        self._resources.check_color_target(document)
        for entity in self.entities:
            if (not entity.is_alive or entity.doc is not self._drawing
                    or entity.dxf.get("owner") != self._space.block_record_handle):
                raise ValueError("The roof entities are unavailable for this operation.")
        removed = []
        dirty, revision = document.dirty, document.revision
        try:
            for entity in reversed(self.entities):
                removed.append(entity)
                self._space.unlink_entity(entity)
            self._resources.undo(document)
        except Exception:
            for entity in reversed(removed):
                if entity.is_alive and entity.dxf.get("owner") is None:
                    self._space.add_entity(entity)
            document._dirty, document.revision = dirty, revision
            raise
        self.removed_handles = [entity.dxf.handle for entity in self.entities]
        self._applied = False
        document.dirty = True


def add_flat_roof(document, points, *, metres_per_unit=None, peto_m=1.0):
    """Prepare an independent flat roof; do not adopt or mutate its source."""
    return AddFlatRoofCommand(document, points, metres_per_unit=metres_per_unit, peto_m=peto_m)
