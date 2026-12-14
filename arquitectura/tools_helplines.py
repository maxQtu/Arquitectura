# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive tools for Architecture construction/help lines."""
from __future__ import annotations

import math
import re

from core.i18n import tr
from tools.base import Tool

from . import helplines
from .tools import _document, _report


_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")


def _point2(value):
    try:
        x, y = float(value[0]), float(value[1])
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError("Choose a valid point.") from exc
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError("Choose a valid point.")
    return (x, y)


def _normalize(direction):
    x, y = float(direction[0]), float(direction[1])
    length = math.hypot(x, y)
    if not math.isfinite(length) or length <= 1e-12:
        raise ValueError("The selected element has no usable direction.")
    x, y = x / length, y / length
    # Give angle/percentage a deterministic positive direction independent of
    # how a LINE happened to be drawn.
    if x < -1e-12 or (abs(x) <= 1e-12 and y < 0.0):
        x, y = -x, -y
    return (x, y)


def _project_to_line(point, start, direction):
    px, py = _point2(point)
    sx, sy = _point2(start)
    ux, uy = _normalize(direction)
    t = (px - sx) * ux + (py - sy) * uy
    return (sx + t * ux, sy + t * uy), (ux, uy)


def _segment_projection(point, start, end):
    px, py = _point2(point)
    ax, ay = _point2(start)
    bx, by = _point2(end)
    dx, dy = bx - ax, by - ay
    ll = dx * dx + dy * dy
    if ll <= 1e-24:
        return None
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ll))
    q = (ax + t * dx, ay + t * dy)
    d2 = (px - q[0]) ** 2 + (py - q[1]) ** 2
    return d2, q, _normalize((dx, dy))


def _polyline_geometry(entity, point):
    kind = entity.dxftype()
    vertices = []
    if kind == "LWPOLYLINE":
        # Curved bulge segments are deliberately rejected: ARC/CIRCLE entities
        # are handled exactly, while a polyline bulge would need a separate arc
        # resolver to avoid silently creating a wrong guide.
        raw = list(entity.get_points("xyb"))
        if any(abs(float(item[2])) > 1e-12 for item in raw):
            raise ValueError("Curved polyline segments are not supported by this help-line tool yet.")
        vertices = [(float(item[0]), float(item[1])) for item in raw]
        closed = bool(entity.closed)
    elif kind == "POLYLINE":
        vertices = [(float(v.dxf.location.x), float(v.dxf.location.y)) for v in entity.vertices]
        closed = bool(entity.is_closed)
    else:
        raise ValueError("Select a line, wall, arc, circle or straight polyline segment.")
    if len(vertices) < 2:
        raise ValueError("The selected polyline has no usable segment.")
    pairs = list(zip(vertices, vertices[1:]))
    if closed:
        pairs.append((vertices[-1], vertices[0]))
    candidates = [result for a, b in pairs if (result := _segment_projection(point, a, b)) is not None]
    if not candidates:
        raise ValueError("The selected polyline has no usable segment.")
    _d2, anchor, direction = min(candidates, key=lambda item: item[0])
    return anchor, direction


def _entity_geometry(entity, point):
    """Return (anchor, tangent direction) at the picked location."""
    if entity is None:
        raise ValueError("Select a line, wall, arc, circle or straight polyline segment.")
    kind = entity.dxftype()
    if kind == "LINE":
        start = entity.dxf.start
        end = entity.dxf.end
        return _project_to_line(point, start, (end.x - start.x, end.y - start.y))
    if kind in ("XLINE", "RAY"):
        start = entity.dxf.start
        vector = entity.dxf.unit_vector
        return _project_to_line(point, start, (vector.x, vector.y))
    if kind in ("ARC", "CIRCLE"):
        center = entity.dxf.center
        px, py = _point2(point)
        rx, ry = px - float(center.x), py - float(center.y)
        radius = math.hypot(rx, ry)
        if radius <= 1e-12:
            # If the click is unexpectedly at the center, use the arc start
            # direction when available, otherwise a stable +X radial.
            angle = math.radians(float(entity.dxf.start_angle)) if kind == "ARC" else 0.0
            rx, ry = math.cos(angle), math.sin(angle)
            radius = 1.0
        ux, uy = rx / radius, ry / radius
        entity_radius = abs(float(entity.dxf.radius))
        anchor = (float(center.x) + ux * entity_radius, float(center.y) + uy * entity_radius)
        return anchor, _normalize((-uy, ux))
    if kind in ("LWPOLYLINE", "POLYLINE"):
        return _polyline_geometry(entity, point)
    raise ValueError("Select a line, wall, arc, circle or straight polyline segment.")


