# SPDX-License-Identifier: GPL-3.0-or-later
"""Small interactive state machines over the undoable architecture actions."""
from __future__ import annotations

import math

from core.i18n import tr
from tools.base import Tool

from .text_input import ask_arch_text


def _document(ctx):
    # Dos contextos reales de IngeCAD: la herramienta recibe ToolContext
    # (con .services) y el comando/catálogo recibe PluginContext (con
    # .host y .document, SIN .services). Pedir ctx.services a secas
    # reventaba el catálogo de Techos antes de abrir nada (dev.120).
    services = getattr(ctx, "services", None)
    document = getattr(services, "document", None)
    if document is None:
        document = getattr(getattr(services, "window", None), "document", None)
    if document is None:
        document = getattr(ctx, "document", None)
    if document is None:
        document = getattr(getattr(ctx, "host", None), "document", None)
    if document is None:
        raise ValueError("Open a drawing first.")
    return document


def _positive(text):
    try:
        value = float(str(text).replace(",", "."))
    except (TypeError, ValueError):
        raise ValueError("Enter a positive finite number.") from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError("Enter a positive finite number.")
    return value


def _scale_from_header(document):
    from core.units import MM_PER_INSUNIT, insunits

    code = insunits(document.doc)
    if code == 0 or code not in MM_PER_INSUNIT:
        return None
    return MM_PER_INSUNIT[code] / 1000.0


def _default_scale(ctx, document):
    """Do not silently interpret a unitless drawing as meters."""
    scale = _scale_from_header(document)
    if scale is not None:
        return scale
    answer = ctx.ask_text(
        tr("Drawing units are undefined. Meters per unit (1=m, 0.01=cm, 0.001=mm):"),
        "1",
    )
    if answer is None:
        return None
    return _positive(answer)


def _report(ctx, error):
    ctx.echo(tr("Architecture: {error}", error=tr(str(error))))


class WallTool(Tool):
    def start(self):
        self.name = "ARCHWALL"
        self._first = None
        self._stage = "thickness"
        try:
            self._doc = _document(self.ctx)
            scale = _default_scale(self.ctx, self._doc)
            if scale is None:
                self.ctx.finish()
                return
            self._thickness = 0.30 / scale
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt("Wall thickness in drawing units <{value:g}>:", value=self._thickness)

    def on_option(self, text):
        if self._stage != "thickness":
            return False
        try:
            self._thickness = _positive(text)
        except ValueError as exc:
            _report(self.ctx, exc)
            return True
        self._start_points()
        return True

    def _start_points(self):
        self._stage = "points"
        self.prompt("Specify first wall axis point:")

    def on_enter(self):
        if self._stage == "thickness":
            self._start_points()
        else:
            self.ctx.finish()

    def on_point(self, point):
        if self._stage != "points":
            return
        if not all(math.isfinite(c) for c in point[:2]):
            _report(self.ctx, ValueError("Point coordinates must be finite."))
            return
        if self._first is None:
            self._first = tuple(point[:2])
            self.last_point = self._first
            self.prompt("Specify second wall axis point:")
            return
        from .actions import add_wall
        from .plan import execute_with_cleanup

        try:
            execute_with_cleanup(self.ctx, add_wall(self._doc, self._first, point, self._thickness))
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr("Earlier block wall created. Use ARCHLEGACYDOOR or ARCHLEGACYWINDOW to add openings."))
        self.ctx.finish()

    def preview_segments(self, cursor):
        if self._first is None:
            return []
        ax, ay = self._first
        bx, by = cursor[:2]
        length = math.hypot(bx - ax, by - ay)
        if not math.isfinite(length) or length < 1e-12:
            return []
        nx, ny = -(by - ay) / length * self._thickness / 2, (bx - ax) / length * self._thickness / 2
        points = [(ax + nx, ay + ny), (bx + nx, by + ny),
                  (bx - nx, by - ny), (ax - nx, ay - ny)]
        return list(zip(points, points[1:] + points[:1]))


