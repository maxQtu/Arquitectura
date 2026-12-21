# SPDX-License-Identifier: GPL-3.0-or-later
"""Placement tools for native architectural pillars in a 2D drawing."""
from __future__ import annotations

import math

from core.i18n import tr
from tools.base import Tool

from .actions import _check_modelspace
from .geometry import point2
from .pillars import (
    ResizePillarCommand, _check_layer, _circle_geometry, _dimension,
    add_circular_pillar, add_rectangular_pillar, measure_pillar, rectangular_points,
)
from .tools import _default_scale, _document, _positive, _report


def _control_pressed():
    """Return whether Ctrl is held during a placement click.

    Qt is imported lazily so the geometry/tool module remains importable in
    non-GUI validation environments.
    """
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier)
    except (ImportError, RuntimeError):
        return False


def _shift_pressed():
    """Return whether Shift is held during a placement click."""
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
    except (ImportError, RuntimeError):
        return False


class _PillarTool(Tool):
    def _start_document(self):
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
            _check_layer(self._doc)
            from .structure_catalog import take_dimensions
            self._catalog_dimensions = take_dimensions(self.ctx,self.name,self._doc)
            scale = 1.0 if self._catalog_dimensions else _default_scale(self.ctx, self._doc)
            if scale is None:
                self._finish()
                return None
            host = getattr(self.ctx.services, "window", None)
            if host is not None:
                from .roomwatch import ensure_room_watch
                ensure_room_watch(host, refresh=False)
            return _dimension(0.30 / scale)
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return None

    def _finish(self):
        self._stage = "done"
        self.ctx.finish()

    def on_cancel(self):
        self._finish()

    def ortho_applies(self):
        return False

    def on_point(self, point):
        if self._stage != "point":
            return
        try:
            command = self._command(point)
            self.ctx.execute(command)
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr("Pillar created."))
        # Keep the placement tool active so several pillars with the same
        # dimensions can be inserted without restarting the command. Each
        # click still executes its own command, therefore each pillar remains
        # an independent Undo step.
        prompt_point = getattr(self, "_prompt_point", None)
        if callable(prompt_point):
            prompt_point()
        elif getattr(self, "_anchor", "center") == "center":
            self.prompt("Specify next pillar center:")
        else:
            self.prompt("Specify next pillar corner:")


def _pillar_reference_line(entity, point):
    """Return a picked straight reference as (anchor, unit direction).

    A wall face in the axis motor is a real LINE, so it can be picked in the
    same way as a native line or an edge of a straight polyline. This is a
    placement-only reference: it is not added to the DXF or stored as a link.
    """
    if entity is None or entity.dxftype() not in (
            "LINE", "XLINE", "RAY", "LWPOLYLINE", "POLYLINE"):
        raise ValueError("Select a straight line, wall face or polyline segment.")
    from .tools_helplines import _entity_geometry

    try:
        return _entity_geometry(entity, point)
    except ValueError as exc:
        raise ValueError("Select a straight line, wall face or polyline segment.") from exc


