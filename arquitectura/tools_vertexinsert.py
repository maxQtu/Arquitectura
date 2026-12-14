# SPDX-License-Identifier: GPL-3.0-or-later
"""Three-click native tool: contour, segment, new vertex."""
from __future__ import annotations
from core.i18n import tr
from tools.base import Tool
from .tools import _document, _report
from .actions import _check_modelspace
from .vertexinsert import source_rows, closest_segment, point2, InsertPolylineVertex
from .polygonfill import record, reference, TYPE_FILL


class AddVertexTool(Tool):
    entity_picker = True

    def start(self):
        self.name = 'ARCHADDVERTEX'
        self._stage = 'select'
        self._entity = None
        self._segment = None
        self._anchor = None
        self.last_point = None
        try:
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt('Añadir vértice: selecciona un polígono o polilínea:')

    def ortho_applies(self):
        return False

    def on_cancel(self):
        self.ctx.finish()

    def on_point(self, point):
        try:
            if self._stage == 'select':
                picker = getattr(self.ctx.services, 'pick_entity', None)
                entity = picker(point) if picker else None
                if entity is not None and entity.dxftype() == "HATCH":
                    metadata = record(entity)
                    if metadata and metadata.get("type") == TYPE_FILL:
                        entity = self._doc.doc.entitydb.get(reference(entity))
                source_rows(entity)
                self._entity = entity
                self.entity_picker = False
                self._stage = 'edge'
                self.prompt('Haz clic sobre el tramo donde quieres añadir el vértice:')
            elif self._stage == 'edge':
                self._segment, self._anchor = closest_segment(self._entity, point)
                self._stage = 'place'
                self.last_point = self._anchor
                self.prompt('Marca la posición del nuevo vértice:')
            elif self._stage == 'place':
                self.ctx.execute(InsertPolylineVertex(self._doc, self._entity, self._segment, point2(point)))
                self.ctx.echo(tr('Vértice añadido. El contorno y su relleno asociado están actualizados.'))
                self.ctx.finish()
        except ValueError as exc:
            _report(self.ctx, exc)

    def preview_segments(self, cursor):
        if self._stage != 'place' or self._entity is None:
            return []
        try:
            rows = source_rows(self._entity)
            p = point2(cursor)
            a = rows[self._segment]
            b = rows[(self._segment + 1) % len(rows)]
            return [(a[:2], p), (p, b[:2])]
        except (ValueError, TypeError, IndexError):
            return []