def _rotate(direction, degrees):
    angle = math.radians(float(degrees))
    c, s = math.cos(angle), math.sin(angle)
    x, y = _normalize(direction)
    return _normalize((x * c - y * s, x * s + y * c))


def _scalar(text, label, suffixes=()):
    token = str(text).strip()
    for suffix in suffixes:
        if token.endswith(suffix):
            token = token[:-len(suffix)].strip()
            break
    token = token.replace(",", ".")
    if _NUMBER.fullmatch(token) is None:
        raise ValueError(f"Enter a finite {label}.")
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(f"Enter a finite {label}.")
    return value


class _HelpBaseTool(Tool):
    allow_help_reference = False

    def _prepare(self, name, picker=False):
        self.name = name
        self.entity_picker = picker
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            from .actions import _check_modelspace
            _check_modelspace(self._doc)
            if name != "ARCHHELPDELETEONE":
                layer = helplines.active_help_layer(self._doc)
                if not helplines.layer_visible(self._doc, layer):
                    raise ValueError("Muestra el grupo activo de líneas de ayuda antes de utilizar esta herramienta.")
                helplines._check_layer_unlocked(self._doc, layer)
            return True
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return False

    def ortho_applies(self):
        return False

    def on_cancel(self):
        self.ctx.finish()

    def _create(self, point, direction, message="Help line created.", *, finish=False):
        command = helplines.add_help_line_direction(self._doc, point, direction)
        self.ctx.execute(command)
        self.ctx.echo(tr(message))
        if finish:
            self.ctx.finish()

    def _picked_geometry(self, point):
        picker = getattr(self.ctx.services, "pick_entity", None)
        entity = picker(point) if picker is not None else None
        if (entity is not None
                and helplines.is_help_layer(entity.dxf.get("layer", "0"))
                and not self.allow_help_reference):
            raise ValueError("Help lines cannot be used as reference entities.")
        return _entity_geometry(entity, point)

    def _preview_rect(self):
        """Visible model rectangle, computed once per preview frame."""
        try:
            viewport = self.ctx.services.window.viewport
            view = viewport.view
            w, h = viewport.width(), viewport.height()
            if w <= 0 or h <= 0:
                return None
            # A small pixel margin prevents strokes ending inside the view.
            corners = [view.screen_to_world(x, y)
                       for x in (-2.0, w + 2.0) for y in (-2.0, h + 2.0)]
            xs, ys = zip(*corners)
            if not all(math.isfinite(v) for v in (*xs, *ys)):
                return None
            return min(xs), min(ys), max(xs), max(ys)
        except (ValueError, TypeError, AttributeError):
            return None

    def _preview_line(self, point, direction):
        try:
            segment = helplines.visible_help_segment(
                self._doc, point, direction, self._preview_rect())
            return [segment] if segment is not None else []
        except (ValueError, TypeError, AttributeError):
            return []

    def _preview_geometry_under_cursor(self, cursor):
        try:
            anchor, direction = self._picked_geometry(cursor)
            return self._preview_line(anchor, direction)
        except (ValueError, TypeError, AttributeError):
            return []


class _HelpAxisTool(_HelpBaseTool):
    axis = "x"
    command_name = "ARCHHELPX"
    label = "X"

    def start(self):
        if not self._prepare(self.command_name, picker=False):
            return
        self.prompt("Specify a point for help axis {axis}:", axis=self.label)

    def on_enter(self):
        # The command remains active until Escape (on_cancel).
        return None

    def on_option(self, text):
        return False

    def on_point(self, point):
        try:
            command = helplines.add_help_line(self._doc, point, self.axis)
            self.ctx.execute(command)
            self.ctx.echo(tr("Help axis {axis} created.", axis=self.label))
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.prompt("Specify another point for help axis {axis}:", axis=self.label)

    def overlay(self, cursor):
        direction = (1.0, 0.0) if self.axis == "x" else (0.0, 1.0)
        preview = self._preview_line(cursor, direction)
        return {"preview": preview} if preview else {}


class HelpAxisXTool(_HelpAxisTool):
    axis = "x"
    command_name = "ARCHHELPX"
    label = "X"


