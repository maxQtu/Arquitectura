# SPDX-License-Identifier: GPL-3.0-or-later
"""Immutable geometry for a non-destructive wall-grip drag preview.

A UI adapter may draw ``segments`` as a transient overlay. Nothing here
writes DXF, changes the host selection or adds an undo entry.
"""
from __future__ import annotations

from dataclasses import dataclass
from .axis_walls import AxisWall, CurvedAxisWall
from .axis_scene import WallScene

START = 'axis-wall-start'
CENTER = 'axis-wall-center'
END = 'axis-wall-end'


@dataclass(frozen=True)
class AxisDragFrame:
    wall_id: str
    role: str
    target: tuple[float, float]
    segments: tuple
    axis_start: tuple[float, float]
    axis_end: tuple[float, float]


def candidate_wall(wall: AxisWall, role: str, target) -> AxisWall:
    if isinstance(wall, CurvedAxisWall):
        raise ValueError('Arc endpoint grips are not supported yet')
    point = (float(target[0]), float(target[1]))
    if role == START:
        a, b = point, wall.end
    elif role == END:
        a, b = wall.start, point
    elif role == CENTER:
        center = ((wall.start[0] + wall.end[0]) / 2,
                  (wall.start[1] + wall.end[1]) / 2)
        dx, dy = point[0] - center[0], point[1] - center[1]
        a = wall.start[0] + dx, wall.start[1] + dy
        b = wall.end[0] + dx, wall.end[1] + dy
    else:
        raise ValueError('Unknown wall grip role')
    # AxisWall rejects infinite or degenerate geometry before any projection.
    return AxisWall(wall.wall_id, a, b, wall.thickness, wall.layer,
                    wall.color, wall.linetype, wall.lineweight, height_m=wall.height_m, next_slab=wall.next_slab)


def preview_frame(scene: WallScene, wall_id: str, role: str, target, *, cache=None) -> AxisDragFrame:
    candidate = candidate_wall(scene.get(wall_id), role, target)
    lines = (scene.preview(replacements={wall_id: candidate}) if cache is None
             else cache.preview(scene, candidate))
    return AxisDragFrame(wall_id, role, (float(target[0]), float(target[1])),
                         tuple(lines), candidate.start, candidate.end)
