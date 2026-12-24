# SPDX-License-Identifier: GPL-3.0-or-later
"""Local keyboard policy for Architecture's text content dialogs.

Do not change ToolController._ask_text globally: it also reads numbers
and options. Room-name prompts explicitly opt into this local editor. Keep ToolContext's injectable callback for headless tests
and other hosts; only replace the native IngeCAD GUI prompt for these tools.
"""
from __future__ import annotations
from .textos import _t

from core.i18n import tr

KEYBOARD_HINT = "Intro: aceptar · Mayús+Intro: nueva línea · Esc: cancelar"


def text_key_action(key, modifiers, qt):
    """Classify Return/Enter, ignoring the keypad flag, not other modifiers."""
    modifiers = modifiers & ~qt.KeypadModifier
    if key in (qt.Key_Return, qt.Key_Enter):
        if modifiers == qt.NoModifier:
            return "accept"
        if modifiers == qt.ShiftModifier:
            return "newline"
    elif key == qt.Key_Escape and modifiers == qt.NoModifier:
        return "cancel"
    return None


def make_text_editor(dialog, text):
    """Create a multiline editor bound only to its own modal dialog."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPlainTextEdit

    class ConfirmTextEdit(QPlainTextEdit):
        def keyPressEvent(self, event):
            action = text_key_action(event.key(), event.modifiers(), Qt)
            if action is None:
                super().keyPressEvent(event)
                return
            event.accept()
            if action == "accept":
                dialog.accept()
            elif action == "newline":
                self.insertPlainText("\n")
            else:
                dialog.reject()

    return ConfirmTextEdit(text, dialog)


def _open_text_dialog(parent, prompt, default):
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

    dialog = QDialog(parent)
    dialog.setWindowTitle(_t(prompt))
    dialog.resize(440, 240)
    layout = QVBoxLayout(dialog)
    label = QLabel(_t(prompt), dialog)
    label.setWordWrap(True)
    layout.addWidget(label)
    editor = make_text_editor(dialog, default)
    layout.addWidget(editor)
    layout.addWidget(QLabel(tr(KEYBOARD_HINT), dialog))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                               QDialogButtonBox.StandardButton.Cancel, parent=dialog)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Accept"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancel"))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    editor.selectAll()
    editor.setFocus()
    return editor.toPlainText() if dialog.exec() == QDialog.DialogCode.Accepted else None


def ask_arch_text(ctx, prompt, default=""):
    """Use the shared editor for native GUI content, not other ask_text calls."""
    services = ctx.services
    parent = getattr(services, "window", None)
    callback = ctx.ask_text
    if parent is not None and getattr(callback, "__self__", None) is services:
        return _open_text_dialog(parent, prompt, default)
    return callback(prompt, default)
