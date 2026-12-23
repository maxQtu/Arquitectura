# SPDX-License-Identifier: GPL-3.0-or-later
"""One dialog for Arquitectura's live interface and toolbar preferences."""

from .interface_theme import (
    active_interface_theme, active_toolbar_icon_size, dark_theme_command,
    light_theme_command, set_toolbar_icon_size,
)
from .icon_styles import active_icon_style, monochrome_icons_command, original_icons_command
from .toolbar_icons import toolbar_icons_command
from .interface_binding_dialogs import show_bindings
from pathlib import Path

_ICONS = Path(__file__).parent / 'icons'


def interface_settings_command(ctx, *args):
    from PySide6.QtCore import QSignalBlocker
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QPushButton

    dialog = QDialog(ctx.host)
    dialog.setWindowTitle('Interfaz')
    dialog.setWindowIcon(QIcon(str(_ICONS / 'interface.svg')))
    dialog.setMinimumWidth(345)
    form = QFormLayout(dialog)

    theme = QComboBox(dialog)
    theme.addItem('Claro', 'claro')
    theme.addItem('Oscuro', 'oscuro')
    theme.setCurrentIndex(0 if active_interface_theme()=='claro' else 1)
    form.addRow('Tema', theme)

    size = QComboBox(dialog)
    for label, pixels in (('18 px · Compacto',18), ('24 px · Grande',24), ('32 px · Gigante',32)):
        size.addItem(label,pixels)
    form.addRow('Tamaño de los iconos', size)

    style = QComboBox(dialog)
    style.addItem('Original', 'original')
    style.addItem('Monocromo', 'monocromo')
    form.addRow('Estilo de iconos', style)

    def sync_icon_settings():
        with QSignalBlocker(size), QSignalBlocker(style):
            size.setCurrentIndex(size.findData(active_toolbar_icon_size()))
            style.setCurrentIndex(style.findData(active_icon_style()))

    sync_icon_settings()
    theme.currentIndexChanged.connect(
        lambda _: (light_theme_command if theme.currentData()=='claro' else dark_theme_command)(ctx))
    size.currentIndexChanged.connect(lambda _: set_toolbar_icon_size(size.currentData()))
    style.currentIndexChanged.connect(
        lambda _: (monochrome_icons_command if style.currentData()=='monocromo' else original_icons_command)(ctx))

    def open_manager():
        toolbar_icons_command(ctx,parent=dialog)
        # Importing a configuration in the manager can change these values.
        sync_icon_settings()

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
