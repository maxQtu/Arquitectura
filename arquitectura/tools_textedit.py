# SPDX-License-Identifier: GPL-3.0-or-later
"""Simple content-only text editor."""
from __future__ import annotations
from .textos import _t

from core.i18n import tr
from tools.base import Tool

from .textedit import (EditTextContentCommand, EditEqualTextsCommand, entity_text,
                       matching_texts, validate_edit_target)
from .tools import _document, _report
from .text_input import KEYBOARD_HINT, make_text_editor


class EditTextTool(Tool):
    entity_picker = True
    wants_selection = False

    def start(self):
        self.name = "ARCHEDITTEXT"
        try:
            self._doc = _document(self.ctx)
            self._drawing = self._doc.doc
            self._space = self._doc.current_space()
            self._repeat = None
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        window = getattr(self.ctx.services, "window", None)
        pending = getattr(window, "_arquitectura_edit_text", None) if window is not None else None
        if window is not None and pending is not None:
            try:
                delattr(window, "_arquitectura_edit_text")
            except AttributeError:
                pass
            handle = pending.get("handle") if isinstance(pending, dict) else None
            entity = self._doc.doc.entitydb.get(handle) if handle else None
            if entity is not None:
                self._edit_entity(entity)
                return
        self.prompt("Select text to edit:")

    def ortho_applies(self):
        return False

    def on_point(self, point):
        picker = getattr(self.ctx.services, "pick_entity", None)
        entity = picker(point) if picker else None
        if self._repeat is None:
            self._edit_entity(entity)
            return
        try:
            self._check_context()
            validate_edit_target(self._doc, entity, self._space)
            if entity_text(entity) != self._repeat:
                self.ctx.execute(EditTextContentCommand(entity, self._repeat))
                self.ctx.echo(tr("Text edited."))
        except ValueError as exc:
            _report(self.ctx, exc)
        self._repeat_prompt()

    def _check_context(self):
        if (_document(self.ctx) is not self._doc or self._doc.doc is not self._drawing
                or self._doc.current_space().block_record_handle != self._space.block_record_handle):
            raise ValueError("Continue in the original drawing and space.")

    def _repeat_prompt(self):
        self.prompt("Select another text to replace [Esc to finish]:")

    def _edit_entity(self, entity):
        try:
            self._check_context()
            current = entity_text(entity)
            targets = matching_texts(self._doc, entity, self._space)
        except ValueError as exc:
            _report(self.ctx, exc)
            return

        try:
            from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox,
                QLabel, QVBoxLayout)
            dialog = QDialog(QApplication.activeWindow())
            dialog.setWindowTitle(tr("Edit text"))
            dialog.resize(440, 240)
            layout = QVBoxLayout(dialog)
            layout.addWidget(QLabel(tr("Text:")))
            editor = make_text_editor(dialog, current)
            layout.addWidget(editor)
            layout.addWidget(QLabel(tr(KEYBOARD_HINT)))
            layout.addWidget(QLabel(tr("{count} editable matching text(s) in this space.", count=len(targets))))
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=dialog)
            buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Accept"))
            buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancel"))
            equal = buttons.addButton(tr("Edit equal texts"), QDialogButtonBox.ButtonRole.ActionRole)
            equal.clicked.connect(lambda: dialog.done(2))
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            editor.selectAll()
            editor.setFocus()
            result = dialog.exec()
            value = editor.toPlainText()
        except Exception as exc:
            _report(self.ctx, ValueError(_t('Text editor could not be opened: {a0}', a0=exc)))
            self.ctx.finish()
            return

        if not result:
            self.ctx.finish()
            return
        try:
            self._check_context()
            if result == 2:
                targets = matching_texts(self._doc, entity, self._space)
                command = EditEqualTextsCommand(self._doc, targets, value)
                if command.commands:
                    self.ctx.execute(command)
                self.ctx.echo(tr("{count} matching text(s) edited.", count=len(command.commands)))
                self.ctx.finish()
                return
            validate_edit_target(self._doc, entity, self._space)
            if current != value:
                self.ctx.execute(EditTextContentCommand(entity, value))
                self.ctx.echo(tr("Text edited."))
            self._repeat = value
            self._repeat_prompt()
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()

    def on_enter(self):
        self.ctx.finish()

    def on_cancel(self):
        self.ctx.finish()
