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


def _segment_distance(point, a, b):
    vx, vy = b[0] - a[0], b[1] - a[1]
    length2 = vx * vx + vy * vy
    if length2 <= 0:
        return math.dist(point, a), a
    t = max(0.0, min(1.0, ((point[0] - a[0]) * vx
                            + (point[1] - a[1]) * vy) / length2))
    projection = (a[0] + t * vx, a[1] + t * vy)
    return math.dist(point, projection), projection


def _self_intersects(points):
    def orient(a, b, c):
        return ((b[0] - a[0]) * (c[1] - a[1])
                - (b[1] - a[1]) * (c[0] - a[0]))

    def crosses(a, b, c, d):
        o1, o2 = orient(a, b, c), orient(a, b, d)
        o3, o4 = orient(c, d, a), orient(c, d, b)
        return ((o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0)
                and o1 and o2 and o3 and o4)

    n = len(points)
    for i in range(n):
        a, b = points[i], points[(i + 1) % n]
        for j in range(i + 1, n):
            if abs(i - j) <= 1 or (i == 0 and j == n - 1):
                continue
            if crosses(a, b, points[j], points[(j + 1) % n]):
                return True
    return False


class CeilingOutlineTool(Tool):
    """Ctrl+doble clic: editar la polilínea del techo sin rehacerlo.

    Clic cerca de un vértice lo selecciona y el siguiente clic lo mueve;
    Añadir inserta un vértice en el lado más cercano al clic; Quitar
    borra el vértice más cercano.  Intro/Terminar aplica todo como un
    solo paso deshacible, conservando tipo y altura y recalculando el
    hueco de escalera; Esc cancela sin tocar nada.  Si el techo estaba
    ligado a una estancia, al editarlo a mano queda como contorno
    propio y se avisa en llano.
    """
    command = 'ARCHCEILINGEDITPOLY'

    def start(self):
        self.name = self.command
        self._active = False
        self._mode = 'move'
        self._selected = None
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
            host = getattr(self.ctx.services, 'window', None)
            handle = getattr(host, '_arquitectura_edit_ceiling', None)
            if host is not None:
                host._arquitectura_edit_ceiling = None
            entity = (self._doc.doc.entitydb.get(handle)
                      if handle else None)
            if entity is None or not entity.is_alive:
                raise ValueError(_t(
                    'Haz Ctrl+doble clic sobre un falso techo para '
                    'editar su contorno.'))
            from .ceilings import read_ceilings
            found = read_ceilings(self._doc.doc.modelspace(),
                                  entity=entity)
            if not found:
                raise ValueError(_t('Eso no es un falso techo editable.'))
            self._entity, self._ceiling = found[0]
            self._points = [tuple(p) for p in self._ceiling.points]
            self._bulges = list(self._ceiling.bulges) or [0.0] * len(self._points)
            self._was_linked = bool(self._ceiling.room_handle
                                    or self._ceiling.room_id)
            self._active = True
            if self._was_linked:
                self.ctx.echo(_t(
                    'Este techo estaba ligado a la estancia: si editas '
                    'su contorno quedará como contorno propio y ya no '
                    'seguirá a la estancia.'))
            self._ask()
        except Exception as exc:
            _warn(self.ctx, ValueError(str(exc) or type(exc).__name__))
            self.ctx.finish()

    def _ask(self):
        if self._selected is not None:
            self.prompt(_t('Indica la nueva posición del vértice '
                           '[Quitar/Terminar]:'))
        elif self._mode == 'add':
            self.prompt(_t('Clica sobre un lado para añadir un vértice '
                           '[Mover/Quitar/Terminar]:'))
        elif self._mode == 'remove':
            self.prompt(_t('Clica cerca del vértice que quieres quitar '
                           '[Mover/Anadir/Terminar]:'))
        else:
            self.prompt(_t('Clica cerca de un vértice para moverlo '
                           '[Anadir/Quitar/Terminar] (Intro termina):'))

    def _nearest_vertex(self, point):
        return min(range(len(self._points)),
                   key=lambda i: math.dist(point, self._points[i]))

    def on_point(self, point):
        if not self._active:
            return
        try:
            if _document(self.ctx) is not self._doc:
                raise ValueError(_t('Continúa en el dibujo original.'))
            p = (float(point[0]), float(point[1]))
            if self._selected is not None:
                index = self._selected
                others = [q for i, q in enumerate(self._points)
                          if i != index]
                if any(math.dist(p, q) <= 1e-9 for q in others):
                    raise ValueError(_t(
                        'Ese punto ya es otro vértice del techo.'))
                self._points[index] = p
                self._selected = None
                self.last_point = p
            elif self._mode == 'add':
                sides = [(self._points[i],
                          self._points[(i + 1) % len(self._points)])
                         for i in range(len(self._points))]
                index = min(range(len(sides)),
                            key=lambda i: _segment_distance(p, *sides[i])[0])
                if any(math.dist(p, q) <= 1e-9 for q in self._points):
                    raise ValueError(_t(
                        'Ese punto ya es un vértice del techo.'))
                self._points.insert(index + 1, p)
                # El lado partido deja de ser arco: dos lados rectos.
                self._bulges[index] = 0.0
                self._bulges.insert(index + 1, 0.0)
                self.last_point = p
            elif self._mode == 'remove':
                if len(self._points) <= 3:
                    raise ValueError(_t(
                        'El techo necesita al menos 3 vértices.'))
                index = self._nearest_vertex(p)
                self._points.pop(index)
                self._bulges.pop(index)
                if self._bulges:
                    self._bulges[index - 1] = 0.0
                self.last_point = None
            else:
                self._selected = self._nearest_vertex(p)
                self.last_point = self._points[self._selected]
            self._ask()
        except Exception as exc:
            _warn(self.ctx, ValueError(str(exc) or type(exc).__name__))
            self._ask()

    def on_option(self, text):
        if not self._active:
            return False
        option = str(text).strip().lstrip('_').upper()
        modes = {'M': 'move', 'MOVER': 'move',
                 'A': 'add', 'ANADIR': 'add', 'AÑADIR': 'add',
                 'Q': 'remove', 'QUITAR': 'remove'}
        if option in modes:
            self._mode = modes[option]
            self._selected = None
            self._ask()
            return True
        if option in ('T', 'TERMINAR', 'FINISH'):
            self._finish()
            return True
        return False

    def on_enter(self):
        if self._active:
            self._finish()

    def _finish(self):
        try:
            if _self_intersects(self._points):
                raise ValueError(_t(
                    'El contorno se cruza consigo mismo; mueve el '
                    'vértice que lo cruza o pulsa Esc para cancelar.'))
            from dataclasses import replace
            from .ceilings import EditCeiling
            # Contorno en coordenadas del plano, hueco de escalera
            # recalculado, tipo/altura/nivel conservados y sin ligadura
            # a la estancia: es ya un contorno propio.
            world = replace(self._ceiling, points=tuple(self._points),
                            bulges=tuple(self._bulges),
                            room_handle=None, room_id=None, holes=())
            world = with_stair_holes(self._doc, world)
            # EditCeiling trabaja en el marco local del INSERT, como
            # ceiling_data: se convierte desde el plano con la inversa.
            inverse = self._entity.matrix44().copy()
            inverse.inverse()  # ezdxf: inversa en el sitio, devuelve None
            local_points = tuple(
                (lambda v: (v.x, v.y))(inverse.transform((*p, 0.0)))
                for p in world.points)
            local_holes = tuple(
                tuple((lambda v: (v.x, v.y))(inverse.transform((*q, 0.0)))
                      for q in hole)
                for hole in world.holes or ())
            updated = replace(world, points=local_points,
                              holes=local_holes)
            self.ctx.execute(EditCeiling(self._doc, self._entity, updated))
        except Exception as exc:
            _warn(self.ctx, ValueError(str(exc) or type(exc).__name__))
            self._ask()
            return
        self._active = False
        self.last_point = None
        message = _t('Contorno del falso techo actualizado.')
        if self._was_linked:
            message += ' ' + _t(
                'Queda como contorno propio, ya no sigue a la estancia.')
        self.ctx.echo(message)
        self.ctx.finish()

    def preview_segments(self, cursor):
        if not self._active:
            return []
        points = list(self._points)
        if self._selected is not None:
            points[self._selected] = (float(cursor[0]), float(cursor[1]))
        return list(zip(points, points[1:] + points[:1]))

    def drawn_segments(self):
        if not self._active:
            return []
        return [(*a, *b) for a, b in
                zip(self._points, self._points[1:] + self._points[:1])]

    def ortho_applies(self):
        return False

    def on_cancel(self):
        self._active = False
        self._selected = None
        self.last_point = None
        self.ctx.finish()
