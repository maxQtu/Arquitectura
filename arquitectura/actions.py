# SPDX-License-Identifier: GPL-3.0-or-later
"""Undoable architectural plan actions over ordinary DXF objects.

Walls are standard INSERTs; their block geometry and dimensions are local.
Native MOVE, ROTATE and COPY therefore retain the architectural information.
Editing an aperture creates a private block for the selected INSERT, so a
copied wall is never changed accidentally. No proprietary CAD objects are used.
"""
from __future__ import annotations
from .textos import _t

import copy
import json
import math
import uuid

from core.commands import Command

from .geometry import (
    interior_label_point, point2, positive,
    validate_openings, wall_parameters, wall_solids,
)


APPID = "INGECAD_ARCH"
LAYERS = {
    "wall": ("ARQ-MUROS", 7),
    "door": ("ARQ-CARPINTERIAS", 153),
    "window": ("ARQ-CARPINTERIAS", 153),
    "room": ("No Imprime", 190),
    "label": ("ARQ-ROTULOS", 153),
    "point": ("ARQ-PUNTOS", 6),
}
_SCHEMA = 1

LAYER_LINEWEIGHTS = {
    "ARQ-COTAS": 15,
    "ARQ-CUBIERTAS": 25,
    "ARQ-PUERTAS": 25,
    "ARQ-VENTANAS": 25,
    "ARQ-CARPINTERIAS": 25,
    "ARQ-ROTULOS": 25,
    "ARQ-FONTANERIA": 20,
    "ARQ-SANEAMIENTO": 20,
    "ARQ-PILARES": 53,
    "ARQ-MUROS": 53,
}

def apply_architecture_layer_lineweight(drawing, name):
    value = LAYER_LINEWEIGHTS.get(name)
    if value is None or name not in drawing.layers:
        return
    layer = drawing.layers.get(name)
    if int(layer.dxf.get("lineweight", -3)) != value:
        layer.dxf.lineweight = value



def _tags(data):
    text = json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    if len(text) > 14000:
        raise ValueError("Architectural metadata is too large.")
    return [(1000, text[i:i + 230]) for i in range(0, len(text), 230)]


def _data(entity):
    try:
        if not entity.has_xdata(APPID):
            return None
        result = json.loads("".join(value for code, value in entity.get_xdata(APPID)
                                    if code == 1000))
        if not isinstance(result, dict) or result.get("schema") != _SCHEMA:
            return None
        return result
    except (AttributeError, ValueError, TypeError, KeyError):
        return None
    except Exception:
        # ezdxf raises DXFValueError for an absent XDATA application.
        return None


def is_wall(entity):
    if entity is None or not getattr(entity, "is_alive", False) or entity.dxftype() != "INSERT":
        return False
    data = _data(entity)
    return data is not None and data.get("type") == "wall"


def _wall_data(entity):
    if not is_wall(entity):
        raise ValueError("Select a wall created by the Architecture plugin.")
    data = _data(entity)
    try:
        _validate_wall_payload(data)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("The wall's architectural data is invalid.") from exc
    if entity.doc is None or entity.dxf.name not in entity.doc.blocks:
        raise ValueError("The wall's block definition is missing.")
    return data


def _validate_wall_payload(data):
    """Check persisted or proposed local geometry before touching the drawing."""
    if not isinstance(data, dict) or data.get("schema") != _SCHEMA or data.get("type") != "wall":
        raise ValueError("The wall's architectural data is invalid.")
    if any(isinstance(data[key], bool) or not isinstance(data[key], (int, float))
           for key in ("length", "thickness")):
        raise ValueError("The wall's architectural data is invalid.")
    length = positive(data["length"], "Wall length")
    positive(data["thickness"], "Wall thickness")
    if not isinstance(data["openings"], list):
        raise ValueError("The wall's architectural data is invalid.")
    for opening in data["openings"]:
        if (not isinstance(opening, dict)
                or any(isinstance(opening[key], bool) or not isinstance(opening[key], (int, float))
                       for key in ("center", "width"))):
            raise ValueError("The wall's architectural data is invalid.")
    validate_openings(length, data["openings"])
    if "outline" in data:
        outline = data["outline"]
        if not isinstance(outline, (list, tuple)) or len(outline) > 2048:
            raise ValueError("The wall outline is invalid or too complex.")
        for segment in outline:
            if not isinstance(segment, (list, tuple)) or len(segment) != 2:
                raise ValueError("The wall outline is invalid or too complex.")
            start, end = point2(segment[0]), point2(segment[1])
            if not math.isfinite(math.dist(start, end)) or start == end:
                raise ValueError("The wall outline is invalid or too complex.")