class _OpeningTool(Tool):
    kind = "window"

    def start(self):
        self.name = "ARCHDOOR" if self.kind == "door" else "ARCHWINDOW"
        self._stage = "width"
        self._wall = None
        self._center = None
        self._hinge = "left"
        self._side = 1
        self.entity_picker = False
        try:
            self._doc = _document(self.ctx)
            scale = _default_scale(self.ctx, self._doc)
            if scale is None:
                self.ctx.finish()
                return
            self._width = (0.90 if self.kind == "door" else 1.20) / scale
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt("Opening width in drawing units <{value:g}>:", value=self._width)

    def _pick_wall(self):
        self._stage = "wall"
        self.entity_picker = True
        self.prompt("Select an earlier block wall (Architecture 0.1 or 0.2):")

    def on_option(self, text):
        if self._stage == "width":
            try:
                self._width = _positive(text)
            except ValueError as exc:
                _report(self.ctx, exc)
                return True
            self._pick_wall()
            return True
        if self._stage == "hinge":
            option = self.option(text)
            if option not in ("L", "R"):
                self.ctx.echo(tr("Choose Left or Right."))
                return True
            self._hinge = "left" if option == "L" else "right"
            self._ask_side()
            return True
        return False

    def on_enter(self):
        if self._stage == "width":
            self._pick_wall()
        elif self._stage == "hinge":
            self._ask_side()
        else:
            self.ctx.finish()

    def _ask_side(self):
        self._stage = "side"
        self.prompt("Specify a point on the door opening side:")

    def ortho_applies(self):
        return self._stage not in ("wall", "side")

    def on_point(self, point):
        from . import actions

        if self._stage == "wall":
            pick = getattr(self.ctx.services, "pick_entity", None)
            entity = pick(point) if pick else None
            if entity is None or not actions.is_wall(entity):
                self.ctx.echo(tr("Select an architecture wall, not an ordinary line."))
                return
            try:
                info = actions.wall_info(entity)
            except ValueError as exc:
                _report(self.ctx, exc)
                return
            self._wall = entity
            self.entity_picker = False
            self._stage = "center"
            self.last_point = info["start"]
            self.prompt("Specify opening center on the wall axis:")
        elif self._stage == "center":
            self._center = tuple(point[:2])
            # Validate before asking for handedness; invalid geometry never
            # creates a command or changes the drawing.
            try:
                actions.add_opening(self._doc, self._wall, self._center,
                                    self._width, kind=self.kind)
            except ValueError as exc:
                _report(self.ctx, exc)
                return
            if self.kind == "door":
                self._stage = "hinge"
                self.prompt("Door hinge along the wall axis [Left/Right] <Left>:")
            else:
                self._commit()
        elif self._stage == "side":
            try:
                matrix = self._wall.matrix44()
                matrix.inverse()
                local = matrix.transform((point[0], point[1], self._wall.dxf.insert.z))
                if not math.isfinite(local.y) or abs(local.y) < 1e-10:
                    self.ctx.echo(tr("Choose a point away from the wall axis."))
                    return
                self._side = 1 if local.y > 0 else -1
                self._commit()
            except (ValueError, ZeroDivisionError) as exc:
                _report(self.ctx, exc)

    def _commit(self):
        from .actions import add_opening
        from .plan import execute_with_cleanup

        try:
            execute_with_cleanup(self.ctx, add_opening(self._doc, self._wall, self._center,
                                                      self._width, kind=self.kind,
                                                      hinge=self._hinge, side=self._side))
        except ValueError as exc:
            _report(self.ctx, exc)
            self._stage = "center"
            self.prompt("Specify opening center on the wall axis:")
            return
        self.ctx.echo(tr("Opening created; the wall faces are cut at the jambs."))
        self.ctx.finish()


class DoorTool(_OpeningTool):
    kind = "door"


class WindowTool(_OpeningTool):
    kind = "window"


