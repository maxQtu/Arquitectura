# SPDX-License-Identifier: GPL-3.0-or-later
"""Select text in click order and preview an undoable vertical alignment."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool

from .tools import _document, _report


_PROMPT = "Select text in order [Undo/Reset] (Enter to align; {count} selected):"
_ENGINE_ERRORS = (ImportError, AttributeError, TypeError, ArithmeticError)


class AlignTextTool(Tool):
    """Keep an ordered local selection; native preselection is an unordered set."""

    entity_picker = True
    wants_selection = False

    def start(self):
        self.name = "ARCHALIGNTEXT"
        self._stage = "select"
        self._texts = []
        self._preview_key = None
        self._preview = []
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            self._drawing = self._doc.doc
            self._space = self._doc.current_space().block_record_handle
            self._context = self._space_context()
            self._frame = self.ucs()
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return
        # The host's preselection is an unordered set. Clear its visual
        # state; only explicit clicks in this command define the order.
        self._sync_selection()
        self.ctx.echo(tr("Select texts one by one in order; the first text stays in place."))
        self._ask()

    def _space_context(self):
        return (getattr(self._doc, "edit_block", None),
                getattr(self._doc, "active_layout", None))

    def _check_target(self):
        if (_document(self.ctx) is not self._doc or self._doc.doc is not self._drawing
                or self._space_context() != self._context
                or self._doc.current_space().block_record_handle != self._space):
            raise ValueError("Continue aligning in the original drawing and space.")

    def _ask(self):
        self.prompt(_PROMPT, count=len(self._texts))

    def _invalidate_preview(self):
        self._preview_key = None
        self._preview = []

    def _sync_selection(self):
        """Display native selection without using its set to infer order."""
        services = self.ctx.services
        if services is None or not hasattr(services, "selection"):
            return
        services.selection = {entity.dxf.handle for entity in self._texts
                              if getattr(entity, "is_alive", False)}
        emit = getattr(getattr(services, "changed", None), "emit", None)
        if emit is not None:
            emit()

    def _report_engine_error(self, error):
        self._invalidate_preview()
        self.ctx.echo(tr("Text alignment could not use the drawing engine: {error}",
                         error=str(error)))
        self._ask()

    def _finish(self):
        if self._stage == "done":
            return
        self._stage = "done"
        self.last_point = None
        self._invalidate_preview()
        self.ctx.finish()

    def ortho_applies(self):
        return False

    def on_point(self, point):
        if self._stage != "select":
            return

        try:
            from .textalign import text_bounds

            self._check_target()
            pick = getattr(self.ctx.services, "pick_entity", None)
            entity = pick(point) if pick else None
            if any(entity is previous for previous in self._texts):
                raise ValueError("That text is already selected.")
            # This also checks owner, layer, type and drawing plane before
            # admitting a click into the ordered list. No entity is changed.
            text_bounds(self._doc, entity, frame=self._frame)
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        except _ENGINE_ERRORS as exc:
            self._report_engine_error(exc)
            return
        self._texts.append(entity)
        self._invalidate_preview()
        self.ctx.echo(tr("Text {count} selected.", count=len(self._texts)))
        self._ask()
        self._sync_selection()

    def on_option(self, text):
        if self._stage != "select":
            return False
        token = self.option(text)
        if token not in ("U", "R"):
            return False
        try:
            self._check_target()
            if token == "R":
                self._texts.clear()
                self.ctx.echo(tr("Text selection reset."))
            elif self._texts:
                self._texts.pop()
                self.ctx.echo(tr("Last selected text removed."))
            else:
                raise ValueError("There is no selected text to remove.")
            self._invalidate_preview()
            self._sync_selection()
        except ValueError as exc:
            _report(self.ctx, exc)
        self._ask()
        return True

    def on_enter(self):
        if self._stage != "select":
            return

        try:
            from .textalign import align_texts

            self._check_target()
            if len(self._texts) < 2:
                raise ValueError("Select at least two texts to align.")
            # Rebuild the plan here: a preview must never bypass validation
            # after another edit, a locked layer or a removed entity.
            command = align_texts(self._doc, self._texts, frame=self._frame)
            self.ctx.execute(command)
        except ValueError as exc:
            self._invalidate_preview()
            _report(self.ctx, exc)
            self._ask()
            return
        except _ENGINE_ERRORS as exc:
            self._report_engine_error(exc)
            return
        self.ctx.echo(tr("{count} text(s) aligned.", count=len(self._texts)))
        self._finish()

    def on_cancel(self):
        self._finish()

    def preview_segments(self, cursor):
        if self._stage != "select" or not self._texts:
            return []

        try:
            from .textalign import plan_alignment, text_bounds

            self._check_target()
            # Mouse motion does not change the layout. Reuse the measured
            # rectangles until the ordered selection or drawing changes.
            key = (getattr(self._doc, "revision", None),
                   tuple(id(entity) for entity in self._texts))
            if key != self._preview_key:
                if len(self._texts) == 1:
                    left, bottom, right, top = text_bounds(
                        self._doc, self._texts[0], frame=self._frame)
                    corners = [self._frame.to_world(x, y) for x, y in
                               ((left, bottom), (right, bottom),
                                (right, top), (left, top))]
                    preview = list(zip(corners, corners[1:] + corners[:1]))
                else:
                    plan = plan_alignment(self._doc, self._texts, frame=self._frame)
                    preview = list(plan.preview_segments)
                self._preview_key, self._preview = key, preview
            return list(self._preview)
        except (ValueError, *_ENGINE_ERRORS):
            self._invalidate_preview()
            return []
