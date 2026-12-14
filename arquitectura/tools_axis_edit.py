# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive axis wall move/delete without touching generated LINE faces."""
from __future__ import annotations
from core.i18n import tr
from tools.base import Tool
from .axis_commands import AxisWallChange, pick_axis_wall
from .axis_scene_dxf import read_scene
from .tools import _document, _report
from .geometry import point2
from .wall_preview_cache import WallPreviewCache


class AxisWallEditTool(Tool):
    delete = False

    def start(self):
        self.name = 'ARCHAXISDELETE' if self.delete else 'ARCHAXISMOVE'
        self._stage = 'select'
        self._preview_cache = WallPreviewCache()
        self.last_point = None
        try:
            from .actions import _check_modelspace
            self._doc = _document(self.ctx)
            _check_modelspace(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt('Haz clic en el muro inteligente que quieres modificar:')

    def on_point(self, point):
        try:
            p = point2(point)
            if self._stage == 'select':
                scene = read_scene(self._doc.doc)
                key = pick_axis_wall(scene, p)
                if key is None:
                    raise ValueError('No hay un muro inteligente bajo ese punto.')
                self._key = key
                self._anchor = p
                if self.delete:
                    self.ctx.execute(AxisWallChange(self._doc, key, delete=True))
                    self.ctx.echo(tr('Muro eliminado; encuentros regenerados.'))
                    self.ctx.finish()
                    return
                self._stage = 'destination'
                self.last_point = p
                self.prompt('Indica el punto de destino del muro:')
                return
            dx,dy = p[0]-self._anchor[0],p[1]-self._anchor[1]
            self.ctx.execute(AxisWallChange(self._doc, self._key, move=(dx,dy)))
            self.ctx.echo(tr('Muro desplazado; encuentros regenerados.'))
            self.ctx.finish()
        except (ValueError, KeyError) as exc:
            _report(self.ctx, exc)

    def on_enter(self):
        self.ctx.finish()

    def preview_segments(self, cursor):
        if self._stage != 'destination':
            return []
        try:
            from .axis_walls import AxisWall
            scene = self._preview_cache.read(self._doc.doc)
            original = scene.get(self._key)
            p = point2(cursor)
            dx,dy = p[0]-self._anchor[0],p[1]-self._anchor[1]
            moved = AxisWall(original.wall_id,
                             (original.start[0]+dx, original.start[1]+dy),
                             (original.end[0]+dx,original.end[1]+dy),
                             original.thickness,original.layer, height_m=original.height_m)
            return list(self._preview_cache.preview(scene, moved))
        except (ValueError,KeyError):
            return []


class AxisWallMoveTool(AxisWallEditTool):
    pass


class AxisWallDeleteTool(AxisWallEditTool):
    delete = True
