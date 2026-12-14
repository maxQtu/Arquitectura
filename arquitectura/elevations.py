# SPDX-License-Identifier: GPL-3.0-or-later
"""Automatic 2D elevations derived from straight Architecture walls."""
from __future__ import annotations

import math

from core.commands import Command
from core import actions as cad_actions
from ezdxf.entities import Line

from .actions import _check_modelspace
from .annotations import unit_factor
from .building_defaults import STOREY_HEIGHT_M
from .linework import is_line_opening, line_opening_info


ELEVATION_LAYER = "ARQ-ALZADOS"
ELEVATION_COLOR = 153
OPENING_HEAD_M = 2.20
WINDOW_SILL_M = 1.10
WINDOW_HEIGHT_M = 1.10


def _point2(value):
    try:
        x, y = float(value[0]), float(value[1])
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError("Choose a valid elevation insertion point.") from exc
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError("Choose a valid elevation insertion point.")
    return x, y


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _delta(a, b):
    return a[0] - b[0], a[1] - b[1]


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _metres(document, value):
    factor = unit_factor(document)
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError("Drawing units are invalid for elevation generation.")
    return float(value) / factor


def _is_full_height_window(info):
    style = str(info.get("window_style", "simple")).lower()
    return "floor" in style or style == "storefront"


def _opening_levels(document, info):
    if info.get('kind') in ('door', 'window') and (info.get('sill_m') is not None or info.get('height_m') is not None):
        from .opening_levels import resolved_levels
        sill, height = resolved_levels(info.get('sill_m'), info.get('height_m'),
                                       command=info.get('catalog_command',''), style=info.get('window_style',''), kind=info.get('kind'))
        return _metres(document, sill), _metres(document, sill+height)
    head = _metres(document, OPENING_HEAD_M)
    if info.get("kind") == "door" or _is_full_height_window(info):
        return 0.0, head
    sill = _metres(document, WINDOW_SILL_M)
    return sill, sill + _metres(document, WINDOW_HEIGHT_M)



def intelligent_wall_info(document, entity):
    """Build an elevation source from a picked axis-wall DXF contour.

    Projected DXF LINEs are only a display: the authoritative endpoints and
    hosted openings are read from WallScene.  In particular, never confuse
    the disposable carpentry symbol strokes with the wall's physical face.
    """
    from .axis_scene_dxf import (
        is_axis_projection, projection_wall_id, projection_opening_id,
        read_scene, selected_axis_ids,
    )
    from .axis_walls import AxisWall
    from .axis_carpentry_styles import _DOORS, _WINDOWS

    if not is_axis_projection(entity):
        raise ValueError("Selecciona una cara de un muro inteligente recto.")
    if projection_opening_id(entity) is not None:
        raise ValueError("Selecciona el contorno del muro, no una linea de la carpinteria.")
    scene = read_scene(document.doc)
    owner = projection_wall_id(entity)
    if owner is None:
        # Compatibility with early axis-view-v1 projections lacking owner XDATA.
        owners = selected_axis_ids(scene, (entity,))
        if len(owners) != 1:
            raise ValueError("No se ha podido identificar un muro inteligente unico.")
        owner = owners[0]
    try:
        wall = scene.get(owner)
    except KeyError as exc:
        raise ValueError("El contorno seleccionado no pertenece a un eje existente.") from exc
    if not isinstance(wall, AxisWall):
        raise ValueError("Los alzados de muros curvos todavia no estan disponibles.")
    length = math.dist(wall.start, wall.end)
    u = ((wall.end[0] - wall.start[0]) / length,
         (wall.end[1] - wall.start[1]) / length)
    n = (-u[1], u[0])
    openings = []
    for op in scene.openings.values():
        if op.wall_id != owner:
            continue
        item = {'kind': op.kind, 'width': op.width, 'sill_m': op.sill_m, 'height_m': op.height_m}
        if op.custom_model:
            item.update(custom_model=op.custom_model,handing=op.handing)
        if op.kind == 'door':
            item['door_style'] = _DOORS.get(op.catalog_command, 'interior')
            item['handing'] = op.handing
        else:
            item['window_style'] = _WINDOWS.get(op.catalog_command, 'casement_single')
        openings.append((op.station * length, item))
    openings.sort(key=lambda value: value[0])
    return {
        'axis_wall_id': owner,
        'axis_signature': scene.to_json(),
        'axis_openings': tuple(openings),
        'origin': wall.start, 'start': wall.start, 'end': wall.end,
        'view_center': ((wall.start[0] + wall.end[0]) / 2,
                        (wall.start[1] + wall.end[1]) / 2),
        'u': u, 'n': n, 'thickness': wall.thickness,
        'lower': 0.0, 'upper': length, 'length': length,
        'epsilon': max(scene.tolerance, length * 1e-9),
    }


