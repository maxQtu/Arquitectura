# SPDX-License-Identifier: GPL-3.0-or-later
"""Rotate an independent TEXT or MTEXT to a selected LINE direction."""
from __future__ import annotations

import math

from core.commands import Command
from core.i18n import tr
from tools.base import Tool

from .tools import _document, _report
from .textmatch import _validate_entity, _current_space


def line_angle(document, line):
    """Return the line orientation in degrees, preserving its DXF direction."""
    space = _current_space(document)
    if line is None or not getattr(line, 'is_alive', False) or line.dxftype() != 'LINE':
        raise ValueError('Select a LINE as the alignment reference.')
    handle = line.dxf.get('handle')
    if (line.doc is not document.doc or line.dxf.get('owner') != space.block_record_handle
            or not handle or document.doc.entitydb.get(handle) is not line):
        raise ValueError('Select a LINE in the current drawing space.')
    start, end = line.dxf.start, line.dxf.end
    dx, dy = float(end.x - start.x), float(end.y - start.y)
    if not all(math.isfinite(v) for v in (dx, dy)) or math.hypot(dx, dy) < 1e-10:
        raise ValueError('The reference LINE has no valid direction.')
    return math.degrees(math.atan2(dy, dx)) % 360.0


class RotateTextToLineCommand(Command):
    name = 'Girar texto a linea'
    needs_regen = True

    def __init__(self, document, text, line):
        space = _current_space(document)
        _validate_entity(document, text, space, editable=True)
        self.handle = text.dxf.handle
        self.angle = line_angle(document, line)
        self.before_rotation = text.dxf.get('rotation') if text.dxf.hasattr('rotation') else None
        # MTEXT text_direction takes precedence over rotation in DXF renderers.
        self.before_direction = (text.dxf.get('text_direction')
                                 if text.dxftype() == 'MTEXT' and text.dxf.hasattr('text_direction')
                                 else None)
        self.is_mtext = text.dxftype() == 'MTEXT'

    def _entity(self, document):
        entity = document.doc.entitydb.get(self.handle)
        if entity is None or not entity.is_alive or entity.dxftype() not in ('TEXT', 'MTEXT'):
            raise ValueError('The original text is no longer available.')
        return entity

    def do(self, document):
        entity = self._entity(document)
        if self.is_mtext:
            entity.dxf.discard('text_direction')
        entity.dxf.rotation = self.angle
        document.dirty = True

    def undo(self, document):
        entity = self._entity(document)
        if self.before_rotation is None:
            entity.dxf.discard('rotation')
        else:
            entity.dxf.rotation = self.before_rotation
        if self.is_mtext:
            if self.before_direction is None:
                entity.dxf.discard('text_direction')
            else:
                entity.dxf.text_direction = self.before_direction
        document.dirty = True


class RotateTextToLineTool(Tool):
    entity_picker = True
    wants_selection = False

    def start(self):
        self.name = 'ARCHTEXTTOLINE'
        self._text = None
        self._stage = 'text'
        try:
            self._doc = _document(self.ctx)
            self._drawing = self._doc.doc
            self._space = self._doc.current_space().block_record_handle
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt('Selecciona el texto que quieres girar:')

    def ortho_applies(self):
        return False

    def on_point(self, point):
        try:
            if (self._doc is not _document(self.ctx) or self._drawing is not self._doc.doc
                    or self._doc.current_space().block_record_handle != self._space):
                raise ValueError('Continue in the original drawing and space.')
            picker = getattr(self.ctx.services, 'pick_entity', None)
            entity = picker(point) if picker else None
            if self._stage == 'text':
                _validate_entity(self._doc, entity, _current_space(self._doc), editable=True)
                self._text = entity
                self._stage = 'line'
                self.prompt('Selecciona la linea de referencia:')
                return
            command = RotateTextToLineCommand(self._doc, self._text, entity)
            self.ctx.execute(command)
            self.ctx.echo(tr('Texto girado a la direccion de la linea.'))
            self.ctx.finish()
        except ValueError as exc:
            _report(self.ctx, exc)
            self.prompt('Selecciona la linea de referencia:' if self._stage == 'line'
                        else 'Selecciona el texto que quieres girar:')

    def on_cancel(self):
        self.ctx.finish()

    def on_enter(self):
        self.ctx.finish()