def _frame(entity):
    """Planar uniform transforms, including a reflected local coordinate frame."""
    matrix = entity.matrix44()
    origin = matrix.transform((0, 0, 0))
    axis_x = matrix.transform((1, 0, 0)) - origin
    axis_y = matrix.transform((0, 1, 0)) - origin
    sx, sy = axis_x.magnitude, axis_y.magnitude
    positive(sx, "Wall scale")
    positive(sy, "Wall scale")
    if (not math.isclose(sx, sy, rel_tol=1e-8, abs_tol=0)
            or abs(axis_x.dot(axis_y)) > sx * sy * 1e-8
            or abs(axis_x.z) > sx * 1e-8 or abs(axis_y.z) > sy * 1e-8):
        raise ValueError("The wall must be planar and uniformly scaled to edit openings.")
    if int(entity.dxf.get("row_count", 1)) != 1 or int(entity.dxf.get("column_count", 1)) != 1:
        raise ValueError("Explode the array into individual wall references before editing openings.")
    return matrix, sx


def wall_info(entity):
    """World dimensions and local openings, plus the current transform scale."""
    data = _wall_data(entity)
    matrix, scale = _frame(entity)
    start = matrix.transform((0, 0, 0))
    end = matrix.transform((data["length"], 0, 0))
    return {
        "length": data["length"] * scale,
        "thickness": data["thickness"] * scale,
        "openings": copy.deepcopy(data["openings"]),
        "scale": scale,
        "start": (start.x, start.y),
        "end": (end.x, end.y),
    }


def _check_layers(document, kinds, target=None):
    names = {LAYERS[kind][0] for kind in kinds}
    if target is not None:
        names.add(target.dxf.get("layer", "0"))
    for name in names:
        if name in document.doc.layers and document.doc.layers.get(name).is_locked():
            raise ValueError(_t('Layer {a0} is locked.', a0=name))


def _check_modelspace(document):
    if getattr(document, "edit_block", None) is not None or getattr(document, "active_layout", None) is not None:
        raise ValueError("Architectural objects must be created or edited in Model space.")


class _Resources:
    """Remember only resources introduced by this action; undo preserves others."""

    def create(self, document, kinds):
        self.layers = []
        self.layer_colors = []
        self.appid = APPID not in document.doc.appids
        if self.appid:
            document.doc.appids.add(APPID)
        for kind in kinds:
            name, color = LAYERS[kind]
            if name not in document.doc.layers:
                document.doc.layers.add(name, color=color, plot=kind != "room", lineweight=LAYER_LINEWEIGHTS.get(name, -3))
                self.layers.append(name)
            else:
                apply_architecture_layer_lineweight(document.doc, name)
            if kind == "label" and name in document.doc.layers:
                layer = document.doc.layers.get(name)
                previous = (layer.dxf.color,
                            layer.dxf.get("true_color") if layer.dxf.hasattr("true_color") else None,
                            layer.dxf.hasattr("true_color"))
                if abs(layer.dxf.color) != color or layer.dxf.hasattr("true_color"):
                    self.layer_colors.append((layer, previous))
                    layer.color = color
                    if layer.dxf.hasattr("true_color"):
                        layer.dxf.discard("true_color")

    def undo(self, document):
        placed = [entity for block in document.doc.blocks for entity in block]
        used_layers = {entity.dxf.get("layer", "0") for entity in placed}
        used_layers.add(document.doc.header.get("$CLAYER", "0"))
        for name in reversed(getattr(self, "layers", [])):
            if name not in used_layers and name in document.doc.layers:
                document.doc.layers.remove(name)
        for layer, (color, true_color, had_true_color) in reversed(getattr(self, "layer_colors", [])):
            if layer.is_alive:
                layer.dxf.color = color
                if had_true_color:
                    layer.dxf.true_color = true_color
                elif layer.dxf.hasattr("true_color"):
                    layer.dxf.discard("true_color")
        if getattr(self, "appid", False) and APPID in document.doc.appids:
            if not any(entity.has_xdata(APPID) for entity in placed):
                document.doc.appids.remove(APPID)


