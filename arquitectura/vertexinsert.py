# SPDX-License-Identifier: GPL-3.0-or-later
"""Undoable insertion of a vertex on a straight span of a native LWPOLYLINE."""
from __future__ import annotations
import math
from core.commands import Command
from .actions import _check_modelspace
from .polygonfill import pair, hatch_shape, fill_geometry, _locked


def point2(point):
    try:
        x, y = float(point[0]), float(point[1])
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError
        if len(point) > 2 and abs(float(point[2])) > 1e-8:
            raise ValueError
        return (x, y)
    except (ValueError, TypeError, IndexError, OverflowError) as exc:
        raise ValueError('Selecciona un punto válido en el plano XY.') from exc


def source_rows(entity):
    if entity is None or not getattr(entity, 'is_alive', False) or entity.dxftype() != 'LWPOLYLINE':
        raise ValueError('Selecciona una polilínea o polígono 2D (LWPOLYLINE).')
    normal = entity.dxf.get('extrusion', (0, 0, 1))
    if any(abs(float(normal[i]) - (1 if i == 2 else 0)) > 1e-8 for i in range(3)):
        raise ValueError('Solo se admiten polilíneas en el plano XY.')
    if abs(float(entity.dxf.get('elevation', 0))) > 1e-8:
        raise ValueError('La polilínea debe estar en Z=0.')
    result = tuple(tuple(float(c) for c in row) for row in entity.get_points('xyseb'))
    if len(result) < 2:
        raise ValueError('La polilínea necesita al menos dos vértices.')
    if any(not all(map(math.isfinite, row)) for row in result):
        raise ValueError('La polilínea contiene coordenadas no válidas.')
    return result


def closest_segment(entity, pick):
    """Nearest finite segment; closed outlines include their last-to-first edge."""
    rows = source_rows(entity)
    p = point2(pick)
    n = len(rows)
    candidate = None
    for i in range(n if entity.closed else n - 1):
        a, b = rows[i], rows[(i + 1) % n]
        dx, dy = b[0] - a[0], b[1] - a[1]
        sq = dx * dx + dy * dy
        if sq < 1e-20:
            continue
        t = max(0., min(1., ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / sq))
        dist2 = (p[0] - a[0] - dx * t) ** 2 + (p[1] - a[1] - dy * t) ** 2
        if candidate is None or dist2 < candidate[0]:
            candidate = (dist2, i, (a[0] + dx*t, a[1] + dy*t))
    if candidate is None:
        raise ValueError('No hay tramos válidos en esta polilínea.')
    index = candidate[1]
    if abs(rows[index][4]) > 1e-12:
        raise ValueError('El tramo seleccionado es curvo. Selecciona un tramo recto.')
    return index, candidate[2]


def revised_rows(entity, index, vertex):
    rows = source_rows(entity)
    p = point2(vertex)
    if not (0 <= index < len(rows) if entity.closed else 0 <= index < len(rows) - 1):
        raise ValueError('El tramo elegido ya no existe.')
    if abs(rows[index][4]) > 1e-12:
        raise ValueError('No se pueden insertar vértices en un tramo curvo.')
    a, b = rows[index], rows[(index+1) % len(rows)]
    if math.dist(p, a[:2]) < 1e-9 or math.dist(p, b[:2]) < 1e-9:
        raise ValueError('El nuevo vértice debe ser distinto de los extremos del tramo.')
    result = list(rows)
    result.insert(index + 1, (p[0], p[1], 0., 0., 0.))
    return tuple(result)


class InsertPolylineVertex(Command):
    name = 'Añadir vértice'
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, entity, segment, point):
        _check_modelspace(document)
        self.drawing = document.doc
        self.entity = entity
        model = self.drawing.modelspace()
        if (entity.doc is not self.drawing or entity.dxf.get('owner') != model.block_record_handle
                or not entity.is_alive):
            raise ValueError('La polilínea debe pertenecer al espacio Modelo actual.')
        if _locked(self.drawing, entity):
            raise ValueError('Desbloquea la capa del polígono antes de modificarlo.')
        self.before = source_rows(entity)
        self.after = revised_rows(entity, segment, point)
        self.hatch = pair(self.drawing, entity, owner=model.block_record_handle)
        if self.hatch is not None and _locked(self.drawing, self.hatch):
            raise ValueError('Desbloquea la capa del relleno asociado.')
        self._hatch_before = (tuple(tuple(row) for row in self.hatch.paths.paths[0].vertices)
                              if self.hatch is not None else None)
        self._applied = False

    def _check(self, document, rows):
        if document.doc is not self.drawing or not self.entity.is_alive:
            raise ValueError('El dibujo o la polilínea ha cambiado.')
        if tuple(source_rows(self.entity)) != rows:
            raise ValueError('El contorno se ha modificado; vuelve a seleccionar el tramo.')

    def _set(self, rows):
        self.entity.set_points(rows, format='xyseb')
        if self.hatch is not None:
            fill_geometry(self.hatch, hatch_shape(self.entity))
            self.hatch.paths.paths[0].source_boundary_objects = [self.entity.dxf.handle]

    def do(self, document):
        self._check(document, self.before)
        try:
            self._set(self.after)
        except Exception:
            self.entity.set_points(self.before, format='xyseb')
            if self.hatch is not None:
                fill_geometry(self.hatch, hatch_shape(self.entity))
                self.hatch.paths.paths[0].source_boundary_objects = [self.entity.dxf.handle]
            raise
        self._applied = True
        document.dirty = True
        document.revision += 1

    def undo(self, document):
        if not self._applied:
            return
        self._check(document, self.after)
        self._set(self.before)
        self._applied = False
        document.dirty = True
        document.revision += 1
