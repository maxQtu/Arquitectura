# SPDX-License-Identifier: GPL-3.0-or-later
"""Configure, place and edit a spiral stair."""
from .textos import _t
import math

from ezdxf.entities import Line
from tools.base import Tool

from .actions import _check_modelspace
from .annotations import unit_factor
from .edit_flights import EditFlight
from .roomdetect import _visible
from .stair_plan import START_CUT_APPID, LOWER_PLAN_APPID
from .spiral_stairs import (
    COMMAND, MAX_STEPS, MIN_RADIUS_M, PLAN_COMMAND, POST_RADIUS_M, SpiralSettings,
    add_spiral, align_landing, landing_minimum_sweep, preview_strokes, spiral_data, spiral_layer, tread_angles,
)
from .stair_railings import railing_kind_combo
from .tools import _document, _report


def configure(host, initial=None, *, plan_only=False):
    from PySide6.QtWidgets import (
        QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QSpinBox,
    )

    old = initial or SpiralSettings()
    dialog = QDialog(host)
    title = 'Modificar escalera de caracol' if initial else 'Escalera de caracol'
    dialog.setWindowTitle(f'{title} 2D' if plan_only else _t(title))
    form = QFormLayout(dialog)

    def number(label, minimum, maximum, value, decimals=2):
        field = QDoubleSpinBox(dialog)
        field.setDecimals(decimals)
        field.setRange(minimum, maximum)
        field.setValue(value)
        form.addRow(_t(label), field)
        return field

    radius = number('Radio exterior (cm)', MIN_RADIUS_M * 100, 10000., old.radius_m * 100)
    post_radius = number('Radio del vástago central (cm)', 1., 100., old.post_radius_m * 100)
    steps = QSpinBox(dialog)
    steps.setRange(2, MAX_STEPS)
    steps.setValue(old.steps)
    form.addRow(_t('Peldaños totales'), steps)
    angle = number('Giro total (°)', 0., 360. * MAX_STEPS, old.angle_deg)
    angle.setSpecialValueText(_t('Automático'))
    angle.setToolTip(_t('Indica 0 para calcular el giro mínimo con una huella de 22 cm.'))
    turn = QComboBox(dialog)
    turn.addItem(_t('Antihorario'), 1)
    turn.addItem(_t('Horario'), -1)
    turn.setCurrentIndex(turn.findData(old.direction))
    form.addRow(_t('Sentido de subida'), turn)
    thickness = number('Espesor de peldaño (cm)', 1., 100., old.thickness_m * 100)
    display = QComboBox(dialog)
    display.addItem(_t('Inicio'), 'start')
    display.addItem('Llegada' if plan_only else 'Llegada (solo planta)', 'arrival')
    display.setCurrentIndex(display.findData(old.variant))
    form.addRow(_t('Representación en planta'), display)
    railing = railing_kind_combo(dialog)
    railing.insertItem(0, 'Sin barandilla', 'none')
    railing.setCurrentIndex(railing.findData(old.railing_kind))
    form.addRow(_t('Barandilla exterior'), railing)
    rail_height = number('Altura de barandilla (m)', .2, 2., old.railing_height_m)
    rail_height.setSingleStep(.05)
    summary = QLabel(dialog)
    summary.setWordWrap(True)
    form.addRow(summary)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog)
    buttons.button(QDialogButtonBox.Ok).setText(_t('Aceptar') if initial else _t('Dibujar'))
    buttons.button(QDialogButtonBox.Cancel).setText(_t('Cancelar'))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)

    def values():
        return SpiralSettings(radius.value() / 100, steps.value(), angle.value(),
                              turn.currentData(), thickness.value() / 100, display.currentData(),
                              railing.currentData(), rail_height.value(), post_radius.value() / 100)

    def refresh(*_):
        settings = values()
        rail_height.setEnabled(settings.railing_kind != 'none')
        try:
            settings.checked()
        except ValueError as exc:
            summary.setText(_t(str(exc)))
            buttons.button(QDialogButtonBox.Ok).setEnabled(False)
            return
        minimum = math.ceil(settings.minimum_angle_deg * 100) / 100
        with_landing = math.ceil(math.degrees(landing_minimum_sweep(settings)) * 100) / 100
        summary.setText(_t('Giro mínimo {a0:.2f}° · Con frente {a1:.2f}° · Ancho libre {a2:.2f} cm', a0=minimum, a1=with_landing, a2=(settings.radius_m - settings.post_radius_m) * 100))
        buttons.button(QDialogButtonBox.Ok).setEnabled(True)

    railing.currentIndexChanged.connect(refresh)
    for field in (radius, post_radius, steps, angle, thickness, rail_height):
        field.valueChanged.connect(refresh)
    refresh()
    return values().checked() if dialog.exec() == QDialog.Accepted else None


