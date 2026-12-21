# SPDX-License-Identifier: GPL-3.0-or-later
"""Create an editable closed polygon with a linked native SOLID hatch."""
from __future__ import annotations
from .textos import _t

import math

from core.i18n import tr
from tools.base import Tool

from .tools import _document, _report
from .actions import _check_modelspace
from .polygonfill import AddSolidPolygon, FillExistingPolygon, vertices


def _tangent_bulge(start, end, direction):
    """Exact signed arc curvature from chord and initial tangent (radians)."""
    chord = math.atan2(end[1]-start[1], end[0]-start[0])
    delta = (chord-direction+math.pi) % math.tau-math.pi
    if abs(abs(delta)-math.pi) < 1e-9:
        raise ValueError("No existe un arco tangente: usa Segundo punto.")
    bulge = math.tan(delta/2)
    return 0.0 if abs(bulge) < 1e-12 else bulge


def _three_point_bulge(start, middle, end):
    """Signed circular arc through three points, using translated vectors."""
    u = (start[0]-middle[0], start[1]-middle[1])
    v = (end[0]-middle[0], end[1]-middle[1])
    lu, lv = math.hypot(*u), math.hypot(*v)
    if min(lu, lv, math.dist(start,end)) <= 1e-10:
        raise ValueError("El arco necesita tres puntos distintos.")
    u, v = (u[0]/lu,u[1]/lu), (v[0]/lv,v[1]/lv)
    cross = u[0]*v[1]-u[1]*v[0]
    if abs(cross) < 1e-12:
        raise ValueError("Los tres puntos del arco no pueden estar alineados.")
    angle = math.atan2(abs(cross), u[0]*v[0]+u[1]*v[1])
    return math.copysign(math.tan((math.pi-angle)/2), -cross)


def _arc_segments(a, b, bulge):
    """Sample only the preview; the DXF keeps the exact bulge."""
    if not bulge or math.dist(a,b) <= 1e-10:
        return [(a,b)]
    from ezdxf.math import bulge_to_arc
    center, first, last, radius = bulge_to_arc(a,b,bulge)
    sweep = (last-first) % math.tau
    steps = max(2, math.ceil(96*sweep/math.tau))
    pts = [(center.x+radius*math.cos(first+sweep*i/steps),
            center.y+radius*math.sin(first+sweep*i/steps)) for i in range(steps+1)]
    if bulge < 0:
        pts.reverse()
    pts[0], pts[-1] = a,b
    return list(zip(pts,pts[1:]))


