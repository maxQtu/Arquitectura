# SPDX-License-Identifier: GPL-3.0-or-later
"""Native multi-region line hatching from detected closed DXF regions."""
from __future__ import annotations

import math
from core.commands import Command
from ezdxf.entities import Hatch
from .actions import _check_modelspace
from .polygonfill import FILL_LAYER, OUTLINE_COLOR, _normalise_circular_boundary

RAYADO_COLOR = 7
from .roomgeometry import room_boundary_geometry


def normalized_region(boundary):
    points = tuple((float(p[0]), float(p[1])) for p in boundary.points)
    bulges = tuple(float(v) for v in boundary.bulges)
    if len(points) != len(bulges):
        raise ValueError('El contorno del area no es valido.')
    # Room detection describes an isolated full CIRCLE with two exact half
    # arcs. DXF HATCH polyline paths require at least three vertices: convert
    # only a validated circle into four exact quarter-circle arcs, without
    # approximating its radius or area with straight chords.
    if len(points) == 2:
        points, bulges = _normalise_circular_boundary(points, bulges)
    if len(points) < 3:
        raise ValueError('El contorno del area no es valido.')
    room_boundary_geometry(points, bulges)
    return tuple((x, y, b) for (x, y), b in zip(points, bulges))


def region_key(rows):
    """Identify an area even when the same circle has a different start angle.

    The room tracer's two semicircles are seeded from the clicked point; the
    quarter-arc vertices of a full circle therefore rotate between clicks.
    A vertex-only key would fail to recognize the same region twice.
    """
    rows = tuple(rows)
    if len(rows) == 4 and all(math.isfinite(v) for row in rows for v in row):
        b = math.tan(math.pi / 8)
        if all(abs(abs(row[2]) - b) < 1e-9 for row in rows) and all(
                row[2] * rows[0][2] > 0 for row in rows):
            (x0, y0, _), (x1, y1, _), (x2, y2, _), (x3, y3, _) = rows
            cx, cy = (x0+x2)*.5, (y0+y2)*.5
            radius = math.hypot(x0-cx, y0-cy)
            tolerance = max(1e-8, radius * 1e-9)
            if (radius > 1e-10 and math.hypot((x1+x3)*.5-cx, (y1+y3)*.5-cy) <= tolerance
                    and all(abs(math.hypot(x-cx, y-cy)-radius) <= tolerance
                            for x, y in ((x1,y1),(x2,y2),(x3,y3)))):
                return ('circle', round(cx, 7), round(cy, 7), round(radius, 7))
    # Preserve the existing key for ordinary polygons and irregular curves.
    return frozenset((round(x, 7), round(y, 7)) for x, y, _ in rows)


def hatch_pattern(hatch, reference1, reference2, angle_degrees, interval):
    """One continuous user-defined pattern line, anchored at reference1.

    The reference vector defines the zero-angle direction; the requested
    angle rotates the rayado relative to that vector. The interval is the
    exact perpendicular separation between adjacent lines in DXF units.
    """
    x1, y1 = map(float, reference1[:2])
    x2, y2 = map(float, reference2[:2])
    dx, dy = x2 - x1, y2 - y1
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2)) or math.hypot(dx, dy) < 1e-10:
        raise ValueError('Los puntos de referencia deben ser distintos.')
    angle = float(angle_degrees)
    distance = float(interval)
    if not math.isfinite(angle) or not math.isfinite(distance) or not (1e-8 <= distance <= 1e9):
        raise ValueError('El angulo debe ser finito y el intervalo mayor que cero.')
    direction = math.atan2(dy, dx) + math.radians(angle)
    theta = math.degrees(direction) % 360.0
    # Pattern definition already includes the final orientation, no second
    # rotation should be applied by ezdxf.
    hatch.set_pattern_fill('ARQ-RAYADO', color=RAYADO_COLOR, angle=0,
                           scale=1, pattern_type=0,
                           definition=[[theta, (x1, y1),
                                        (-math.sin(direction) * distance,
                                         math.cos(direction) * distance), []]])
    return theta


class HatchEnclosedAreas(Command):
    name = 'Rayar area encerrada'
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, regions, reference1, reference2, angle, interval):
        _check_modelspace(document)
        self.drawing = document.doc
        if not 1 <= len(regions) <= 100:
            raise ValueError('Selecciona entre 1 y 100 areas encerradas.')
        self.regions = tuple(normalized_region(r) for r in regions)
        keys = [region_key(r) for r in self.regions]
        if len(set(keys)) != len(keys):
            raise ValueError('Has seleccionado la misma area mas de una vez.')
        self.hatches = []
        for region in self.regions:
            hatch = Hatch.new(dxfattribs={'layer': FILL_LAYER, 'color': RAYADO_COLOR})
            hatch_pattern(hatch, reference1, reference2, angle, interval)
            hatch.dxf.associative = 0  # Detected walls are not replaced with outline entities.
            hatch.paths.add_polyline_path(region, is_closed=True, flags=1)
            self.hatches.append(hatch)
        self._applied = False

    @property
    def entities(self):
        return tuple(self.hatches)

    def do(self, document):
        if document.doc is not self.drawing or self._applied:
            raise ValueError('No se puede aplicar el rayado en este dibujo.')
        _check_modelspace(document)
        space = document.doc.modelspace()
        if FILL_LAYER not in document.doc.layers:
            document.doc.layers.add(FILL_LAYER, color=OUTLINE_COLOR)
        if document.doc.layers.get(FILL_LAYER).is_locked():
            raise ValueError('La capa ARQ-TRAMAS esta bloqueada.')
        try:
            for hatch in self.hatches:
                if hatch.dxf.get('owner') != space.block_record_handle:
                    space.add_entity(hatch)
        except Exception:
            for hatch in self.hatches:
                if hatch.is_alive and hatch.dxf.get('owner') == space.block_record_handle:
                    space.unlink_entity(hatch)
            raise
        self._applied = True
        document.dirty = True
        document.revision += 1

    def undo(self, document):
        if not self._applied:
            return
        space = document.doc.modelspace()
        for hatch in self.hatches:
            if hatch.is_alive and hatch.dxf.get('owner') == space.block_record_handle:
                space.unlink_entity(hatch)
        self._applied = False
        document.dirty = True
        document.revision += 1