class RectangularPillarTool(_PillarTool):
    """Place a rectangular pillar freely or against a selected straight edge."""

    def start(self):
        self.name = "ARCHPILLARRECT"
        self._stage = "width"
        self._angle = 0.0
        self._anchor = "corner"
        self._mirror = False
        self._reference = None  # (point on line, unit direction); temporary
        self.entity_picker = False
        default = self._start_document()
        if default is None:
            return
        # Tab/Shift+Tab during placement, like library blocks. The guard
        # only routes the key while this tool is asking for the point, so
        # Tab keeps its normal focus behaviour in the width/depth prompts.
        from .tools_lines import _install_wall_axis_tab
        _install_wall_axis_tab(getattr(self.ctx.services, "window", None))
        if self._catalog_dimensions:
            self._width,self._depth=map(_dimension,self._catalog_dimensions)
            host=getattr(self.ctx.services,'window',None)
            repeat=getattr(host,'_arquitectura_pillar_repeat',None)
            if repeat:
                host._arquitectura_pillar_repeat=None
                self._angle=float(repeat.get('angle',0.0))%360.0
                self._anchor=repeat.get('anchor','center')
            self._stage='point'; self._prompt_point(); return
        self._width = self._depth = default
        self.prompt("Pillar width in drawing units <{value:g}>:", value=self._width)

    def _next(self):
        if self._stage == "width":
            self._stage = "depth"
            self.prompt("Pillar depth in drawing units <{value:g}>:", value=self._depth)
        elif self._stage == "depth":
            # Keep the current direct insertion workflow, with an optional
            # Align step to orient/seat one face on a drawing reference.
            self._stage = "point"
            self._prompt_point()

    def _prompt_point(self):
        if self._anchor == "center":
            self.prompt("Specify pillar center [Align/Free] (Tab rotates 45 degrees; Shift+Tab mirrors; Ctrl+click rotates 90 degrees):")
        else:
            self.prompt("Specify pillar corner [Align/Free] (Tab rotates 45 degrees; Shift+Tab mirrors; Ctrl+click rotates 90 degrees):")

    def _rotate_pillar(self, step):
        self._angle = (self._angle + step) % 360.0
        self.ctx.echo(tr("Pillar rotation: {angle:g} degrees.", angle=self._angle))
        self._prompt_point()
        return True

    def cycle_pillar_option(self):
        """Tab while placing: rotate 45 degrees, like library blocks."""
        if self._stage != "point":
            return False
        return self._rotate_pillar(45.0)

    def cycle_pillar_mirror(self):
        """Shift+Tab while placing: toggle mirror, like library blocks."""
        if self._stage != "point":
            return False
        self._mirror = not self._mirror
        self.ctx.echo(tr("Pillar mirror enabled.") if self._mirror
                      else tr("Pillar mirror disabled."))
        self._prompt_point()
        return True

    def _prompt_reference(self):
        self._stage = "reference"
        # Raw entity picking disables osnap for a reliable line/wall pick.
        self.entity_picker = True
        self.prompt("Select a straight line, wall face or polyline edge [Free]:")

    def _placement_point(self, point):
        """Seat the insertion corner on the reference without changing it."""
        point = point2(point)
        if self._reference is None:
            return point
        from .tools_helplines import _project_to_line

        anchor, direction = self._reference
        projected, _direction = _project_to_line(point, anchor, direction)
        return projected

    def on_point(self, point):
        if self._stage == "reference":
            try:
                picker = getattr(self.ctx.services, "pick_entity", None)
                entity = picker(point) if callable(picker) else None
                self._reference = _pillar_reference_line(entity, point)
                _anchor, direction = self._reference
                self._angle = math.degrees(math.atan2(direction[1], direction[0])) % 360.0
            except (ValueError, TypeError, AttributeError) as exc:
                _report(self.ctx, ValueError(str(exc)))
                return
            self.entity_picker = False
            self._stage = "point"
            self.ctx.echo(tr("Pillar aligned with selected reference."))
            self._prompt_point()
            return
        if self._stage == "point" and _shift_pressed():
            self.cycle_pillar_mirror()
            return
        if self._stage == "point" and _control_pressed():
            self._rotate_pillar(90.0)
            return
        if self._stage == "point":
            try:
                point = self._placement_point(point)
            except ValueError as exc:
                _report(self.ctx, exc)
                return
        super().on_point(point)

    def on_option(self, text):
        if self._stage in ("width", "depth"):
            try:
                setattr(self, "_" + self._stage, _positive(text))
            except ValueError as exc:
                _report(self.ctx, exc)
                return True
            self._next()
            return True
        option = self.option(text)
        if self._stage == "point" and option == "A":
            self._prompt_reference()
            return True
        if self._stage in ("point", "reference") and option == "F":
            self._reference = None
            self._angle = 0.0
            self.entity_picker = False
            self._stage = "point"
            self._prompt_point()
            return True
        return False

    def on_enter(self):
        if self._stage in ("width", "depth"):
            self._next()
        elif self._stage == "reference":
            # Empty Enter abandons reference picking, not the whole tool.
            self._stage = "point"
            self.entity_picker = False
            self._prompt_point()
        elif self._stage != "done":
            self._finish()

    def _command(self, point):
        return add_rectangular_pillar(self._doc, point, self._width, self._depth,
                                      angle=self._angle, anchor=self._anchor,
                                      mirror=self._mirror)

    def preview_segments(self, cursor):
        if self._stage != "point":
            return []
        try:
            point = self._placement_point(cursor)
            points = rectangular_points(point, self._width, self._depth,
                                        self._angle, self._anchor, self._mirror)
        except ValueError:
            return []
        # Match the committed cross: both axes finish on the outline.
        center = (sum(p[0] for p in points)/4, sum(p[1] for p in points)/4)
        axes = []
        for a, b in ((points[0], points[1]), (points[1], points[2])):
            dx, dy = b[0]-a[0], b[1]-a[1]
            factor = .5
            axes.append(((center[0]-factor*dx, center[1]-factor*dy),
                         (center[0]+factor*dx, center[1]+factor*dy)))
        return list(zip(points, points[1:] + points[:1])) + axes


