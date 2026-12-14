# SPDX-License-Identifier: GPL-3.0-or-later
"""Turn native texts toward the drawing's positive X axis in one undo step."""
from __future__ import annotations

import math

from core import annotative
from core.commands import Command
from core.i18n import tr
from tools.base import Tool

from .textmatch import _current_space, _validate_text_ownership
from .tools import _document, _report


def _horizontal_attributes(entity):
    """Return only the fields needed to turn a text about its own anchor."""
    normal = entity.dxf.get('extrusion', (0., 0., 1.))
    if (not all(math.isfinite(v) for v in normal)
            or math.hypot(normal[0], normal[1]) > 1e-9 or abs(normal[2]) < 1e-9):
        raise ValueError('The selected text is outside the drawing plane.')

    if entity.dxftype() == 'TEXT':
        target = 0. if normal[2] > 0 else 180.
        _, anchor, end = entity.get_placement()
        if end is not None:
            # Aligned and Fit take their direction and length from two points.
            delta = end - anchor
            angle = math.degrees(math.atan2(delta.y, delta.x))
            length = math.hypot(delta.x, delta.y)
            if (not all(math.isfinite(v) for v in (*anchor, *end, length))
                    or length < 1e-12 or abs(delta.z) > 1e-9):
                raise ValueError('The selected text has invalid alignment points.')
            if abs(math.remainder(angle - target, 360.)) <= 1e-9:
                return {}
            return {'align_point': (anchor.x + math.copysign(length, normal[2]), anchor.y, end.z),
                    'rotation': target}
        angle = entity.dxf.get('rotation', 0.)
    else:
        columns = getattr(entity, '_columns', None)
        if columns is not None and (columns.linked_columns or columns.linked_handles):
            raise ValueError('Linked MTEXT columns cannot be rotated as independent texts.')
        target = 0.
        angle = entity.get_rotation()
        if entity.dxf.hasattr('text_direction'):
            direction = entity.dxf.text_direction
            length = math.hypot(*direction)
            if not math.isfinite(length) or length < 1e-12:
                raise ValueError('The selected text has an invalid direction.')
            horizontal = (length, 0., 0.)
            if direction.isclose(horizontal) and direction.x > 0.:
                return {}
            attrs = {'text_direction': horizontal}
            if entity.dxf.hasattr('rotation'):
                attrs['rotation'] = target
            return attrs

    if not math.isfinite(angle):
        raise ValueError('The selected text has an invalid direction.')
    return {} if abs(math.remainder(angle - target, 360.)) <= 1e-9 else {'rotation': target}


class HorizontalTextsCommand(Command):
    name = 'ARCHTEXTHORIZONTAL'
    needs_regen = True

    def __init__(self, document, space, edits):
        self._drawing = document.doc
        self._space = space
        self.edits = tuple((entity, attrs, {name: entity.dxf.get(name) for name in attrs})
                           for entity, attrs in edits)

    @staticmethod
    def _write(entity, attrs):
        for name, value in attrs.items():
            if value is None:
                entity.dxf.discard(name)
            else:
                entity.dxf.set(name, value)

    def _apply(self, document, *, undo=False):
        if document.doc is not self._drawing:
            raise ValueError('Continue in the original drawing and space.')
        for entity, _, _ in self.edits:
            _validate_text_ownership(document, entity, self._space, editable=not undo)

        applied = []
        try:
            for entity, after, before in self.edits:
                attrs, revert = (before, after) if undo else (after, before)
                applied.append((entity, revert))
                self._write(entity, attrs)
        except Exception:
            for entity, revert in reversed(applied):
                self._write(entity, revert)
            raise
        document.dirty = True

    def do(self, document):
        self._apply(document)

    def undo(self, document):
        self._apply(document, undo=True)


class HorizontalTextsTool(Tool):
    wants_selection = True

    def start(self):
        self.name = 'ARCHTEXTHORIZONTAL'
        try:
            self._doc = _document(self.ctx)
            self._space = _current_space(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()

    def selection_prompt(self):
        return tr('Select texts to rotate horizontally (Enter when done):')

    def on_selection(self, entities):
        try:
            document = _document(self.ctx)
            space = _current_space(document)
            if document is not self._doc or space is not self._space:
                raise ValueError('Continue in the original drawing and space.')

            texts = dict.fromkeys(e for e in entities if e.dxftype() in ('TEXT', 'MTEXT'))
            if not texts:
                self.ctx.echo(tr('No text objects selected.'))
                return

            edits = []
            editable = 0
            scale = annotative.current_scale(document.doc) if space.is_modelspace else None
            show_all = annotative.all_visible(space)
            for entity in texts:
                try:
                    _validate_text_ownership(document, entity, space, editable=True)
                    if annotative.representation_for(entity, scale, show_all) is not None:
                        raise ValueError('Select texts displayed at their default annotation representation.')
                    attrs = _horizontal_attributes(entity)
                except ValueError as exc:
                    _report(self.ctx, exc)
                    continue
                editable += 1
                if attrs:
                    edits.append((entity, attrs))

            if edits:
                self.ctx.execute(HorizontalTextsCommand(document, space, edits))
                self.ctx.echo(tr('{count} text(s) rotated horizontally.', count=len(edits)))
            elif editable:
                self.ctx.echo(tr('The selected texts are already horizontal.'))
        except ValueError as exc:
            _report(self.ctx, exc)
        finally:
            self.ctx.finish()