def full_wall_info(document, first, second):
    """Expand a selected face pair to the full tagged straight wall span.

    Openings split native wall faces into several LINE fragments.  Selecting
    any surviving fragment must still generate the complete elevation, so the
    common wall_id is used only as a hint and every candidate is also checked
    against the selected pair's actual two supporting lines.
    """
    from .linework import _data, _line_points, pair_info

    info = pair_info(document, first, second)
    first_data, second_data = _data(first), _data(second)
    if (not first_data or not second_data
            or first_data.get("type") != "parallel_face"
            or second_data.get("type") != "parallel_face"
            or not first_data.get("wall_id")
            or first_data.get("wall_id") != second_data.get("wall_id")
            or first_data.get("face") == second_data.get("face")):
        return info

    wall_id = first_data["wall_id"]
    first_face = first_data.get("face")
    origin, u, n = info["origin"], info["u"], info["n"]
    thickness = info["thickness"]
    eps = max(info["epsilon"], thickness * 1e-6)
    stations = []
    for entity in document.doc.modelspace():
        if entity.dxftype() != "LINE":
            continue
        data = _data(entity)
        if (not data or data.get("type") != "parallel_face"
                or data.get("wall_id") != wall_id
                or data.get("face") not in (first_face, second_data.get("face"))):
            continue
        try:
            a, b = _line_points(entity)
        except ValueError:
            continue
        direction = (b[0] - a[0], b[1] - a[1])
        length = math.hypot(*direction)
        if length <= 1e-12 or abs(_cross((direction[0] / length, direction[1] / length), u)) > 1e-7:
            continue
        expected = 0.0 if data.get("face") == first_face else thickness
        if (abs(_dot(_delta(a, origin), n) - expected) > eps
                or abs(_dot(_delta(b, origin), n) - expected) > eps):
            continue
        stations.extend((_dot(_delta(a, origin), u), _dot(_delta(b, origin), u)))

    if len(stations) < 4:
        return info
    low, high = min(stations), max(stations)
    if high - low <= info["epsilon"]:
        return info
    return {**info,
            "start": (origin[0] + u[0] * low, origin[1] + u[1] * low),
            "end": (origin[0] + u[0] * high, origin[1] + u[1] * high),
            "lower": low, "upper": high, "length": high - low}

def openings_on_wall(document, wall_info):
    """Return openings for axis walls or legacy native parallel faces."""
    if 'axis_wall_id' in wall_info:
        return list(wall_info['axis_openings'])
    u, n = wall_info["u"], wall_info["n"]
    origin = wall_info["origin"]
    low, high = wall_info["lower"], wall_info["upper"]
    thickness = wall_info["thickness"]
    eps = max(wall_info.get("epsilon", 1e-9), thickness * 1e-7, wall_info["length"] * 1e-9)
    result = []
    for entity in document.doc.modelspace():
        if not is_line_opening(entity):
            continue
        try:
            info = line_opening_info(document, entity)
        except ValueError:
            continue
        if abs(_cross(info["u"], u)) > 1e-7:
            continue
        if abs(info["thickness"] - thickness) > max(eps, thickness * 1e-6):
            continue
        relative = _delta(info["center"], origin)
        station = _dot(relative, u)
        transverse = _dot(relative, n)
        if abs(transverse - thickness / 2.0) > max(eps, thickness * 1e-5):
            continue
        half = info["width"] / 2.0
        if station + half < low - eps or station - half > high + eps:
            continue
        result.append((station, info))
    result.sort(key=lambda item: item[0])
    return result


