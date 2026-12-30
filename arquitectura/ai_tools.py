# SPDX-License-Identifier: GPL-3.0-or-later
"""Tools Arquitectura offers IngeCAD's AI assistant and MCP bridge.

Registered through ``PluginSpec.ai_tools`` (plugin contract level 3) when
the host provides it; on an older IngeCAD without ``AiTool`` the plugin
simply registers nothing extra and keeps working as before.

Handlers receive a ``PluginContext`` (``ctx.document``, ``ctx.execute``)
and return a JSON-able dict.  Coordinates and wall thickness are in
drawing units (metres in the usual Arquitectura drawings); heights,
lengths and areas reported back are in metres / square metres.
"""
from __future__ import annotations

import math

try:  # IngeCAD >= 0.8.1 (contract level 3)
    from core.plugins import AiTool as _AiTool

    import inspect as _inspect

    # A host whose AiTool is not the real dataclass (older IngeCAD, test
    # doubles) gets no assistant tools instead of a broken activation.
    AiTool = _AiTool if "name" in _inspect.signature(_AiTool).parameters \
        else None
except Exception:  # older host: no assistant tools, plugin unaffected
    AiTool = None

try:
    from core.ai.tools import ToolError
except Exception:  # pragma: no cover - older host / test doubles
    class ToolError(Exception):
        """A call that cannot be done; its text goes back to the model."""


def _document(ctx):
    document = getattr(ctx, "document", None)
    if document is None or getattr(document, "doc", None) is None:
        raise ToolError("No drawing is open. Open a drawing first.")
    return document


def _factor(document):
    from .annotations import unit_factor

    return unit_factor(document)


def _scene(document):
    from .axis_scene_dxf import read_scene

    try:
        return read_scene(document.doc)
    except Exception as exc:
        raise ToolError(f"The Arquitectura wall data cannot be read: {exc}") from exc


def _project(document):
    from .project_levels import read_project

    try:
        return read_project(document)
    except Exception:
        return None


def _rooms(document):
    """(entity, data) for every Arquitectura room boundary in Model space."""
    from . import actions

    out = []
    for entity in document.doc.modelspace():
        if not getattr(entity, "is_alive", False):
            continue
        try:
            if not entity.has_xdata(actions.APPID):
                continue
        except Exception:
            continue
        data = actions._data(entity)
        if data and data.get("type") == "room":
            out.append((entity, data))
    return out


def _room_area(entity, data):
    from .roomassoc import _measure

    try:
        return _measure(entity, data)
    except Exception:
        return None


def _level_name(document, project, point, key=None, ring=None):
    """Level a point/footprint belongs to, or None when not resolvable."""
    if project is None or not project.levels:
        return None
    try:
        from .level_zones import Resolver, Scope, SpatialObject

        resolver = Resolver(document, Scope(), project=project)
        if ring:
            assignment = resolver.resolve(
                SpatialObject(key or "", "", (tuple(ring),)))
        else:
            assignment = resolver.point(point)
        if assignment.level_id:
            for level in project.levels:
                if level.id == assignment.level_id:
                    return level.name
    except Exception:
        return None
    return None


def _counts(document, scene):
    openings = list(scene.openings.values())
    try:
        from .pillar_elevations import read_pillars

        pillars = len(list(read_pillars(document.doc.modelspace())))
    except Exception:
        pillars = 0
    return {
        "walls": len(scene.walls),
        "openings": len(openings),
        "doors": sum(1 for o in openings if getattr(o, "kind", "") == "door"),
        "windows": sum(1 for o in openings if getattr(o, "kind", "") == "window"),
        "pillars": pillars,
        "rooms": len(_rooms(document)),
    }


def project_info(ctx):
    """Levels with elevations, and how much Arquitectura data there is."""
    document = _document(ctx)
    scene = _scene(document)
    project = _project(document)
    levels = []
    if project is not None:
        blocks = {b.id: b.name for b in project.blocks}
        for level in sorted(project.levels,
                            key=lambda l: (l.elevation_m, l.name.casefold())):
            levels.append({
                "name": level.name,
                "kind": level.kind,
                "elevation_m": round(level.elevation_m, 3),
                "absolute_elevation_m": round(project.absolute(level), 3),
                "height_m": round(level.height_m, 3),
                "slab_m": round(level.slab_m, 3),
                "blocks": [blocks.get(b, b) for b in level.blocks],
            })
    return {
        "levels": levels,
        "counts": _counts(document, scene),
        "metres_per_drawing_unit": _factor(document),
        "note": ("Coordinates and thickness in these tools are drawing "
                 "units; lengths, heights and areas are metres."),
    }


