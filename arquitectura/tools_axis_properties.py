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


def parse_layers(rows, total):
    """Validate dialog rows (name, thickness, material, color) as WallLayers.

    Empty rows are ignored.  Layers must add up to the wall thickness; the
    error is in plain words so the dialog can show it and stay open.
    """
    from .axis_walls import WallLayer
    layers = []
    for name, thickness, material, color in rows:
        if not str(name).strip() and not str(material).strip():
            continue
        try:
            layers.append(WallLayer(str(name), float(str(thickness).replace(',', '.')),
                                    str(material), int(color)))
        except (TypeError, ValueError):
            raise ValueError(_t(
                'Revisa las capas del muro: nombre, espesor positivo y '
                'color ACI (256 = por capa).')) from None
    if layers:
        summed = sum(item.thickness for item in layers)
        if abs(summed - total) > max(1e-9, abs(total) * 1e-6):
            raise ValueError(_t(
                'Las capas suman {a0:g} y el ancho total es {a1:g}: no '
                'cuadran. Ajusta una capa o pulsa «Ancho total = suma de '
                'capas».', a0=summed, a1=total))
    return tuple(layers)


def edit_dialog(document, wall, host=None):
    from PySide6.QtWidgets import (QApplication, QWidget, QDialog, QFormLayout,
        QDoubleSpinBox, QComboBox, QDialogButtonBox, QTableWidget,
        QTableWidgetItem, QPushButton, QHBoxLayout, QLabel, QMessageBox,
        QRadioButton, QButtonGroup)
    parent = QApplication.activeWindow()
    dlg = QDialog(parent if isinstance(parent, QWidget) else None)
    dlg.setWindowTitle(_t('Propiedades de murete') if wall.height_m is not None else _t('Propiedades de muro inteligente'))
    form = QFormLayout(dlg)
    thickness = QDoubleSpinBox(dlg)
    thickness.setDecimals(5)
    thickness.setRange(0.00001, 1000000.0)
    thickness.setValue(wall.thickness)
    form.addRow(_t('Espesor (unidades del dibujo)'), thickness)
    # Which face stays fixed when the width grows or shrinks; the guide
    # on the wall shows I/D and the fixed face while the dialog is open.
    align_row = QHBoxLayout()
    align_buttons = {}
    align_group = QButtonGroup(dlg)
    for value, label in (('left', 'Izquierda'), ('center', 'Centro'),
                         ('right', 'Derecha')):
        button = QRadioButton(_t(label), dlg)
        button.setChecked(value == 'center')
        align_group.addButton(button)
        align_buttons[value] = button
        align_row.addWidget(button)
    form.addRow(_t('Cara fija al cambiar el ancho'), align_row)
    from .wall_guide import show_wall_guide
    guide = show_wall_guide(host, wall, 'center') if host is not None else None
    if guide is not None:
        for value, button in align_buttons.items():
            button.toggled.connect(
                lambda checked, v=value: guide.update_align(v) if checked else None)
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
    # Inner leaves (hojas), from one face to the other, for later automatic
    # construction details.  Empty table = wall without defined layers.
    form.addRow(QLabel(_t(
        'Capas internas (hojas), de una cara a la otra; deben sumar el '
        'ancho total. Sin capas, el muro queda como hasta ahora.')))
    table = QTableWidget(0, 4, dlg)
    table.setHorizontalHeaderLabels(
        [_t('Nombre'), _t('Espesor'), _t('Material'), _t('Color ACI')])

    def add_row(item=None):
        row = table.rowCount()
        table.insertRow(row)
        values = ((item.name, f'{item.thickness:g}', item.material,
                   str(item.color)) if item is not None else
                  (_t('Hoja {a0}', a0=row + 1), '', '', '256'))
        for column, value in enumerate(values):
            table.setItem(row, column, QTableWidgetItem(value))

    for item in wall.layers:
        add_row(item)
    form.addRow(table)
    layer_buttons = QHBoxLayout()
    add_button = QPushButton(_t('Añadir capa'), dlg)
    add_button.clicked.connect(lambda: add_row())
    remove_button = QPushButton(_t('Quitar capa'), dlg)

    def remove_row():
        row = table.currentRow()
        if row >= 0:
            table.removeRow(row)

    remove_button.clicked.connect(remove_row)
    sum_button = QPushButton(_t('Ancho total = suma de capas'), dlg)

    def use_sum():
        total = 0.0
        for row in range(table.rowCount()):
            cell = table.item(row, 1)
            try:
                total += float(cell.text().replace(',', '.')) if cell else 0.0
            except ValueError:
                pass
        if total > 0:
            thickness.setValue(total)

    sum_button.clicked.connect(use_sum)
    for button in (add_button, remove_button, sum_button):
        layer_buttons.addWidget(button)
    form.addRow(layer_buttons)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=dlg)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    form.addRow(buttons)
    try:
        while True:
            if dlg.exec() != QDialog.Accepted:
                return None
            rows = []
            for row in range(table.rowCount()):
                cells = [table.item(row, column) for column in range(4)]
                rows.append(tuple(cell.text() if cell else '' for cell in cells))
            try:
                layers = parse_layers(rows, thickness.value())
            except ValueError as exc:
                QMessageBox.warning(dlg, _t('Capas del muro'), str(exc))
                continue
            break
    finally:
        if guide is not None:
            guide.dispose()
    align = next(value for value, button in align_buttons.items()
                 if button.isChecked())
    return dict(thickness=thickness.value(), layer=layer.currentText(),
                color=color.currentData(), linetype=linetype.currentText(),
                lineweight=weight.currentData(), height_m=height.value() if height is not None else None,
                next_slab=None, layers=layers, align=align)


def edit_wall_properties(ctx, wall):
    """Ctrl+double click on a smart wall: its properties in one undoable step.

    ``ctx`` is the PluginContext of the double-click hook (host/document/
    execute/echo, no services); the dialog and command are the same ones the
    ARCHWALLPROPERTIES tool uses, so joins and hosted carpentry regenerate
    through ``write_scene`` and one undo restores the wall.
    """
    document = ctx.document
    values = edit_dialog(document, wall, host=getattr(ctx, 'host', None))
    if values is None or ctx.document is not document:
        return True
    ctx.execute(AxisWallPropertiesChange(document, (wall.wall_id,), **values))
    ctx.echo(_t('Propiedades del muro actualizadas; encuentros regenerados.'))
    return True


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
            values = edit_dialog(self.document, wall,
                                 host=getattr(self.ctx.services, 'window', None))
            if values is not None:
                self.ctx.execute(AxisWallPropertiesChange(self.document, (wall_id,), **values))
                self.ctx.echo(_t('Propiedades del muro actualizadas; encuentros regenerados.'))
        except (ValueError, KeyError, AttributeError) as exc:
            _report(self.ctx, exc)
        finally:
            self.ctx.finish()

    def on_enter(self):
        self.ctx.finish()
