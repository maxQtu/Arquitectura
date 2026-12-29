# SPDX-License-Identifier: GPL-3.0-or-later
"""Native IngeCAD grips for axis-based walls, without editing projected faces.

The LINE grip handler is shared with legacy architectural wall faces. Only
XDATA-marked axis projections are handled here; every other LINE is delegated.
"""
from __future__ import annotations
from .textos import _t

from .axis_commands import AxisWallGripChange
from .axis_walls import CurvedAxisWall
from .axis_drag_preview import preview_frame
from .wall_preview_cache import WallPreviewCache
from .axis_scene_dxf import (
    is_axis_projection, read_scene, selected_axis_ids, projection_wall_id,
    projection_opening_id,
)

START = 'axis-wall-start'
CENTER = 'axis-wall-center'
END = 'axis-wall-end'
_ROLES = (START, CENTER, END)


def _is_carpentry_stroke(entity):
    """Opening-symbol stroke: it carries the host wall id, but selecting
    the carpentry must not show (or drag) the wall's green grips."""
    return projection_opening_id(entity) is not None


def _wall(entity, scene=None):
    if not is_axis_projection(entity):
        return None
    doc = entity.doc
    if doc is None or not entity.is_alive:
        return None
    if scene is None:
        scene = read_scene(doc)
    owner = projection_wall_id(entity)
    if owner is not None:
        try:
            return scene.get(owner)
        except KeyError:
            raise ValueError(_t('Contorno de muro sin eje correspondiente: ') + owner) from None
    ids = selected_axis_ids(scene, [entity])
    if len(ids) != 1:
        raise ValueError('El contorno no identifica un unico muro')
    return scene.get(ids[0])


class AxisWallGripHandler:
    """Return axis endpoints and midpoint for any non-ambiguous wall face."""

    def __init__(self, legacy, on_preview=None):
        self.legacy = legacy
        # Optional drawing callback supplied by a host UI adapter. The core
        # IngeCAD 0.8 grip API does not itself expose an overlay painter.
        self.on_preview = on_preview
        self.last_preview = None
        self._active_entity = None
        self._preview_cache = WallPreviewCache()

    def cancel_preview(self):
        """Discard a pending frame; call this on drag cancellation."""
        self.last_preview = None
        self._active_entity = None
        self._preview_cache.clear()
        if self.on_preview is not None:
            self.on_preview(None)

    def preview(self, entity, role, point):
        """Calculate current full-junction outline without altering the DXF."""
        if not is_axis_projection(entity) or _is_carpentry_stroke(entity):
            return None
        if entity.doc is None or not entity.is_alive:
            return None
        scene = self._preview_cache.read(entity.doc)
        wall = _wall(entity, scene)
        if wall is None:
            return None
        return preview_frame(scene, wall.wall_id, role, point, cache=self._preview_cache)

    def grips(self, entity):
        if not is_axis_projection(entity):
            return self.legacy.grips(entity)
        if _is_carpentry_stroke(entity):
            return []  # carpentry selection: no host-wall grips
        try:
            if entity.doc is None or not entity.is_alive:
                return []
            wall = _wall(entity, self._preview_cache.read(entity.doc))
        except (ValueError, KeyError):
            # Do not expose the native LINE grips on an unresolvable face:
            # changing it would make it inconsistent with saved axis data.
            return []
        if wall is None:
            return []
        if isinstance(wall, CurvedAxisWall):
            return []  # Curved arc grips will use an arc-specific editing adapter.
        a, b = wall.start, wall.end
        mid = ((a[0]+b[0])/2, (a[1]+b[1])/2)
        return [(*a, START), (*mid, CENTER), (*b, END)]

    def move(self, entity, index, role, point):
        if not is_axis_projection(entity):
            return self.legacy.move(entity, index, role, point)
        if _is_carpentry_stroke(entity):
            return True  # claimed, but a carpentry stroke never drags its wall
        # Called repeatedly by IngeCAD while dragging: reuse proven static
        # contours but keep the authoritative scene untouched.
        # An optional UI adapter can paint this frame in a transient overlay.
        try:
            frame = self.preview(entity, role, point)
        except (ValueError, KeyError):
            # An invalid destination leaves the previous valid frame in place.
            return True
        if frame is not None:
            self.last_preview = frame
            self._active_entity = entity
            if self.on_preview is not None:
                self.on_preview(frame)
        return True

    def drop(self, ctx, entity, index, role, point):
        if not is_axis_projection(entity):
            return self.legacy.drop(ctx, entity, index, role, point)
        if _is_carpentry_stroke(entity):
            return None
        self.cancel_preview()
        if role not in _ROLES or ctx is None or getattr(ctx, 'document', None) is None:
            return None
        try:
            wall = _wall(entity)
            if wall is None:
                return None
            return AxisWallGripChange(ctx.document, wall.wall_id, role, point)
        except (ValueError, KeyError):
            return None
