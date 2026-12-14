# SPDX-License-Identifier: GPL-3.0-or-later
"""Quick native Architecture text with fixed paper sizes."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool

from . import actions, textactions
from .tools import _default_scale, _document, _report
from .text_input import ask_arch_text


class ArchitectureTextTool(Tool):
    command_name = "ARCHTEXT"
    text_type = "body"
    content_prompt = "Text 2.25 mm (on paper; line breaks are allowed):"
    created_message = "Text created at 2.25 mm on paper at the drawing scale."

    insertion_prompt = "Specify the Architecture text insertion point (Esc to finish):"

    def start(self):
        self.name = self.command_name
        self._stage = "content"
        try:
            self._doc = _document(self.ctx)
            actions._check_modelspace(self._doc)
            actions._check_layers(self._doc, ("label",))
            self._factor = _default_scale(self.ctx, self._doc)
            if self._factor is None:
                self.ctx.finish()
                return
            content = ask_arch_text(self.ctx, tr(self.content_prompt), "")
            if content is None:
                self.ctx.finish()
                return
            self._text = textactions.validate_text(content)
            from .roomwatch import ensure_room_watch

            ensure_room_watch(getattr(self.ctx.services, "window", None), refresh=False)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self._stage = "insert"
        self.prompt(self.insertion_prompt)

    def ortho_applies(self):
        return False

    def on_point(self, point):
        if self._stage != "insert":
            return
        try:
            self.ctx.execute(textactions.add_arch_text(
                self._doc, point, self._text, metres_per_unit=self._factor,
                text_type=self.text_type))
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr(self.created_message))
        self.prompt(self.insertion_prompt)

    def preview_entities(self, cursor):
        """Show the exact text following the cursor before the placing click.

        All four Architecture sizes share this method. The returned MTEXT is
        detached, so mouse movement does not create or change DXF entities.
        """
        if self._stage != "insert":
            return []
        try:
            entity = textactions.preview_arch_text(
                self._doc, cursor, self._text, metres_per_unit=self._factor,
                text_type=self.text_type)
        except (ValueError, TypeError, AttributeError, OverflowError):
            return []
        return [entity]

    def on_enter(self):
        if self._stage == "insert":
            self.prompt(self.insertion_prompt)


class ArchitectureMiniTextTool(ArchitectureTextTool):
    command_name = "ARCHTEXTMINI"
    text_type = "mini"
    content_prompt = "Text mini 1.5 mm (on paper; line breaks are allowed):"
    created_message = "Text mini created at 1.5 mm on paper at the drawing scale."


class ArchitectureTitleTextTool(ArchitectureTextTool):
    command_name = "ARCHTEXTTITLE"
    text_type = "heading"
    content_prompt = "Text 4 mm (on paper; line breaks are allowed):"
    created_message = "Text created at 4 mm on paper at the drawing scale."


class ArchitectureLargeTextTool(ArchitectureTextTool):
    command_name = "ARCHTEXT8"
    text_type = "large"
    content_prompt = "Text 8 mm (on paper; line breaks are allowed):"
    created_message = "Text created at 8 mm on paper at the drawing scale."
