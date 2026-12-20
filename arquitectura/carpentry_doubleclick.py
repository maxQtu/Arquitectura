# SPDX-License-Identifier: GPL-3.0-or-later
"""Identify Architecture openings and walls from picked projections."""
from __future__ import annotations
from .carpentry_models import DOORS as EXTERIOR_DOORS, WINDOW, WINDOW_STYLE, VANO_COMMAND, VANO_STYLE
from .doorstyles import WICKET_COMMAND, WICKET_STYLE


_DOOR_COMMANDS = {
    "simple": "ARCHDOOR",
    "interior": "ARCHDOOR",
    "interior_glazed": "ARCHDOORGLAZED",
    "entrance": "ARCHDOORENTRANCE",
    "entrance_fixed": "ARCHDOORENTRANCEFIXED",
    "interior_double": "ARCHDOORDOUBLE",
    "interior_double_glazed": "ARCHDOORDOUBLEGLAZED",
    "garage_sectional": "ARCHDOORGARAGE",
    WICKET_STYLE: WICKET_COMMAND,
    "sliding_interior": "ARCHDOORSLIDING",
    "sliding_interior_double": "ARCHDOORSLIDINGDOUBLE",
    "sliding_wardrobe": "ARCHDOORWARDROBE",
    "hinged_wardrobe": "ARCHDOORWARDROBE",
    "sliding_exterior": "ARCHDOOREXTERIORSLIDING",
    "elevator": "ARCHDOORELEVATOR",
    "swing_glass": "ARCHDOORSWINGGLASS",
    **{style:command for command,style in EXTERIOR_DOORS.items()},
}

_WINDOW_COMMANDS = {
    "simple": "ARCHWINDOW",
    "casement_single": "ARCHWINDOW",
    "casement_double": "ARCHWINDOWDOUBLE",
    "sliding_double": "ARCHWINDOWSLIDING",
    "sliding_floor": "ARCHWINDOWFLOOR",
    "sliding_floor_triple": "ARCHWINDOWFLOORTRIPLE",
    "casement_floor": "ARCHWINDOWFLOORCASEMENT",
    "casement_floor_single": "ARCHWINDOWFLOORSINGLE",
    "storefront": "ARCHWINDOWSTOREFRONT",
    WINDOW_STYLE:WINDOW,
    VANO_STYLE:VANO_COMMAND,
}


def command_for_opening(info: dict) -> str | None:
    if info.get("kind") == "door":
        return _DOOR_COMMANDS.get(info.get("door_style", "simple"))
    if info.get("kind") == "window":
        return _WINDOW_COMMANDS.get(info.get("window_style", "simple"))
    return None


def axis_opening_from_projection(document, entity):
    """Identify a live smart carpentry stroke by its persisted opening id.

    The visible LINE is regenerated on edits, so it cannot itself be copied.
    Do not infer IDs from adjacent geometry or accept stale/locked projections.
    """
    from .axis_scene_dxf import projection_opening_id, projection_wall_id, read_scene
    from .locking import is_locked_by_architecture
    from .visibility import is_hidden_by_architecture

    opening_id = projection_opening_id(entity)
    if not opening_id or document is None:
        return None
    try:
        doc = document.doc
        space = doc.modelspace()
        if (not entity.is_alive or entity.doc is not doc
                or entity.dxf.get('owner') != space.block_record_handle
                or doc.entitydb.get(entity.dxf.handle) is not entity
                or is_hidden_by_architecture(entity)
                or is_locked_by_architecture(entity)):
            return None
        layer = doc.layers.get(entity.dxf.get('layer', '0'))
        if layer is not None and (layer.is_locked() or layer.is_off() or layer.is_frozen()):
            return None
        scene = read_scene(doc)
        opening = scene.openings.get(opening_id)
        if opening is None or projection_wall_id(entity) != opening.wall_id:
            return None
        scene.get(opening.wall_id)  # reject an orphaned source record
        return opening
    except (ValueError, KeyError, AttributeError, TypeError):
        return None


def _wall_repeat(document, entity, point):
    """Return (command, thickness) for a tagged native wall face."""
    from .curvedjoins import find_wall_face, wall_pair_info

    if entity is None or entity.dxftype() not in ("LINE", "ARC"):
        return None
    partner = find_wall_face(document, entity, point=point)
    if partner is None:
        return None
    info = wall_pair_info(document, entity, partner)
    thickness = float(info["thickness"])
    if thickness <= 0:
        return None
    return ("ARCHCURVEDWALL" if entity.dxftype() == "ARC" else "ARCHWALL", thickness)



def _axis_wall_at_face(document, entity):
    """Find an intelligent wall from its *visible* DXF projection.

    A generated contour LINE is just a display fragment: its DXF ``LINE``
    length and its distance from the other face are not the wall geometry.
    The persisted axis scene is authoritative for both thickness and type.
    Generated door/window symbols also use LINE projections; exclude them.
    """
    import math

    from .axis_scene_dxf import (
        is_axis_projection, projection_wall_id, read_scene, selected_axis_ids,
    )

    if entity is None or not is_axis_projection(entity):
        return None
    doc = document.doc
    try:
        space = doc.modelspace()
        if (not entity.is_alive or entity.doc is not doc
                or entity.dxf.get('owner') != space.block_record_handle
                or doc.entitydb.get(entity.dxf.handle) is not entity):
            return None
        layer = doc.layers.get(entity.dxf.get('layer', '0'))
        if layer is not None and (layer.is_locked() or layer.is_off() or layer.is_frozen()):
            return None
        # Carpentry strokes are tagged as projection lines too; double-click
        # on them must not unexpectedly start a wall.
        tags = entity.get_xdata('INGECAD_ARCH_AXIS_VIEW')
        if (not tags or tags[0].value != 'axis-view-v1'
                or len(tags) >= 3 and tags[2].value == 'opening-symbol'):
            return None
        scene = read_scene(doc)
        owner = projection_wall_id(entity)
        if owner is None:
            # Documents saved by older axis versions lack an owner tag.
            # Reuse the conservative geometric disambiguation, never guess.
            ids = selected_axis_ids(scene, [entity])
            if len(ids) != 1:
                return None
            owner = ids[0]
        wall = scene.get(owner)
        thickness = float(wall.thickness)
        if not math.isfinite(thickness) or thickness <= 0:
            return None
        return wall
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def install_double_click_repeat(host) -> None:
    """Compatibility no-op for pre-0.8 callers.

    Arquitectura 0.38.17 uses ``PluginSpec.on_double_click`` instead of
    replacing ``MainWindow.on_canvas_double_click``.
    """
    return None


def install_auto_heal_erase(host) -> None:
    """Compatibility no-op for pre-0.8 callers.

    ERASE/Delete healing now runs through the official level-2 plugin reactor
    registered in :mod:`plugin_hooks`.
    """
    return None
