# SPDX-License-Identifier: GPL-3.0-or-later
"""Pick a source text, then match one or many destination texts."""
from __future__ import annotations

from core.i18n import tr
from tools.base import Tool

from .tools import _document, _report


class MatchTextTool(Tool):
    entity_picker = True
    wants_selection = False
    modifies_selection = True

    def start(self):
        self.name = "ARCHMATCHTEXT"
        self._stage = "source"
        self._source = None
        self._targets = []
        self._window_start = None
        try:
            self._doc = _document(self.ctx)
            self._drawing = self._doc.doc
            self._space = self._doc.current_space().block_record_handle
            self._frame = self.ucs()
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self._sync_selection()
        self.ctx.echo(tr("Select the source text whose properties will be copied."))
        self.prompt("Select source text:")

    def ortho_applies(self):
        return False

    def _pick(self, point):
        picker = getattr(self.ctx.services, "pick_entity", None)
        return picker(point) if picker else None

    def _check_context(self):
        if (self._doc.doc is not self._drawing
                or self._doc.current_space().block_record_handle != self._space):
            raise ValueError("Continue in the original drawing and space.")

    def _sync_selection(self):
        services = self.ctx.services
        if services is None or not hasattr(services, "selection"):
            return
        services.selection = {
            entity.dxf.handle for entity in self._targets
            if getattr(entity, "is_alive", False) and entity.dxf.get("handle")
        }
        emit = getattr(getattr(services, "changed", None), "emit", None)
        if emit is not None:
            emit()

    def _ask_targets(self):
        self.prompt(
            "Select destination text(s) or window [Enter to apply] ({count} selected):",
            count=len(self._targets),
        )

    @staticmethod
    def _rect(a, b):
        ax, ay = float(a[0]), float(a[1])
        bx, by = float(b[0]), float(b[1])
        return (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))

    @staticmethod
    def _intersects(a, b):
        return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])

    def _window_texts(self, first, second):
        from .textalign import text_bounds
        from .textmatch import _current_space, _validate_entity

        window = self._rect(self._frame.to_ucs(float(first[0]), float(first[1])), self._frame.to_ucs(float(second[0]), float(second[1])))
        space = _current_space(self._doc)
        found = []
        for entity in space:
            if entity is self._source or entity.dxftype() not in ("TEXT", "MTEXT"):
                continue
            try:
                _validate_entity(self._doc, entity, space, editable=True)
                bounds = text_bounds(self._doc, entity, frame=self._frame)
            except (ValueError, ImportError, AttributeError, TypeError, ArithmeticError):
                continue
            if self._intersects(window, bounds):
                found.append(entity)
        return found

    def _add_target(self, entity):
        if entity is self._source:
            raise ValueError("The source text cannot also be a destination.")
        if any(entity is target for target in self._targets):
            self._targets = [target for target in self._targets if target is not entity]
            self.ctx.echo(tr("Destination text removed from selection."))
        else:
            self._targets.append(entity)
            self.ctx.echo(tr("Destination text added; {count} selected.", count=len(self._targets)))
        self._sync_selection()

    def on_point(self, point):
        if self._stage not in ("source", "targets", "window"):
            return
        try:
            from .textmatch import _current_space, _validate_entity

            self._check_context()
            space = _current_space(self._doc)

            if self._stage == "source":
                entity = self._pick(point)
                _validate_entity(self._doc, entity, space, editable=True)
                self._source = entity
                self._stage = "targets"
                self.ctx.echo(tr(
                    "Source text selected. Select destination texts one by one, or click empty space to start a selection window."
                ))
                self._ask_targets()
                return

            if self._stage == "window":
                selected = self._window_texts(self._window_start, point)
                before = len(self._targets)
                for entity in selected:
                    if not any(entity is target for target in self._targets):
                        self._targets.append(entity)
                added = len(self._targets) - before
                self._window_start = None
                self._stage = "targets"
                self._sync_selection()
                self.ctx.echo(tr("{count} destination text(s) added by window.", count=added))
                self._ask_targets()
                return

            entity = self._pick(point)
            if entity is not None and entity.dxftype() in ("TEXT", "MTEXT"):
                _validate_entity(self._doc, entity, space, editable=True)
                self._add_target(entity)
                self._ask_targets()
                return

            # An empty click starts a rectangular crossing selection. The next
            # click closes it; any TEXT/MTEXT whose measured bounds intersect
            # the rectangle is added to the destination set.
            self._window_start = point
            self._stage = "window"
            self.ctx.echo(tr("Specify the opposite corner of the text selection window."))
            self.prompt("Opposite corner:")
        except ValueError as exc:
            _report(self.ctx, exc)
            if self._stage == "window":
                self._window_start = None
                self._stage = "targets"
                self._ask_targets()

    def on_enter(self):
        if self._stage == "window":
            self._window_start = None
            self._stage = "targets"
            self.ctx.echo(tr("Selection window cancelled."))
            self._ask_targets()
            return
        if self._stage != "targets":
            return
        try:
            from .textmatch import match_texts

            self._check_context()
            if not self._targets:
                raise ValueError("Select at least one destination text.")
            command = match_texts(self._doc, self._source, self._targets)
            self.ctx.execute(command)
        except ValueError as exc:
            _report(self.ctx, exc)
            self._ask_targets()
            return
        self.ctx.echo(tr("Text properties matched to {count} text(s).", count=len(self._targets)))
        self._finish()

    def _finish(self):
        self._stage = "done"
        self._window_start = None
        self._sync_selection()
        self.ctx.finish()

    def on_cancel(self):
        self._finish()

    def preview_segments(self, cursor):
        if self._stage != "window" or self._window_start is None:
            return []
        try:
            a = self._frame.to_ucs(float(self._window_start[0]), float(self._window_start[1]))
            b = self._frame.to_ucs(float(cursor[0]), float(cursor[1]))
            left, bottom, right, top = self._rect(a, b)
            corners = [self._frame.to_world(x, y) for x, y in (
                (left, bottom), (right, bottom), (right, top), (left, top)
            )]
            return list(zip(corners, corners[1:] + corners[:1]))
        except (AttributeError, TypeError, ArithmeticError):
            return []
