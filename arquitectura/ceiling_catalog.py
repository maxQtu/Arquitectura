# SPDX-License-Identifier: GPL-3.0-or-later
"""Catálogo de Techos y diálogo de edición (doble clic)."""
from .textos import _t
from .ceilings import KINDS, LABELS, FILL_RGB, default_height

MODES = (('Clic en estancia', 'room'), ('Rectángulo', 'rect'),
         ('Polilínea por puntos', 'poly'))


def _thumbnail(kind):
    from PySide6.QtCore import Qt, QSize, QPointF, QRectF
    from PySide6.QtGui import QIcon, QPainter, QColor, QPen, QPixmap, QPolygonF
    pixmap = QPixmap(166, 110)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    r, g, b = FILL_RGB[kind]
    room = QPolygonF([QPointF(28, 18), QPointF(138, 18),
                      QPointF(138, 82), QPointF(28, 82)])
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(r, g, b))
    painter.drawPolygon(room)
    pen = QPen(QColor(150, 150, 150), 2, Qt.DashLine)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    painter.drawPolygon(room)
    # Corte esquemático: línea del falso techo bajo el forjado.
    painter.setPen(QPen(QColor(90, 90, 90), 3))
    painter.drawLine(QPointF(28, 96), QPointF(138, 96))
    painter.setPen(QPen(QColor(r * 2 // 3, g * 2 // 3, b * 2 // 3), 2))
    painter.drawLine(QPointF(34, 104), QPointF(132, 104))
    painter.end()
    return QIcon(pixmap)


def _fields(dlg, kind, height_m, form):
    from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox
    auto = QCheckBox(_t('A 5 cm del techo del nivel'), dlg)
    spin = QDoubleSpinBox(dlg)
    spin.setDecimals(2)
    spin.setRange(0.5, 20)
    spin.setSingleStep(0.05)
    spin.setSuffix(' m')

    def refresh(*_):
        spin.setEnabled(not auto.isChecked())

    def set_kind(new_kind, height):
        auto.setChecked(height is None)
        spin.setValue(height if height is not None else 2.30)
        refresh()

    set_kind(kind, height_m)
    auto.toggled.connect(refresh)
    form.addRow(auto)
    form.addRow(_t('Altura libre'), spin)
    return auto, spin, set_kind


def show_catalog(ctx):
    # Nunca en silencio: si algo falla al abrir, se avisa en llano en la
    # línea de comandos en vez de no hacer nada (dev.120 no abría nada).
    try:
        _show_catalog(ctx)
    except ValueError:
        ctx.echo(_t('Abre primero un dibujo.'))
    except Exception as exc:  # noqa: BLE001 - avisar, no tragar
        ctx.echo(_t('Techos no pudo abrirse: {a0}', a0=str(exc)))


def _show_catalog(ctx):
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QListWidget,
                                   QListWidgetItem, QDialogButtonBox,
                                   QAbstractItemView, QFormLayout, QComboBox,
                                   QMessageBox)
    from .catalog_appearance import style_catalog_list
    from .tools import _document
    document = _document(ctx)
    dlg = QDialog(getattr(ctx, 'host', None))
    dlg.setWindowTitle(_t('Techos') + _t(' — Arquitectura'))
    dlg.resize(560, 430)
    layout = QVBoxLayout(dlg)
    layout.addWidget(QLabel(_t('Selecciona el tipo de falso techo.')))
    listing = QListWidget(dlg)
    style_catalog_list(listing)
    listing.setViewMode(QListWidget.IconMode)
    listing.setIconSize(QSize(166, 110))
    listing.setGridSize(QSize(175, 150))
    listing.setResizeMode(QListWidget.Adjust)
    listing.setMovement(QListWidget.Static)
    listing.setSelectionMode(QAbstractItemView.SingleSelection)
    listing.setWordWrap(True)
    for kind in KINDS:
        item = QListWidgetItem(_thumbnail(kind), _t(LABELS[kind]))
        item.setData(256, kind)
        listing.addItem(item)
    listing.setCurrentRow(0)
    layout.addWidget(listing, 1)
    form = QFormLayout()
    mode = QComboBox(dlg)
    for label, value in MODES:
        mode.addItem(_t(label), value)
    form.addRow(_t('Dibujar por'), mode)
    auto, spin, set_kind = _fields(dlg, 'fijo', None, form)
    layout.addLayout(form)
    layout.addWidget(QLabel(_t(
        'El sombreado se enciende al crear el techo, en la capa de su '
        'tipo; apágala si no quieres verlo.')))
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dlg)
    layout.addWidget(buttons)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    listing.currentItemChanged.connect(
        lambda item, _prev: item and set_kind(item.data(256),
                                              default_height(item.data(256))))
    listing.itemDoubleClicked.connect(lambda _item: dlg.accept())
    if dlg.exec() != QDialog.Accepted or listing.currentItem() is None:
        return
    kind = listing.currentItem().data(256)
    height = None if auto.isChecked() else spin.value()
    host = getattr(ctx, 'host', None)
    if host is not None:
        host._arquitectura_structure_dimensions = (
            'ARCHCEILING', document, (kind, height, mode.currentData()))
    ctx.start_tool('ARCHCEILING')


def edit_ceiling(ctx, entity, ceiling):
    from PySide6.QtWidgets import (QDialog, QVBoxLayout, QDialogButtonBox,
                                   QFormLayout, QComboBox, QMessageBox)
    from .ceilings import EditCeiling
    from dataclasses import replace
    dlg = QDialog(getattr(ctx, 'host', None))
    dlg.setWindowTitle(_t('Modificar falso techo') + _t(' — Arquitectura'))
    layout = QVBoxLayout(dlg)
    form = QFormLayout()
    combo = QComboBox(dlg)
    for kind in KINDS:
        combo.addItem(_t(LABELS[kind]), kind)
    combo.setCurrentIndex(KINDS.index(ceiling.kind))
    form.addRow(_t('Tipo'), combo)
    auto, spin, set_kind = _fields(dlg, ceiling.kind, ceiling.height_m, form)
    layout.addLayout(form)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dlg)
    layout.addWidget(buttons)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    combo.currentIndexChanged.connect(
        lambda _i: set_kind(combo.currentData(),
                            default_height(combo.currentData())))
    if dlg.exec() != QDialog.Accepted:
        return False
    updated = replace(ceiling, kind=combo.currentData(),
                      height_m=None if auto.isChecked() else spin.value())
    try:
        document = getattr(ctx, 'document', None)
        if document is None:
            from .tools import _document
            document = _document(ctx)
        from .ceilings import with_pillar_holes
        ctx.execute(EditCeiling(document, entity,
                                with_pillar_holes(document, updated)))
    except ValueError as exc:
        QMessageBox.warning(dlg, _t('Techos'), str(exc))
        return False
    return True