def straight_edges(document, entity, depth=0):
    """Actual straight edges, including native polylines and attached DXFs."""
    from core import xrefs

    if depth > 12:
        return
    kind = entity.dxftype()
    if kind == 'LINE':
        a, b = tuple(entity.dxf.start)[:2], tuple(entity.dxf.end)[:2]
        if math.dist(a, b) > 1e-10:
            yield a, b
    elif kind == 'INSERT' and xrefs.is_xref_insert(entity):
        child = xrefs.referenced_for_insert(document, entity)
        if child is None:
            return
        matrix = entity.matrix44()
        for item in child.doc.modelspace():
            if not _visible(child.doc, item):
                continue
            for a, b in straight_edges(child, item, depth + 1):
                yield tuple(matrix.transform((*a, 0.)))[:2], tuple(matrix.transform((*b, 0.)))[:2]
    elif kind in ('LWPOLYLINE', 'POLYLINE', 'INSERT'):
        for item in entity.virtual_entities():
            yield from straight_edges(document, item, depth + 1)


def edge_distance(point, edge):
    a, b = edge
    dx, dy = b[0] - a[0], b[1] - a[1]
    d = dx * dx + dy * dy
    if d <= 1e-20:
        return math.inf
    t = min(1., max(0., ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / d))
    return math.dist(point, (a[0] + t * dx, a[1] + t * dy))


