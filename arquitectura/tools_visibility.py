# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive hide/show tools for Architecture utilities."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool

from .tools import _document, _report
from .visibility import hide_entities, is_hidden_by_architecture, show_hidden_entities


class HideObjectsTool(Tool):
    wants_selection = True
    modifies_selection = True

    def start(self):
        self.name = "ARCHHIDE"
        try:
            self._doc = _document(self.ctx)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()

    def selection_prompt(self):
        return tr("Select objects to hide (Enter when done):")

    def on_selection(self, entities):
        try:
            visible = [entity for entity in entities if not is_hidden_by_architecture(entity)]
            command = hide_entities(self._doc, visible)
            count = len(command.entities)
            self.ctx.execute(command)
            services = getattr(self.ctx, "services", None)
            if services is not None and hasattr(services, "selection"):
                services.selection = set()
            self.ctx.echo(tr("Ocultar: {count} object(s) hidden.", count=count))
        except ValueError as exc:
            _report(self.ctx, exc)
        finally:
            self.ctx.finish()


class ShowObjectsTool(Tool):
    wants_selection = False
    modifies_selection = True

    def start(self):
        self.name = "ARCHSHOW"
        try:
            document = _document(self.ctx)
            command = show_hidden_entities(document)
            count = len(command.entities)
            self.ctx.execute(command)
            self.ctx.echo(tr("Mostrar: {count} object(s) restored.", count=count))
        except ValueError as exc:
            _report(self.ctx, exc)
        finally:
            self.ctx.finish()


def install_visibility_selection_filter(host) -> None:
    """Compatibility no-op; selection filtering uses PluginSpec hook API 2."""
    return None
