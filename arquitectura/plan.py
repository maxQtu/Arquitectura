# SPDX-License-Identifier: GPL-3.0-or-later
"""Refresh the 2D wall outlines from current model geometry, in one undo step."""
from __future__ import annotations

import copy
import math


def _segment_key(segments, tolerance):
    """Direction-independent set for harmless float changes after transforms."""
    result = set()
    for a, b in segments:
        a = tuple(round(float(v) / tolerance) for v in a[:2])
        b = tuple(round(float(v) / tolerance) for v in b[:2])
        if a != b:
            result.add(tuple(sorted((a, b))))
    return result


def _base_segments(data):
    from .geometry import wall_solids

    half = data["thickness"] / 2
    result = []
    for low, high in wall_solids(data["length"], data["openings"]):
        points = [(low, -half), (high, -half), (high, half), (low, half)]
        result.extend(zip(points, points[1:] + points[:1]))
    return result


def clean_walls(document):
    """Return an undoable plan refresh; no edit happens while it is prepared.

    Axes and aperture dimensions stay in each INSERT's local coordinates.
    Only the displayed solid-wall edges are cached in ``outline``. The cache
    can be rebuilt after native MOVE/ROTATE/COPY from the current placements.
    """
    from . import actions
    from .editing import ReplaceWallsCommand
    from .joins import clean_outlines

    actions._check_modelspace(document)
    walls, records = [], []
    for entity in document.doc.modelspace():
        if not actions.is_wall(entity):
            continue
        data = actions._wall_data(entity)
        matrix, scale = actions._frame(entity)
        origin = matrix.transform((0, 0, 0))
        end = matrix.transform((data["length"], 0, 0))
        if not math.isclose(origin.z, 0.0, abs_tol=1e-8):
            raise ValueError("Wall cleanup requires walls in the XY plane at elevation zero.")
        key = entity.dxf.handle
        walls.append({
            "key": key,
            "start": (origin.x, origin.y),
            "end": (end.x, end.y),
            "thickness": data["thickness"] * scale,
            "openings": [dict(item, center=item["center"] * scale,
                              width=item["width"] * scale)
                         for item in data["openings"]],
        })
        records.append((key, entity, data, matrix))
    outlines = clean_outlines(walls)
    changes = []
    for key, entity, original, matrix in records:
        if not outlines[key]:
            raise ValueError("A wall is completely covered by another wall. Separate or remove the duplicate before cleanup.")
        inverse = matrix.copy()
        inverse.inverse()
        local_segments = []
        for a, b in outlines[key]:
            p = inverse.transform((a[0], a[1], 0))
            q = inverse.transform((b[0], b[1], 0))
            local_segments.append(((p.x, p.y), (q.x, q.y)))
        tolerance = max(original["length"], original["thickness"], 1.0) * 1e-9
        new_key = _segment_key(local_segments, tolerance)
        base_key = _segment_key(_base_segments(original), tolerance)
        previous_key = _segment_key(original.get("outline", _base_segments(original)), tolerance)
        if new_key == previous_key:
            continue
        data = copy.deepcopy(original)
        if new_key == base_key:
            data.pop("outline", None)
        else:
            data["outline"] = local_segments
        changes.append((entity, data))
    return ReplaceWallsCommand(document, changes, name="Clean architectural wall junctions")


def execute_with_cleanup(ctx, command):
    """Execute an architectural edit without touching wall junctions.

    Kept under the historic function name for compatibility with existing
    tools. Junction cleanup is now exclusively performed by clean_command().
    """
    ctx.execute(command)


def clean_command(ctx, *args):
    from core.i18n import tr

    try:
        if ctx.document is None:
            raise ValueError("Open a drawing first.")
        command = clean_walls(ctx.document)
        if command.changed_count:
            ctx.execute(command)
        ctx.echo(tr("Wall junctions refreshed: {count} walls changed.", count=command.changed_count))
    except ValueError as exc:
        ctx.echo(tr("Architecture: {error}", error=tr(str(exc))))
