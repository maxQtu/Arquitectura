# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive native double-line walls and separate opening symbols."""
from __future__ import annotations

import math

from core.i18n import tr
from tools.base import Tool
from .geometry import point2
from .carpentry_placement_preview import OpeningPlacementPreview, line_span_fits
from .tools import _document, _positive, _default_scale, _report


def _install_wall_axis_tab(host):
    """Route Tab to the active architecture tool without changing focus."""
    if host is None or getattr(host, "_arquitectura_wall_axis_tab_guard", None) is not None:
        return
    try:
        from PySide6.QtCore import QEvent, QObject, Qt
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return
    app = QApplication.instance()
    if app is None:
        return

    class _WallAxisTabGuard(QObject):
        def __init__(self, window):
            super().__init__(window)
            self.window = window

        def eventFilter(self, watched, event):  # noqa: N802 - Qt override
            if event.type() != QEvent.KeyPress or event.key() not in (Qt.Key_Tab, Qt.Key_Backtab):
                return False
            if (QApplication.activeModalWidget() is not None
                    or QApplication.activeWindow() is not self.window):
                return False
            manager = getattr(self.window, "tools", None)
            tool = getattr(manager, "tool", None) if manager is not None else None
            def refresh():
                viewport=getattr(self.window,'viewport',None)
                if viewport is not None and hasattr(viewport,'update'):
                    try:viewport.update()
                    except RuntimeError:pass
            # Library-block and rectangular-pillar placement also use Tab,
            # but only on the drawing or command line (never while tabbing
            # through a dock's controls). Both rotate 45 degrees with Tab
            # and mirror with Shift+Tab.
            library_cycle = getattr(tool, "cycle_library_option", None)
            pillar_cycle = getattr(tool, "cycle_pillar_option", None)
            placement_cycle = library_cycle if callable(library_cycle) else pillar_cycle
            if callable(placement_cycle):
                focus_fn = getattr(QApplication, 'focusWidget', None)
                focus = focus_fn() if callable(focus_fn) else None
                if focus is not None:
                    targets = (getattr(self.window, 'viewport', None),
                               getattr(self.window, 'command_line', None))
                    if not any(w is focus or (w is not None and callable(getattr(w, 'isAncestorOf', None))
                                               and w.isAncestorOf(focus)) for w in targets):
                        return False
                if event.key() == Qt.Key_Tab and event.modifiers() == Qt.NoModifier:
                    cycle = placement_cycle
                elif (event.key() in (Qt.Key_Tab, Qt.Key_Backtab)
                      and event.modifiers() == Qt.ShiftModifier):
                    cycle = getattr(tool, 'cycle_library_mirror', None)
                    if not callable(cycle):
                        cycle = getattr(tool, 'cycle_pillar_mirror', None)
                else:
                    return False
                if callable(cycle) and cycle():
                    preview = getattr(manager, '_preview_now', None)
                    if callable(preview):
                        preview()
                    refresh()
                    event.accept()
                    return True
                return False
            # Alzado 2D: keep Tab within drawing/command input and rebuild
            # the changed preview immediately (without a mouse movement).
            elevation_cycle = getattr(tool, "cycle_elevation_option", None)
            if callable(elevation_cycle):
                focus_fn = getattr(QApplication, 'focusWidget', None)
                focus = focus_fn() if callable(focus_fn) else None
                if focus is not None:
                    targets = (getattr(self.window, 'viewport', None),
                               getattr(self.window, 'command_line', None))
                    if not any(w is focus or (w is not None and callable(getattr(w, 'isAncestorOf', None))
                                               and w.isAncestorOf(focus)) for w in targets):
                        return False
                if event.key() != Qt.Key_Tab or event.modifiers() != Qt.NoModifier:
                    return False
                if elevation_cycle():
                    preview = getattr(manager, '_preview_now', None)
                    if callable(preview):
                        preview()
                    refresh()
                    event.accept()
                    return True
                return False
            # Dimensions opt in to plain Tab only. IngeCAD's free-key
            # dispatcher handles F4-F6, not Tab. Reuse this filter instead
            # of adding a global shortcut or a second event filter.
            dimension_cycle = getattr(tool, "cycle_dimension_option", None)
            if not callable(dimension_cycle):
                dimension_cycle = getattr(tool, "cycle_room_option", None)
            if not callable(dimension_cycle):
                dimension_cycle = getattr(tool, "cycle_batch_option", None)
            if callable(dimension_cycle):
                if (event.key() != Qt.Key_Tab
                        or event.modifiers() != Qt.NoModifier):
                    return False
                if dimension_cycle():
                    refresh()
                    event.accept()
                    return True
                return False
            backtab=(event.key() == Qt.Key_Backtab or bool(event.modifiers() & Qt.ShiftModifier))
            if backtab:
                cycle = getattr(tool, "cycle_carpentry_reference", None)
            else:
                cycle = getattr(tool, "cycle_wall_axis", None)
                if not callable(cycle):
                    cycle = getattr(tool, "cycle_carpentry_side", None)
                if not callable(cycle):
                    cycle = getattr(tool, "cycle_carpentry_reference", None)
            if callable(cycle) and cycle():
                refresh()
                event.accept()
                return True
            if not backtab:
                fallback=getattr(tool,'cycle_carpentry_reference',None)
                if callable(fallback) and fallback is not cycle and fallback():
                    refresh()
                    event.accept()
                    return True
            return False

    guard = _WallAxisTabGuard(host)
    host._arquitectura_wall_axis_tab_guard = guard
    app.installEventFilter(guard)