class RoomTool(Tool):
    command = "ARCHROOM"
    _initial_internal = False

    def start(self):
        self.name = self.command
        self._stage = "points"
        self._points = []
        self.entity_picker = False
        try:
            self._doc = _document(self.ctx)
            # Observe completed CAD edits without changing the host's history
            # or its plugin API. Fake/headless contexts have no window.
            host = getattr(self.ctx.services, "window", None)
            if host is not None:
                from .roomwatch import ensure_room_watch
                ensure_room_watch(host)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        from .annotations import metres_per_unit

        # Resolve metres from the drawing once, without an extra room prompt.
        # Unitless drawings use the annotation subsystem's existing 1 m fallback.
        self._scale = metres_per_unit(self._doc)
        self._ask_name()

    def _ask_name(self):
        answer = ask_arch_text(self.ctx, tr("Room name:"), tr("Room"))
        if answer is None:
            self.ctx.finish()
            return
        self._label = answer.strip() or tr("Room")
        self._stage = "internal" if self._initial_internal else "points"
        # An internal point identifies a face of the drawing, rather than a
        # vertex. Use the raw pointer so OSNAP cannot pull it onto a wall.
        self.entity_picker = self._stage == "internal"
        self._point_prompt()

    def on_option(self, text):
        option = self.option(text)
        if self._stage == "points" and not self._points and option == "I":
            self._stage = "internal"
            self.entity_picker = True
            self.last_point = None
            self._point_prompt()
            return True
        if self._stage == "internal":
            if option == "V":
                self._stage = "points"
                self.entity_picker = False
                self.last_point = None
                self._point_prompt()
                return True
            # Coordinates continue through the controller's point parser.
            return False
        if option == "C":
            self._commit()
            return True
        if option == "U":
            if self._points:
                self._points.pop()
            self.last_point = self._points[-1] if self._points else None
            self._point_prompt()
            return True
        return False

    def on_enter(self):
        if self._stage == "internal":
            self._point_prompt()
        elif self._stage == "label":
            self.ctx.finish()
        elif self._points:
            self._commit()
        else:
            self.ctx.finish()

    def _point_prompt(self):
        if self._stage == "internal":
            self.prompt("Pick a point inside a closed room or [Vertices]:")
        elif self._points:
            self.prompt("Specify next boundary point or [Close/Undo] (Enter to close):")
        else:
            self.prompt("Specify first room boundary point or [Internal point]:")

    def ortho_applies(self):
        return self._stage == "points"

    def on_point(self, point):
        if self._stage == "internal":
            self._commit_inside(point)
            return
        if self._stage == "label":
            self._commit_label(point)
            return
        if self._stage != "points":
            return
        p = tuple(point[:2])
        if not all(math.isfinite(c) for c in p):
            _report(self.ctx, ValueError("Point coordinates must be finite."))
            return
        if self._points and math.dist(p, self._points[-1]) < 1e-10:
            return
        if len(self._points) >= 3 and math.dist(p, self._points[0]) < 1e-10:
            self._commit()
            return
        self._points.append(p)
        self.last_point = p
        self._point_prompt()

    def _begin_label_placement(self, points, *, bulges=None):
        self._room_points = [tuple(p[:2]) for p in points]
        self._room_bulges = list(bulges) if bulges is not None else [0.0] * len(self._room_points)
        self._stage = "label"
        self.entity_picker = False
        self.last_point = None
        self.prompt("Specify room label position:")

    def _commit(self):
        if len(self._points) < 3:
            self.ctx.echo(tr("A room needs at least three boundary points."))
            return
        self._begin_label_placement(self._points)

    def _commit_inside(self, point):
        from .roomdetect import room_boundary_at

        try:
            boundary = room_boundary_at(self._doc, point, include_petos=True)
        except ValueError as exc:
            _report(self.ctx, exc)
            self._point_prompt()
            return
        self._begin_label_placement(boundary.points, bulges=boundary.bulges)
        self.ctx.echo(tr("Room boundary detected. Place its associated area label."))

    def _commit_label(self, point):
        from .actions import add_room

        try:
            self.ctx.execute(add_room(
                self._doc, self._room_points, label=self._label,
                metres_per_unit=self._scale, bulges=self._room_bulges,
                label_point=point))
        except ValueError as exc:
            _report(self.ctx, exc)
            self.prompt("Specify room label position:")
            return
        self.ctx.echo(tr("Room area associated with its boundary; editing the polygon updates the label."))
        self.ctx.finish()

    def preview_segments(self, cursor):
        if self._stage == "label":
            points = getattr(self, "_room_points", [])
            if not points:
                return []
            return list(zip(points, points[1:] + points[:1]))
        if self._stage != "points" or not self._points:
            return []
        points = self._points + [tuple(cursor[:2])]
        return list(zip(points, points[1:] + points[:1]))


