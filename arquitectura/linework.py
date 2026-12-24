# SPDX-License-Identifier: GPL-3.0-or-later
"""Architecture over native model-space LINEs.

The current DXF geometry, rather than a saved wall axis, is authoritative.
XDATA is an identification hint: COPY duplicates it and TRIM can spread it
over several pieces. Opening operations therefore verify their local physical
surroundings and never rebuild a complete wall from stale metadata.
"""
from __future__ import annotations
from .textos import _t

import json
import math
import uuid

from ezdxf.entities import Insert, Line
from ezdxf.layouts import VirtualLayout

from core.commands import Command

from . import actions, doorstyles, windowstyles
from .carpentry_type import type_name as validate_type_name
from .carpentry_models import VANO_STYLE
from .geometry import point2, positive


_SCHEMA = 2


def _data(entity):
    try:
        if not entity.has_xdata(actions.APPID):
            return None
        data = json.loads("".join(value for code, value in entity.get_xdata(actions.APPID)
                                  if code == 1000))
        return data if isinstance(data, dict) and data.get("schema") == _SCHEMA else None
    except Exception:
        return None


def _tag(entity, data):
    entity.set_xdata(actions.APPID, actions._tags(data))


def _point(value):
    result = point2(value)
    try:
        if len(value) > 2 and (not math.isfinite(float(value[2])) or abs(float(value[2])) > 1e-9):
            raise ValueError("Architectural lines must lie in the XY plane (Z = 0).")
    except TypeError as exc:
        raise ValueError("A point needs two finite coordinates.") from exc
    return result


def _length(value, name):
    if isinstance(value, bool):
        raise ValueError(_t('{a0} must be finite and greater than zero.', a0=name))
    return positive(value, name)


def _side(value):
    if isinstance(value, bool) or value not in (-1, 1):
        raise ValueError("Wall or opening side must be 1 or -1.")
    return int(value)


def _plus(p, u, distance):
    return _point((p[0] + u[0] * distance, p[1] + u[1] * distance))


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _delta(a, b):
    return a[0] - b[0], a[1] - b[1]


def _epsilon(points, span=1.0):
    return max(1e-9, abs(span) * 1e-9,
               max((abs(v) for p in points for v in p), default=0.0) * 5e-14)


def _line_points(entity):
    if entity is None or not getattr(entity, "is_alive", False) or entity.dxftype() != "LINE":
        raise ValueError("Select two straight LINE entities for the wall faces.")
    first, second = _point(entity.dxf.start), _point(entity.dxf.end)
    _length(math.dist(first, second), "Wall face length")
    if abs(float(entity.dxf.get("thickness", 0))) > 1e-9:
        raise ValueError("Architectural lines must have zero DXF extrusion thickness.")
    return first, second


def _check_target(document, entity, space=None):
    space = document.doc.modelspace() if space is None else space
    if (entity is None or not getattr(entity, "is_alive", False)
            or entity.doc is not document.doc
            or entity.dxf.get("owner") != space.block_record_handle):
        raise ValueError("Select entities in the current Model space.")
    layer = entity.dxf.get("layer", "0")
    if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
        raise ValueError(_t('Layer {a0} is locked.', a0=layer))


def _pair_geometry(first, second):
    if first is second:
        raise ValueError("Select two different wall faces.")
    a, b = _line_points(first)
    c, d = _line_points(second)
    length = math.dist(a, b)
    other_length = math.dist(c, d)
    u = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    v = ((d[0] - c[0]) / other_length, (d[1] - c[1]) / other_length)
    left = (-u[1], u[0])
    epsilon = _epsilon((a, b, c, d), max(length, other_length))
    if abs(u[0] * v[1] - u[1] * v[0]) > 1e-8:
        raise ValueError("The two wall faces must be parallel.")
    offset = _dot(_delta(c, a), left)
    if abs(_dot(_delta(d, a), left) - offset) > epsilon:
        raise ValueError("The two wall faces must be parallel.")
    thickness = abs(offset)
    if thickness <= epsilon:
        raise ValueError("The two wall faces must have a nonzero separation.")
    n = left if offset > 0 else (-left[0], -left[1])
    second_low, second_high = sorted((_dot(_delta(c, a), u), _dot(_delta(d, a), u)))
    low, high = max(0.0, second_low), min(length, second_high)
    if high - low <= epsilon:
        raise ValueError("The wall faces must overlap along their length.")
    return {"start": _plus(a, u, low), "end": _plus(a, u, high),
            "origin": a, "u": u, "n": n, "thickness": thickness,
            "lower": low, "upper": high, "length": high - low,
            "first": first, "second": second, "epsilon": epsilon}


def pair_info(document, first, second):
    """Current parallel faces; lower/upper are distances from first.start.

    ``start`` and ``end`` delimit their shared span on the first face. ``n``
    points from that face towards the second, independent of endpoint order.
    """
    actions._check_modelspace(document)
    _check_target(document, first)
    _check_target(document, second)
    return _pair_geometry(first, second)


