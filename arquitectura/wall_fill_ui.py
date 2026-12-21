# SPDX-License-Identifier: GPL-3.0-or-later
"""Drawing-local wall fill settings, one reversible host command."""
from .textos import _t
from core.commands import Command
from .wall_fill import settings, store, validate
from .axis_scene_dxf import read_scene, write_scene
from .actions import _check_modelspace


class WallFillSettings(Command):
    name = 'Arquitectura: masa de color de muros'
    needs_regen = True

    def __init__(self, document, after):
        _check_modelspace(document)
        self.drawing = document.doc
        self.before = settings(self.drawing)
        self.after = validate(after)

    def _apply(self, document, value):
        if document.doc is not self.drawing:
            raise ValueError('El dibujo ha cambiado')
        write_scene(self.drawing, read_scene(self.drawing), fill_style=value)
        store(self.drawing, value)
        document.dirty = True
        document.revision += 1

    def do(self, document):
        self._apply(document, self.after)

    def undo(self, document):
        self._apply(document, self.before)


def wall_fill_command(ctx, *args):
    from PySide6.QtWidgets import (QDialog, QFormLayout, QCheckBox, QSpinBox,
                                   QDialogButtonBox, QLabel)
    from .wall_catalog import load_catalog
    try:
        document = ctx.document
        if document is None:
            raise ValueError('Abre primero un dibujo')
        _check_modelspace(document)
        current = settings(document.doc)
        scene = read_scene(document.doc)
        dlg = QDialog(ctx.host)
        dlg.setWindowTitle(_t('Masa de color de muros'))
        form = QFormLayout(dlg)
        enabled = QCheckBox(_t('Activar relleno de muros inteligentes'), dlg)
        enabled.setChecked(current['enabled'])
        form.addRow(enabled)
        color = QSpinBox(dlg); color.setRange(1, 255); color.setValue(current['color'])
        form.addRow(_t('Color general (ACI)'), color)
        form.addRow(QLabel(_t('Por espesor: -1 = general; 0 = sin relleno; 1–255 = ACI.')))
        sizes = {f'{w.thickness * scene.metres_per_unit * 100:.6f}' for w in scene.walls}
        sizes.update(current['types'])
        try:
            sizes.update(f"{item['thickness_cm']:.6f}" for item in load_catalog())
        except (ValueError, OSError, KeyError, TypeError):
            pass
        # A scroll area avoids an oversized dialog for unusual drawings.
        from PySide6.QtWidgets import QScrollArea, QWidget
        scroll = QScrollArea(dlg); scroll.setWidgetResizable(True)
        inner = QWidget(); rows = QFormLayout(inner)
        controls = {}
        for cm in sorted(sizes, key=float):
            box = QSpinBox(inner); box.setRange(-1, 255); box.setValue(current['types'].get(cm, -1))
            box.setSpecialValueText(_t('General'))
            rows.addRow(f'{float(cm):g} cm', box); controls[cm] = box
        scroll.setWidget(inner); scroll.setMinimumHeight(180); form.addRow(scroll)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=dlg)
        buttons.accepted.connect(dlg.accept); buttons.rejected.connect(dlg.reject); form.addRow(buttons)
        dlg.resize(470, 420)
        if dlg.exec() != QDialog.Accepted:
            return
        after = validate(dict(enabled=enabled.isChecked(), color=color.value(),
                              types={cm: box.value() for cm, box in controls.items() if box.value() >= 0}))
        if after != current:
            ctx.execute(WallFillSettings(document, after))
        ctx.echo(_t('Masa de color de muros: ') + (_t('activada') if after['enabled'] else _t('desactivada')))
    except (ValueError, AttributeError, KeyError, TypeError) as exc:
        ctx.echo(_t('Arquitectura: ') + _t(str(exc)))