class HelpAxisYTool(_HelpAxisTool):
    axis = "y"
    command_name = "ARCHHELPY"
    label = "Y"


class HelpTwoPointsTool(_HelpBaseTool):
    def start(self):
        self._stage = "first"
        self._first = None
        if self._prepare("ARCHHELP2POINTS", picker=False):
            self.prompt("Specify first point of the help line:")

    def on_enter(self):
        # The command remains active until Escape (on_cancel).
        return None

    def on_option(self, text):
        return False

    def on_point(self, point):
        try:
            p = _point2(point)
            if self._stage == "first":
                self._first = p
                self._stage = "second"
                self.last_point = p
                self.prompt("Specify second point of the help line:")
                return
            direction = (p[0] - self._first[0], p[1] - self._first[1])
            self._create(self._first, direction, "Help line through two points created.")
            self._first = None
            self._stage = "first"
            self.last_point = None
            self.prompt("Specify first point of the next help line:")
        except ValueError as exc:
            _report(self.ctx, exc)

    def overlay(self, cursor):
        if self._stage != "second" or self._first is None:
            return {}
        try:
            p = _point2(cursor)
            direction = (p[0] - self._first[0], p[1] - self._first[1])
        except (ValueError, TypeError):
            return {}
        preview = self._preview_line(self._first, direction)
        return {"preview": preview} if preview else {}


class HelpCircleTool(_HelpBaseTool):
    """Repeated centre/radius circles in the current auxiliary group."""

    def start(self):
        self._center = None
        if self._prepare("ARCHHELPCIRCLE"):
            self.prompt("Indica el centro del círculo de ayuda (Esc para salir):")

    def on_enter(self):
        return None

    def _create_circle(self, radius):
        self.ctx.execute(helplines.add_help_circle(self._doc, self._center, radius))
        self.ctx.echo(tr("Círculo de ayuda creado."))
        self._center = None
        self.last_point = None
        self.prompt("Indica el centro de otro círculo de ayuda (Esc para salir):")

    def on_option(self, text):
        if self._center is None:
            return False
        # Like the native circle tool, a plain number is a radius, not a
        # coordinate. Decimal comma and point are accepted; @/polar/XY are
        # handled by the host's normal point parser.
        try:
            radius = _scalar(text, "radio")
        except ValueError:
            return False
        try:
            self._create_circle(radius)
        except ValueError as exc:
            _report(self.ctx, exc)
        return True

    def on_point(self, point):
        try:
            p = _point2(point)
            if self._center is None:
                self._center = self.last_point = p
                self.prompt("Indica un punto del círculo o escribe su radio:")
            else:
                self._create_circle(math.dist(self._center, p))
        except ValueError as exc:
            _report(self.ctx, exc)

    def overlay(self, cursor):
        if self._center is None:
            return {}
        try:
            radius = helplines._circle_radius(self._center, math.dist(self._center, _point2(cursor)))
            from tools.draw import _circle_preview
            return {"help_circle": (self._center, radius),
                    "preview": [(self._center, _point2(cursor))] + _circle_preview(self._center, radius, 96),
                    "help_circle_radial": [(self._center, _point2(cursor))]}
        except (ValueError, TypeError, AttributeError):
            return {}


