# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-drawing construction guide groups and native temporary tracking.

Group membership/visibility are ordinary DXF layers. Choosing where to put
new guides is session-only and creates no resources until the first guide.
Temporary guides use the host's existing OTRACK feature, not DXF entities.
"""
from __future__ import annotations
from .textos import _t
from collections import Counter

from . import helplines as h
from .actions import _check_modelspace
from .help_controls import set_group_visibility


def apply_group_options(ctx, active, changes):
    """Apply the dialog atomically; the active group is not drawing history."""
    document = ctx.document
    _check_modelspace(document)
    layer = h.canonical_help_layer(active)
    if layer is None:
        raise ValueError("Grupo de líneas de ayuda desconocido.")
    set_group_visibility(ctx, changes)
    h.set_active_help_layer(document, layer)
    ctx.echo(_t('Grupo activo de líneas de ayuda: {a0}.', a0=h.help_group_label(layer)))
    if not h.layer_visible(document, layer):
        ctx.echo(_t("El grupo activo está oculto. Muéstralo antes de crear guías."))
    elif h._layer_locked(document, layer):
        ctx.echo(_t("El grupo activo está bloqueado. Desbloquéalo antes de crear guías."))


def group_options_command(ctx, *args):
    document = ctx.document
    if document is None:
        ctx.echo(_t("Abre un dibujo primero."))
        return
    try:
        _check_modelspace(document)
    except ValueError as exc:
        ctx.echo(_t(str(exc)))
        return
    from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                                   QGridLayout, QLabel, QPushButton, QVBoxLayout, QHBoxLayout)
    counts = Counter(h.canonical_help_layer(e.dxf.layer)
                     for e in document.doc.modelspace() if h.is_help_entity(e))
    dlg = QDialog(ctx.host)
    dlg.setWindowTitle(_t("Grupos de líneas de ayuda"))
    layout = QVBoxLayout(dlg)
    info = QLabel(_t("El grupo activo recibe las nuevas guías. Cada grupo es una capa DXF independiente; las guías ocultas no producen referencias."))
    info.setWordWrap(True)
    layout.addWidget(info)
    choice = QComboBox(dlg)
    for label, name, _ in h.HELP_GROUPS:
        choice.addItem(label, name)
    choice.setCurrentIndex(choice.findData(h.active_help_layer(document)))
    layout.addWidget(QLabel(_t("Grupo activo para nuevas guías:")))
    layout.addWidget(choice)
    grid = QGridLayout()
    layout.addLayout(grid)
    for i, label in enumerate(("Grupo", "Visible", "Guías", "Estado")):
        grid.addWidget(QLabel(_t(label)), 0, i)
    boxes = {}
    for row, (label, name, _) in enumerate(h.HELP_GROUPS, start=1):
        grid.addWidget(QLabel(_t(label)), row, 0)
        box = QCheckBox(dlg)
        box.setAccessibleName("Mostrar " + label)
        grid.addWidget(box, row, 1)
        grid.addWidget(QLabel(str(counts[name])), row, 2)
        if name not in document.doc.layers:
            box.setChecked(True)
            box.setEnabled(False)
            status = "Al crear la primera guía"
        else:
            layer = document.doc.layers.get(name)
            box.setChecked(h.layer_visible(document, name))
            if layer.is_frozen():
                box.setEnabled(False)
                status = "Congelado (gestor de capas)"
            else:
                boxes[name] = box
                status = "Bloqueado" if layer.is_locked() else "Disponible"
        grid.addWidget(QLabel(status), row, 3)
    quick = QHBoxLayout()
    layout.addLayout(quick)
    for text, value in (("Mostrar todos", True), ("Ocultar todos", False)):
        button = QPushButton(_t(text), dlg)
        button.clicked.connect(lambda _checked=False, value=value:
                               [box.setChecked(value) for box in boxes.values()])
        quick.addWidget(button)
    note = QLabel(_t("Alt+H: ocultar todos los grupos visibles o volver a mostrar todos los no congelados. Deshacer recupera la visibilidad anterior. Las capas nuevas no se crean hasta dibujar; al reabrir el DXF, el grupo activo vuelve a General."))
    note.setWordWrap(True)
    layout.addWidget(note)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=dlg)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    layout.addWidget(buttons)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return
    try:
        apply_group_options(ctx, choice.currentData(), {name: box.isChecked() for name, box in boxes.items()})
    except ValueError as exc:
        ctx.echo(_t(str(exc)))


def delete_active_group_command(ctx, *args):
    document = ctx.document
    if document is None:
        ctx.echo(_t("Abre un dibujo primero."))
        return
    try:
        layer = h.active_help_layer(document)
        command = h.delete_help_lines(document, layer=layer)
        if not command.entities:
            ctx.echo(_t("El grupo activo no tiene guías."))
            return
        ctx.execute(command)
        ctx.echo(_t('{a0} auxiliares borradas del grupo {a1}.', a0=len(command.entities), a1=h.help_group_label(layer)))
    except ValueError as exc:
        ctx.echo(_t(str(exc)))


def temporary_guides_command(ctx, *args):
    """Expose the same native mode as F11, without another snapping engine.

    Host toolbar commands cancel a running tool. F11 remains the way to
    toggle during a drawing operation (native keyboard handler).
    """
    toggle = getattr(ctx.host, "_toggle_mode", None)
    controller = getattr(ctx.host, "tools", None)
    if not callable(toggle) or controller is None or not hasattr(controller, "otrack_on"):
        ctx.echo(_t("Seguimiento temporal: utiliza F11 si tu versión de IngeCAD lo admite."))
        return
    toggle("otrack")
    if controller.otrack_on:
        ctx.echo(_t("Guías temporales activadas (F11). Durante un comando, detén el cursor sobre una referencia; aparece una cruz de adquisición. Desplázate horizontal o verticalmente hasta la alineación. Las direcciones polares dependen de la configuración nativa."))
    else:
        ctx.echo(_t("Guías temporales desactivadas (F11)."))