def find_parallel_face(document, first, point=None):
    """Find one geometrically compatible tagged partner, or return None.

    An ordinary imported LINE deliberately requires an explicit second pick.
    Duplicate COPY/TRIM identifiers never overrule spatial disambiguation.
    """
    actions._check_modelspace(document)
    _check_target(document, first)
    _line_points(first)
    data = _data(first)
    if not data or data.get("type") != "parallel_face" or not data.get("wall_id"):
        return None
    point = _point(point) if point is not None else None
    candidates = []
    for candidate in document.doc.modelspace():
        if candidate is first or candidate.dxftype() != "LINE":
            continue
        other = _data(candidate)
        if (not other or other.get("type") != "parallel_face"
                or other.get("wall_id") != data["wall_id"]
                or other.get("face") == data.get("face")):
            continue
        try:
            info = _pair_geometry(first, candidate)
            _check_target(document, candidate)
        except ValueError:
            continue
        if point is not None:
            station = _dot(_delta(point, info["origin"]), info["u"])
            if not info["lower"] - info["epsilon"] <= station <= info["upper"] + info["epsilon"]:
                continue
        candidates.append(candidate)
    # Nearer does not necessarily mean related: closely translated native
    # copies can put the wrong face between the two true partners. Ask for a
    # second pick whenever geometry and identifiers leave multiple choices.
    return candidates[0] if len(candidates) == 1 else None


def _tags_equal(first, second):
    return len(first) == len(second) and all(
        code == other_code and actions._tag_value_equal(value, other_value)
        for (code, value), (other_code, other_value) in zip(first, second))


def _signature(entity, version):
    return actions._geometry_tags(entity, version)


def _same_style(first, second, version):
    # Normalising only the endpoints preserves every other DXF attribute,
    # application XDATA and extension-dictionary reference in the comparison.
    # Own face hints may differ legitimately after an explicit new pairing.
    def tags(entity):
        clone = entity.copy()
        clone.dxf.start, clone.dxf.end = (0, 0, 0), (1, 0, 0)
        if clone.has_xdata(actions.APPID):
            clone.discard_xdata(actions.APPID)
        return _signature(clone, version)
    return _tags_equal(tags(first), tags(second))


def _new_line(start, end, layer):
    return Line.new(dxfattribs={"start": _point(start), "end": _point(end), "layer": layer})


def _copy_line(entity, start, end):
    result = entity.copy()
    result.dxf.start, result.dxf.end = (*_point(start), 0), (*_point(end), 0)
    return result


def _face_tag(wall_id, face):
    return {"schema": _SCHEMA, "type": "parallel_face", "wall_id": wall_id, "face": face}


class _NativeCommand(Command):
    """Replace a small local set atomically, retaining entity identities on undo."""

    needs_regen = True
    touches_blocks = True

    def __init__(self, document, name, old, new, kinds, *, block=None,
                 faces=(), entity=None, check_surroundings=False):
        actions._check_modelspace(document)
        self.name = name
        self.space(document)
        self.old = list(old)
        if len({id(e) for e in self.old}) != len(self.old):
            raise ValueError("An entity cannot occur twice in the same operation.")
        for target in self.old:
            _check_target(document, target, self._space)
        self.signatures = [_signature(e, document.doc.dxfversion) for e in self.old]
        self.entities = tuple(new)
        self.faces = tuple(faces)
        self.entity = entity
        self.kinds = tuple(kinds)
        self.block = block
        self.check_surroundings = check_surroundings
        self.resources = actions._Resources()
        self.door_linetype = doorstyles.LinetypeResource()
        actions._check_layers(document, self.kinds)
        self._applied = False

    def _resolve(self, document):
        resolved = []
        for target, signature in zip(self.old, self.signatures):
            if not getattr(target, "is_alive", False) or target.dxf.get("owner") != self._space.block_record_handle:
                # Native COPY destroys and recreates copied objects on redo.
                # A full unique signature is required; no handle or UUID guess.
                matches = [e for e in self._space
                           if _tags_equal(_signature(e, document.doc.dxfversion), signature)]
                if len(matches) != 1:
                    raise ValueError("The original entities are missing or cannot be identified unambiguously.")
                target = matches[0]
            if not _tags_equal(_signature(target, document.doc.dxfversion), signature):
                raise ValueError("The selected geometry changed before the operation was applied.")
            _check_target(document, target, self._space)
            resolved.append(target)
        if len({id(e) for e in resolved}) != len(resolved):
            raise ValueError("The original entities cannot be identified unambiguously.")
        self.old = resolved

    def do(self, document):
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        self._resolve(document)
        if self.check_surroundings:
            _info, current, _healed = _surroundings(document, self.old[-1])
            if {id(e) for e in current} != {id(e) for e in self.old}:
                raise ValueError("The opening's surrounding geometry changed before the operation was applied.")
        actions._check_layers(document, self.kinds)
        for target in self.entities:
            if not target.is_alive or target.dxf.get("owner") is not None:
                raise ValueError("The replacement geometry is unavailable.")
            layer = target.dxf.get("layer", "0")
            if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
                raise ValueError(_t('Layer {a0} is locked.', a0=layer))
        dirty_before = document.dirty
        placed, removed = [], []
        created_block = False
        try:
            self.resources.create(document, self.kinds)
            self.door_linetype.create(document, bool(self.block and (
                doorstyles.needs_linetype(self.block[1]) or windowstyles.needs_linetype(self.block[1]))))
            if self.block:
                name, data = self.block
                if name in document.doc.blocks:
                    _validate_symbol_block(document.doc.blocks.get(name), data, document.doc.dxfversion)
                else:
                    definition = document.doc.blocks.new(name)
                    created_block = True
                    _draw_symbol(definition, data)
            for target in self.entities:
                # Track first: add_entity may bind before an unexpected error.
                placed.append(target)
                self._space.add_entity(target)
            for target in self.old:
                removed.append(target)
                self._space.unlink_entity(target)
        except Exception:
            for target in reversed(removed):
                if target.is_alive and target.dxf.get("owner") is None:
                    self._space.add_entity(target)
            for target in reversed(placed):
                if target.is_alive and target.dxf.get("owner") == self._space.block_record_handle:
                    self._space.unlink_entity(target)
            if self.block and created_block:
                actions._remove_unused_block(document, self.block[0])
            self.resources.undo(document)
            self.door_linetype.undo(document)
            document.dirty = dirty_before
            raise
        self.removed_handles = [e.dxf.handle for e in self.old]
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        for target in reversed(self.entities):
            self._space.unlink_entity(target)
        for target in self.old:
            self._space.add_entity(target)
        self.removed_handles = [e.dxf.handle for e in self.entities]
        if self.block:
            actions._remove_unused_block(document, self.block[0])
        self.resources.undo(document)
        self.door_linetype.undo(document)
        self._applied = False
        document.dirty = True