class HelpDivide2Tool(_HelpBaseTool):
    """Divide the segment between two points into equal bays with help lines."""

    def start(self):
        self._stage = "divisions"
        self._divisions = None
        self._first = None
        if self._prepare("ARCHHELPDIVIDE2", picker=False):
            self.prompt("Number of equal divisions [2]:")

    def on_enter(self):
        # Enter accepts the default when entering the division count.
        # Once drawing, the command remains active until Escape.
        if self._stage == "divisions":
            self.on_option("2")
        return None

    def on_option(self, text):
        if self._stage != "divisions":
            return False
        try:
            raw = str(text).strip()
            if not re.fullmatch(r"[+-]?\d+", raw):
                raise ValueError("Enter a whole number of divisions.")
            divisions = int(raw)
            if divisions < 2:
                raise ValueError("Enter at least 2 divisions.")
            if divisions > 500:
                raise ValueError("Dividir2 supports at most 500 divisions.")
            self._divisions = divisions
            self._stage = "first"
            self.prompt("Specify first point:")
        except ValueError as exc:
            _report(self.ctx, exc)
        return True

    def on_point(self, point):
        try:
            p = _point2(point)
            if self._stage == "first":
                self._first = p
                self._stage = "second"
                self.last_point = p
                self.prompt("Specify second point:")
                return
            if self._stage != "second":
                return
            command = helplines.add_help_divisions(
                self._doc, self._first, p, self._divisions)
            self.ctx.execute(command)
            self.ctx.echo(tr(
                "Dividir2 created {count} intermediate help line(s) for {divisions} divisions.",
                count=self._divisions - 1, divisions=self._divisions))
            self._first = None
            self._stage = "first"
            self.last_point = None
            self.prompt("Specify first point for the next division:")
        except ValueError as exc:
            _report(self.ctx, exc)

    def overlay(self, cursor):
        if self._stage != "second" or self._first is None or self._divisions is None:
            return {}
        try:
            p = _point2(cursor)
            dx, dy = p[0] - self._first[0], p[1] - self._first[1]
            length = math.hypot(dx, dy)
            if not math.isfinite(length) or length <= 1e-12:
                return {}
            perpendicular = (-dy / length, dx / length)
            preview = []
            rect = self._preview_rect()
            for index in range(1, self._divisions):
                fraction = index / self._divisions
                location = (self._first[0] + dx * fraction, self._first[1] + dy * fraction)
                segment = helplines.visible_help_segment(self._doc, location, perpendicular, rect)
                if segment is not None:
                    preview.append(segment)
        except (ValueError, TypeError):
            return {}
        return {"preview": preview} if preview else {}


class HelpThroughTool(_HelpBaseTool):
    def start(self):
        if self._prepare("ARCHHELPTHROUGH", picker=True):
            self.prompt("Select a line, wall, arc or circle for a coincident/tangent help line:")

    def on_enter(self):
        # The command remains active until Escape (on_cancel).
        return None

    def on_option(self, text):
        return False

    def on_point(self, point):
        try:
            anchor, direction = self._picked_geometry(point)
            self._create(anchor, direction, "Passing help line created.")
            self.prompt("Select another line, wall, arc or circle:")
        except ValueError as exc:
            _report(self.ctx, exc)

    def overlay(self, cursor):
        preview = self._preview_geometry_under_cursor(cursor)
        return {"preview": preview} if preview else {}


class HelpParallelTool(_HelpBaseTool):
    # Construction/help lines are valid references for successive offsets.
    allow_help_reference = True

    def start(self):
        self._stage = "distance"
        self._distance = None
        self._anchor = None
        self._direction = None
        if self._prepare("ARCHHELPPARALLEL", picker=False):
            self.prompt("Parallel distance in drawing units:")

    def on_enter(self):
        # The command remains active until Escape (on_cancel).
        return None

    def on_option(self, text):
        if self._stage not in ("distance", "reference"):
            return False
        try:
            distance = _scalar(text, "parallel distance")
            if distance <= 1e-12:
                raise ValueError("Enter a parallel distance greater than zero.")
            self._distance = distance
            self._stage = "reference"
            self.entity_picker = True
            self.prompt("Select a line, wall, help line, arc or circle, or type a new distance:")
        except ValueError as exc:
            _report(self.ctx, exc)
        return True

    def on_point(self, point):
        try:
            if self._stage == "reference":
                anchor, direction = self._picked_geometry(point)
                self._anchor = anchor
                self._direction = direction
                self._stage = "side"
                self.entity_picker = False
                self.prompt("Click the side where the parallel help line should be created:")
                return
            if self._stage != "side":
                return
            px, py = _point2(point)
            ux, uy = self._direction
            nx, ny = -uy, ux
            side_value = (px - self._anchor[0]) * nx + (py - self._anchor[1]) * ny
            if abs(side_value) <= 1e-12:
                raise ValueError("Click clearly on one side of the reference element.")
            sign = 1.0 if side_value > 0.0 else -1.0
            location = (self._anchor[0] + nx * self._distance * sign,
                        self._anchor[1] + ny * self._distance * sign)
            self._create(location, self._direction, "Parallel help line created.", finish=False)
            self._anchor = None
            self._direction = None
            self._stage = "reference"
            self.entity_picker = True
            self.prompt("Select another reference, or type a new distance <{distance:g}>:".format(
                distance=self._distance))
        except ValueError as exc:
            _report(self.ctx, exc)

    def overlay(self, cursor):
        # No provisional parallel line: the side is chosen by the final click.
        # Keep the side-selection state and the committed construction untouched.
        return {}