def _block_name():
    return "IA_WALL_" + uuid.uuid4().hex


def _remove_unused_block(document, name):
    if name not in document.doc.blocks:
        return
    if any(entity.dxftype() == "INSERT" and entity.dxf.name == name
           for block in document.doc.blocks for entity in block):
        return
    document.doc.blocks.delete_block(name, safe=False)


def _draw_wall(block, data):
    length, half = data["length"], data["thickness"] / 2
    if "outline" in data:
        for start, end in data["outline"]:
            block.add_line(start, end, dxfattribs={"layer": LAYERS["wall"][0]})
    else:
        for low, high in wall_solids(length, data["openings"]):
            block.add_lwpolyline([(low, -half), (high, -half), (high, half), (low, half)],
                                 close=True, dxfattribs={"layer": LAYERS["wall"][0]})
    for opening in data["openings"]:
        low, high = opening["center"] - opening["width"] / 2, opening["center"] + opening["width"] / 2
        width = opening["width"]
        layer = LAYERS[opening["kind"]][0]
        if opening["kind"] == "window":
            for y in (-half * 0.65, half * 0.65):
                block.add_line((low, y), (high, y), dxfattribs={"layer": layer})
            # Window jambs are the ends of the neighbouring wall polygons.
            block.add_line((low, 0), (high, 0), dxfattribs={"layer": layer})
        else:
            side = opening["side"]
            left_hinge = opening["hinge"] == "left"
            hinge_x = low if left_hinge else high
            hinge_y = side * half
            block.add_line((hinge_x, hinge_y), (hinge_x, hinge_y + side * width),
                           dxfattribs={"layer": layer})
            if left_hinge:
                start, end = (0, 90) if side == 1 else (270, 360)
            else:
                start, end = (90, 180) if side == 1 else (180, 270)
            block.add_arc((hinge_x, hinge_y), width, start, end,
                          dxfattribs={"layer": layer})


def _tag_value_equal(first, second):
    if isinstance(first, (float, int)) and isinstance(second, (float, int)):
        return math.isclose(first, second, rel_tol=1e-12, abs_tol=1e-10)
    if isinstance(first, (tuple, list)) or isinstance(second, (tuple, list)):
        try:
            return len(first) == len(second) and all(_tag_value_equal(a, b) for a, b in zip(first, second))
        except TypeError:
            return False
    return first == second


def _geometry_tags(entity, version):
    from ezdxf.lldxf.tagwriter import TagCollector

    # Handles and owners belong to the real document; the expected virtual
    # entities have neither. Every other tag matters, including style and
    # XDATA attached to an interior entity by a user or another plugin.
    return [(tag.code, tag.value) for tag in TagCollector.dxftags(entity, dxfversion=version)
            if tag.code not in (5, 330)]