def add_wall_faces(document, faces):
    """Create pairs of parallel native faces, including mitred chain segments.

    Each item is ``((start1, end1), (start2, end2))``. Their projected lengths
    may differ; each pair must have a shared nonzero longitudinal interval.
    """
    actions._check_modelspace(document)
    result = []
    for pair in faces:
        try:
            (a, b), (c, d) = pair
        except (ValueError, TypeError) as exc:
            raise ValueError("Each wall segment needs two pairs of endpoints.") from exc
        first = _new_line(a, b, actions.LAYERS["wall"][0])
        second = _new_line(c, d, actions.LAYERS["wall"][0])
        _pair_geometry(first, second)
        wall_id = uuid.uuid4().hex
        _tag(first, _face_tag(wall_id, 0))
        _tag(second, _face_tag(wall_id, 1))
        result.extend((first, second))
    if not result:
        raise ValueError("A wall needs at least one segment.")
    return _NativeCommand(document, "Parallel line walls", (), result, ("wall",), faces=result)


def add_parallel_wall(document, start, end, thickness, side=1, centered=False):
    """Two native faces; the directed reference is a face unless centered."""
    start, end = _point(start), _point(end)
    thickness = _length(thickness, "Wall thickness")
    side = _side(side)
    length = _length(math.dist(start, end), "Wall length")
    n = (-(end[1] - start[1]) / length * side, (end[0] - start[0]) / length * side)
    offset = -thickness / 2 if centered else 0
    return add_wall_faces(document, [((_plus(start, n, offset), _plus(end, n, offset)),
                                     (_plus(start, n, offset + thickness), _plus(end, n, offset + thickness)))])


def _draw_symbol(block, data):
    if data["kind"] == "window":
        windowstyles.draw(block, data, mirrored=data.get("hinge")=="right")
    else:
        doorstyles.draw(block, data)


def _style_dimensions(data, scale=1.0):
    """One stable public information shape for both families and old symbols."""
    if data["kind"] == "window":
        values = windowstyles.dimensions(data, scale)
        frame = 0 if values["window_style"] in ("simple", VANO_STYLE) else values.get("frame_width") or 0
        return {"door_style": "simple", "leaf_thickness": None, "projection": None,
                **values, "clear_width": float(data["width"]) * scale - 2 * frame}
    return {"window_style": "simple", "frame_depth": None,
            **doorstyles.dimensions(data, scale)}


def _same_symbol(actual, expected, version):
    return len(actual) == len(expected) and all(
        _tags_equal(_signature(a, version), _signature(b, version))
        for a, b in zip(actual, expected))


def _legacy_side_window(block, data, version):
    if data.get("door_style") not in doorstyles.SIDE_WINDOWS:
        return False
    if any(abs(v) > 1e-9 for v in block.block.dxf.base_point):
        return False
    actual = list(block)
    for revision in (50, 49):
        expected = VirtualLayout()
        doorstyles.draw(expected, data, side_window_plan=revision)
        if _same_symbol(actual, list(expected), version):
            return True
    return False


