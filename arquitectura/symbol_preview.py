# SPDX-License-Identifier: GPL-3.0-or-later
"""Lightweight cursor outlines from the same DXF symbol builder as insertion."""
from __future__ import annotations

import math

from ezdxf.layouts import VirtualLayout


def _dash_path(points, dash, gap):
    drawing, remaining = True, dash
    result = []
    for start, end in zip(points, points[1:]):
        length = math.dist(start, end)
        if length <= 1e-12:
            continue
        u = ((end[0] - start[0]) / length, (end[1] - start[1]) / length)
        done = 0.0
        while done < length - 1e-12:
            step = min(remaining, length - done)
            if drawing and step > 1e-12:
                result.append(((start[0] + u[0] * done, start[1] + u[1] * done),
                               (start[0] + u[0] * (done + step), start[1] + u[1] * (done + step))))
            done += step
            remaining -= step
            if remaining <= 1e-12:
                drawing = not drawing
                remaining = dash if drawing else gap
    return result


def symbol_segments(data, center, u, n):
    """World segments, including dashed swing/projection, without document writes."""
    from .doorstyles import LINETYPE_NAME, LINETYPE_PATTERN
    from .linework import _draw_symbol

    layout = VirtualLayout()
    _draw_symbol(layout, data)
    result = []
    primitives = []
    for entity in layout:
        primitives.extend(entity.virtual_entities() if entity.dxftype() == "LWPOLYLINE" else (entity,))
    for entity in primitives:
        if entity.dxftype() == "LINE":
            points = [tuple(entity.dxf.start)[:2], tuple(entity.dxf.end)[:2]]
        elif entity.dxftype() == "ARC":
            start = math.radians(entity.dxf.start_angle)
            sweep = math.radians((entity.dxf.end_angle - entity.dxf.start_angle) % 360)
            steps = max(12, math.ceil(sweep / (math.pi / 64)))
            cx, cy, _z = entity.dxf.center
            radius = entity.dxf.radius
            points = [(cx + radius * math.cos(start + sweep * i / steps),
                       cy + radius * math.sin(start + sweep * i / steps)) for i in range(steps + 1)]
        else:
            continue
        if entity.dxf.get("linetype") == LINETYPE_NAME:
            factor = entity.dxf.get("ltscale", 1.0)
            segments = _dash_path(points, LINETYPE_PATTERN[1] * factor, -LINETYPE_PATTERN[2] * factor)
        else:
            segments = list(zip(points, points[1:]))
        for a, b in segments:
            result.append(tuple((center[0] + u[0] * p[0] + n[0] * p[1],
                                 center[1] + u[1] * p[0] + n[1] * p[1]) for p in (a, b)))
    return result