class SolidPolygonTool(Tool):
    command = "ARCHFILLPOLYGON"

    def start(self):
        self.name = self.command
        self._points = []
        self._bulges = []
        self._arc_mode = False
        self._second = False
        self._middle = None
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
            host = getattr(self.ctx.services, "window", None)
            if host is not None:
                from .roomwatch import ensure_room_watch
                ensure_room_watch(host, refresh=False)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self._ask()

    def ortho_applies(self):
        return False

    def on_cancel(self):
        self.ctx.finish()

    def on_enter(self):
        if self._second:
            self._second, self._middle = False, None
            if not self._bulges:
                self._arc_mode = False
            self._ask()
            return
        self._close()

    def on_option(self, text):
        value = self.option(text) or text.strip().lstrip("_").upper()
        if value in ("U", "UNDO", "DESHACER"):
            if self._second:
                self._second, self._middle = False, None
            elif self._points:
                self._points.pop()
                if self._bulges:
                    self._bulges.pop()
            if not self._bulges:
                self._arc_mode = self._second = False
                self._middle = None
            self.last_point = self._points[-1] if self._points else None
            self._ask()
            return True
        if not self._points:
            return False
        if value in ("A", "ARC", "ARCO"):
            self._arc_mode = True
            self._second = not bool(self._bulges)
            self._middle = None
        elif value in ("L", "LINE", "LINEA", "LÍNEA", "RECTA"):
            self._arc_mode = self._second = False
            self._middle = None
        elif value in ("S", "SECOND", "SEGUNDO", "SEGUNDO PUNTO", "3P"):
            self._arc_mode = self._second = True
            self._middle = None
        elif value in ("C", "CL", "CLOSE", "CERRAR"):
            self._close()
            return True
        else:
            return False
        self._ask()
        return True

    def _ask(self):
        if not self._points:
            self.prompt("Polígono de relleno: marca el primer vértice:")
        elif self._second:
            self.prompt("Arco: marca el punto intermedio [Línea/Deshacer]:" if self._middle is None
                        else "Arco: marca el punto final [Línea/Deshacer]:")
        elif self._arc_mode:
            self.prompt("Final de arco tangente [Línea/Segundo punto/Cerrar/Deshacer] (Ctrl invierte):")
        else:
            self.prompt("Siguiente vértice [Arco/Cerrar/Deshacer] (Enter cierra):")

    def _direction(self):
        if not self._bulges:
            return None
        a,b = self._points[-2:]
        return math.atan2(b[1]-a[1], b[0]-a[0])+2*math.atan(self._bulges[-1])

    def _next_bulge(self, xy):
        if self._second:
            if self._middle is None:
                raise ValueError("Marca primero el punto intermedio del arco.")
            return _three_point_bulge(self._points[-1], self._middle, xy)
        if self._arc_mode:
            direction = self._direction()
            if direction is None:
                raise ValueError("Marca tres puntos para el primer arco.")
            return _tangent_bulge(self._points[-1], xy, direction + (math.pi if self.ctrl_held() else 0))
        return 0.0

    def _close(self):
        try:
            if self._second:
                raise ValueError("Completa el arco o cambia a Línea antes de cerrar.")
            if len(self._points) < 2:
                raise ValueError("Se necesitan más vértices para cerrar el polígono.")
            self._commit(self._next_bulge(self._points[0]))
        except (ValueError, ArithmeticError) as exc:
            _report(self.ctx, exc)

    def on_point(self, point):
        try:
            xy = (float(point[0]), float(point[1]))
            if not all(map(math.isfinite, xy)):
                raise ValueError("Coordenadas no válidas.")
            if not self._points:
                self._points.append(xy)
                self.last_point = xy
                self._ask()
                return
            if math.dist(self._points[-1], xy) <= 1e-10:
                return
            if self._second and self._middle is None:
                self._middle = xy
                self._ask()
                return
            bulge = self._next_bulge(xy)
            if len(self._points) >= 2 and math.dist(self._points[0], xy) <= 1e-8:
                self._commit(bulge)
                return
            if len(self._points) >= 1000:
                raise ValueError("Máximo 1000 vértices.")
            self._bulges.append(bulge)
            self._points.append(xy)
            self._second, self._middle = False, None
            self.last_point = xy
            self._ask()
        except (ValueError, TypeError, ArithmeticError) as exc:
            _report(self.ctx, exc)

    def _commit(self, closing_bulge=0.0):
        if _document(self.ctx) is not self._doc:
            raise ValueError("El dibujo activo ha cambiado.")
        points, bulges = list(self._points), self._bulges + [closing_bulge]
        if len(points) == 2 and any(bulges):
            # Split a curved edge into two exact arcs, so the existing linked
            # hatch validator accepts a two-edge circular segment or lens.
            i = next(i for i,b in enumerate(bulges) if b)
            a,b = points[i],points[(i+1)%2]
            q = bulges[i]
            mid = ((a[0]+b[0])/2+q*(b[1]-a[1])/2,
                   (a[1]+b[1])/2-q*(b[0]-a[0])/2)
            half = math.tan(math.atan(q)/2)
            points.insert(i+1,mid)
            bulges[i:i+1] = [half,half]
        if any(bulges):
            command = AddSolidPolygon(self._doc, points, bulges=bulges)
        else:
            command = AddSolidPolygon(self._doc, vertices(points))
        self.ctx.execute(command)
        self.ctx.echo(_t("Polígono cerrado con relleno sólido asociado."))
        self.ctx.finish()

    def preview_segments(self, cursor):
        if not self._points:
            return []
        try:
            xy = (float(cursor[0]), float(cursor[1]))
            if not all(map(math.isfinite,xy)):
                return []
        except (TypeError, ValueError, IndexError):
            return []
        segs = []
        for a,b,q in zip(self._points,self._points[1:],self._bulges):
            segs.extend(_arc_segments(a,b,q))
        try:
            segs.extend(_arc_segments(self._points[-1],xy,self._next_bulge(xy)))
        except (ValueError, ArithmeticError):
            pts = [self._points[-1]] + ([self._middle] if self._middle is not None else []) + [xy]
            segs.extend(zip(pts,pts[1:]))
        return segs