def refresh_side_window_plans(doc):
    """Replace exact earlier symbols, preserving their INSERTs and wall cuts."""
    changed = False
    replacements = {}
    for entity in doc.modelspace():
        if entity.dxftype() != "INSERT" or not entity.has_xdata(actions.APPID):
            continue
        data = _data(entity)
        if not data or data.get("type") != "line_opening" or data.get("door_style") not in doorstyles.SIDE_WINDOWS:
            continue
        name = entity.dxf.name
        if name not in replacements:
            try:
                block = doc.blocks.get(name)
                if block is None or not _legacy_side_window(block, data, doc.dxfversion):
                    continue
                symbol = VirtualLayout()
                _draw_symbol(symbol, data)
            except (AttributeError, KeyError, TypeError, ValueError):
                continue
            definition = doc.blocks.new("IA_OPEN_" + uuid.uuid4().hex)
            symbol.move_all_to_layout(definition)
            replacements[name] = definition.name
        entity.dxf.name = replacements[name]
        changed = True
    return changed


def _validate_symbol_block(block, data, version):
    message = "The opening symbol was edited outside Architecture; its wall surroundings cannot be changed safely."
    if any(abs(v) > 1e-9 for v in block.block.dxf.base_point):
        raise ValueError(message)
    expected = VirtualLayout()
    _draw_symbol(expected, data)
    actual, generated = list(block), list(expected)

    if _same_symbol(actual, generated, version) or _legacy_side_window(block, data, version):
        return
    centered_wardrobe=(data.get('kind')=='door' and data.get('door_style')=='sliding_wardrobe'
                       and data.get('wardrobe_style_version')==3)
    candidates=[generated]
    # Older line windows and centered wardrobes ignored right-hand metadata.
    # Accept only their exact old symbol, not arbitrary geometry changes.
    if (data.get('kind')=='window' or centered_wardrobe) and data.get('hinge')=='right':
        legacy=VirtualLayout()
        _draw_symbol(legacy,dict(data,hinge='left'))
        old=list(legacy)
        if _same_symbol(actual,old,version):
            return
        candidates.append(old)
    if centered_wardrobe:
        for candidate in candidates:
            if len(candidate)<2 or not all(entity.dxftype()=='LINE' and entity.dxf.color==256
                                          for entity in candidate[-2:]):
                continue
            # DXF writers omit explicit ByLayer colors; older releases used
            # ACI 8 or 9. Every other tag and both guide colors stay strict.
            for saved, expected in zip(actual[-2:],candidate[-2:]):
                if not saved.dxf.hasattr('color'):
                    expected.dxf.discard('color')
            if _same_symbol(actual,candidate,version):
                return
            for legacy_color in (8,9):
                for entity in candidate[-2:]:
                    entity.dxf.color=legacy_color
                if _same_symbol(actual,candidate,version):
                    return
    raise ValueError(message)


def is_line_opening(entity):
    if entity is None or not getattr(entity, "is_alive", False) or entity.dxftype() != "INSERT":
        return False
    data = _data(entity)
    return data is not None and data.get("type") == "line_opening"


def line_opening_info(document, entity):
    """Read current world placement and dimensions of an independent symbol."""
    actions._check_modelspace(document)
    return _read_opening(document, entity)


def _read_opening(document, entity, *, validate_symbol=True):
    """Pinned-model-space reader, also usable when redo runs from a layout tab.

    ``validate_symbol=False`` is reserved for conservative reopen recovery: the
    INSERT XDATA and placement remain authoritative while host-side DXF
    normalisation of a door block definition must not prevent healing its
    otherwise exact wall gap. Editing still uses strict symbol validation.
    """
    _check_target(document, entity)
    if not is_line_opening(entity):
        raise ValueError("Select an Architecture door or window symbol.")
    data = _data(entity)
    try:
        width = _length(data["width"], "Opening width")
        thickness = _length(data["thickness"], "Wall thickness")
        if data["kind"] not in ("door", "window") or data["hinge"] not in ("left", "right"):
            raise ValueError("The opening's architectural data is invalid.")
        _side(data["side"])
        if not isinstance(data["opening_id"], str) or not data["opening_id"]:
            raise ValueError("The opening's architectural data is invalid.")
        from .window_shutters import validate_shutter
        validate_shutter(data.get('shutter', False), data['kind'])
        validate_type_name(data.get('type_name',''))
        _style_dimensions(data)
    except (KeyError, TypeError) as exc:
        raise ValueError("The opening's architectural data is invalid.") from exc
    if entity.dxf.name not in document.doc.blocks:
        raise ValueError("The opening's symbol definition is missing.")
    if validate_symbol:
        _validate_symbol_block(document.doc.blocks.get(entity.dxf.name), data, document.doc.dxfversion)
    matrix, scale = actions._frame(entity)
    origin = matrix.transform((0, 0, 0))
    center = _point(origin)
    x, y = matrix.transform((1, 0, 0)) - origin, matrix.transform((0, 1, 0)) - origin
    u, n = (x.x / scale, x.y / scale), (y.x / scale, y.y / scale)
    return {**data, **_style_dimensions(data, scale),
            "center": center, "position": center, "width": width * scale,
            "thickness": thickness * scale, "u": u, "n": n, "scale": scale,
            "entity": entity}