class RoomRectangleTool(RoomTool):
    """Create an associative room from two opposite rectangle corners."""

    command = "ARCHROOMRECT"

    def _ask_name(self):
        answer = ask_arch_text(self.ctx, tr("Room name:"), tr("Room"))
        if answer is None:
            self.ctx.finish()
            return
        self._label = answer.strip() or tr("Room")
        self._stage = "rect_first"
        self.entity_picker = False
        self._corner1 = None
        self.last_point = None
        self.prompt("Specify first room rectangle corner:")

    def ortho_applies(self):
        # Like IngeCAD RECTANG: the opposite corner must remain free.
        # If ORTHO constrains this second point, one coordinate stays equal to
        # the first corner and the room becomes a zero-width/zero-height box.
        return self._stage != "rect_second"

    def on_enter(self):
        self.ctx.finish()

    def on_point(self, point):
        if self._stage == "label":
            self._commit_label(point)
            return
        p = tuple(point[:2])
        if not all(math.isfinite(c) for c in p):
            _report(self.ctx, ValueError("Point coordinates must be finite."))
            return
        if self._stage == "rect_first":
            self._corner1 = p
            self.last_point = p
            self._stage = "rect_second"
            self.prompt("Specify opposite room rectangle corner:")
            return
        if self._stage != "rect_second" or self._corner1 is None:
            return
        x1, y1 = self._corner1
        x2, y2 = p
        if abs(x2 - x1) < 1e-10 or abs(y2 - y1) < 1e-10:
            self.ctx.echo(tr("The room rectangle needs non-zero width and height."))
            self.prompt("Specify opposite room rectangle corner:")
            return
        self._points = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        self._begin_label_placement(self._points)

    def preview_segments(self, cursor):
        if self._stage == "label":
            points = getattr(self, "_room_points", [])
            return list(zip(points, points[1:] + points[:1])) if points else []
        if self._stage != "rect_second" or self._corner1 is None:
            return []
        x1, y1 = self._corner1
        x2, y2 = tuple(cursor[:2])
        points = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
        return list(zip(points, points[1:] + points[:1]))


class RoomAutoTool(RoomTool):
    """Direct entry into the internal-point option of the associated room tool."""

    command = "ARCHROOMAUTO"
    _initial_internal = True

    def start(self):
        self._batch = None
        super().start()
        from .tools_lines import _install_wall_axis_tab
        _install_wall_axis_tab(getattr(self.ctx.services, 'window', None))

    def _point_prompt(self):
        if self._stage == 'internal':
            self.prompt('Pick a point inside a closed room or [Vertices]:')
            self.ctx.echo(tr("Tab: multiple rooms."))
        elif self._stage == 'multiple':
            self.prompt('Pick another room [Name/Undo] (Enter: save, Esc: cancel):')
        else:
            super()._point_prompt()

    def cycle_room_option(self):
        if self._stage == 'internal':
            from .room_batch import RoomBatch
            try:
                self._batch = RoomBatch(self._doc, self._label, self._scale)
            except ValueError as exc:
                _report(self.ctx, exc)
                return False
            self._stage = 'multiple'
            self.entity_picker = True
            self._point_prompt()
            return True
        if self._stage == 'multiple' and not self._batch.commands:
            self._batch = None
            self._stage = 'internal'
            self._point_prompt()
            return True
        return False

    def on_option(self, text):
        if self._stage != 'multiple':
            return super().on_option(text)
        option = text.strip().casefold()
        if option in ('n', 'name', 'nombre'):
            answer = ask_arch_text(self.ctx, tr('Room name:'), self._batch.prefix)
            if answer is not None and answer.strip():
                self._batch.prefix = answer.strip()
            self._point_prompt()
            return True
        if option in ('u', 'undo', 'd', 'deshacer'):
            self._batch.undo_pending()
            self._point_prompt()
            return True
        return False

    def on_key(self, key):
        return self.cycle_room_option() if key == 'Tab' else False

    def on_point(self, point):
        if self._stage != 'multiple':
            return super().on_point(point)
        try:
            command = self._batch.add(point)
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr('{label}: {area} m²; {count} rooms pending.',
                         label=command.label, area=f'{command.area:.2f}', count=len(self._batch.commands)))
        self._point_prompt()

    def on_enter(self):
        if self._stage != 'multiple':
            return super().on_enter()
        try:
            if self._batch.commands:
                self.ctx.execute(self._batch.command())
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.finish()

    def preview_segments(self, cursor):
        if self._stage != 'multiple':
            return super().preview_segments(cursor)
        # Stored straight-chord preview only; exact arcs are saved in DXF.
        return self._batch.preview