class HelpEraseOneTool(_HelpBaseTool):
    """Dedicated guide-only picking, independent of OSNAP or wall selection."""

    def start(self):
        self._candidates = ()
        self._candidate_revision = None
        if self._prepare("ARCHHELPDELETEONE", picker=True):
            self.prompt("Selecciona la línea o círculo de ayuda a borrar (Esc para salir):")

    def on_enter(self):
        return None

    def _nearest(self, point):
        revision = self._doc.revision
        if self._candidate_revision != revision:
            self._candidates = tuple(e for e in self._doc.doc.modelspace()
                                     if helplines.is_help_entity(e))
            self._candidate_revision = revision
        tolerance = self.ctx.services.pick_tolerance()
        return helplines.nearest_help_line(self._doc, point, tolerance, self._candidates)

    def on_point(self, point):
        try:
            entity = self._nearest(point)
            if entity is None:
                raise ValueError("No hay una línea o círculo de ayuda cerca del cursor.")
            self.ctx.execute(helplines.delete_help_line(self._doc, entity))
            self._candidate_revision = None
            self.ctx.echo(tr("Auxiliar de ayuda borrada."))
            self.prompt("Selecciona otra línea o círculo de ayuda (Esc para salir):")
        except ValueError as exc:
            _report(self.ctx, exc)

    def overlay(self, cursor):
        try:
            entity = self._nearest(cursor)
            if entity is None:
                return {}
            if entity.dxftype() == "CIRCLE":
                from tools.draw import _circle_preview
                center, radius = helplines.circle_geometry(entity)
                return {"help_circle": (center, radius), "preview": _circle_preview(center, radius, 96)}
            segment = helplines.visible_existing_guide(self._doc, entity, self._preview_rect())
            return {"preview": [segment]} if segment is not None else {}
        except (ValueError, TypeError, AttributeError):
            return {}


class HelpMultiParallelTool(_HelpBaseTool):
    """Create equal or varying consecutive offsets as one history step."""
    allow_help_reference = True

    def start(self):
        self._stage = "distance"
        self._distances = ()
        self._spacing = None
        self._anchor = self._direction = None
        self._preview_key = None
        self._preview_segments = []
        if self._prepare("ARCHHELPMULTI", picker=True):
            self.prompt("Distancia entre guías, o lista de distancias separadas por ; (unidades del dibujo):")

    def _reference_prompt(self):
        self._stage = "reference"
        self._anchor = self._direction = None
        self._preview_key = None
        self._preview_segments = []
        self.prompt("Selecciona una referencia, o escribe N para definir otras distancias:")

    def on_enter(self):
        return None

    def on_option(self, text):
        token = str(text).strip()
        try:
            if self._stage == "distance":
                parts = token.split(";")
                if len(parts) > helplines.MAX_PARALLEL_GUIDES:
                    raise ValueError("Introduce como máximo 500 distancias.")
                distances = tuple(_scalar(part, "distancia") for part in parts)
                if any(d <= 1e-12 for d in distances):
                    raise ValueError("Las distancias deben ser mayores que cero.")
                if len(distances) > 1:
                    self._distances = distances
                    self._reference_prompt()
                else:
                    self._spacing = distances[0]
                    self._stage = "count"
                    self.prompt("Número de nuevas líneas de ayuda (1-500):")
                return True
            if self._stage == "count":
                if not re.fullmatch(r"[0-9]+", token):
                    raise ValueError("Introduce un número entero de líneas de ayuda.")
                count = int(token)
                if not 1 <= count <= helplines.MAX_PARALLEL_GUIDES:
                    raise ValueError("Introduce entre 1 y 500 líneas de ayuda.")
                self._distances = (self._spacing,) * count
                self._reference_prompt()
                return True
            if self._stage == "reference" and token.upper() == "N":
                self._stage = "distance"
                self.prompt("Distancia entre guías, o lista separada por ;:")
                return True
        except ValueError as exc:
            _report(self.ctx, exc)
            return True
        return False

    def on_point(self, point):
        try:
            if self._stage == "reference":
                self._anchor, self._direction = self._picked_geometry(point)
                self._stage = "side"
                self._preview_key = None
                self.prompt("Indica el lado hacia el que crear las paralelas:")
            elif self._stage == "side":
                command = helplines.add_help_parallels(self._doc, self._anchor,
                                                      self._direction, self._distances, point)
                self.ctx.execute(command)
                self.ctx.echo(tr("Líneas de ayuda creadas: {count}.", count=len(self._distances)))
                self._reference_prompt()
        except ValueError as exc:
            _report(self.ctx, exc)

    def overlay(self, cursor):
        if self._stage != "side" or self._anchor is None:
            return {}
        try:
            px, py = _point2(cursor)
            ax, ay = self._anchor
            ux, uy = self._direction
            side = (px - ax) * -uy + (py - ay) * ux
            if abs(side) <= 1e-12:
                return {}
            rect = self._preview_rect()
            key = (side > 0.0, rect)
            if key != self._preview_key:
                placements = helplines.parallel_placements(self._anchor, self._direction,
                                                           self._distances, cursor)
                self._preview_segments = [segment for anchor, direction in placements
                    if (segment := helplines.visible_help_segment(self._doc, anchor, direction, rect)) is not None]
                self._preview_key = key
            return {"preview": self._preview_segments} if self._preview_segments else {}
        except (ValueError, TypeError, AttributeError):
            return {}