def _opening_geometry(info, point, width, kind, hinge, side, symbol_template=None, *,
                      door_style="simple", frame_width=None, leaf_thickness=None,
                      projection=None, window_style="simple", frame_depth=None,
                      leaf_width=None, wardrobe_leaf_min=None, wardrobe_leaf_max=None,
                      wardrobe_style_version=None, sill_m=None, height_m=None, shutter=False, type_name=""):
    if kind not in ("door", "window") or hinge not in ("left", "right"):
        raise ValueError("Invalid opening kind or door hinge.")
    side = _side(side)
    point, width = _point(point), _length(width, "Opening width")
    if kind == "window" and door_style != "simple":
        raise ValueError("Door styles apply only to door openings.")
    if kind == "door" and window_style != "simple":
        raise ValueError("Window styles apply only to window openings.")
    style_data = (
        doorstyles.parameters(width, door_style, frame_width, leaf_thickness, projection, leaf_width,
                              wardrobe_leaf_min=wardrobe_leaf_min,
                              wardrobe_leaf_max=wardrobe_leaf_max,
                              wardrobe_style_version=wardrobe_style_version)
        if kind == "door" else windowstyles.parameters(
            width, info["thickness"], window_style, frame_width, frame_depth))
    if (door_style in doorstyles._SIDE_PANELS and style_data["frame_width"] > info["thickness"]
            and not math.isclose(style_data["frame_width"], info["thickness"], rel_tol=1e-10)):
        raise ValueError("The entrance frame depth cannot exceed the wall thickness.")
    if (door_style == "elevator" and style_data["leaf_thickness"] > info["thickness"]
            and not math.isclose(style_data["leaf_thickness"], info["thickness"], rel_tol=1e-10)):
        raise ValueError("The elevator door leaf thickness cannot exceed the wall thickness.")
    if (door_style == "sliding_interior_double" and style_data["leaf_thickness"] > info["thickness"]
            and not math.isclose(style_data["leaf_thickness"], info["thickness"], rel_tol=1e-10)):
        raise ValueError("The sliding door leaf thickness cannot exceed the wall thickness.")
    if door_style == "sliding_wardrobe":
        count = (doorstyles.wardrobe_layout(
            width, style_data["frame_width"], style_data["leaf_thickness"],
            style_data["wardrobe_leaf_min"], style_data["wardrobe_leaf_max"])["leaf_count"]
            if style_data.get("wardrobe_style_version") == 3 else None)
        doorstyles.validate_wardrobe_depth(info["thickness"], style_data["leaf_thickness"],
                                           leaf_count=count)
    u, n, origin = info["u"], info["n"], info["origin"]
    center_station = _dot(_delta(point, origin), u)
    low, high = center_station - width / 2, center_station + width / 2
    if low <= info["lower"] + info["epsilon"] or high >= info["upper"] - info["epsilon"]:
        raise ValueError("The opening must fit strictly inside both wall faces, without touching an end or another opening.")
    opening_id = uuid.uuid4().hex
    face_data = [_data(info["first"]), _data(info["second"])]
    compatible = all(d and d.get("type") == "parallel_face" for d in face_data)
    compatible = compatible and face_data[0].get("wall_id") == face_data[1].get("wall_id") \
        and face_data[0].get("face") != face_data[1].get("face")
    wall_id = face_data[0]["wall_id"] if compatible else uuid.uuid4().hex
    fragments, corners = [], []
    for index, entity in enumerate((info["first"], info["second"])):
        a, b = _line_points(entity)
        if _dot(_delta(b, a), u) < 0:
            a, b = b, a
        face_origin = _plus(origin, n, info["thickness"] * index)
        left, right = _plus(face_origin, u, low), _plus(face_origin, u, high)
        pieces = (_copy_line(entity, a, left), _copy_line(entity, right, b))
        for piece in pieces:
            _tag(piece, face_data[index] if compatible else _face_tag(wall_id, index))
        fragments.extend(pieces)
        corners.append((left, right))
    jambs = []
    for i in range(2):
        jamb = _copy_line(info["first"], corners[0][i], corners[1][i])
        _tag(jamb, {"schema": _SCHEMA, "type": "line_jamb",
                    "opening_id": opening_id, "host_wall_id": wall_id})
        jambs.append(jamb)
    center = _plus(_plus(origin, u, center_station), n, info["thickness"] / 2)
    data = {"schema": _SCHEMA, "type": "line_opening", "opening_id": opening_id,
            "host_wall_id": wall_id,
            "width": width, "thickness": info["thickness"], "kind": kind,
            "hinge": hinge, "side": side}
    data.update(style_data)
    from .opening_levels import level_metadata
    from .window_shutters import validate_shutter
    data.update(level_metadata(sill_m, height_m))
    if validate_shutter(shutter, kind):
        data['shutter'] = True
    if name:=validate_type_name(type_name):
        data['type_name'] = name
    name = "IA_OPEN_" + uuid.uuid4().hex
    symbol = symbol_template.copy() if symbol_template is not None else Insert.new(
        dxfattribs={"layer": actions.LAYERS[kind][0]})
    symbol.dxf.name = name
    symbol.dxf.insert = (*center, 0)
    symbol.dxf.rotation = math.degrees(math.atan2(u[1], u[0]))
    symbol.dxf.xscale = symbol.dxf.zscale = 1
    symbol.dxf.yscale = 1 if u[0] * n[1] - u[1] * n[0] > 0 else -1
    symbol.dxf.extrusion = (0, 0, 1)
    symbol.dxf.row_count = symbol.dxf.column_count = 1
    _tag(symbol, data)
    return tuple(fragments + jambs + [symbol]), symbol, (name, data)