def list_rooms(ctx, limit=100):
    """Rooms with name, level (when resolvable) and area in m²."""
    document = _document(ctx)
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        raise ToolError("limit must be an integer.")
    if limit < 1:
        raise ToolError("limit must be 1 or more.")
    limit = min(limit, 500)
    project = _project(document)
    rooms = []
    for entity, data in _rooms(document):
        area = _room_area(entity, data)
        centre = None
        try:
            points = [tuple(p[:2]) for p in entity.vertices_in_wcs()]
            if points:
                centre = (sum(p[0] for p in points) / len(points),
                          sum(p[1] for p in points) / len(points))
        except Exception:
            pass
        rooms.append({
            "name": str(data.get("label") or "Estancia"),
            "level": (_level_name(document, project, centre)
                      if centre else None),
            "area_m2": round(area, 2) if area is not None else None,
            "handle": str(entity.dxf.handle),
        })
    rooms.sort(key=lambda r: (r["level"] or "", r["name"].casefold()))
    return {"rooms": rooms[:limit], "total": len(rooms),
            "truncated": len(rooms) > limit}


def list_walls(ctx, limit=100):
    """Smart walls: id, level, length, thickness, height and endpoints."""
    document = _document(ctx)
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        raise ToolError("limit must be an integer.")
    if limit < 1:
        raise ToolError("limit must be 1 or more.")
    limit = min(limit, 500)
    scene = _scene(document)
    project = _project(document)
    factor = _factor(document)
    from .axis_walls import AxisWall

    walls = []
    for wall in scene.walls:
        if isinstance(wall, AxisWall):
            start, end = wall.start, wall.end
            length = math.dist(start, end)
            ring = wall.quad()
            entry = {
                "id": wall.wall_id,
                "kind": "straight",
                "start": [round(start[0], 3), round(start[1], 3)],
                "end": [round(end[0], 3), round(end[1], 3)],
                "length_m": round(length * factor, 3),
            }
        else:  # curved wall
            ring = wall.polygon()
            entry = {
                "id": wall.wall_id,
                "kind": "curved",
                "center": [round(wall.center[0], 3), round(wall.center[1], 3)],
                "radius_m": round(wall.radius * factor, 3),
                "length_m": round(abs(wall.sweep) * wall.radius * factor, 3),
            }
        entry["thickness_m"] = round(wall.thickness * factor, 3)
        entry["height_m"] = wall.height_m
        entry["layer"] = wall.layer
        entry["level"] = _level_name(
            document, project, None, key="wall:" + wall.wall_id, ring=ring)
        walls.append(entry)
    return {"walls": walls[:limit], "total": len(walls),
            "truncated": len(walls) > limit}


def _number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise ToolError(f"{name} must be a finite number.")
    return float(value)


