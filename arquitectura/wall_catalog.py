# SPDX-License-Identifier: GPL-3.0-or-later
"""Persistent user library of simple two-face wall types (dimensions in cm)."""
from __future__ import annotations
from .textos import _t

import json
import math
from pathlib import Path

DEFAULTS = tuple({'name': f'Muro {cm} cm', 'thickness_cm': float(cm)}
                 for cm in (7, 10, 15, 20, 25, 30, 40))
PARTITIONS = tuple({'name':f'Murete {cm} cm','thickness_cm':float(cm),'height_m':2.70}
                   for cm in (7,10,15))
SHUNTS = ({'name':'Shunt','thickness_cm':20.,'height_m':2.50},)


def catalog_path():
    from .lugares import config_file
    return config_file('arquitectura_muros.json')


def validate_type(name, thickness_cm, height_m=None):
    name = str(name).strip()
    if not name or len(name) > 100:
        raise ValueError('El nombre debe tener entre 1 y 100 caracteres.')
    value = float(thickness_cm)
    if not math.isfinite(value) or not 0 < value <= 1000:
        raise ValueError('El espesor debe estar entre 0 y 1000 cm.')
    result={'name':name,'thickness_cm':value}
    if height_m is not None:
        from .axis_walls import validate_partition_height
        result['height_m']=validate_partition_height(float(height_m))
    return result


def _validate_items(items, partition):
    if not isinstance(items,list):
        raise ValueError('Formato de catálogo de muros no válido.')
    result=[validate_type(item['name'],item['thickness_cm'],
                          float(item['height_m']) if partition else None) for item in items]
    if len({w['name'].casefold() for w in result})!=len(result):
        raise ValueError('El catálogo contiene nombres duplicados.')
    return result


def load_catalog(path=None, *, partition=False, shunt=False):
    path=Path(path) if path is not None else catalog_path()
    defaults=SHUNTS if shunt else PARTITIONS if partition else DEFAULTS
    if not path.exists():
        return [dict(item) for item in defaults]
    data=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data,dict) or 'walls' not in data:
        raise ValueError('Formato de catálogo de muros no válido.')
    key='shunts' if shunt else 'partitions' if partition else 'walls'
    return _validate_items(data.get(key,list(defaults)),partition or shunt)


def save_catalog(items, path=None, *, partition=False, shunt=False):
    path=Path(path) if path is not None else catalog_path()
    result=_validate_items(list(items),partition or shunt)
    key='shunts' if shunt else 'partitions' if partition else 'walls'
    payload={'version':3}
    for name in ('walls','partitions','shunts'):
        payload[name]=result if name==key else load_catalog(path,partition=name=='partitions',shunt=name=='shunts')
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    temporary.replace(path)


