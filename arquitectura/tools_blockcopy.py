# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive double-click copy placement for ordinary block references."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool

from .blockcopy import copy_rotated_block
from .geometry import point2
from .tools import _document, _report
from .tools_pillars import _control_pressed, _shift_pressed


class BlockCopyTool(Tool):
    """Place repeated copies of an INSERT; keep the transform until cancellation."""

    def start(self):
        self.name = "ARCHBLOCKCOPY"
        self._stage = "point"
        self._angle = 0.0
        self._mirror = False
        self._doc = _document(self.ctx)
        host = getattr(self.ctx.services, "window", None)
        repeat = getattr(host, "_arquitectura_repeat_block", None) if host is not None else None
        handle = repeat.get("handle") if isinstance(repeat, dict) else None
        self._source = self._doc.doc.entitydb.get(handle) if handle else None
        if self._source is None or not self._source.is_alive or self._source.dxftype() != "INSERT":
            self.ctx.echo(tr("The block selected for copying is no longer available."))
            self._finish()
            return
        if host is not None and getattr(self.ctx.services, "tool", None) is self:
            from .block_library.placement import install_placement_keys

            install_placement_keys(host)
            from .tools_lines import _install_wall_axis_tab

            _install_wall_axis_tab(host)
        self._prompt()

    def _prompt(self):
        self.prompt("Specify block destination (Tab or Ctrl+click rotates 45 degrees; Shift+click mirrors; Esc finishes):")

    def _finish(self):
        self._stage = "done"
        self.ctx.finish()

    def on_cancel(self):
        self._finish()

    def ortho_applies(self):
        return False

    def placement_preview_key(self):
        if self._stage == "point" and self._source.is_alive:
            return self._source, self._angle, self._mirror
        return None

    def placement_preview_point(self, point):
        return point

    def cycle_library_option(self):
        """Use the library's existing scoped Tab handler for block copies."""
        if self._stage != "point" or not self._source.is_alive:
            return False
        self._angle = (self._angle + 45.0) % 360.0
        self.ctx.echo(tr("Block copy rotation: {angle:g} degrees.", angle=self._angle))
        return True

    def on_point(self, point):
        if self._stage != "point":
            return
        if _shift_pressed():
            self._mirror = not self._mirror
            self.ctx.echo(tr("Block copy mirror enabled.") if self._mirror else tr("Block copy mirror disabled."))
            self._prompt()
            return
        if _control_pressed():
            self.cycle_library_option()
            self._prompt()
            return
        try:
            command = copy_rotated_block(
                self._doc, self._source, point, self._angle, mirror=self._mirror
            )
            self.ctx.execute(command)
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr("Block copied."))
        # Keep the original source and the chosen transform for the next copy.
        # Each click is its own undoable command; cancellation only ends placement.
        self._prompt()

    def preview_entities(self, cursor):
        """Display the *real* INSERT, not its bounding rectangle.

        Build exactly the same detached copy that a placement would commit.
        The command is never executed; no entity, block definition, history
        entry or DXF metadata is written to the active drawing while moving
        the mouse.  This also previews nested blocks, arcs, text and attributes
        with their actual rotation, scale and mirror state.
        """
        if self._stage != "point" or not self._source.is_alive:
            return []
        try:
            ghost = copy_rotated_block(
                self._doc, self._source, cursor, self._angle, mirror=self._mirror
            )
            return [ghost.copy]
        except (TypeError, ValueError, OverflowError):
            return []

    def preview_segments(self, cursor):
        # Do not draw the old four-sided bounding rectangle over the DXF ghost.
        return []