def _validate_block_geometry(block, data, version):
    from ezdxf.layouts import VirtualLayout

    message = "The wall block was edited outside Architecture. Keep that geometry or restore the managed wall before editing it."
    if any(abs(value) > 1e-10 for value in block.block.dxf.base_point):
        raise ValueError(message)
    expected = VirtualLayout()
    _draw_wall(expected, data)
    actual_entities, expected_entities = list(block), list(expected)
    if len(actual_entities) != len(expected_entities):
        raise ValueError(message)
    for actual, generated in zip(actual_entities, expected_entities):
        actual_tags, expected_tags = _geometry_tags(actual, version), _geometry_tags(generated, version)
        if len(actual_tags) != len(expected_tags):
            raise ValueError(message)
        if any(code != other_code or not _tag_value_equal(value, other_value)
               for (code, value), (other_code, other_value) in zip(actual_tags, expected_tags)):
            raise ValueError(message)


def validate_wall_geometry(entity):
    """Refuse to regenerate a managed wall whose interior was edited manually."""
    data = _wall_data(entity)
    block = entity.doc.blocks.get(entity.dxf.name)
    _validate_block_geometry(block, data, entity.doc.dxfversion)


class AddWallCommand(Command):
    name = "Architectural wall"
    needs_regen = True
    touches_blocks = True

    def __init__(self, document, start, end, thickness):
        _check_modelspace(document)
        _check_layers(document, ("wall",))
        self.start, self.end, length, thickness, self.angle = wall_parameters(start, end, thickness)
        self.data = {"schema": _SCHEMA, "type": "wall", "length": length,
                     "thickness": thickness, "openings": []}
        self.tags = _tags(self.data)
        self.block_name = _block_name()
        self.entity = None
        self.resources = _Resources()
        self.space(document)

    def do(self, document):
        _check_layers(document, ("wall",))
        self.resources.create(document, ("wall",))
        try:
            if self.block_name not in document.doc.blocks:
                block = document.doc.blocks.new(self.block_name)
                _draw_wall(block, self.data)
            if self.entity is not None and self.entity.is_alive:
                self.space(document).add_entity(self.entity)
            else:
                self.entity = self.space(document).add_blockref(
                    self.block_name, self.start,
                    dxfattribs={"rotation": self.angle, "layer": LAYERS["wall"][0]})
                self.entity.set_xdata(APPID, self.tags)
        except Exception:
            if self.entity is not None and self.entity.is_alive and self.entity.dxf.get("owner") is not None:
                self.space(document).unlink_entity(self.entity)
            _remove_unused_block(document, self.block_name)
            self.resources.undo(document)
            raise
        document.dirty = True

    def undo(self, document):
        self.removed_handles = [self.entity.dxf.handle]
        self.space(document).unlink_entity(self.entity)
        _remove_unused_block(document, self.block_name)
        self.resources.undo(document)
        document.dirty = True


def add_wall(document, start, end, thickness):
    return AddWallCommand(document, start, end, thickness)