def _wardrobe_limits(document, door_style, minimum, maximum):
    """New and edited wardrobes use physical bounds in the document's units.

    A native SCALE may enlarge the stored symbol and its profiles. Rebuilding
    it must nevertheless restore the requested 35–60 cm physical leaf bounds.
    Explicit caller bounds are passed together to the style's validator; a
    partially specified pair is not silently completed.
    """
    if door_style in ("sliding_wardrobe", "hinged_wardrobe") and minimum is None and maximum is None:
        from .annotations import unit_factor

        factor = unit_factor(document)
        return .35 / factor, .60 / factor
    return minimum, maximum


def wardrobe_profiles(document):
    """The current wardrobe's fixed physical jamb/leaf sizes in drawing units."""
    from .annotations import unit_factor

    factor = unit_factor(document)
    return .05 / factor, .02 / factor


def add_line_opening(document, first, second, point, width, kind="door", hinge="left", side=1,
                     *, door_style="simple", frame_width=None, leaf_thickness=None,
                     projection=None, window_style="simple", frame_depth=None,
                     leaf_width=None, wardrobe_leaf_min=None, wardrobe_leaf_max=None,
                     wardrobe_style_version=None, sill_m=None, height_m=None, shutter=False, type_name=""):
    """Cut both current LINEs and add two jambs and one independent symbol."""
    info = pair_info(document, first, second)
    wardrobe_leaf_min, wardrobe_leaf_max = _wardrobe_limits(
        document, door_style, wardrobe_leaf_min, wardrobe_leaf_max)
    if door_style in ("hinged_wardrobe", "sliding_wardrobe"):
        if wardrobe_style_version is None:
            wardrobe_style_version = 3 if door_style == "sliding_wardrobe" else 2
        fixed_frame, fixed_leaf = wardrobe_profiles(document)
        frame_width = fixed_frame if frame_width is None else frame_width
        leaf_thickness = fixed_leaf if leaf_thickness is None else leaf_thickness
    outputs, symbol, block = _opening_geometry(
        info, point, width, kind, hinge, side, door_style=door_style,
        frame_width=frame_width, leaf_thickness=leaf_thickness, projection=projection,
        window_style=window_style, frame_depth=frame_depth, leaf_width=leaf_width,
        wardrobe_leaf_min=wardrobe_leaf_min, wardrobe_leaf_max=wardrobe_leaf_max,
        wardrobe_style_version=wardrobe_style_version, sill_m=sill_m, height_m=height_m, shutter=shutter,
        type_name=type_name)
    return _NativeCommand(document, "Opening in parallel lines", (first, second), outputs,
                          ("wall", kind), block=block, entity=symbol)


def _close(a, b, epsilon):
    return math.dist(a, b) <= epsilon


def _matches_segment(entity, a, b, epsilon):
    try:
        c, d = _line_points(entity)
    except ValueError:
        return False
    return (_close(a, c, epsilon) and _close(b, d, epsilon)) \
        or (_close(a, d, epsilon) and _close(b, c, epsilon))


