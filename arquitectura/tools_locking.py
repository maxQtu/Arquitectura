# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive lock/unlock tools for Architecture utilities."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool

from .tools import _document, _report
from .locking import is_locked_by_architecture, lock_entities, unlock_entities


class LockObjectsTool(Tool):
    wants_selection = True
    modifies_selection = True

    def start(self):
        self.name = "ARCHLOCK"
        try:
            self._doc = _document(self.ctx)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()

    def selection_prompt(self):
        return tr("Select objects to lock (Enter when done):")

    def on_selection(self, entities):
        try:
            unlocked = [entity for entity in entities if not is_locked_by_architecture(entity)]
            command = lock_entities(self._doc, unlocked)
            count = len(command.entities)
            self.ctx.execute(command)
            services = getattr(self.ctx, "services", None)
            if services is not None and hasattr(services, "selection"):
                services.selection = set()
            self.ctx.echo(tr("Bloqueo: {count} object(s) locked.", count=count))
        except ValueError as exc:
            _report(self.ctx, exc)
        finally:
            self.ctx.finish()


class UnlockObjectsTool(Tool):
    wants_selection = False
    modifies_selection = True

    def start(self):
        self.name = "ARCHUNLOCK"
        try:
            document = _document(self.ctx)
            command = unlock_entities(document)
            count = len(command.entities)
            self.ctx.execute(command)
            self.ctx.echo(tr("Desbloqueo: {count} object(s) unlocked.", count=count))
        except ValueError as exc:
            _report(self.ctx, exc)
        finally:
            self.ctx.finish()