class AddOpeningCommand(Command):
    name = "Architectural opening"
    needs_regen = True
    touches_blocks = True

    def __init__(self, document, wall_entity, point, width, kind="door", hinge="left", side=1):
        _check_modelspace(document)
        self.entity = wall_entity
        data = _wall_data(wall_entity)
        validate_wall_geometry(wall_entity)
        if kind not in ("door", "window"):
            raise ValueError("Opening kind must be door or window.")
        if hinge not in ("left", "right") or side not in (-1, 1):
            raise ValueError("Invalid door hinge or opening side.")
        self.kind = kind
        _check_layers(document, ("wall", kind), wall_entity)
        space = self.space(document)
        if wall_entity.doc is not document.doc or wall_entity.dxf.owner != space.block_record_handle:
            raise ValueError("Select a wall in the current Model space.")
        matrix, scale = _frame(wall_entity)
        point = point2(point)
        inverse = matrix.copy()
        inverse.inverse()
        origin = matrix.transform((0, 0, 0))
        local_point = inverse.transform((point[0], point[1], origin.z))
        self.old_name = wall_entity.dxf.name
        self.old_tags = list(wall_entity.get_xdata(APPID))
        self.old_data = copy.deepcopy(data)
        self.old_matrix = tuple(matrix)
        self.old_layer = wall_entity.dxf.get("layer", "0")
        self.data = copy.deepcopy(data)
        self.data.pop("outline", None)
        self.data["openings"].append({"center": local_point.x,
                                       "width": positive(width, "Opening width") / scale,
                                       "kind": kind, "hinge": hinge, "side": side})
        validate_openings(self.data["length"], self.data["openings"])
        self.data["openings"].sort(key=lambda item: item["center"])
        self.tags = _tags(self.data)
        self.block_name = _block_name()
        self.resources = _Resources()

    def do(self, document):
        if not self.entity.is_alive or self.entity.dxf.get("owner") != self.space(document).block_record_handle:
            # The host's native COPY destroys its result on undo and creates
            # a new handle on redo. Rebind only when exactly one wall matches
            # the original geometry, metadata, layer and placement. Never
            # guess between coincident copies.
            candidates = []
            for candidate in self.space(document):
                if (is_wall(candidate) and candidate.dxf.name == self.old_name
                        and candidate.dxf.get("layer", "0") == self.old_layer
                        and _data(candidate) == self.old_data
                        and tuple(candidate.matrix44()) == self.old_matrix):
                    candidates.append(candidate)
            if len(candidates) != 1:
                raise ValueError("The original wall is missing or cannot be identified unambiguously.")
            self.entity = candidates[0]
        if not self.entity.is_alive or self.entity.dxf.name != self.old_name:
            raise ValueError("The selected wall changed before the opening was applied.")
        validate_wall_geometry(self.entity)
        _check_layers(document, ("wall", self.kind), self.entity)
        self.resources.create(document, ("wall", self.kind))
        try:
            if self.block_name not in document.doc.blocks:
                block = document.doc.blocks.new(self.block_name)
                _draw_wall(block, self.data)
            self.entity.dxf.name = self.block_name
            self.entity.set_xdata(APPID, self.tags)
        except Exception:
            self.entity.dxf.name = self.old_name
            self.entity.set_xdata(APPID, self.old_tags)
            _remove_unused_block(document, self.block_name)
            self.resources.undo(document)
            raise
        document.dirty = True

    def undo(self, document):
        self.entity.dxf.name = self.old_name
        self.entity.set_xdata(APPID, self.old_tags)
        _remove_unused_block(document, self.block_name)
        self.resources.undo(document)
        document.dirty = True


def add_opening(document, wall_entity, point, width, kind="door", hinge="left", side=1):
    return AddOpeningCommand(document, wall_entity, point, width, kind, hinge, side)


def _literal_mtext(text):
    return str(text).replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _room_name(label):
    """Normalize paragraph breaks while keeping the existing 100-character limit."""
    name = str(label).replace("\r\n", "\n").replace("\r", "\n").strip() or "Estancia"
    if len(name) > 100:
        raise ValueError("The room name must be at most 100 characters.")
    return name


def _room_name_mtext(label):
    """Encode each literal name paragraph separately, before the derived area."""
    return r"\P".join(_literal_mtext(line) for line in str(label).replace("\r\n", "\n").replace("\r", "\n").split("\n"))