def _surroundings(document, entity, *, allow_reopened_hints=False):
    """Recognise only the current local gap, refusing damaged/ambiguous edges.

    ``allow_reopened_hints`` is a conservative compatibility path for drawings
    whose CAD save/reload cycle preserved the physical opening and its symbol
    but dropped INGECAD_ARCH XDATA from the split wall LINEs.  Geometry still
    has to be unique and exact; only the Architecture hint tags may be absent.
    """
    info = _read_opening(document, entity, validate_symbol=not allow_reopened_hints)
    center, u, n = info["center"], info["u"], info["n"]
    epsilon = _epsilon((center,), max(info["width"], info["thickness"]))
    corners = []
    for offset in (-info["thickness"] / 2, info["thickness"] / 2):
        base = _plus(center, n, offset)
        corners.append((_plus(base, u, -info["width"] / 2), _plus(base, u, info["width"] / 2)))
    lines = [e for e in document.doc.modelspace() if e.dxftype() == "LINE"]
    jambs = []
    message = "The opening's adjacent lines were changed or are ambiguous; restore or select the wall geometry before editing this opening."
    # COPY of only the symbol must not let either copy heal their shared gap
    # and leave the other floating over newly joined wall faces.
    for other in document.doc.modelspace():
        if other is entity or not is_line_opening(other):
            continue
        data = _data(other)
        try:
            matrix, scale = actions._frame(other)
            other_center = _point(matrix.transform((0, 0, 0)))
            axis = matrix.transform((1, 0, 0)) - matrix.transform((0, 0, 0))
            other_u = axis.x / scale, axis.y / scale
            other_width = _length(data["width"], "Opening width") * scale
            other_thickness = _length(data["thickness"], "Wall thickness") * scale
        except (ValueError, TypeError, KeyError):
            continue
        displacement = _delta(other_center, center)
        if (abs(u[0] * other_u[1] - u[1] * other_u[0]) <= 1e-8
                and abs(_dot(displacement, n)) <= epsilon
                and abs(other_thickness - info["thickness"]) <= epsilon
                and abs(_dot(displacement, u)) < (other_width + info["width"]) / 2 - epsilon):
            raise ValueError(message)
    for i in range(2):
        matches = [e for e in lines if _matches_segment(e, corners[0][i], corners[1][i], epsilon)]
        if len(matches) != 1:
            raise ValueError(message)
        data = _data(matches[0])
        if not allow_reopened_hints:
            if not data or data.get("type") != "line_jamb" or data.get("opening_id") != info["opening_id"]:
                raise ValueError(message)
        elif data is not None and (data.get("type") != "line_jamb"
                                   or data.get("opening_id") not in (None, info["opening_id"])):
            # Never steal a jamb that is explicitly owned by another opening.
            raise ValueError(message)
        _check_target(document, matches[0])
        jambs.append(matches[0])
    fragments, healed = [], []
    for left, right in corners:
        adjacent = []
        endpoints = []
        for corner, direction in ((left, -1), (right, 1)):
            matches = []
            for candidate in lines:
                if candidate in jambs:
                    continue
                try:
                    a, b = _line_points(candidate)
                except ValueError:
                    continue
                other = b if _close(a, corner, epsilon) else a if _close(b, corner, epsilon) else None
                if other is None:
                    continue
                displacement = _delta(other, corner)
                if abs(_dot(displacement, n)) <= epsilon and _dot(displacement, u) * direction > epsilon:
                    matches.append((candidate, other))
            if len(matches) != 1:
                raise ValueError(message)
            target, outer = matches[0]
            _check_target(document, target)
            if allow_reopened_hints:
                hint = _data(target)
                if hint is not None and hint.get("type") != "parallel_face":
                    raise ValueError(message)
            adjacent.append(target)
            endpoints.append(outer)
        if not _same_style(adjacent[0], adjacent[1], document.doc.dxfversion):
            raise ValueError("The adjacent wall pieces have different styles or application data; they cannot be merged safely.")
        # No other segment may occupy the supposed empty interval. This
        # catches a moved symbol, overlapping copies and manually filled gaps.
        for candidate in lines:
            if candidate in jambs or candidate in adjacent:
                continue
            try:
                a, b = _line_points(candidate)
            except ValueError:
                continue
            if abs(_dot(_delta(a, left), n)) > epsilon or abs(_dot(_delta(b, left), n)) > epsilon:
                continue
            low, high = sorted((_dot(_delta(a, left), u), _dot(_delta(b, left), u)))
            if min(high, info["width"]) - max(low, 0.0) > epsilon:
                raise ValueError(message)
        fragments.extend(adjacent)
        healed.append(_copy_line(adjacent[0], endpoints[0], endpoints[1]))
    if len({id(e) for e in fragments + jambs}) != 6:
        raise ValueError(message)
    _pair_geometry(healed[0], healed[1])

    if allow_reopened_hints:
        # The healed result must once again be a proper Architecture wall.
        # Reuse one unambiguous surviving wall_id when possible; otherwise a
        # fresh id is safer than guessing ownership from stale copied hints.
        ids = {data.get("wall_id") for data in map(_data, fragments)
               if data and data.get("type") == "parallel_face" and data.get("wall_id")}
        if len(ids) > 1:
            raise ValueError(message)
        wall_id = next(iter(ids), uuid.uuid4().hex)
        for index, face in enumerate(healed):
            _tag(face, _face_tag(wall_id, index))
    return info, tuple(fragments + jambs + [entity]), tuple(healed)


def remove_line_opening(document, entity):
    """Heal only the two unambiguous, same-style adjacent face intervals.

    Normal drawings use the strict persisted hints.  Reopened drawings get one
    geometry-only fallback when the symbol is still a valid Architecture
    opening but the surrounding LINE hints were lost by the host save cycle.
    """
    actions._check_modelspace(document)
    reopened = False
    try:
        info, old, faces = _surroundings(document, entity)
    except ValueError as strict_error:
        try:
            info, old, faces = _surroundings(document, entity, allow_reopened_hints=True)
            reopened = True
        except ValueError:
            raise strict_error
    command = _NativeCommand(document, "Remove opening from parallel lines", old, faces,
                             ("wall", info["kind"]), faces=faces,
                             check_surroundings=not reopened)
    return command


def heal_erased_line_opening(document, entity):
    """Close the wall gap after *entity* was already erased by native ERASE.

    This is the reactor-safe counterpart of :func:`remove_line_opening`: the
    opening symbol is already unlinked, so only its surviving jambs/fragments
    are replaced by the two healed wall faces.
    """
    actions._check_modelspace(document)
    try:
        info, old, faces = _surroundings(document, entity)
    except ValueError as strict_error:
        try:
            info, old, faces = _surroundings(document, entity, allow_reopened_hints=True)
        except ValueError:
            raise strict_error
    surviving = tuple(target for target in old if target is not entity)
    return _NativeCommand(
        document, "Heal erased opening", surviving, faces,
        ("wall", info["kind"]), faces=faces, check_surroundings=False,
    )