class ParallelWallTool(Tool):
    chain = False

    def start(self):
        self.name = "ARCHCHAIN" if self.chain else "ARCHWALL"
        self._stage = "thickness"
        self._points = []
        self._segment_axes = []  # Frozen axis mode of every finished segment.
        self._arch_fixed_chain = None
        self._arch_chain_preview = None
        self._closed = False
        self._side, self._centered = 1, False
        self._axis_mode = 0  # 0=first face, 1=center, 2=opposite face
        self.last_point = None
        try:
            from .actions import _check_modelspace
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
            scale = _default_scale(self.ctx, self._doc)
            if scale is None:
                self.ctx.finish()
                return
            self._thickness = 0.30 / scale
            host = getattr(self.ctx.services, "window", None)
            _install_wall_axis_tab(host)
            # ARCHCHAIN remembers the last wall thickness used during this
            # INGECAD session and proposes it on the next invocation.
            if self.chain and host is not None:
                try:
                    remembered = float(getattr(host, "_arquitectura_last_chain_thickness", 0.0))
                except (TypeError, ValueError, OverflowError):
                    remembered = 0.0
                if math.isfinite(remembered) and remembered > 0:
                    self._thickness = remembered
            self._partition_height = None
            self._wall_layer = None
            self._next_slab = False
            repeated = False
            pending = getattr(host, "_arquitectura_repeat_wall", None) if host is not None else None
            if isinstance(pending, dict) and pending.get("command") == self.name:
                try:
                    value = float(pending.get("thickness", 0.0))
                    if value > 0:
                        self._thickness = value
                        self._partition_height = pending.get("height_m")
                        self._wall_layer = pending.get("layer")
                        self._next_slab = False
                        repeated = True
                finally:
                    host._arquitectura_repeat_wall = None
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        # ARCHCHAIN always begins at the first point. The thickness comes
        # from the previous chain or from the wall catalog (via the pending
        # repeat), with 30 cm only for the first-ever chain in the session.
        # ARCHWALL retains its interactive thickness prompt.
        if self.chain:
            self._remember_chain_thickness()
            self._point_prompt()
            return
        if repeated:
            self._remember_chain_thickness()
            self._point_prompt()
            return
        self.prompt("Wall thickness in drawing units <{value:g}>:", value=self._thickness)

    def _axis_label(self):
        return ("First face", "Center", "Opposite face")[self._axis_mode]

    def cycle_wall_axis(self):
        """Cycle insertion reference while drawing: first face, center, other face."""
        if self._stage != "points":
            return False
        self._axis_mode = (self._axis_mode + 1) % 3
        if self._axis_mode == 0:
            self._side, self._centered = 1, False
        elif self._axis_mode == 1:
            self._side, self._centered = 1, True
        else:
            self._side, self._centered = -1, False
        self.ctx.echo(tr("Wall insertion axis: {axis}.", axis=tr(self._axis_label())))
        self._point_prompt()
        return True

    def _point_prompt(self):
        self._stage = "points"
        axis = tr(self._axis_label())
        if not self._points:
            self.prompt("Specify first wall insertion point (Tab changes axis; current: {axis}):", axis=axis)
        elif self.chain:
            self.prompt("Specify next wall insertion point or [Close/Undo] (Tab: axis; Esc: close contour; Enter: finish open wall) <{axis}>:", axis=axis)
        else:
            self.prompt("Specify second wall insertion point (Tab changes axis; current: {axis}):", axis=axis)

    def on_option(self, text):
        if self._stage == "thickness":
            try:
                self._thickness = _positive(text)
            except ValueError as exc:
                _report(self.ctx, exc)
                return True
            self._remember_chain_thickness()
            self._point_prompt()
            return True
        option = self.option(text)
        if self._stage == "points" and self.chain:
            if option == "C":
                self._closed = True
                self._commit()
                return True
            if option == "U":
                if self._points:
                    self._points.pop()
                    if self._segment_axes:
                        self._segment_axes.pop()
                self.last_point = self._points[-1] if self._points else None
                self._point_prompt()
                return True
        return False

    def _remember_chain_thickness(self):
        # Shared last-used thickness for ARCHWALL, ARCHCHAIN,
        # ARCHRECTWALL and the wall catalog (same session field).
        host = getattr(self.ctx.services, "window", None)
        if host is not None and math.isfinite(self._thickness) and self._thickness > 0:
            host._arquitectura_last_chain_thickness = self._thickness

    def on_enter(self):
        """Enter finishes the chain as open wall faces (Esc closes it)."""
        if self._stage == "thickness":
            self._remember_chain_thickness()
            self._point_prompt()
        elif self._stage == "points" and self.chain:
            if len(self._points) < 2:
                self.ctx.finish()
                return
            self._closed = False
            self._commit()
        else:
            self.ctx.finish()

    def on_cancel(self):
        """Esc closes a three-or-more vertex chain; otherwise cancels.

        The host forwards Escape to the active tool via tools.cancel().
        Preserve the already selected points when the closure is valid.
        """
        if self.chain and self._stage == "points" and len(self._points) >= 3:
            self._closed = True
            self._commit()
        else:
            self.ctx.finish()

    def ortho_applies(self):
        return self._stage == "points"

    @staticmethod
    def _project_to_segment(point, start, end):
        dx, dy = end[0] - start[0], end[1] - start[1]
        length2 = dx * dx + dy * dy
        if length2 <= 1e-30:
            return None
        t = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length2
        t_clamped = max(0.0, min(1.0, t))
        projected = (start[0] + t_clamped * dx, start[1] + t_clamped * dy)
        return projected, t_clamped, math.dist(point, projected)

    def _fixed_chain_faces(self):
        """The accepted path is independent of cursor position and Tab mode."""
        from .linechains import chain_faces_by_axis
        key = (tuple(self._points), tuple(self._segment_axes), self._thickness)
        cached = getattr(self, '_arch_fixed_chain', None)
        if cached is not None and cached[0] == key:
            if cached[1] is None:
                raise ValueError('Invalid accepted chain')
            return cached[1]
        try:
            faces = tuple(chain_faces_by_axis(self._points, self._thickness,
                                             self._segment_axes, closed=False))
        except ValueError:
            self._arch_fixed_chain = (key, None)
            raise
        self._arch_fixed_chain = (key, faces)
        return faces

    def _self_chain_hit(self, point):
        """Return an axis point when *point* hits an earlier wall segment.

        The user may snap to either visible face, not only to the insertion
        reference.  The final segment of the current path is excluded so a
        normal continuation is never mistaken for a self-termination.
        """
        if not self.chain or len(self._points) < 3:
            return None
        try:
            faces = self._fixed_chain_faces()
        except ValueError:
            return None
        tolerance = max(1e-8, abs(self._thickness) * 1e-4)
        best = None
        # Exclude the most recently drawn segment: ending on that segment is
        # just a zero/reversed continuation, not a new T junction.
        for index, ((face_a, face_b), axis_a, axis_b) in enumerate(
                zip(faces[:-1], self._points[:-2], self._points[1:-1])):
            axis_projection = self._project_to_segment(point, axis_a, axis_b)
            if axis_projection is None:
                continue
            axis_point, axis_t, axis_distance = axis_projection
            # Only the interior of an earlier segment is the new behaviour;
            # existing vertices keep their normal chain semantics.
            if axis_t <= 1e-7 or axis_t >= 1.0 - 1e-7:
                continue
            distances = [axis_distance]
            for start, end in (face_a, face_b):
                projected = self._project_to_segment(point, start, end)
                if projected is not None:
                    distances.append(projected[2])
            distance = min(distances)
            if distance <= tolerance and (best is None or distance < best[0]):
                best = (distance, axis_point, index)
        return None if best is None else best[1]

    def on_point(self, point):
        if self._stage != "points":
            return
        try:
            point = point2(point)
            if self._points and math.dist(point, self._points[-1]) < 1e-10:
                return
            if self.chain and len(self._points) >= 3 and math.dist(point, self._points[0]) < 1e-10:
                self._closed = True
                self._commit()
                return
            self_hit = self._self_chain_hit(point)
            if self_hit is not None:
                self._commit_to_earlier_segment(self_hit)
                return
            if len(self._points) >= 100:
                raise ValueError("A chain supports at most 100 path points in this version.")
            if self.chain and self._points:
                self._segment_axes.append(self._axis_mode)
            self._points.append(point)
            self.last_point = point
            if not self.chain and len(self._points) == 2:
                self._commit()
            else:
                self._point_prompt()
        except ValueError as exc:
            _report(self.ctx, exc)

    def _commit_to_earlier_segment(self, hit):
        """End a chain at the axis of its earlier wall, regenerating all joins."""
        if len(self._points) < 3 or math.dist(self._points[-1], hit) < 1e-10:
            return
        try:
            from .axis_commands import make_axis_wall_command
            points = list(self._points) + [hit]
            modes = list(self._segment_axes) + [self._axis_mode]
            self.ctx.execute(make_axis_wall_command(self._doc, points,
                                                     self._thickness, modes, height_m=self._partition_height,
                                                     layer=self._wall_layer,next_slab=self._next_slab))
        except ValueError as exc:
            _report(self.ctx, exc)
            self._point_prompt()
            return
        self.ctx.echo(tr("Muro por ejes creado; encuentros regenerados automáticamente."))
        self.ctx.finish()

    def _commit(self):
        self._remember_chain_thickness()
        try:
            from .axis_commands import make_axis_wall_command
            modes = list(self._segment_axes)
            if self._closed:
                modes.append(self._axis_mode)
            # ARCHWALL picks two points; ARCHCHAIN uses one mode per segment.
            if not self.chain and len(self._points) == 2:
                modes = [self._axis_mode]
            self.ctx.execute(make_axis_wall_command(self._doc, self._points,
                              self._thickness, modes, closed=self._closed, height_m=self._partition_height,
                              layer=self._wall_layer,next_slab=self._next_slab))
        except ValueError as exc:
            _report(self.ctx, exc)
            if self.chain:
                self._point_prompt()
            return
        self.ctx.echo(tr("Muro por ejes creado; encuentros regenerados automáticamente."))
        self.ctx.finish()

    def preview_segments(self, cursor):
        if not self._points:
            return []
        key = (tuple(self._points), tuple(self._segment_axes), self._thickness,
               self._stage, self._closed, self._axis_mode, self.chain,
               point2(cursor) if self._stage == 'points' else None)
        cached = getattr(self, '_arch_chain_preview', None)
        if cached is None or cached[0] != key:
            cached = (key, tuple(self._calculate_preview_segments(cursor)))
            self._arch_chain_preview = cached
        return list(cached[1])

    def _calculate_preview_segments(self, cursor):
        from .linechains import chain_faces_by_axis
        points = list(self._points)
        modes = list(self._segment_axes)
        preview_closed = self._closed
        branch_hit = None
        if self._stage == "points":
            cursor = point2(cursor)
            tol = max(1e-10, abs(self._thickness) * 1e-6)
            if self.chain and len(points) >= 3 and math.dist(cursor, points[0]) <= tol:
                preview_closed = True
            else:
                branch_hit = self._self_chain_hit(cursor)
                if branch_hit is None and math.dist(cursor, points[-1]) > tol:
                    points.append(cursor)
                    modes.append(self._axis_mode)
        if preview_closed:
            modes.append(self._axis_mode)
        try:
            if branch_hit is not None:
                base = self._fixed_chain_faces()
                branch = chain_faces_by_axis([self._points[-1], branch_hit],
                                             self._thickness, [self._axis_mode])
                return [segment for pair in (*base, *branch) for segment in pair]
            faces = chain_faces_by_axis(points, self._thickness, modes,
                                        closed=preview_closed)
            return [segment for pair in faces for segment in pair]
        except ValueError:
            return []

    def drawn_segments(self):
        if len(self._points) < 2:
            return []
        return [(a[0], a[1], b[0], b[1]) for a, b in zip(self._points, self._points[1:])]