def elevation_segments(document, wall_info, reverse=False, insertion=(0.0, 0.0)):
    """Build line segments for a simple wall elevation and its carpentry."""
    from .doorstyles import WICKET_COMMAND, WICKET_STYLE

    ox, oy = _point2(insertion)
    length = wall_info["length"]
    height = _metres(document, STOREY_HEIGHT_M)
    if length <= 0:
        raise ValueError("The selected wall has no usable elevation length.")

    def p(x, y):
        return ox + x, oy + y

    segments = [
        (p(0, 0), p(length, 0)),
        (p(length, 0), p(length, height)),
        (p(length, height), p(0, height)),
        (p(0, height), p(0, 0)),
    ]

    low = wall_info["lower"]
    wicket_library = None
    for station, info in openings_on_wall(document, wall_info):
        center = station - low
        if reverse:
            center = length - center
        half = info["width"] / 2.0
        left, right = center - half, center + half
        left, right = max(0.0, left), min(length, right)
        if right - left <= 1e-12:
            continue
        bottom, top = _opening_levels(document, info)
        top = min(height, top)
        if top - bottom <= 1e-9:
            continue
        if info.get('door_style') == WICKET_STYLE and not info.get('custom_model'):
            if wicket_library is None:
                from .elevation_carpentry import Library
                wicket_library = Library()
            hand = info.get('handing', info.get('hinge', 'left'))
            placed = wicket_library.place(WICKET_COMMAND, left, bottom, right-left, top-bottom,
                                          _metres(document, 1.), mirror=(hand == 'right') != reverse)
            if placed is not None:
                segments.extend((p(*a),p(*b)) for a,b in placed.segments())
                continue
        segments.extend([
            (p(left, bottom), p(right, bottom)),
            (p(right, bottom), p(right, top)),
            (p(right, top), p(left, top)),
            (p(left, top), p(left, bottom)),
        ])
        if info.get("custom_model"):
            from .custom_carpentry import placement
            placed=placement(info["custom_model"],left,bottom,right-left,top-bottom,mirror=(info.get("handing")=="right")!=reverse)
            segments.extend((p(*a),p(*b)) for a,b in placed.segments())
            continue
        # Minimal leaf/panel reading in elevation. This keeps the output light
        # while making double/triple carpentry recognisable at a glance.
        style = str(info.get("window_style", info.get("door_style", ""))).lower()
        if "triple" in style:
            for fraction in (1.0 / 3.0, 2.0 / 3.0):
                x = left + (right - left) * fraction
                segments.append((p(x, bottom), p(x, top)))
        elif ("double" in style or "sliding" in style
              or style in ("interior_double", "interior_double_glazed")):
            x = (left + right) / 2.0
            segments.append((p(x, bottom), p(x, top)))
    return segments


class AddElevationCommand(Command):
    """Create a generated elevation as ordinary LINE entities in one undo step."""

    name = "Create Architecture elevation"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, wall_info, reverse, insertion):
        _check_modelspace(document)
        if 'axis_wall_id' in wall_info:
            from .axis_scene_dxf import read_scene
            if read_scene(document.doc).to_json() != wall_info['axis_signature']:
                raise ValueError('El muro ha cambiado durante la creacion del alzado. Vuelve a seleccionarlo.')
        self._drawing = document.doc
        self.space(document)
        if ELEVATION_LAYER in document.doc.layers and document.doc.layers.get(ELEVATION_LAYER).is_locked():
            raise ValueError("Layer ARQ-ALZADOS is locked.")
        segments = elevation_segments(document, wall_info, reverse=reverse, insertion=insertion)
        self.entities = []
        for start, end in segments:
            entity = Line.new(dxfattribs={"start": (*start, 0.0), "end": (*end, 0.0)})
            cad_actions.dress_new_entity(document, entity, ELEVATION_LAYER)
            entity.dxf.layer = ELEVATION_LAYER
            entity.dxf.color = 256
            self.entities.append(entity)
        self._created_layer = False
        self._applied = False

    def _check(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Create the elevation in its original drawing.")
        _check_modelspace(document)

    def do(self, document):
        self._check(document)
        if self._applied:
            raise ValueError("This elevation is already applied.")
        if ELEVATION_LAYER not in document.doc.layers:
            document.doc.layers.add(ELEVATION_LAYER, color=ELEVATION_COLOR)
            self._created_layer = True
        elif document.doc.layers.get(ELEVATION_LAYER).is_locked():
            raise ValueError("Layer ARQ-ALZADOS is locked.")
        added = []
        try:
            for entity in self.entities:
                self._space.add_entity(entity)
                added.append(entity)
        except Exception:
            for entity in reversed(added):
                if entity.is_alive and entity.dxf.get("owner") == self._space.block_record_handle:
                    self._space.unlink_entity(entity)
            raise
        self._applied = True
        self.removed_handles = []
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        self._check(document)
        removed = []
        try:
            for entity in self.entities:
                if entity.is_alive and entity.dxf.get("owner") == self._space.block_record_handle:
                    self._space.unlink_entity(entity)
                    removed.append(entity)
        except Exception:
            for entity in removed:
                if entity.is_alive and entity.dxf.get("owner") is None:
                    self._space.add_entity(entity)
            raise
        self.removed_handles = [e.dxf.handle for e in removed if e.dxf.handle]
        self._applied = False
        if self._created_layer and ELEVATION_LAYER in document.doc.layers:
            used = any(e.dxf.get("layer", "0") == ELEVATION_LAYER for block in document.doc.blocks for e in block)
            if not used and document.doc.header.get("$CLAYER", "0") != ELEVATION_LAYER:
                document.doc.layers.remove(ELEVATION_LAYER)
                self._created_layer = False
        document.dirty = True


def add_elevation(document, wall_info, reverse, insertion):
    return AddElevationCommand(document, wall_info, reverse, insertion)