def rehydrate_reopened_wall_hints(document):
    """Restore missing wall/jamb hints around intact persisted openings.

    This is deliberately metadata-only and conservative.  It touches an
    opening only when its symbol is valid and all six surrounding LINE pieces
    are uniquely identified by their exact current geometry.  Existing
    conflicting Architecture ownership is never overwritten.
    """
    actions._check_modelspace(document)
    repaired = 0
    for symbol in list(document.doc.modelspace()):
        if not is_line_opening(symbol):
            continue
        try:
            info, old, _faces = _surroundings(document, symbol, allow_reopened_hints=True)
        except ValueError:
            continue
        surrounding = list(old[:-1])
        fragments, jambs = surrounding[:4], surrounding[4:]
        ids = {data.get("wall_id") for data in map(_data, fragments)
               if data and data.get("type") == "parallel_face" and data.get("wall_id")}
        if len(ids) > 1:
            continue
        wall_id = next(iter(ids), uuid.uuid4().hex)
        changed = False
        # _surroundings appends the two adjacent fragments face by face.
        for index in range(2):
            for face in fragments[index * 2:index * 2 + 2]:
                desired = _face_tag(wall_id, index)
                if _data(face) != desired:
                    _tag(face, desired)
                    changed = True
        symbol_data = _data(symbol) or {}
        if symbol_data.get("host_wall_id") != wall_id:
            symbol_data = dict(symbol_data)
            symbol_data["host_wall_id"] = wall_id
            _tag(symbol, symbol_data)
            changed = True
        desired_jamb = {"schema": _SCHEMA, "type": "line_jamb",
                        "opening_id": info["opening_id"], "host_wall_id": wall_id}
        for jamb in jambs:
            if _data(jamb) != desired_jamb:
                _tag(jamb, desired_jamb)
                changed = True
        if changed:
            repaired += 1
    return repaired


def edit_line_opening(document, entity, *, point=None, width=None, hinge=None, side=None,
                      door_style=None, frame_width=None, leaf_thickness=None,
                      projection=None, window_style=None, frame_depth=None,
                      leaf_width=None, wardrobe_leaf_min=None, wardrobe_leaf_max=None,
                      wardrobe_style_version=None, sill_m=None, height_m=None, shutter=None, type_name=None):
    """Locally heal and recut an opening in one atomic, reversible operation."""
    actions._check_modelspace(document)
    info, old, healed = _surroundings(document, entity)
    if (info["door_style"] == "elevator" and width is not None
            and not math.isclose(_length(width, "Opening width"), info["width"], rel_tol=1e-10)):
        raise ValueError("The elevator door opening width is fixed; only its position and face side can be changed.")
    pair = _pair_geometry(*healed)
    # Reading old wardrobes keeps their exact symbol. Editing adopts the
    # current centered sliding type and physical profiles in one undo command.
    if door_style is None:
        door_style = ("sliding_wardrobe" if info["door_style"] in ("sliding_wardrobe", "hinged_wardrobe")
                      else info["door_style"])
    wardrobe_leaf_min, wardrobe_leaf_max = _wardrobe_limits(
        document, door_style, wardrobe_leaf_min, wardrobe_leaf_max)
    if door_style in ("hinged_wardrobe", "sliding_wardrobe"):
        if wardrobe_style_version is None:
            wardrobe_style_version = 3 if door_style == "sliding_wardrobe" else 2
        fixed_frame, fixed_leaf = wardrobe_profiles(document)
        frame_width = fixed_frame if frame_width is None else frame_width
        leaf_thickness = fixed_leaf if leaf_thickness is None else leaf_thickness
    outputs, symbol, block = _opening_geometry(
        pair, info["center"] if point is None else point,
        info["width"] if width is None else width, info["kind"],
        info["hinge"] if hinge is None else hinge, info["side"] if side is None else side,
        symbol_template=entity,
        door_style=door_style,
        frame_width=info["frame_width"] if frame_width is None else frame_width,
        leaf_thickness=info["leaf_thickness"] if leaf_thickness is None else leaf_thickness,
        projection=info["projection"] if projection is None else projection,
        window_style=info["window_style"] if window_style is None else window_style,
        frame_depth=info["frame_depth"] if frame_depth is None else frame_depth,
        leaf_width=info.get("leaf_width") if leaf_width is None else leaf_width,
        wardrobe_leaf_min=wardrobe_leaf_min, wardrobe_leaf_max=wardrobe_leaf_max,
        wardrobe_style_version=wardrobe_style_version,
        sill_m=info.get("sill_m") if sill_m is None else sill_m,
        height_m=info.get("height_m") if height_m is None else height_m,
        shutter=info.get('shutter', False) if shutter is None else shutter,
        type_name=info.get('type_name','') if type_name is None else type_name)
    return _NativeCommand(document, "Edit opening in parallel lines", old, outputs,
                          ("wall", info["kind"]), block=block, entity=symbol, check_surroundings=True)