class AddRoomCommand(Command):
    """A closed room boundary with a persistent reciprocal label association."""
    name = "Architectural room"
    needs_regen = True

    def __init__(self, document, points, label="Estancia", metres_per_unit=1.0, text_height=None,
                 *, bulges=None, label_point=None, stair_inventory=None):
        _check_modelspace(document)
        _check_layers(document, ("room", "label"))
        from .roomgeometry import room_boundary_geometry

        geometry = room_boundary_geometry(points, bulges)
        self.points, self.bulges = geometry.points, geometry.bulges
        area, center = geometry.area, geometry.center
        self.metres_per_unit = positive(metres_per_unit, "Metres per drawing unit")
        self.area = area * self.metres_per_unit * self.metres_per_unit
        from .room_stair_deductions import deduction, footprints, geometry_key
        if stair_inventory is None:
            stair_inventory=footprints(document,self.metres_per_unit)
        excluded=deduction(geometry,self.metres_per_unit,stair_inventory)
        self.area=max(0.,self.area-excluded)
        if not math.isfinite(self.area):
            raise ValueError("Room measurements exceed the supported numeric range.")
        if label_point is not None:
            self.center = point2(label_point)
            if not all(math.isfinite(c) for c in self.center):
                raise ValueError("The room label point must be finite.")
        elif any(self.bulges):
            self.center = geometry.interior_point()
        else:
            self.center = interior_label_point(self.points, center)
        from . import annotations

        self.scale_text = text_height is None
        self._text_appid_created = False
        self.text_height = positive(text_height if text_height is not None else
                                    annotations.text_height(document, self.metres_per_unit, text_type="body"),
                                    "Text height")
        self.label = _room_name(label)
        self.room_id = uuid.uuid4().hex
        self.tags = _tags({"schema": _SCHEMA, "type": "room", "label": self.label,
                           "metres_per_unit": self.metres_per_unit,
                           "area_m2": self.area, "associative": True,
                           "stair_deduction_m2": excluded, "stair_boundary_key": geometry_key(geometry),
                           "room_id": self.room_id})
        self.entity = self.label_entity = None
        self.resources = _Resources()
        self.space(document)

    def do(self, document):
        _check_layers(document, ("room", "label"))
        self.resources.create(document, ("room", "label"))
        try:
            from . import annotations

            self._text_appid_created = bool(self.scale_text and annotations.APPID not in document.doc.appids)
            if self._text_appid_created:
                document.doc.appids.add(annotations.APPID)
            if self.entity is not None and self.entity.is_alive:
                self.space(document).add_entity(self.entity)
                self.space(document).add_entity(self.label_entity)
            else:
                self.entity = self.space(document).add_lwpolyline(
                    [(x, y, bulge) for (x, y), bulge in zip(self.points, self.bulges)],
                    format="xyb", close=True, dxfattribs={"layer": LAYERS["room"][0]})
                self.entity.set_xdata(APPID, self.tags)
                text = f"{_room_name_mtext(self.label)}\\P{self.area:.2f} m²"
                self.label_entity = self.space(document).add_mtext(
                    text, dxfattribs={"insert": self.center, "char_height": self.text_height,
                                     "attachment_point": 5, "layer": LAYERS["label"][0]})
                self.label_entity.set_xdata(APPID, _tags({"schema": _SCHEMA,
                                           "type": "room-label", "associative": True,
                                           "room_id": self.room_id})
                                           + [(1005, self.entity.dxf.handle)])
                self.entity.set_xdata(APPID, self.tags
                                     + [(1005, self.label_entity.dxf.handle)])
            if self.scale_text:
                self.label_entity.dxf.char_height = annotations.text_height(document, self.metres_per_unit, text_type="body")
                annotations.annotate_text(self.label_entity, metres_per_unit=self.metres_per_unit, text_type="body")
        except Exception:
            for entity in (self.entity, self.label_entity):
                if entity is not None and entity.is_alive and entity.dxf.get("owner") is not None:
                    self.space(document).unlink_entity(entity)
            self.resources.undo(document)
            if self._text_appid_created:
                annotations.remove_unused_appid(document)
            raise
        document.dirty = True

    def undo(self, document):
        self.removed_handles = [self.entity.dxf.handle, self.label_entity.dxf.handle]
        self.space(document).unlink_entity(self.label_entity)
        self.space(document).unlink_entity(self.entity)
        self.resources.undo(document)
        if self._text_appid_created:
            from .annotations import remove_unused_appid

            remove_unused_appid(document)
        document.dirty = True


def add_room(document, points, label="Estancia", metres_per_unit=1.0, text_height=None,
             *, bulges=None, label_point=None, stair_inventory=None):
    return AddRoomCommand(document, points, label, metres_per_unit, text_height,
                          bulges=bulges, label_point=label_point, stair_inventory=stair_inventory)