class HelpPerpendicularTool(_HelpBaseTool):
    allow_help_reference = True

    def start(self):
        self._stage = "reference"
        self._direction = None
        if self._prepare("ARCHHELPPERP", picker=True):
            self.prompt("Select the reference line, wall, help line, arc or circle:")

    def on_enter(self):
        # The command remains active until Escape (on_cancel).
        return None

    def on_option(self, text):
        return False

    def on_point(self, point):
        try:
            if self._stage == "reference":
                _anchor, direction = self._picked_geometry(point)
                self._direction = (-direction[1], direction[0])
                self._stage = "place"
                self.entity_picker = False
                self.prompt("Specify a point for the perpendicular help line:")
                return
            self._create(point, self._direction, "Perpendicular help line created.")
            self._direction = None
            self._stage = "reference"
            self.entity_picker = True
            self.prompt("Select another reference for a perpendicular help line:")
        except ValueError as exc:
            _report(self.ctx, exc)

    def overlay(self, cursor):
        if self._stage != "place" or self._direction is None:
            return {}
        preview = self._preview_line(cursor, self._direction)
        return {"preview": preview} if preview else {}


class _HelpRelativeTool(_HelpBaseTool):
    allow_help_reference = True
    command_name = ""
    default_value = 0.0
    prompt_text = ""
    pick_prompt = ""
    result_message = "Help line created."

    def start(self):
        self._stage = "value"
        self._value = self.default_value
        self._reference_direction = None
        if self._prepare(self.command_name, picker=False):
            self.prompt(self.prompt_text, value=self._value)

    def _advance_to_reference(self):
        self._stage = "reference"
        self.entity_picker = True
        self.prompt(self.pick_prompt)

    def on_enter(self):
        if self._stage == "value":
            self._advance_to_reference()
        # Enter at the reference/place stages does not terminate the tool.

    def on_option(self, text):
        if self._stage != "value":
            return False
        try:
            self._value = self._parse(text)
            self._advance_to_reference()
        except ValueError as exc:
            _report(self.ctx, exc)
        return True

    def on_point(self, point):
        try:
            if self._stage == "reference":
                _anchor, direction = self._picked_geometry(point)
                self._reference_direction = direction
                self._stage = "place"
                self.entity_picker = False
                self.prompt("Specify a point for the help line:")
                return
            if self._stage == "place":
                command = helplines.add_symmetric_help_lines(
                    self._doc, point, self._direction(self._reference_direction))
                self.ctx.execute(command)
                self.ctx.echo(tr(self.result_message.format(value=self._value)))
                self._reference_direction = None
                self._advance_to_reference()
        except ValueError as exc:
            _report(self.ctx, exc)

    def overlay(self, cursor):
        if self._stage != "place" or self._reference_direction is None:
            return {}
        try:
            direction = self._direction(self._reference_direction)
        except (ValueError, TypeError):
            return {}
        preview = [segment for vector in helplines.symmetric_directions(direction)
                   for segment in self._preview_line(cursor, vector)]
        return {"preview": preview} if preview else {}


