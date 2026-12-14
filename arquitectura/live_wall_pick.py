# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve a wall face after native ERASE and Architecture auto-healing.

The host's pick/spatial cache may briefly return the detached LINE removed by
an erase reactor.  A newly restored face has a different DXF handle even when
it occupies exactly the same space.  Do not use stale entity references.
"""
from __future__ import annotations

import math


def _distance_to_segment(point, entity):
    start = entity.dxf.start
    end = entity.dxf.end
    ax, ay = float(start[0]), float(start[1])
    bx, by = float(end[0]), float(end[1])
    px, py = float(point[0]), float(point[1])
    vx, vy = bx - ax, by - ay
    length2 = vx * vx + vy * vy
    if length2 <= 1e-20:
        return math.inf
    t = max(0.0, min(1.0, ((px-ax)*vx + (py-ay)*vy) / length2))
    return math.hypot(px - (ax + t*vx), py - (ay + t*vy))


def _live(document, entity):
    if entity is None or not getattr(entity, 'is_alive', False):
        return False
    try:
        space = document.doc.modelspace()
        handle = entity.dxf.get('handle')
        return (entity.dxftype() == 'LINE' and entity.doc is document.doc
                and entity.dxf.get('owner') == space.block_record_handle
                and handle is not None and document.doc.entitydb.get(handle) is entity)
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def pick_live_wall_face(document, picked, point):
    """Return a live wall LINE or None; recover only a stale tagged wall pick.

    Recovery requires the same wall/face identity and a nearby location. Never
    replace a live pick, reinterpret an ordinary LINE, or select an unrelated
    nearby wall. These constraints keep spatial ambiguity fail-closed.
    """
    if _live(document, picked):
        return picked
    if picked is None or getattr(picked, 'dxftype', lambda: '')() != 'LINE':
        return None
    from .linework import _data
    original = _data(picked) or {}
    if original.get('type') != 'parallel_face' or not original.get('wall_id'):
        return None
    wall_id, face = original['wall_id'], original.get('face')
    try:
        distance = _distance_to_segment(point, picked)
        # Only recover a stale pick which was genuinely under the click.
        start, end = picked.dxf.start, picked.dxf.end
        length = math.hypot(float(end[0])-float(start[0]), float(end[1])-float(start[1]))
        if distance > max(1e-7, 0.01 * length):
            return None
        candidates = []
        for entity in document.doc.modelspace():
            if not _live(document, entity):
                continue
            data = _data(entity) or {}
            if (data.get('type') != 'parallel_face' or
                    data.get('wall_id') != wall_id or data.get('face') != face):
                continue
            if entity.dxf.get('layer') in document.doc.layers and document.doc.layers.get(entity.dxf.layer).is_locked():
                continue
            if _distance_to_segment(point, entity) <= distance + max(1e-7, length * 1e-8):
                candidates.append(entity)
        return candidates[0] if len(candidates) == 1 else None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