class SpiralStairTool(Tool):
    command = COMMAND
    plan_only = False

    def start(self):
        self.origin = None
        self.settings = None
        self.entity_picker = False
        self.front_mode = True
        self._edge_cache = {}
        try:
            self.document = _document(self.ctx)
            _check_modelspace(self.document)
            self.factor = unit_factor(self.document)
            self.settings = configure(getattr(self.ctx.services, 'window', None), plan_only=self.plan_only)
        except ValueError as exc:
            _report(self.ctx, exc)
        if self.settings is None:
            self.ctx.finish()
        else:
            self.prompt('Marca el centro del poste de la escalera de caracol:')

    def bearing(self, point):
        dx, dy = point[0] - self.origin[0], point[1] - self.origin[1]
        if math.hypot(dx, dy) * self.factor < 1e-8:
            raise ValueError('Marca la dirección del arranque fuera del centro.')
        return math.atan2(dy, dx)

    def _arrival_prompt(self):
        self.entity_picker = self.front_mode
        if self.front_mode:
            self.prompt('Selecciona el frente recto del forjado superior [Dirección]:')
        else:
            self.prompt('Marca la dirección del arranque del primer peldaño [Frente]:')

    def on_option(self, text):
        if self.origin is None:
            return False
        choice = text.strip().lstrip('_').casefold()
        if choice in ('d', 'dirección', 'direccion'):
            self.front_mode = False
        elif choice in ('f', 'frente'):
            self.front_mode = True
        else:
            return False
        self._arrival_prompt()
        refresh = getattr(self.ctx.services, '_preview_now', None)
        if callable(refresh):
            refresh()
        return True

    def _front(self, point):
        services = self.ctx.services
        index = getattr(services, 'index', None)
        shown = getattr(services, '_shown', None)
        tolerance = getattr(services, 'pick_tolerance', lambda: .025 / self.factor)()
        if index is not None and callable(shown):
            model_point = services.to_space(*point)
            handles = shown(index.pick_all(model_point, tolerance))
            candidates = (index.entity(handle) for handle in handles)
        else:
            picker = getattr(services, 'pick_entity', None)
            candidates = (picker(point),) if callable(picker) else ()
            model_point = point
        for entity in candidates:
            if entity is None:
                continue
            if entity not in self._edge_cache:
                self._edge_cache[entity] = tuple(straight_edges(self.document, entity))
            edge = min(self._edge_cache[entity], key=lambda e: edge_distance(model_point, e),
                       default=None)
            if edge is not None and edge_distance(model_point, edge) <= tolerance:
                return edge
        raise ValueError('Selecciona una línea o un tramo recto del frente.')

    def _placement(self, point):
        if self.front_mode:
            return align_landing(self.origin, self._front(point), self.settings, self.factor)
        return self.bearing(point), None

    def on_point(self, point):
        try:
            if _document(self.ctx) is not self.document:
                raise ValueError('El dibujo activo ha cambiado.')
            if self.origin is None:
                self.origin = self.last_point = tuple(point[:2])
                self._arrival_prompt()
            else:
                bearing, landing = self._placement(point)
                command = add_spiral(self.document, self.origin, bearing,
                                     self.settings, plan_only=self.plan_only, landing=landing)
                self.ctx.execute(command)
                self.ctx.finish()
        except (ValueError, ArithmeticError) as exc:
            _report(self.ctx, exc)

    def preview_entities(self, cursor):
        if self.origin is None:
            return []
        try:
            bearing, landing = self._placement(cursor)
            strokes = preview_strokes(self.settings, bearing, self.factor, landing)
        except (ValueError, ArithmeticError):
            return []
        layer = spiral_layer(self.settings, self.plan_only)
        return [Line.new(dxfattribs={
            'start': (a[0] + self.origin[0], a[1] + self.origin[1]),
            'end': (b[0] + self.origin[0], b[1] + self.origin[1]), 'color': color, 'layer': layer,
        }) for a, b, color, _ in strokes]



class SpiralPlanTool(SpiralStairTool):
    command = PLAN_COMMAND
    plan_only = True


class EditSpiral(EditFlight):
    def __init__(self, document, entity, spiral, settings):
        _check_modelspace(document)
        self.name = 'Modificar escalera de caracol 2D' if spiral.plan_only else 'Modificar escalera de caracol'
        bearing = spiral.bearing
        if spiral.landing:
            end = bearing + spiral.settings.direction * spiral.angles[-1]
            bearing = end - settings.direction * tread_angles(settings, spiral.landing)[-1]
        self.plan = add_spiral(document, (0., 0.), bearing, settings, factor=spiral.factor,
                               plan_only=spiral.plan_only, landing=spiral.landing)
        self._prepare_replacement(document, entity, self.plan.appid,
                                  spiral_layer(spiral.settings, spiral.plan_only))


def edit_spiral_dialog(ctx, document, entity):
    original = entity.dxf.name
    spiral = spiral_data(document.doc, entity)
    record = document.doc.blocks[original].block_record
    refresh_cut = (spiral.settings.variant == 'start' and not record.has_xdata(START_CUT_APPID)
                   or spiral.settings.variant == 'arrival' and not record.has_xdata(LOWER_PLAN_APPID))
    settings = configure(ctx.host, spiral.settings, plan_only=spiral.plan_only)
    if settings is not None and (settings != spiral.settings or refresh_cut):
        if ctx.document is not document or entity.dxf.name != original:
            raise ValueError('El dibujo o el bloque ha cambiado.')
        ctx.execute(EditSpiral(document, entity, spiral, settings))