class SolidRectangleTool(SolidPolygonTool):
    """Two opposite UCS corners, using the same linked SOLID hatch command."""

    command = "ARCHFILLRECT"

    def start(self):
        self._axis = (1.0, 0.0)
        super().start()

    def _ask(self):
        self.prompt("Rectángulo de relleno: marca la esquina opuesta:"
                    if self._points else "Rectángulo de relleno: marca la primera esquina:")

    def on_enter(self):
        self._ask()

    def on_option(self, text):
        return False

    def on_point(self, point):
        from .rectanglewalls import rectangle_geometry
        try:
            if _document(self.ctx) is not self._doc:
                raise ValueError("El dibujo activo ha cambiado.")
            xy = (float(point[0]), float(point[1]))
            if not all(map(math.isfinite, xy)):
                raise ValueError("Coordenadas no válidas.")
            if not self._points:
                self._axis = tuple(self.ucs().vector_to_world(1.0, 0.0))
                self._points = [xy]
                self.last_point = xy
                self._ask()
                return
            corners = rectangle_geometry(self._points[0], xy, axis=self._axis).points
            command = AddSolidPolygon(self._doc, corners)
            command.name = "Rectángulo de relleno"
            self.ctx.execute(command)
        except (ValueError, TypeError, IndexError, ArithmeticError) as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(_t("Rectángulo cerrado con relleno sólido asociado."))
        self.ctx.finish()

    def preview_segments(self, cursor):
        from .rectanglewalls import rectangle_geometry
        if not self._points:
            return []
        try:
            pts = rectangle_geometry(self._points[0], cursor, axis=self._axis).points
        except (ValueError, TypeError, IndexError, ArithmeticError):
            return []
        return list(zip(pts, pts[1:] + pts[:1]))


class SolidPolygonByPointTool(Tool):
    """Create the same editable SOLID polygon from a point inside a closed region."""

    command = "ARCHFILLPOLYGONPOINT"
    wants_selection = False
    modifies_selection = False

    def start(self):
        self.name = self.command
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt("Polígono de relleno por punto: indica un punto dentro del recinto cerrado (Esc para terminar):")

    def ortho_applies(self):
        return False

    def on_point(self, point):
        try:
            from .roomdetect import room_boundary_at
            boundary = room_boundary_at(self._doc, point, tolerant_openings=True)
            command = AddSolidPolygon(self._doc, boundary.points, bulges=boundary.bulges)
            self.ctx.execute(command)
        except (ValueError, TypeError, ArithmeticError) as exc:
            _report(self.ctx, exc)
            self.prompt("No se creó el relleno. Indica otro punto dentro de un recinto cerrado (Esc para terminar):")
            return
        self.ctx.echo(_t("Polígono cerrado con relleno sólido asociado creado por punto interior."))
        self.prompt("Indica otro punto dentro de un recinto cerrado (Esc para terminar):")

    def on_enter(self):
        self.prompt("Indica un punto dentro de un recinto cerrado (Esc para terminar):")

    def on_cancel(self):
        self.ctx.finish()


class SolidPolygonFromSelectionTool(Tool):
    """Click an existing closed polygon to create its associated SOLID fill."""

    command = "ARCHFILLPOLYGONSELECT"
    entity_picker = True
    wants_selection = False
    modifies_selection = False

    def start(self):
        self.name = self.command
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt("Relleno de polígono: selecciona el contorno de una polilínea cerrada (Enter/Esc termina):")

    def ortho_applies(self):
        return False

    def on_point(self, point):
        try:
            if _document(self.ctx) is not self._doc:
                raise ValueError("El dibujo activo ha cambiado.")
            picker = getattr(self.ctx.services, "pick_entity", None)
            entity = picker(point) if callable(picker) else None
            if entity is None:
                raise ValueError("Haz clic sobre una polilínea cerrada existente.")
            cmd = FillExistingPolygon(self._doc, entity)
            self.ctx.execute(cmd)
        except (ValueError, TypeError, AttributeError, ArithmeticError) as exc:
            _report(self.ctx, exc)
        else:
            self.ctx.echo(_t("Relleno sólido creado y asociado al polígono original."))
        self.prompt("Selecciona otro polígono cerrado (Enter/Esc termina):")

    def on_enter(self):
        self.ctx.finish()

    def on_cancel(self):
        self.ctx.finish()