class ParallelWallChainTool(ParallelWallTool):
    chain = True


class _LineOpeningTool(OpeningPlacementPreview, Tool):
    kind = "window"
    skip_initial_width_prompt = False

    def start(self):
        self.name = "ARCHDOOR" if self.kind == "door" else "ARCHWINDOW"
        self._stage = "width"
        self._first = self._second = self._center = None
        self._hinge, self._side = "left", 1
        self.entity_picker = False
        try:
            from .actions import _check_modelspace
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
            scale = _default_scale(self.ctx, self._doc)
            if scale is None:
                self.ctx.finish()
                return
            self._width = (0.90 if self.kind == "door" else 1.20) / scale
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        if not self.skip_initial_width_prompt:
            self.prompt("Opening width in drawing units <{value:g}>:", value=self._width)

    def _pick_face(self):
        self._stage = "first"
        self.entity_picker = True
        self.prompt("Select the first wall face (a LINE):")

    def _ask_center(self):
        from .linework import pair_info
        self._info = pair_info(self._doc, self._first, self._second)
        self._stage = "center"
        self.entity_picker = False
        self.last_point = self._info["start"]
        self.prompt("Specify opening center, or [Middle] for the available span:")

    def _set_center(self, point):
        from .linework import add_line_opening
        self._center = point2(point)
        add_line_opening(self._doc, self._first, self._second, self._center,
                         self._width, kind=self.kind)
        if self.kind == "door":
            self._stage = "hinge"
            self.prompt("Door hinge along the first face [Left/Right] <Left>:")
        else:
            self._commit()

    def on_option(self, text):
        try:
            if self._stage == "width":
                self._width = _positive(text)
                self._pick_face()
                return True
            option = self.option(text)
            if self._stage == "center" and option == "M":
                a, b = self._info["start"], self._info["end"]
                self._set_center(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
                return True
            if self._stage == "hinge":
                if option not in ("L", "R"):
                    self.ctx.echo(tr("Choose Left or Right."))
                    return True
                self._hinge = "left" if option == "L" else "right"
                self._ask_side()
                return True
        except ValueError as exc:
            _report(self.ctx, exc)
            return True
        return False

    def _ask_side(self):
        self._stage = "side"
        self.prompt("Specify a point on the door opening side:")

    def on_enter(self):
        if self._stage == "width":
            self._pick_face()
        elif self._stage == "hinge":
            self._ask_side()
        else:
            self.ctx.finish()

    def ortho_applies(self):
        return False

    def on_point(self, point):
        from .linework import find_parallel_face, pair_info
        try:
            point = point2(point)
            if self._stage in ("first", "second"):
                pick = getattr(self.ctx.services, "pick_entity", None)
                entity = pick(point) if pick else None
                from .live_wall_pick import pick_live_wall_face
                entity = pick_live_wall_face(self._doc, entity, point)
                if entity is None or entity.dxftype() != "LINE":
                    raise ValueError("Select a straight LINE representing a wall face.")
                if self._stage == "first":
                    self._first = entity
                    self._second = find_parallel_face(self._doc, entity, point=point)
                    if self._second is None:
                        self._stage = "second"
                        self.prompt("Select the opposite parallel wall face:")
                    else:
                        self._ask_center()
                else:
                    pair_info(self._doc, self._first, entity)
                    self._second = entity
                    self._ask_center()
            elif self._stage == "center":
                self._set_center(point)
            elif self._stage == "side":
                info = pair_info(self._doc, self._first, self._second)
                # Side follows the normal from the first selected face to the
                # second one, measured at the mid-plane, not old coordinates.
                a, n = info["start"], info["n"]
                distance = (point[0] - a[0]) * n[0] + (point[1] - a[1]) * n[1] - info["thickness"] / 2
                if abs(distance) < 1e-10:
                    raise ValueError("Choose a point away from the wall axis.")
                self._side = 1 if distance > 0 else -1
                self._commit()
        except ValueError as exc:
            _report(self.ctx, exc)

    def _commit(self):
        from .linework import add_line_opening
        try:
            self.ctx.execute(add_line_opening(self._doc, self._first, self._second,
                                              self._center, self._width, kind=self.kind,
                                              hinge=self._hinge, side=self._side))
        except ValueError as exc:
            _report(self.ctx, exc)
            self._stage = "center"
            self.prompt("Specify opening center, or [Middle] for the available span:")
            return
        self.ctx.echo(tr("Opening created; the wall faces are cut at the jambs."))
        self.ctx.finish()

    def _placement_segments(self, cursor):
        if self._stage not in ("center", "hinge", "side"):
            return []
        info = self._info
        a, u, n = info["start"], info["u"], info["n"]
        point = cursor if self._stage == "center" else self._center
        if point is None:
            return []
        distance = (point[0] - a[0]) * u[0] + (point[1] - a[1]) * u[1]
        ends = [(a[0] + u[0] * (distance + sign * self._width / 2),
                 a[1] + u[1] * (distance + sign * self._width / 2)) for sign in (-1, 1)]
        thickness = info["thickness"]
        segments = [(p, (p[0] + n[0] * thickness, p[1] + n[1] * thickness)) for p in ends]
        if self.kind == "window":
            for offset in (.175 * thickness, .5 * thickness, .825 * thickness):
                segments.append(tuple((p[0] + n[0] * offset, p[1] + n[1] * offset) for p in ends))
            return segments if line_span_fits(info, point, self._width) else self._invalid_placement(segments)
        side = self._side
        if self._stage == "side":
            transverse = (cursor[0] - a[0]) * n[0] + (cursor[1] - a[1]) * n[1] - thickness / 2
            if abs(transverse) > 1e-10:
                side = 1 if transverse > 0 else -1
        base = ends[0 if self._hinge == "left" else 1]
        hinge = (base[0] + n[0] * thickness * (side + 1) / 2,
                 base[1] + n[1] * thickness * (side + 1) / 2)
        leaf = (hinge[0] + side * n[0] * self._width,
                hinge[1] + side * n[1] * self._width)
        segments.append((hinge, leaf))
        direction = 1 if self._hinge == "left" else -1
        arc = []
        for step in range(25):
            angle = step / 24 * math.pi / 2
            arc.append((hinge[0] + self._width * (direction * u[0] * math.cos(angle) + side * n[0] * math.sin(angle)),
                        hinge[1] + self._width * (direction * u[1] * math.cos(angle) + side * n[1] * math.sin(angle))))
        segments.extend(zip(arc, arc[1:]))
        return segments if line_span_fits(info, point, self._width) else self._invalid_placement(segments)


class LineDoorTool(_LineOpeningTool):
    kind = "door"


class LineWindowTool(_LineOpeningTool):
    kind = "window"


class LineOpeningEditTool(Tool):
    kind = None
    delete = False
    entity_picker = True

    def start(self):
        self.name = "ARCHOPENDELETE" if self.delete else "ARCHOPENEDIT"
        self._stage = "pick"
        self.entity_picker = True
        try:
            from .actions import _check_modelspace
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt("Select the door or window symbol:")

    def ortho_applies(self):
        return False

    def on_point(self, point):
        from .linework import is_line_opening, line_opening_info
        try:
            if self._stage == "pick":
                pick = getattr(self.ctx.services, "pick_entity", None)
                entity = pick(point) if pick else None
                if entity is None or not is_line_opening(entity):
                    raise ValueError("Select a door or window symbol created on line walls.")
                info = line_opening_info(self._doc, entity)
                if self.kind is not None and info["kind"] != self.kind:
                    raise ValueError("The selected symbol is not the requested opening type.")
                self._entity, self._info = entity, info
                self.entity_picker = False
                if self.delete:
                    self._apply()
                else:
                    self._stage = "choice"
                    if info["kind"] == "door":
                        self.prompt("Opening property [Position/Width/Hinge/Flip] <Width>:")
                    else:
                        self.prompt("Opening property [Position/Width] <Width>:")
            elif self._stage == "position":
                self._apply(point=point2(point))
        except ValueError as exc:
            _report(self.ctx, exc)

    def _ask_width(self):
        self._stage = "width"
        self.prompt("New opening width <{value:g}>:", value=self._info["width"])

    def on_option(self, text):
        try:
            option = self.option(text)
            if self._stage == "choice":
                if option == "P":
                    self._stage = "position"
                    self.last_point = self._info["center"]
                    self.prompt("Specify the new opening center on the same wall span:")
                elif option == "W":
                    self._ask_width()
                elif option == "H" and self._info["kind"] == "door":
                    self._stage = "hinge"
                    self.prompt("Door hinge [Left/Right] <{hinge}>:", hinge=tr("Left") if self._info["hinge"] == "left" else tr("Right"))
                elif option == "F" and self._info["kind"] == "door":
                    self._apply(side=-self._info["side"])
                else:
                    self.ctx.echo(tr("Choose one of the opening properties shown in the prompt."))
                return True
            if self._stage == "width":
                self._apply(width=_positive(text))
                return True
            if self._stage == "hinge":
                if option in ("L", "R"):
                    self._apply(hinge="left" if option == "L" else "right")
                else:
                    self.ctx.echo(tr("Choose Left or Right."))
                return True
        except ValueError as exc:
            _report(self.ctx, exc)
            return True
        return False

    def on_enter(self):
        if self._stage == "choice":
            self._ask_width()
        elif self._stage == "width":
            self._apply(width=self._info["width"])
        elif self._stage == "hinge":
            self._apply(hinge=self._info["hinge"])
        else:
            self.ctx.finish()

    def _apply(self, **changes):
        from .linework import edit_line_opening, remove_line_opening
        try:
            command = (remove_line_opening(self._doc, self._entity) if self.delete else
                       edit_line_opening(self._doc, self._entity, **changes))
            self.ctx.execute(command)
        except ValueError as exc:
            _report(self.ctx, exc)
            if self.delete:
                self.entity_picker = True
            return
        self.ctx.echo(tr("Opening removed and adjacent faces joined." if self.delete else
                         "Opening updated using the current wall lines."))
        self.ctx.finish()


class LineOpeningDeleteTool(LineOpeningEditTool):
    delete = True


class DoorEditTool(LineOpeningEditTool):
    kind = "door"


class DoorDeleteTool(LineOpeningDeleteTool):
    kind = "door"


class WindowEditTool(LineOpeningEditTool):
    kind = "window"


class WindowDeleteTool(LineOpeningDeleteTool):
    kind = "window"
