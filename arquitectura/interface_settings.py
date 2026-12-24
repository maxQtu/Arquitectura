# SPDX-License-Identifier: GPL-3.0-or-later
"""One dialog for Arquitectura's live interface and toolbar preferences."""

from .toolbar_icons import toolbar_icons_command
from .interface_binding_dialogs import show_bindings
from pathlib import Path

_ICONS = Path(__file__).parent / 'icons'


def interface_settings_command(ctx, *args):
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QPushButton

    dialog = QDialog(ctx.host)
    dialog.setWindowTitle('Interfaz')
    dialog.setWindowIcon(QIcon(str(_ICONS / 'interface.svg')))
    dialog.setMinimumWidth(345)
    form = QFormLayout(dialog)

    def open_manager():
        toolbar_icons_command(ctx,parent=dialog)

    manager = QPushButton(QIcon(str(_ICONS / 'icon_manager.svg')),
                          'Gestor de iconos / vista compacta…', dialog)
    manager.setAutoDefault(False)
    manager.clicked.connect(open_manager)
    form.addRow(manager)

    for label, shortcuts, icon in (('Alias…', False, 'alias.svg'),
                                   ('Atajos…', True, 'shortcuts.svg')):
        button = QPushButton(QIcon(str(_ICONS / icon)), label, dialog)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _checked=False, keyboard=shortcuts:
                               show_bindings(ctx, dialog, shortcuts=keyboard))
        form.addRow(button)

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
    buttons.button(QDialogButtonBox.StandardButton.Close).setText('Cerrar')
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    try:
        dialog.exec()
    finally:
        dialog.deleteLater()
