# SPDX-License-Identifier: GPL-3.0-or-later
"""Place a prefix and consecutive numbers as native Architecture text."""
from __future__ import annotations

import unicodedata

from core.i18n import tr
from tools.base import Tool

from . import actions, textactions
from .tools import _default_scale, _document, _report


MAX_NUMBER = 1000
MAX_PREFIX_LENGTH = 64


def validate_prefix(value):
    """Keep a literal, single-line prefix; the tool adds its own hyphen."""
    if not isinstance(value, str):
        raise ValueError("Enter a prefix of 1 to 64 characters on one line.")
    if any(unicodedata.category(char) in ("Cc", "Cf", "Cs", "Zl", "Zp")
           for char in value):
        raise ValueError("Numbering prefixes cannot contain line breaks or control characters.")
    prefix = value.strip()
    if not prefix or len(prefix) > MAX_PREFIX_LENGTH:
        raise ValueError("Enter a prefix of 1 to 64 characters on one line.")
    return prefix


class NumberingTool(Tool):
    """One reversible text per click; Enter/Esc keep completed placements."""

    modifies_selection = False

    def start(self):
        self.name = "ARCHNUMBER"
        self._stage = "prefix"
        self._next = 1
        self._placements = []
        self._changed_signal = None
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            self._drawing = self._doc.doc
            actions._check_modelspace(self._doc)
            actions._check_layers(self._doc, ("label",))
            self._factor = _default_scale(self.ctx, self._doc)
            if self._factor is None:
                self._finish()
                return
            answer = self.ctx.ask_text(tr("Numbering prefix without the separator (for example P):"), "P")
            if answer is None:
                self._finish()
                return
            self._prefix = validate_prefix(answer)
            from .roomwatch import ensure_room_watch

            ensure_room_watch(getattr(self.ctx.services, "window", None), refresh=False)
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return
        self._stage = "insert"
        # The native Undo/Redo buttons leave an interactive tool running.
        # Observe only this controller while this tool is active, so its
        # next number and visible prompt also follow those history changes.
        signal = getattr(self.ctx.services, "changed", None)
        if signal is not None and hasattr(signal, "connect"):
            self._changed_signal = signal
            signal.connect(self._on_controller_changed)
        self._ask_point()

    def _disconnect(self):
        signal, self._changed_signal = self._changed_signal, None
        if signal is not None:
            signal.disconnect(self._on_controller_changed)

    def _finish(self):
        self._stage = "done"
        self._disconnect()
        self.ctx.finish()

    def _check_target(self):
        if _document(self.ctx) is not self._doc or self._doc.doc is not self._drawing:
            raise ValueError("Continue numbering in its original Model drawing.")
        actions._check_modelspace(self._doc)

    def _sync_number(self):
        applied = [(number, command) for number, command in self._placements
                   if command._applied]
        latest = max(applied, key=lambda item: item[0]) if applied else None
        number = latest[0] + 1 if latest else 1
        changed = number != self._next
        self._next = number
        self.last_point = latest[1].point if latest else None
        return changed

    def _label(self):
        return f"{self._prefix}-{self._next}"

    def _ask_point(self):
        self.prompt("Place {label} [Undo] (Enter to finish):", label=self._label())

    def _on_controller_changed(self):
        if (self._stage != "insert"
                or getattr(self.ctx.services, "tool", self) is not self):
            self._disconnect()
            return
        if self._sync_number():
            self._ask_point()

    def _history(self):
        window = getattr(self.ctx.services, "window", None)
        history = getattr(window, "history", None)
        if history is None:
            history = getattr(self.ctx.services, "history", None)
        if history is None:
            history = getattr(self.ctx.execute, "__self__", None)
        return history if getattr(history, "document", None) is self._doc else None

    def ortho_applies(self):
        return False

    def on_point(self, point):
        if self._stage != "insert":
            return
        try:
            self._check_target()
            self._sync_number()
            if self._next > MAX_NUMBER:
                self._finish()
                return
            number, label = self._next, self._label()
            command = textactions.add_arch_text(
                self._doc, point, label, metres_per_unit=self._factor,
                text_type="normal")
            self.ctx.execute(command)
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self._placements.append((number, command))
        self._sync_number()
        if number == MAX_NUMBER:
            self.ctx.echo(tr("Numbering completed at {label}.", label=label))
            self._finish()
            return
        self._ask_point()

    def on_option(self, text):
        if self._stage != "insert" or self.option(text) != "U":
            return False
        try:
            self._check_target()
            self._sync_number()
            applied = [(number, command) for number, command in self._placements
                       if command._applied]
            if not applied:
                raise ValueError("No number from this sequence can be undone.")
            latest = max(applied, key=lambda item: item[0])[1]
            history = self._history()
            stack = getattr(history, "_undo", ())
            if not stack or stack[-1] is not latest:
                raise ValueError("The last number is not the latest drawing operation. Finish numbering to use the drawing undo history.")
            self.ctx.undo_last()
            self._sync_number()
        except ValueError as exc:
            _report(self.ctx, exc)
        self._ask_point()
        return True

    def on_enter(self):
        if self._stage == "insert":
            self._finish()

    def on_cancel(self):
        if self._stage != "done":
            self._finish()
