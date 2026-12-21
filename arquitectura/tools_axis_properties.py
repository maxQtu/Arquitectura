# SPDX-License-Identifier: GPL-3.0-or-later
"""Single-wall architectural properties editor for axis-first walls."""
from __future__ import annotations
from .textos import _t

from tools.base import Tool
from .tools import _document, _report
from .axis_scene_dxf import read_scene, selected_axis_ids
from .axis_commands import AxisWallPropertiesChange, AxisWallPropertyFieldChange, pick_axis_wall
from .geometry import point2

LINEWEIGHTS = (-1, -2, -3, 0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211)


def edit_murete_height(ctx, wall):
    from PySide6.QtWidgets import QInputDialog
    from .special_walls import is_shunt

    document = ctx.document
    height, accepted = QInputDialog.getDouble(
        ctx.host, _t('Altura del Shunt') if is_shunt(wall) else _t('Altura del murete'),
        _t('Altura (m)'), wall.height_m, .10, 50., 3,
    )
    if not accepted or ctx.document is not document or height == wall.height_m:
        return
    try:
        command = AxisWallPropertyFieldChange(document, (wall.wall_id,), 'height_m', height)
        ctx.execute(command)
    except (ValueError, KeyError) as exc:
        ctx.echo(_t(str(exc)))


def edit_dialog(document, wall):
    from PySide6.QtWidgets import (QApplication, QWidget, QDialog, QFormLayout,
        QDoubleSpinBox, QComboBox, QDialogButtonBox)
    parent = QApplication.activeWindow()
    dlg = QDialog(parent if isinstance(parent, QWidget) else None)
    dlg.setWindowTitle(_t('Propiedades de murete') if wall.height_m is not None else _t('Propiedades de muro inteligente'))
    form = QFormLayout(dlg)
    thickness = QDoubleSpinBox(dlg)
    thickness.setDecimals(5)
    thickness.setRange(0.00001, 1000000.0)
    thickness.setValue(wall.thickness)
    form.addRow(_t('Espesor (unidades del dibujo)'), thickness)
    height = None
    if wall.height_m is not None:
        height = QDoubleSpinBox(dlg)
        height.setRange(.10, 50.)
        height.setDecimals(3)
        height.setValue(wall.height_m)
        form.addRow(_t('Altura (m)'), height)
    layer = QComboBox(dlg)
    layer.setEditable(False)
    names = sorted((entry.dxf.name for entry in document.doc.layers), key=str.casefold)
    if wall.layer not in names: names.append(wall.layer)
    layer.addItems(names)
    layer.setCurrentText(wall.layer)
    form.addRow(_t('Capa'), layer)
    color = QComboBox(dlg)
    color.addItem(_t('Por capa (ByLayer)'), 256)
    color.addItem(_t('Por bloque (ByBlock)'), 0)
    for c in range(1,256): color.addItem(_t('ACI {a0}', a0=c), c)
    color.setCurrentIndex(color.findData(wall.color))
    form.addRow(_t('Color DXF'), color)
    linetype = QComboBox(dlg)
    linetype.addItems(['BYLAYER', 'BYBLOCK'])
    linetype.addItems(sorted((x.dxf.name for x in document.doc.linetypes
                             if x.dxf.name.upper() not in ('BYLAYER','BYBLOCK')), key=str.casefold))
    if wall.linetype not in [linetype.itemText(i) for i in range(linetype.count())]:
        linetype.addItem(wall.linetype)
    linetype.setCurrentText(wall.linetype)
    form.addRow(_t('Tipo de linea'), linetype)
    weight = QComboBox(dlg)
    for value in LINEWEIGHTS:
        description = {-1:'Por capa (ByLayer)', -2:'Por bloque (ByBlock)', -3:'Predeterminado'}.get(value, f'{value/100:.2f} mm')
        weight.addItem(description, value)
    weight.setCurrentIndex(weight.findData(wall.lineweight))
    form.addRow(_t('Grosor de linea'), weight)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=dlg)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    form.addRow(buttons)
    if dlg.exec() != QDialog.Accepted:
        return None
    return dict(thickness=thickness.value(), layer=layer.currentText(),
                color=color.currentData(), linetype=linetype.currentText(),
                lineweight=weight.currentData(), height_m=height.value() if height is not None else None,
                next_slab=None)


class AxisWallPropertiesTool(Tool):
    def start(self):
        self.name = 'ARCHWALLPROPERTIES'
        try:
            self.document = _document(self.ctx)
            from .actions import _check_modelspace
            _check_modelspace(self.document)
            selection = getattr(self.ctx.services, 'selected_entities', None)
            selected = list(selection()) if callable(selection) else []
            ids = selected_axis_ids(read_scene(self.document.doc), selected)
            if ids:
                self._open(ids[0])
                return
        except (ValueError, KeyError, AttributeError) as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt('Selecciona una cara del muro inteligente para editar sus propiedades:')

    def on_point(self, point):
        try:
            key = pick_axis_wall(read_scene(self.document.doc), point2(point))
            if key is None:
                raise ValueError('No hay un muro inteligente en ese punto')
            self._open(key)
        except (ValueError, KeyError, AttributeError) as exc:
            _report(self.ctx, exc)

    def _open(self, wall_id):
        try:
            scene = read_scene(self.document.doc)
            wall = scene.get(wall_id)
            values = edit_dialog(self.document, wall)
            if values is not None:
                self.ctx.execute(AxisWallPropertiesChange(self.document, (wall_id,), **values))
                self.ctx.echo(_t('Propiedades del muro actualizadas; encuentros regenerados.'))
        except (ValueError, KeyError, AttributeError) as exc:
            _report(self.ctx, exc)
        finally:
            self.ctx.finish()

    def on_enter(self):
        self.ctx.finish()