class CircularPillarTool(_PillarTool):
    """Diameter, then center point; the committed geometry is a true circle."""

    def start(self):
        self.name = "ARCHPILLARCIRCLE"
        self._stage = "diameter"
        default = self._start_document()
        if default is None:
            return
        if self._catalog_dimensions:
            self._diameter=_dimension(self._catalog_dimensions[0]); self._ask_point(); return
        self._diameter = default
        self.prompt("Pillar diameter in drawing units <{value:g}>:", value=self._diameter)

    def _ask_point(self):
        self._stage = "point"
        self.prompt("Specify pillar center:")

    def on_option(self, text):
        if self._stage != "diameter":
            return False
        try:
            self._diameter = _positive(text)
        except ValueError as exc:
            _report(self.ctx, exc)
            return True
        self._ask_point()
        return True

    def on_enter(self):
        if self._stage == "diameter":
            self._ask_point()
        elif self._stage != "done":
            self._finish()

    def _command(self, point):
        return add_circular_pillar(self._doc, point, self._diameter)

    def preview_segments(self, cursor):
        if self._stage != "point":
            return []
        try:
            (cx, cy), radius = _circle_geometry(point2(cursor), self._diameter)
        except ValueError:
            return []
        # Only the lightweight cursor preview is tessellated. The drawing
        # receives a native CIRCLE and retains exact circular snaps.
        points = [(cx + radius * math.cos(i * math.tau / 64),
                   cy + radius * math.sin(i * math.tau / 64)) for i in range(64)]
        arm = radius
        axes = [((cx-arm, cy), (cx+arm, cy)), ((cx, cy-arm), (cx, cy+arm))]
        return list(zip(points, points[1:] + points[:1])) + axes


def _host(ctx):
    """Main window from either context: PluginContext (double click, .host)
    or the native ToolContext (.services.window)."""
    return getattr(ctx, "host", None) or getattr(getattr(ctx, "services", None), "window", None)


def repeat_pillar(ctx, document, entity):
    """Double click: copy this pillar, ready to insert with its dimensions."""
    measured = measure_pillar(entity)
    if measured is None:
        return False
    host = _host(ctx)
    if measured["shape"] == "circular":
        command, dimensions = "ARCHPILLARCIRCLE", (measured["diameter"],)
    else:
        command = "ARCHPILLARRECT"
        dimensions = (measured["width"], measured["depth"])
        if host is not None:
            host._arquitectura_pillar_repeat = {"angle": measured["angle"], "anchor": "center"}
    if host is not None:
        host._arquitectura_structure_dimensions = (command, document, dimensions)
    ctx.start_tool(command)
    ctx.echo(tr("Copiando el pilar: elige dónde insertarlo. Ctrl+doble clic para cambiar sus dimensiones."))
    return True


def edit_pillar_dialog(ctx, document, entity):
    """Ctrl+double click: small dialog with the pillar dimensions in cm."""
    measured = measure_pillar(entity)
    if measured is None:
        return False
    from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QDoubleSpinBox,
                                   QFormLayout, QVBoxLayout)
    from .annotations import unit_factor

    factor = unit_factor(document) * 100.0  # drawing units -> cm
    dialog = QDialog(_host(ctx))
    dialog.setWindowTitle(tr("Dimensiones del pilar"))
    layout = QVBoxLayout(dialog)
    form = QFormLayout()
    layout.addLayout(form)
    fields = []
    labels = ((tr("Diámetro (cm)"), measured["diameter"]),) if measured["shape"] == "circular" else (
        (tr("Ancho (cm)"), measured["width"]), (tr("Fondo (cm)"), measured["depth"]))
    for label, value in labels:
        spin = QDoubleSpinBox(dialog)
        spin.setRange(1.0, 1000.0)
        spin.setDecimals(1)
        spin.setValue(value * factor)
        form.addRow(label, spin)
        fields.append(spin)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog)
    buttons.button(QDialogButtonBox.Ok).setText(tr("Aceptar"))
    buttons.button(QDialogButtonBox.Cancel).setText(tr("Cancelar"))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() != QDialog.Accepted:
        return True
    dimensions = tuple(spin.value() / factor for spin in fields)
    try:
        ctx.execute(ResizePillarCommand(document, entity, dimensions))
    except (ValueError, TypeError, ArithmeticError) as exc:
        _report(ctx, exc)
    return True
