# SPDX-License-Identifier: GPL-3.0-or-later
"""Herramienta Techos: clic en estancia, rectángulo o polilínea."""
import math

from tools.base import Tool

from .textos import _t
from .tools import _document
from .actions import _check_modelspace
from .annotations import unit_factor
from .ceilings import (Ceiling, AddCeiling, LABELS, default_height,
                       room_at_point, with_stair_holes)


def level_name_at(document, point):
    """Nombre del nivel cuya zona contiene el punto, si hay proyecto."""
    try:
        from .level_zones import read_zones, level_for
        from .project_levels import read_project
        project = read_project(document)
        if project is None:
            return None
        for zone in read_zones(document):
            ring = zone.ring
            inside = False
            for a, b in zip(ring, ring[1:] + ring[:1]):
                if (a[1] > point[1]) != (b[1] > point[1]):
                    x = a[0] + (point[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
                    if point[0] < x:
                        inside = not inside
            if inside:
                level = level_for(project, zone.level_id)
                return level.name if level else zone.name
    except Exception:
        return None
    return None


def _warn(ctx, error):
    # Aviso en llano, nunca tragado: _t propio, sin depender del tr del
    # núcleo (en tests ese sustituto ni acepta argumentos).
    ctx.echo(_t('Arquitectura: {a0}', a0=str(error)))


class CeilingTool(Tool):
    command = 'ARCHCEILING'

    def start(self):
        self.name = self.command
        self._points = []
        self._active = False
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
            self._factor = unit_factor(self._doc)
            from .structure_catalog import take_dimensions
            values = take_dimensions(self.ctx, self.command, self._doc)
            self._kind, self._height, self._mode = values or ('fijo', None, 'room')
            # Clic dentro de la estancia: punto crudo, sin que el imán
            # lo pegue a un muro (como la estancia automática).
            self.entity_picker = self._mode == 'room'
            self._active = True
            self._ask()
        except ValueError as exc:
            _warn(self.ctx, exc)
            self.ctx.finish()

    def _ask(self):
        if self._mode == 'room':
            self.prompt(_t('Clica dentro de la estancia [Rectangulo/Polilinea]:'))
        elif self._mode == 'rect':
            self.prompt(_t('Indica la primera esquina del techo [Estancia/Polilinea]:')
                        if not self._points else
                        _t('Indica la esquina opuesta del techo [Quitar]:'))
        else:
            self.prompt(_t('Indica el primer vértice del techo [Estancia/Rectangulo]:')
                        if not self._points else
                        _t('Indica el siguiente vértice [Quitar/Cerrar] (Intro cierra):'))

    def _check(self):
        if _document(self.ctx) is not self._doc:
            raise ValueError(_t('Continúa en el dibujo original.'))
        _check_modelspace(self._doc)

    def _create(self, ceiling):
        self._check()
        # Descuenta la proyección de la escalera que caiga dentro.
        ceiling = with_stair_holes(self._doc, ceiling)
        self.ctx.execute(AddCeiling(self._doc, ceiling))
        self._active = False
        self.last_point = None
        self.ctx.echo(_t('{a0} creado; el relleno está en su capa desconectada.',
                         a0=_t(LABELS[ceiling.kind])))
        self.ctx.finish()

    def on_point(self, point):
        if not self._active:
            return
        try:
            self._check()
            p = (float(point[0]), float(point[1]))
            if self._mode == 'room':
                found = room_at_point(self._doc, p)
                if found is not None:
                    entity, geometry, data = found
                    points, bulges = tuple(geometry.points), tuple(geometry.bulges)
                    center = geometry.center
                    room_handle = str(entity.dxf.handle)
                    room_id = str(data.get('room_id') or '') or None
                    label = str(data.get('label') or '')
                else:
                    # Sin estancia creada (lo normal en los planos de
                    # Alfonso: solo muros), se detecta el recinto cerrado
                    # entre muros, como la estancia automática.
                    from .roomdetect import room_boundary_at
                    try:
                        boundary = room_boundary_at(
                            self._doc, p, include_petos=True,
                            tolerant_openings=True)
                    except ValueError:
                        raise ValueError(_t(
                            'Ahí no se detecta una estancia cerrada; clica '
                            'dentro de una habitación o usa '
                            'Rectangulo/Polilinea.'))
                    points, bulges = tuple(boundary.points), tuple(boundary.bulges)
                    center = p
                    room_handle = room_id = None
                    label = ''
                height = self._height
                if height is None and 'cocina' in label.lower():
                    height = 2.30
                    self.ctx.echo(_t('Cocina: altura libre 2,30 m.'))
                ceiling = Ceiling(
                    points, self._kind, height, bulges,
                    room_handle=room_handle, room_id=room_id,
                    level_name=level_name_at(self._doc, center))
                self._create(ceiling)
                return
            if self._points and math.dist(p, self._points[-1]) <= 1e-9:
                raise ValueError(_t('Indica otro punto.'))
            self._points.append(p)
            self.last_point = p
            if self._mode == 'rect' and len(self._points) == 2:
                (x0, y0), (x1, y1) = self._points
                if abs(x1 - x0) <= 1e-9 or abs(y1 - y0) <= 1e-9:
                    self._points.pop()
                    raise ValueError(_t('El rectángulo necesita ancho y fondo.'))
                points = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
                self._create(Ceiling(
                    points, self._kind, self._height,
                    level_name=level_name_at(
                        self._doc, ((x0 + x1) / 2, (y0 + y1) / 2))))
                return
            self._ask()
        except Exception as exc:  # nunca mudo: aviso en llano y sigue
            _warn(self.ctx, ValueError(str(exc) or type(exc).__name__))
            self._ask()

    def _finish_poly(self):
        if len(self._points) < 3:
            _warn(self.ctx, ValueError(_t('El techo necesita al menos 3 vértices.')))
            return
        points = tuple(self._points)
        centroid = (sum(p[0] for p in points) / len(points),
                    sum(p[1] for p in points) / len(points))
        try:
            self._create(Ceiling(points, self._kind, self._height,
                                 level_name=level_name_at(self._doc, centroid)))
        except Exception as exc:
            _warn(self.ctx, ValueError(str(exc) or type(exc).__name__))

    def on_enter(self):
        if not self._active:
            return
        if self._mode == 'poly' and self._points:
            self._finish_poly()
        else:
            self.on_cancel()

    def on_option(self, text):
        if not self._active:
            return False
        option = str(text).strip().lstrip('_').upper()
        modes = {'E': 'room', 'ESTANCIA': 'room', 'R': 'rect',
                 'RECTANGULO': 'rect', 'RECTÁNGULO': 'rect',
                 'P': 'poly', 'POLILINEA': 'poly', 'POLILÍNEA': 'poly'}
        if option in modes and not self._points:
            self._mode = modes[option]
            self.entity_picker = self._mode == 'room'
            self._ask()
            return True
        if option in ('Q', 'QUITAR', 'U', 'UNDO') and self._points:
            self._points.pop()
            self.last_point = self._points[-1] if self._points else None
            self._ask()
            return True
        if option in ('C', 'CERRAR', 'CLOSE') and self._mode == 'poly':
            self._finish_poly()
            return True
        return False

    def ortho_applies(self):
        # Ni el clic en la estancia ni la esquina opuesta del rectángulo
        # se dejan constreñir por ORTHO (quedaría un rectángulo nulo).
        if self._mode == 'room':
            return False
        return not (self._mode == 'rect' and self._points)

    def preview_segments(self, cursor):
        # IngeCAD espera pares de puntos ((x1,y1),(x2,y2)); devolver
        # tuplas planas (x1,y1,x2,y2) rompía el repintado y el puntero
        # desaparecía tras el primer punto (dev.121).
        if not self._active or not self._points:
            return []
        p = (float(cursor[0]), float(cursor[1]))
        if self._mode == 'rect':
            (x0, y0) = self._points[0]
            corners = [(x0, y0), (p[0], y0), p, (x0, p[1])]
            return list(zip(corners, corners[1:] + corners[:1]))
        points = self._points + [p]
        segments = list(zip(points, points[1:]))
        if len(self._points) >= 2:
            segments.append((p, self._points[0]))  # cierre a la vista
        return segments

    def drawn_segments(self):
        if len(self._points) < 2:
            return []
        return [(*a, *b) for a, b in zip(self._points, self._points[1:])]

    def on_cancel(self):
        self._active = False
        self._points = []
        self.last_point = None
        self.ctx.finish()


class CeilingTableTool(Tool):
    command = 'ARCHCEILINGTABLE'

    def start(self):
        self.name = self.command
        self._active = False
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
            from .ceiling_table import collect, table_lines
            table_lines(collect(self._doc))
            self._active = True
            self.prompt(_t('Indica el punto superior izquierdo del cuadro '
                           'de superficies de falsos techos:'))
        except ValueError as exc:
            _warn(self.ctx, exc)
            self.ctx.finish()

    def on_point(self, point):
        if not self._active:
            return
        try:
            if _document(self.ctx) is not self._doc:
                raise ValueError(_t('Continúa en el dibujo original.'))
            from .ceiling_table import AddCeilingTableCommand
            self.ctx.execute(AddCeilingTableCommand(
                self._doc, (float(point[0]), float(point[1]))))
        except ValueError as exc:
            _warn(self.ctx, exc)
            return
        self._active = False
        self.ctx.echo(_t('Cuadro de superficies de falsos techos creado.'))
        self.ctx.finish()

    def on_cancel(self):
        self._active = False
        self.ctx.finish()