class HelpAngleTool(_HelpRelativeTool):
    command_name = "ARCHHELPANGLE"
    default_value = 45.0
    prompt_text = "Angle relative to selected element in degrees <{value:g}>:"
    pick_prompt = "Selecciona una línea, muro, línea de ayuda, arco o círculo como referencia del ángulo:"
    result_message = "Guías simétricas creadas con ángulo {value:g}°."

    def _parse(self, text):
        return _scalar(text, "angle in degrees", ("°", "º"))

    def _direction(self, direction):
        return _rotate(direction, self._value)


class HelpPercentTool(_HelpRelativeTool):
    command_name = "ARCHHELPPERCENT"
    default_value = 10.0
    prompt_text = "Slope relative to selected element in percent <{value:g}%>:"
    pick_prompt = "Selecciona una línea, muro, línea de ayuda, arco o círculo como referencia de la pendiente:"
    result_message = "Guías simétricas creadas con pendiente {value:g} %."

    def _parse(self, text):
        return _scalar(text, "slope percentage", ("%",))

    def _direction(self, direction):
        return _rotate(direction, math.degrees(math.atan(self._value / 100.0)))


def install_help_line_selection_filter(host) -> None:
    """Compatibility no-op; PluginSpec.on_selection_changed filters helpers."""
    return None


def install_help_line_shortcuts(host) -> None:
    """Install Architecture window shortcuts, including wall-clean/join shortcuts."""
    if host is None or getattr(host, "_arquitectura_help_line_shortcuts", None) is not None:
        return
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QAction, QKeySequence, QShortcut

        bindings = (
            ("Alt+X", "ARCHHELPX"),
            ("Alt+Y", "ARCHHELPY"),
            ("Alt+B", "ARCHDELETEHELPLINES"),
            ("Alt+F2", "ARCHEXTENDWALL"),
            ("Ctrl+F2", "ARCHFILLETWALL"),
            ("Alt+F3", "ARCHWALLY"),
            ("Alt+W", "ARCHCHAIN"),
            ("Alt+C", "ARCHDIMENSION"),
            ("Alt+N", "ARCHROOM"),
            ("Alt+2", "ARCHFILLPOLYGON"),
            ("Ctrl+Q", "ARCHHELPPARALLEL"),
            ("Ctrl+E", "ARCHMEASURE"),
            ("F4", "ARCHWALLCATALOG"),
            ("F5", "ARCHBLOCKLIB"),
            ("Shift+F9", "ARCHSELECTBYATTRIBUTE"),
        )
        optional = (
            ("Alt+H", "ARCHHELPTOGGLE"),
            ("Alt+G", "ARCHHELPGROUPS"),
            ("Alt+Shift+H", "ARCHHELPSNAP"),
            ("Alt+Shift+B", "ARCHHELPDELETEONE"),
            ("Ctrl+Shift+Q", "ARCHHELPMULTI"),
        )
        occupied = {shortcut.key() for shortcut in host.findChildren(QShortcut)
                    if shortcut.isEnabled()}
        occupied.update(key for action in host.findChildren(QAction)
                        for key in action.shortcuts())
        bindings += tuple((keys, command) for keys, command in optional
                          if QKeySequence(keys) not in occupied)
        sequences = {QKeySequence(keys) for keys, _command in bindings}

        changed = []
        # Existing host shortcuts can also be QShortcut children rather than
        # QAction bindings. An overlapping function-key shortcut makes Qt report an
        # ambiguous activation and neither command runs.
        disabled_shortcuts = []
        for existing in host.findChildren(QShortcut):
            if existing.key() in sequences and existing.isEnabled():
                existing.setEnabled(False)
                disabled_shortcuts.append(existing)
        for action in host.findChildren(QAction):
            keys = list(action.shortcuts())
            kept = [key for key in keys if key not in sequences]
            if len(kept) != len(keys):
                action.setShortcuts(kept)
                changed.append((action, tuple(keys)))

        shortcuts = []
        for keys, command in bindings:
            shortcut = QShortcut(QKeySequence(keys), host)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut
                                if keys in ("F4", "F5") else Qt.ShortcutContext.WindowShortcut)
            shortcut.setProperty("architecture_command", command)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(lambda command=command: host._invoke_command(command))
            shortcuts.append(shortcut)
        host._arquitectura_help_line_shortcuts = (
            tuple(shortcuts), tuple(changed), tuple(disabled_shortcuts))
    except (ImportError, AttributeError, TypeError):
        pass