def create_wall(ctx, x1, y1, x2, y2, thickness, height_m=None, level=None):
    """Create one straight smart wall on its centreline.

    ``thickness`` is in drawing units; ``height_m`` (optional) makes it a
    partition of that height in metres, otherwise it rises to the level
    height like a wall drawn by hand.  ``level`` (optional) is a level
    name from arquitectura_project_info and assigns the wall to it.
    """
    document = _document(ctx)
    start = (_number(x1, "x1"), _number(y1, "y1"))
    end = (_number(x2, "x2"), _number(y2, "y2"))
    thickness = _number(thickness, "thickness")
    if thickness <= 0:
        raise ToolError("thickness must be positive (drawing units, "
                        "usually metres: 0.25 for a 25 cm wall).")
    length = math.dist(start, end)
    if length <= 1e-9:
        raise ToolError("The wall start and end points are the same.")
    if height_m is not None:
        height_m = _number(height_m, "height_m")
        if not 0.10 <= height_m <= 50.0:
            raise ToolError("height_m must be between 0.10 and 50 metres.")

    level_obj = None
    if level is not None:
        project = _project(document)
        if project is None or not project.levels:
            raise ToolError("This drawing has no Arquitectura levels, so "
                            "the wall cannot be assigned to one. Call "
                            "without level, or set levels up first.")
        matches = [l for l in project.levels
                   if l.name.casefold() == str(level).casefold()]
        if not matches:
            names = ", ".join(sorted({l.name for l in project.levels}))
            raise ToolError(f"There is no level called {level!r}. "
                            f"Levels here: {names}.")
        if len({l.id for l in matches}) > 1:
            raise ToolError(f"More than one block has a level called "
                            f"{level!r}; create the wall without level "
                            "and assign it by hand.")
        level_obj = matches[0]

    from .axis_commands import AxisWallEdit

    before = {w.wall_id for w in _scene(document).walls}
    try:
        ctx.execute(AxisWallEdit(document, [(start, end)], thickness,
                                 height_m=height_m))
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(f"The wall could not be created: {exc}") from exc

    scene = _scene(document)
    new = [w for w in scene.walls if w.wall_id not in before]
    wall = new[0] if new else None

    if level_obj is not None and wall is not None:
        # Manual level assignment, same record the zones dialog writes;
        # it joins the assistant's single undo step with the wall.
        try:
            from .level_zones import (ChangeOverride, Scope, SpatialObject,
                                      object_signature)

            signature = object_signature(SpatialObject(
                "wall:" + wall.wall_id, "", (wall.quad(),)))
            ctx.execute(ChangeOverride(document, Scope(),
                                       "wall:" + wall.wall_id,
                                       level_obj.id, signature=signature))
        except Exception as exc:
            raise ToolError(
                f"The wall was created but could not be assigned to "
                f"level {level_obj.name!r}: {exc}") from exc

    factor = _factor(document)
    return {
        "created": True,
        "id": wall.wall_id if wall else None,
        "start": [start[0], start[1]],
        "end": [end[0], end[1]],
        "length_m": round(length * factor, 3),
        "thickness_m": round(thickness * factor, 3),
        "height_m": height_m,
        "level": level_obj.name if level_obj else None,
    }


def _tools():
    if AiTool is None:
        return ()
    number = {"type": "number"}
    return (
        AiTool(
            "arquitectura_project_info",
            "Arquitectura project summary for this drawing: its levels "
            "(name, kind, floor elevation and clear height in metres) and "
            "how many smart walls, openings (doors/windows), pillars and "
            "rooms it contains. Call this first to learn the levels and "
            "the drawing units before creating anything.",
            project_info),
        AiTool(
            "arquitectura_list_rooms",
            "List the Arquitectura rooms in this drawing with name, level "
            "(when it can be resolved) and floor area in square metres.",
            list_rooms,
            {"limit": {"type": "integer",
                       "description": "Maximum rooms to return (default 100)."}}),
        AiTool(
            "arquitectura_list_walls",
            "List the Arquitectura smart walls: id, level (when it can be "
            "resolved), length and thickness in metres, partition height "
            "in metres (null = rises to the level height) and centreline "
            "endpoints in drawing units.",
            list_walls,
            {"limit": {"type": "integer",
                       "description": "Maximum walls to return (default 100)."}}),
        AiTool(
            "arquitectura_create_wall",
            "Create one straight Arquitectura smart wall along the "
            "centreline from (x1, y1) to (x2, y2). Coordinates and "
            "thickness are in drawing units (usually metres, so "
            "thickness 0.25 is a 25 cm wall). Optional height_m makes "
            "it a partition of that height in metres; without it the "
            "wall rises to the level height. Optional level is a level "
            "name from arquitectura_project_info. The wall is a real "
            "editable smart wall: it joins neighbours, takes doors and "
            "windows, and appears in automatic views and the IngeTrazo "
            "export. One undo (U) removes it.",
            create_wall,
            {"x1": number, "y1": number, "x2": number, "y2": number,
             "thickness": number,
             "height_m": {"type": "number",
                          "description": "Partition height in metres."},
             "level": {"type": "string",
                       "description": "Level name to assign the wall to."}},
            ("x1", "y1", "x2", "y2", "thickness"),
            mutates=True),
    )


AI_TOOLS = _tools()