def show_catalog(ctx, *args):
    """Open editor; choose a type to start continuous native wall creation."""
    from PySide6.QtCore import Qt, QSize
    from PySide6.QtGui import QIcon, QPainter, QColor, QPen, QPixmap
    from PySide6.QtWidgets import (QApplication, QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                                   QListWidget, QListWidgetItem, QPushButton, QDialogButtonBox,
                                   QFormLayout, QLineEdit, QDoubleSpinBox, QMessageBox, QTabBar, QComboBox)
    try:
        catalogs=(load_catalog(),load_catalog(shunt=True))
        items=catalogs[0]
    except (ValueError, OSError, KeyError, TypeError) as exc:
        QMessageBox.warning(getattr(ctx, 'host', None), _t('Muro'), _t('No se pudo leer el catálogo: {a0}', a0=exc))
        return

    owner = getattr(ctx, 'host', None)
    dlg = QDialog(owner)
    dlg.setWindowTitle(_t('Muro — Arquitectura'))
    dlg.resize(640, 460)
    outer = QVBoxLayout(dlg)
    add_button = QPushButton(_t('Nuevo'), dlg)

    from .catalog_appearance import catalog_tabs
    tabs = catalog_tabs(dlg, ('Muros', 'Shunt'), add_button)
    outer.addWidget(tabs)
    wall_list = QListWidget(dlg)
    from .catalog_appearance import style_catalog_list
    style_catalog_list(wall_list)
    wall_list.setViewMode(QListWidget.IconMode)
    wall_list.setIconSize(QSize(140, 68))
    wall_list.setGridSize(QSize(188, 110))
    wall_list.setResizeMode(QListWidget.Adjust)
    wall_list.setWordWrap(True)
    outer.addWidget(wall_list, 1)
    button_row = QHBoxLayout()
    edit_button = QPushButton(_t('Modificar'))
    delete_button = QPushButton(_t('Eliminar'))
    for button in (add_button, edit_button, delete_button):
        button_row.addWidget(button)
    fill_button = QPushButton(_t('Masa de color...'))
    button_row.addWidget(fill_button)
    button_row.addStretch(1)
    outer.addLayout(button_row)
    footer = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    footer.button(QDialogButtonBox.Ok).setText(_t('Dibujar muro'))
    outer.addWidget(footer)

    def preview(cm):
        pm = QPixmap(140, 68)
        pm.fill(QColor('#ffffff'))
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor('#454545'))
        pen.setWidth(2)
        painter.setPen(pen)
        sep = max(5, min(48, int(cm * 1.2)))
        center = 34
        try:
            from .wall_fill import settings
            from ezdxf.colors import DXF_DEFAULT_COLORS, int2rgb
            document = ctx.document
            style = settings(document.doc) if document is not None else None
            if style and style['enabled']:
                aci = style['types'].get(f'{cm:.6f}', style['color'])
                if aci:
                    rgb = int2rgb(DXF_DEFAULT_COLORS[aci])
                    painter.fillRect(12, center - sep // 2, 116, 2 * (sep // 2), QColor(*rgb))
        except (ValueError, AttributeError, KeyError, TypeError):
            pass
        painter.drawLine(12, center - sep // 2, 128, center - sep // 2)
        painter.drawLine(12, center + sep // 2, 128, center + sep // 2)
        painter.end()
        return QIcon(pm)

    def rebuild(selected=None):
        wall_list.clear()
        for index, wall in enumerate(items):
            cm = wall['thickness_cm']
            label = f"{wall['name']}\n{cm:g} cm"
            if 'height_m' in wall:
                label+=f" · {wall['height_m']:g} m"
            entry = QListWidgetItem(preview(cm), label)
            entry.setData(Qt.UserRole, index)
            wall_list.addItem(entry)
        if items:
            wall_list.setCurrentRow(max(0, min(len(items) - 1, selected if selected is not None else 0)))

    def selected_index():
        item = wall_list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def type_dialog(original=None):
        editor = QDialog(dlg)
        index=tabs.currentIndex()
        partition=index!=0
        category=('muro','Shunt')[index]
        editor.setWindowTitle((_t('Modificar tipo de ') if original else _t('Nuevo tipo de '))+category)
        form = QFormLayout(editor)
        name = QLineEdit(editor)
        name.setText(original['name'] if original else '')
        size = QDoubleSpinBox(editor)
        size.setRange(0.1, 1000.0)
        size.setDecimals(2)
        size.setSingleStep(1.0)
        size.setSuffix(' cm')
        size.setValue(original['thickness_cm'] if original else 20.0 if index==1 else 10.0)
        form.addRow(_t('Nombre:'), name)
        form.addRow(_t('Espesor:'), size)
        height=None
        if partition:
            height=QDoubleSpinBox(editor)
            height.setRange(.10,50.)
            height.setDecimals(3)
            height.setSuffix(' m')
            height.setValue(original['height_m'] if original else 2.50)
            form.addRow(_t('Altura:'),height)
        actions = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        form.addRow(actions)
        actions.accepted.connect(editor.accept)
        actions.rejected.connect(editor.reject)
        if editor.exec() != QDialog.Accepted:
            return None
        try:
            item = validate_type(name.text(),size.value(),height.value() if height is not None else None)
            if any(w['name'].casefold() == item['name'].casefold() and w is not original for w in items):
                raise ValueError('Ya existe otro tipo con ese nombre en esta categoría.')
            return item
        except ValueError as exc:
            QMessageBox.warning(dlg, _t('Tipo de muro'), _t(str(exc)))
            return None

    def persist():
        try:
            save_catalog(items,shunt=tabs.currentIndex()==1)
            return True
        except (ValueError, OSError) as exc:
            QMessageBox.critical(dlg, _t('Muro'), _t('No se pudieron guardar los cambios: {a0}', a0=exc))
            return False

    def create():
        item = type_dialog()
        if item is not None:
            items.append(item)
            if persist():
                rebuild(len(items) - 1)
            else:
                items.pop()

    def edit():
        index = selected_index()
        if index is None:
            return
        updated = type_dialog(items[index])
        if updated is not None:
            old = items[index]
            items[index] = updated
            if persist():
                rebuild(index)
            else:
                items[index] = old

    def remove():
        index = selected_index()
        if index is None:
            return
        if QMessageBox.question(dlg, _t('Eliminar tipo'), _t('¿Eliminar «{a0}» del catálogo?', a0=items[index]['name'])) != QMessageBox.Yes:
            return
        old = items.pop(index)
        if persist():
            rebuild(min(index, len(items) - 1))
        else:
            items.insert(index, old)

    def configure_fill():
        from .wall_fill_ui import wall_fill_command
        index = selected_index()
        wall_fill_command(ctx)
        rebuild(index)
    def select_category(index):
        nonlocal items
        items=catalogs[index]
        footer.button(QDialogButtonBox.Ok).setText(('Dibujar muro','Dibujar Shunt')[index])
        fill_button.setEnabled(index==0)
        rebuild()

    tabs.currentChanged.connect(select_category)
    fill_button.clicked.connect(configure_fill)
    add_button.clicked.connect(create)
    edit_button.clicked.connect(edit)
    delete_button.clicked.connect(remove)
    footer.accepted.connect(dlg.accept)
    footer.rejected.connect(dlg.reject)
    wall_list.itemDoubleClicked.connect(lambda _: dlg.accept())
    rebuild(5)
    if dlg.exec() != QDialog.Accepted:
        return
    index = selected_index()
    if index is None:
        QMessageBox.information(owner, _t('Muro'), _t('Crea o selecciona primero un tipo de esta categoría.'))
        return
    wall = items[index]
    # Tool expects drawing units; scale converts drawing units to meters.
    from .tools import _default_scale
    try:
        # Plugin command callbacks receive PluginContext, unlike interactive
        # tool callbacks. PluginContext exposes document directly, not services.
        document = getattr(ctx, "document", None)
        if document is None:
            document = getattr(getattr(ctx, "host", None), "document", None)
        if document is None:
            raise ValueError("Abre primero un dibujo.")
        scale = _default_scale(ctx, document)
        if scale is None:
            return
        thickness = wall['thickness_cm'] / 100.0 / scale
        host = ctx.host
        pending = {'command': 'ARCHCHAIN', 'thickness': thickness, 'height_m': wall.get('height_m'),
                   'next_slab': False}
        if tabs.currentIndex()==1:
            from .special_walls import SHUNT_LAYER
            pending['layer']=SHUNT_LAYER
        host._arquitectura_repeat_wall = pending
        ctx.start_tool('ARCHCHAIN')
        category=('Muro','Muro especial')[tabs.currentIndex()]
        ctx.echo(_t('{a0} «{a1}» ({a2:g} cm): marca los puntos consecutivos y pulsa Escape para terminar.', a0=category, a1=wall['name'], a2=wall['thickness_cm']))
    except (ValueError, AttributeError) as exc:
        QMessageBox.warning(owner, _t('Muro'), _t(str(exc)))
