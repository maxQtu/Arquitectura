# SPDX-License-Identifier: GPL-3.0-or-later
"""Native architectural dimensions, with short witnesses and paper-sized text.

Every managed dimension has its own XDATA application. Its current native
definition points and manual text position remain authoritative. Resizing
renders detached candidates first; old blocks can be retained until a larger
scale-change transaction commits, so a later text failure rolls back exactly.
"""
from __future__ import annotations
from .textos import _t

from copy import deepcopy
from dataclasses import dataclass, field
from threading import local
import json
import math

from ezdxf.entities import Dimension
from ezdxf.lldxf.tagwriter import TagCollector

from core import actions as cad_actions, annotative, dimassoc
from core.commands import Command
from . import actions, annotations
from .geometry import point2
from .textactions import TextStyleResource, TEXT_STYLE_ATTRIBUTES, _future_architecture_style


APPID = "INGECAD_ARQ_DIMENSIONS"
LAYER = "ARQ-COTAS"
COLOR = 8
DIMSTYLE_BASE = "ARQ-COTAS"
INVALID_SLOPE_TEXT = "— %"
DIMENSION_TEXT_HEIGHTS_MM = {"normal": 2.25, "title": 5.0}
_SIZE_FACTORS = {"dimtxt": 1., "dimasz": .8, "dimtsz": .6,
                 "dimexe": .5, "dimfxl": .5, "dimdle": .47, "dimgap": .37}
_BASE_STYLE = {
    "dimscale": 1., "dimtxt": 1., "dimtsz": .6,
    "dimexe": .5, "dimfxl": .5, "dimdle": .47, "dimgap": .37,
    "dimfxlon": 1, "dimexo": 0., "dimtad": 1, "dimjust": 0,
    "dimtix": 1, "dimtmove": 2, "dimtih": 0, "dimtoh": 0,
    "dimatfit": 3, "dimtofl": 1, "dimse1": 0, "dimse2": 0,
    "dimsd1": 0, "dimsd2": 0, "dimdec": 2, "dimzin": 0,
    "dimdsep": 46, "dimlfac": 1., "dimpost": "", "dimlunit": 2,
    "dimalt": 0, "dimtol": 0, "dimlim": 0, "dimtfill": 0,
    "dimclrd": 0, "dimclre": 0, "dimclrt": 0, "dimlwd": 0, "dimlwe": 0,
}



# A vertical dimension must be read from bottom to top even when snap noise
# places its axis just beyond 90 degrees.  The host folds its reading angle
# before snapping; that can turn +90 into -90.  Scope the correction to
# Architecture DIMENSIONs only, including subsequent native re-rendering.
_VERTICAL_READING_TOL = 0.01  # degrees; affects reading direction, not length


def install_arch_dimension_reading():
    from contextvars import ContextVar
    from core import ezdxf_patches
    from ezdxf.render.dim_linear import LinearDimension

    original_init = LinearDimension.__init__
    if getattr(original_init, "_architecture_vertical_reading", False):
        return
    # IngeCAD 0.8.0 installs its direction normalizer before loading plugins.
    # Never replace an unknown/unpatched renderer.
    if not getattr(original_init, "_ingecad_patch", False):
        return
    original_reading = ezdxf_patches.reading_angle
    architecture_scope = ContextVar("architecture_dimension_reading", default=False)

    def reading_angle(angle):
        if architecture_scope.get():
            upwards = float(angle) % 180.0
            if abs(upwards - 90.0) <= _VERTICAL_READING_TOL:
                return upwards
        return original_reading(angle)

    def init(renderer, dimension, ucs=None, override=None):
        token = architecture_scope.set(dimension.has_xdata(APPID))
        try:
            original_init(renderer, dimension, ucs, override)
        finally:
            architecture_scope.reset(token)

    init._ingecad_patch = True
    init._architecture_vertical_reading = True
    ezdxf_patches.reading_angle = reading_angle
    LinearDimension.__init__ = init


_preview_resources = local()


def _dimension_preview_drawing(live):
    """Reuse a scratch DXF in this thread. Never bind a preview to the live DXF."""
    import ezdxf

    style = _future_architecture_style(live)
    key = live.dxfversion, style
    cached = getattr(_preview_resources, "drawing", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    scratch = ezdxf.new(live.dxfversion)
    if style in scratch.styles:
        scratch.styles.get(style).update_dxf_attribs(dict(TEXT_STYLE_ATTRIBUTES))
    else:
        scratch.styles.new(style, dxfattribs=dict(TEXT_STYLE_ATTRIBUTES))
    scratch.dimstyles.new(DIMSTYLE_BASE, dxfattribs={**_BASE_STYLE, "dimtxsty": style})
    scratch.layers.add(LAYER, color=COLOR, lineweight=actions.LAYER_LINEWEIGHTS[LAYER])
    scratch.appids.add(APPID)
    _preview_resources.drawing = key, scratch
    return scratch


def preview_arch_dimension(command, document):
    """Render a native dimension in an isolated drawing, never the live DXF."""
    install_arch_dimension_reading()
    live = document.doc
    scratch = _dimension_preview_drawing(live)
    space = scratch.modelspace()
    try:
        result = command._new_dimension(space, DIMSTYLE_BASE, command._style_overrides(document))
        dim = result.dimension
        data = _metadata(document, command.metres_per_unit, text_type=command.text_type)
        if command.dimension_kind is not None:
            data["kind"] = command.dimension_kind
        dim.set_xdata(APPID, _payload(data))
        result.render()
        entities = []
        for entity in dim.virtual_entities():
            if entity.dxftype() == "POINT":  # construction points, not printed
                continue
            entity.dxf.layer = LAYER if LAYER in live.layers else "0"
            if entity.dxf.color in (0, 256):
                entity.dxf.color = COLOR
            entities.append(entity)
        return entities
    finally:
        for dim in list(space):
            name = dim.dxf.get("geometry", "")
            space.delete_entity(dim)
            if name in scratch.blocks:
                scratch.blocks.delete_block(name, safe=False)


def _point(value):
    point = point2(value)
    if len(value) > 2 and (not math.isfinite(float(value[2])) or abs(float(value[2])) > 1e-9):
        raise ValueError("Architecture dimension points must lie in the XY plane.")
    return point


@dataclass(frozen=True)
class DimensionGeometry:
    p1: tuple
    p2: tuple
    location: tuple
    angle: float
    start: tuple
    end: tuple
    measurement: float
    mode: str


def dimension_geometry(p1, p2, location, mode="aligned", angle=None):
    """Read-only projection used identically by creation and UI preview."""
    p1, p2, location = _point(p1), _point(p2), _point(location)
    delta = p2[0] - p1[0], p2[1] - p1[1]
    length = math.hypot(*delta)
    if not math.isfinite(length) or length <= 0:
        raise ValueError("Select two different dimension points.")
    if mode not in ("auto", "horizontal", "vertical", "aligned"):
        raise ValueError("Choose Auto, Horizontal, Vertical or Aligned dimension mode.")
    if mode == "aligned":
        if angle is not None:
            raise ValueError("An aligned dimension does not take a separate angle.")
        angle = math.degrees(math.atan2(delta[1], delta[0]))
    elif mode == "horizontal":
        angle = 0.
    elif mode == "vertical":
        angle = 90.
    elif angle is None:
        angle = cad_actions.linear_dim_angle(p1, p2, location)
    try:
        value = float(angle)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("The dimension angle must be finite.") from exc
    if isinstance(angle, bool) or not math.isfinite(value):
        raise ValueError("The dimension angle must be finite.")
    angle = value % 360
    theta = math.radians(angle)
    u, n = (math.cos(theta), math.sin(theta)), (-math.sin(theta), math.cos(theta))
    measurement = abs(math.fsum((delta[0] * u[0], delta[1] * u[1])))
    if measurement <= length * 1e-12:
        raise ValueError("The dimension must measure a nonzero length.")

    def project(point):
        offset = math.fsum(((location[0] - point[0]) * n[0],
                            (location[1] - point[1]) * n[1]))
        return point[0] + offset * n[0], point[1] + offset * n[1]

    start, end = project(p1), project(p2)
    if not all(math.isfinite(value) for point in (start, end) for value in point):
        raise ValueError("Dimension geometry exceeds the supported numeric range.")
    return DimensionGeometry(p1, p2, location, angle, start, end, measurement, mode)


@dataclass(frozen=True)
class AngularDimensionGeometry:
    vertex: tuple
    p1: tuple
    p2: tuple
    location: tuple
    radius: float
    start_angle: float
    end_angle: float
    sweep: float
    measurement: float
    swapped: bool
    mode: str = "angular"


def angular_dimension_geometry(vertex, p1, p2, location, *, region_free=True):
    """Native three-point angle; the cursor selects its minor or reflex sector.

    All calculations use vectors relative to the vertex. A straight angle is
    valid; coincident rays and a zero placement radius are not. ``region_free``
    is false for already ordered rays, such as an existing arc or a sector
    returned by ``angular_from_lines``.
    """
    vertex, p1, p2, location = map(_point, (vertex, p1, p2, location))
    lengths = tuple(math.hypot(point[0] - vertex[0], point[1] - vertex[1])
                    for point in (p1, p2, location))
    if not all(math.isfinite(value) for value in lengths):
        raise ValueError("Angular dimension geometry exceeds the supported numeric range.")
    if lengths[0] <= 0 or lengths[1] <= 0:
        raise ValueError("Select angle endpoints different from its vertex.")
    if lengths[2] <= 0:
        raise ValueError("Place the dimension arc away from the angle vertex.")
    original = p1
    if region_free:
        p1, p2 = cad_actions.angular_points(vertex, p1, p2, location)
    start = math.degrees(math.atan2(p1[1] - vertex[1], p1[0] - vertex[0])) % 360
    end = math.degrees(math.atan2(p2[1] - vertex[1], p2[0] - vertex[0])) % 360
    sweep = (end - start) % 360
    if min(sweep, 360 - sweep) <= 1e-10:
        raise ValueError("Select two different angle directions.")
    # The native renderer constructs the arc in absolute drawing coordinates.
    if not all(math.isfinite(center + sign * lengths[2])
               for center in vertex for sign in (-1, 1)):
        raise ValueError("Angular dimension geometry exceeds the supported numeric range.")
    return AngularDimensionGeometry(vertex, p1, p2, location, lengths[2],
                                    start, end, sweep, sweep, p1 != original)


def angular_preview_segments(geometry):
    """Read-only arc and radial guides; no dimension blocks or resources."""
    steps = max(2, min(180, math.ceil(geometry.sweep / 3)))
    vertex, radius = geometry.vertex, geometry.radius
    points = []
    for index in range(steps + 1):
        angle = math.radians(geometry.start_angle + geometry.sweep * index / steps)
        points.append((vertex[0] + radius * math.cos(angle),
                       vertex[1] + radius * math.sin(angle)))
    return [(vertex, points[0]), (vertex, points[-1]), *zip(points, points[1:])]


def slope_percentage_text(angle_degrees):
    """Unsigned rise/run percentage for an angular dimension's chosen sector.

    Folding modulo 180 degrees makes obtuse/reflex sectors and either ray
    order agree. Perpendicular rays have an infinite slope, rather than a
    huge finite value produced by floating-point ``tan(pi / 2)``.
    """
    try:
        angle = float(angle_degrees)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("The slope dimension angle must be finite.") from exc
    if isinstance(angle_degrees, bool) or not math.isfinite(angle):
        raise ValueError("The slope dimension angle must be finite.")
    acute = abs(math.remainder(angle, 180.))
    if math.isclose(acute, 90., rel_tol=0., abs_tol=1e-12):
        return "∞ %"
    return f"{100. * math.tan(math.radians(acute)):.2f} %"


def _dimension_text_type(text_type):
    if not isinstance(text_type, str) or text_type not in ("normal", "title"):
        raise ValueError("Choose a dimension text size of 2.25 or 5 mm on paper.")
    return text_type


def _saved_text_type(data):
    if "text_type" in data:
        return _dimension_text_type(data["text_type"])
    # Older dimensions stored the chosen paper height but not an explicit type.
    # Preserve that saved size instead of adopting the current global setting.
    paper = data.get("paper_mm")
    if isinstance(paper, bool):
        raise ValueError("Invalid Architecture dimension metadata.")
    try:
        paper = float(paper)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Invalid Architecture dimension metadata.") from exc
    if paper not in (2.25, 3., 5.):
        raise ValueError("Invalid Architecture dimension metadata.")
    return "title" if paper == 5. else "normal"


def _sizes(document, factor, *, text_type="normal"):
    text_type = _dimension_text_type(text_type)
    annotation_role = "body" if text_type == "normal" else "title"
    height = annotations.text_height(document, factor, text_type=annotation_role)
    return {"dimscale": 1., **{name: height * ratio for name, ratio in _SIZE_FACTORS.items()}}


def dimension_style_overrides(document, factor, *, text_type="normal"):
    """Native DIMSTYLE values in drawing units; creates no drawing resources."""
    factor = annotations.metres_per_unit(document, factor)
    return {**_BASE_STYLE, **_sizes(document, factor, text_type=text_type), "dimlfac": factor}


def angular_dimension_style_overrides(document, factor):
    """Degrees are dimensionless; drawing units affect the graphic sizes only."""
    return {**dimension_style_overrides(document, factor), "dimlfac": 1.,
            "dimaunit": 0, "dimadec": 2, "dimazin": 0}


def _tags(entity):
    if not entity.has_xdata(APPID):
        return ()
    return tuple((tag.code, tag.value) for tag in entity.get_xdata(APPID))


def dimension_data(entity):
    if entity is None or not getattr(entity, "is_alive", False) or entity.dxftype() != "DIMENSION":
        return None
    try:
        raw = "".join(str(value) for code, value in _tags(entity) if code == 1000)
        data = json.loads(raw) if len(raw) <= 2048 else None
        return data if isinstance(data, dict) and data.get("schema") == 1 and data.get("type") == "dimension" else None
    except (ValueError, TypeError, AttributeError):
        return None


def _metadata(document, factor, old=None, *, text_type="normal"):
    text_type = _dimension_text_type(text_type)
    scale = annotations.working_scale(document)
    paper = DIMENSION_TEXT_HEIGHTS_MM[text_type]
    return {**(old or {}), "schema": 1, "type": "dimension", "metres_per_unit": factor,
            "working_scale": scale, "paper_mm": paper, "text_type": text_type}


def _payload(data, old=()):
    return tuple(actions._tags(data) + [(code, value) for code, value in old if code != 1000])


def _locked(document, entity=None):
    name = entity.dxf.get("layer", "0") if entity is not None else LAYER
    return name in document.doc.layers and document.doc.layers.get(name).is_locked()


def _check_layer(document):
    if _locked(document):
        raise ValueError(_t('Layer {a0} is locked.', a0=LAYER))


def _on_model(document, entity):
    return (entity is not None and entity.is_alive and entity.doc is document.doc
            and entity.dxf.get("owner") == document.doc.modelspace().block_record_handle)


def _block_names(drawing):
    return {block.name for block in drawing.blocks}


def _block_used(drawing, name):
    folded = name.casefold()
    if annotative.block_referenced(drawing, name):
        return True
    for entity in drawing.entitydb.values():
        if entity.is_alive and entity.dxftype() == "INSERT" and entity.dxf.name.casefold() == folded:
            return True
    for style in drawing.dimstyles:
        if any(str(style.dxf.get(key, "")).casefold() == folded for key in ("dimblk", "dimblk1", "dimblk2", "dimldrblk")):
            return True
    return False


def _drop_blocks(drawing, names):
    # *D blocks may contain the arrow INSERTs. Remove those first, then an
    # arrow block made by this operation can also become unreferenced.
    for name in sorted(set(names), key=lambda name: (not name.startswith("*D"), name)):
        if name in drawing.blocks and not _block_used(drawing, name):
            drawing.blocks.delete_block(name, safe=False)


def _drop_layers(drawing, names):
    used = {str(entity.dxf.get("layer", "0")).casefold()
            for block in drawing.blocks for entity in block}
    used.add(str(drawing.header.get("$CLAYER", "0")).casefold())
    for name in names:
        if name in drawing.layers and name.casefold() not in used:
            drawing.layers.remove(name)


class _Resources:
    def __init__(self):
        self.text = TextStyleResource()
        self.style = None
        self.style_created = self.appid_created = self.layer_created = False

    def create(self, document):
        drawing = document.doc
        self.style_created = self.appid_created = self.layer_created = False
        self.layer_color_previous = None
        self.appid_created = APPID not in drawing.appids
        if self.appid_created:
            drawing.appids.add(APPID)
        self.layer_created = LAYER not in drawing.layers
        if self.layer_created:
            drawing.layers.add(LAYER, color=COLOR, lineweight=actions.LAYER_LINEWEIGHTS[LAYER])
        else:
            layer = drawing.layers.get(LAYER)
            actions.apply_architecture_layer_lineweight(drawing, LAYER)
            if abs(layer.dxf.color) != COLOR or layer.dxf.hasattr("true_color"):
                self.layer_color_previous = (
                    layer.dxf.color,
                    layer.dxf.get("true_color") if layer.dxf.hasattr("true_color") else None,
                    layer.dxf.hasattr("true_color"),
                )
                layer.color = COLOR
                if layer.dxf.hasattr("true_color"):
                    layer.dxf.discard("true_color")
        text_style = self.text.create(document)
        attributes = {**_BASE_STYLE, "dimtxsty": text_style}
        for index in range(1, len(drawing.dimstyles) + 2):
            name = DIMSTYLE_BASE if index == 1 else f"{DIMSTYLE_BASE}-{index}"
            if name not in drawing.dimstyles:
                self.style = drawing.dimstyles.new(name, dxfattribs=attributes)
                self.style_created = True
                return self.style.dxf.name
            style = drawing.dimstyles.get(name)
            if not annotative.is_annotative(style) and all(
                    style.dxf.get(key, None) == value for key, value in attributes.items()):
                self.style = style
                return style.dxf.name
        raise ValueError("A compatible Architecture dimension style could not be created.")

    def undo(self, document):
        drawing = document.doc
        if self.style_created and self.style is not None and self.style.is_alive:
            name = self.style.dxf.name
            if (name in drawing.dimstyles and drawing.dimstyles.get(name) is self.style
                    and str(drawing.header.get("$DIMSTYLE", "")).casefold() != name.casefold()
                    and not any(entity.is_alive and entity.dxftype() in ("DIMENSION", "ARC_DIMENSION")
                                and str(entity.dxf.get("dimstyle", "")).casefold() == name.casefold()
                                for entity in drawing.entitydb.values())):
                drawing.dimstyles.remove(name)
        self.text.undo(document)
        if self.layer_color_previous is not None and LAYER in drawing.layers:
            layer = drawing.layers.get(LAYER)
            color, true_color, had_true_color = self.layer_color_previous
            layer.dxf.color = color
            if had_true_color:
                layer.dxf.true_color = true_color
            elif layer.dxf.hasattr("true_color"):
                layer.dxf.discard("true_color")
        if self.appid_created and APPID in drawing.appids and not any(
                entity.has_xdata(APPID) for block in drawing.blocks for entity in block):
            drawing.appids.remove(APPID)
        if self.layer_created:
            _drop_layers(drawing, (LAYER,))


def _check_associations(document, refs, allowed_bits=(1, 2)):
    if refs is None:
        return
    if not isinstance(refs, dict) or any(bit not in allowed_bits or not isinstance(ref, dimassoc.Reference)
                                         for bit, ref in refs.items()):
        raise ValueError("Dimension object-snap associations are invalid.")
    for ref in refs.values():
        for handle in (*ref.handles, *(ref.others or [])):
            source = document.doc.entitydb.get(handle)
            if source is None or not source.is_alive:
                raise ValueError("Dimension object-snap associations are invalid.")


class AddArchitectureDimensionCommand(Command):
    name = "Create Architecture dimension"
    needs_regen = True
    association_bits = (1, 2)
    dimension_kind = None

    def __init__(self, document, p1, p2, location, *, mode="aligned", angle=None,
                 metres_per_unit=None, associate=None, text_type="normal"):
        geometry = dimension_geometry(p1, p2, location, mode, angle)
        self._initialize(document, geometry, metres_per_unit, associate, text_type=text_type)
        if not math.isfinite(self.geometry.measurement * self.metres_per_unit):
            raise ValueError("Dimension geometry exceeds the supported numeric range.")

    def _initialize(self, document, geometry, metres_per_unit, associate, *, text_type="normal"):
        actions._check_modelspace(document)
        _check_layer(document)
        self.geometry = geometry
        self.text_type = _dimension_text_type(text_type)
        self.metres_per_unit = annotations.metres_per_unit(document, metres_per_unit)
        self._style_overrides(document)
        _check_associations(document, associate, self.association_bits)
        self.associate = associate
        self.dim = None
        self._drawing = document.doc
        self._resources = _Resources()
        self._applied = self._ever_applied = False
        self._created_blocks = set()
        self._created_layers = set()
        self.space(document)

    def _style_overrides(self, document):
        return dimension_style_overrides(document, self.metres_per_unit,
                                         text_type=self.text_type)

    def _new_dimension(self, space, style, override):
        geometry = self.geometry
        result = space.add_linear_dim(
            base=geometry.start, p1=geometry.p1, p2=geometry.p2, angle=geometry.angle,
            dimstyle=style, text="<>", override=override,
            dxfattribs={"layer": LAYER, "color": 256})
        if geometry.mode == "aligned":
            result.dimension.dxf.dimtype = (result.dimension.dxf.dimtype & ~7) | 1
        return result

    def _dimension_text(self):
        return "<>"

    @property
    def entity(self):
        return self.dim

    @property
    def entities(self):
        return [] if self.dim is None else [self.dim]

    def do(self, document):
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        if document.doc is not self._drawing:
            raise ValueError("Create Architecture dimensions in the current Model drawing.")
        if not self._ever_applied:
            actions._check_modelspace(document)
        _check_layer(document)
        _check_associations(document, self.associate, self.association_bits)
        override = self._style_overrides(document)
        drawing, space = document.doc, self.space(document)
        old_blocks = _block_names(drawing)
        old_layers = {entry.dxf.name for entry in drawing.layers}
        dirty, revision = document.dirty, document.revision
        self.dim = None
        try:
            style = self._resources.create(document)
            result = self._new_dimension(space, style, override)
            self.dim = result.dimension
            data = _metadata(document, self.metres_per_unit, text_type=self.text_type)
            if self.dimension_kind is not None:
                data["kind"] = self.dimension_kind
            self.dim.set_xdata(APPID, _payload(data))
            install_arch_dimension_reading()
            result.render()
            cad_actions._stamp_dim_block_byblock(document, self.dim)
            if self.associate and dimassoc.dimassoc_mode(document) == 2:
                dimassoc.attach(document, self.dim, self.associate)
        except Exception:
            if self.dim is not None and self.dim.is_alive:
                dimassoc.detach(document, self.dim)
                space.delete_entity(self.dim)
            _drop_blocks(drawing, _block_names(drawing) - old_blocks)
            self._resources.undo(document)
            _drop_layers(drawing, {entry.dxf.name for entry in drawing.layers} - old_layers)
            self.dim = None
            document.dirty, document.revision = dirty, revision
            raise
        self._created_blocks = _block_names(drawing) - old_blocks
        self._created_layers = {entry.dxf.name for entry in drawing.layers} - old_layers
        self._applied = self._ever_applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        if document.doc is not self._drawing:
            raise ValueError("Create Architecture dimensions in the current Model drawing.")
        blocks = set(self._created_blocks)
        if self.dim is not None and self.dim.is_alive:
            blocks.add(self.dim.dxf.get("geometry", ""))
            self.removed_handles = [self.dim.dxf.handle]
            dimassoc.detach(document, self.dim)
            self.space(document).delete_entity(self.dim)
        _drop_blocks(document.doc, blocks)
        self._resources.undo(document)
        _drop_layers(document.doc, self._created_layers)
        self.dim = None
        self._applied = False
        document.dirty = True


def add_arch_dimension(document, p1, p2, location, *, mode="aligned", angle=None,
                       metres_per_unit=None, associate=None, text_type="normal"):
    """Create an aligned dimension by default; explicit legacy API modes remain available."""
    return AddArchitectureDimensionCommand(document, p1, p2, location, mode=mode, angle=angle,
                                            metres_per_unit=metres_per_unit, associate=associate,
                                            text_type=text_type)


@dataclass(frozen=True)
class RadialDimensionGeometry:
    center: tuple
    radius: float
    location: tuple
    measurement: float
    mode: str = "radius"


def radial_dimension_geometry(center, radius, location):
    center, location = _point(center), _point(location)
    radius = float(radius)
    distance = math.dist(center, location)
    if not math.isfinite(radius) or radius <= 0 or not math.isfinite(distance) or distance <= 0:
        raise ValueError("A radial dimension needs a positive radius and a direction.")
    if not all(math.isfinite(c + sign * radius) for c in center for sign in (-1, 1)):
        raise ValueError("Dimension geometry exceeds the supported numeric range.")
    return RadialDimensionGeometry(center, radius, location, radius)


class AddArchitectureRadiusDimensionCommand(AddArchitectureDimensionCommand):
    """Native editable DXF radius with the architectural scale and layer."""
    name = "Create Architecture radius dimension"
    association_bits = ()
    dimension_kind = "radius"

    def __init__(self, document, center, radius, location, *, metres_per_unit=None):
        geometry = radial_dimension_geometry(center, radius, location)
        self._initialize(document, geometry, metres_per_unit, None)
        if not math.isfinite(geometry.radius*self.metres_per_unit):
            raise ValueError("Dimension geometry exceeds the supported numeric range.")

    def _style_overrides(self, document):
        return {**dimension_style_overrides(document, self.metres_per_unit),
                "dimtix": 0, "dimtofl": 0}

    def _new_dimension(self, space, style, override):
        g = self.geometry
        return space.add_radius_dim(center=g.center, radius=g.radius, location=g.location,
                                    dimstyle=style, text="<>", override=override,
                                    dxfattribs={"layer": LAYER, "color": 256})


def add_arch_radius_dimension(document, center, radius, location, *, metres_per_unit=None):
    return AddArchitectureRadiusDimensionCommand(document, center, radius, location,
                                                   metres_per_unit=metres_per_unit)


class AddArchitectureAngularDimensionCommand(AddArchitectureDimensionCommand):
    name = "Create Architecture angular dimension"
    association_bits = (1, 2, 4)
    dimension_kind = "angular"

    def __init__(self, document, vertex, p1, p2, location, *, metres_per_unit=None,
                 associate=None, region_free=True):
        geometry = angular_dimension_geometry(vertex, p1, p2, location, region_free=region_free)
        _check_associations(document, associate, self.association_bits)
        if associate is not None:
            # Callers tie bits 1/2 to their input rays. The cursor may reverse
            # them to select a reflex angle; carry the native references too.
            associate = {({1: 2, 2: 1}.get(bit, bit) if geometry.swapped else bit): ref
                         for bit, ref in associate.items()}
        self._initialize(document, geometry, metres_per_unit, associate)

    def _style_overrides(self, document):
        return angular_dimension_style_overrides(document, self.metres_per_unit)

    def _new_dimension(self, space, style, override):
        geometry = self.geometry
        return space.add_angular_dim_3p(
            base=geometry.location, center=geometry.vertex, p1=geometry.p1, p2=geometry.p2,
            dimstyle=style, text=self._dimension_text(), override=override,
            dxfattribs={"layer": LAYER, "color": 256})


def add_arch_angular_dimension(document, vertex, p1, p2, location, *, metres_per_unit=None,
                               associate=None, region_free=True):
    """An atomic, native angle in degrees with the architectural graphic style."""
    return AddArchitectureAngularDimensionCommand(
        document, vertex, p1, p2, location, metres_per_unit=metres_per_unit,
        associate=associate, region_free=region_free)


class AddArchitectureSlopeDimensionCommand(AddArchitectureAngularDimensionCommand):
    """Native angular geometry with a managed, derived percentage label."""
    name = "Create Architecture slope dimension"
    dimension_kind = "slope"

    def _dimension_text(self):
        return slope_percentage_text(self.geometry.measurement)


def add_arch_slope_dimension(document, vertex, p1, p2, location, *, metres_per_unit=None,
                             associate=None, region_free=True):
    """An atomic native angular dimension labelled as a slope percentage."""
    return AddArchitectureSlopeDimensionCommand(
        document, vertex, p1, p2, location, metres_per_unit=metres_per_unit,
        associate=associate, region_free=region_free)


def _entity_tags(entity):
    return tuple((tag.code, str(tag.value)) for tag in TagCollector.dxftags(entity))


def _block_fingerprint(drawing, name):
    if not name or name not in drawing.blocks:
        return None
    block = drawing.blocks.get(name)
    return tuple(_entity_tags(entity) for entity in block)


def _fingerprint(document, entity):
    override = entity.override()
    style_name = entity.dxf.get("dimstyle", "Standard")
    text_name = override.get("dimtxsty", "Standard")
    resources = []
    for table, name in ((document.doc.dimstyles, style_name), (document.doc.styles, text_name)):
        resources.append(_entity_tags(table.get(name)) if name in table else None)
    return (_entity_tags(entity), _block_fingerprint(document.doc, entity.dxf.get("geometry")),
            tuple(resources))


@dataclass(frozen=True)
class DimensionState:
    attributes: dict
    xdata: object
    block_name: str
    block_attributes: dict
    block_record_attributes: dict
    block_entities: tuple
    block_fingerprint: object


def _snapshot(document, entity):
    name = entity.dxf.get("geometry", "")
    block = document.doc.blocks.get(name) if name in document.doc.blocks else None
    attrs = deepcopy(entity.dxf.all_existing_dxf_attribs())
    return DimensionState(attrs, deepcopy(entity.xdata), name,
                          deepcopy(block.block.dxf.all_existing_dxf_attribs()) if block else {},
                          deepcopy(block.block_record.dxf.all_existing_dxf_attribs()) if block else {},
                          tuple(e.copy() for e in block) if block else (),
                          _block_fingerprint(document.doc, name))


def _assign(entity, attributes, xdata):
    keep = {"handle", "owner"}
    for name in tuple(entity.dxf.all_existing_dxf_attribs()):
        if name not in attributes and name not in keep:
            entity.dxf.discard(name)
    for name, value in attributes.items():
        if name not in keep:
            entity.dxf.set(name, value)
    entity.xdata = deepcopy(xdata)


def _restored_block(document, state):
    drawing, name = document.doc, state.block_name
    if not name:
        return None
    if name in drawing.blocks and _block_fingerprint(drawing, name) == state.block_fingerprint:
        return name
    # Never overwrite a shared block another dimension now uses. A private
    # restored block has the same exact primitives, with fresh DXF handles.
    if name in drawing.blocks:
        block = drawing.blocks.new_anonymous_block(type_char="D")
    else:
        block = drawing.blocks.new(name)
    for target, attributes in ((block.block, state.block_attributes),
                               (block.block_record, state.block_record_attributes)):
        for key, value in attributes.items():
            if key not in ("handle", "owner", "name"):
                target.dxf.set(key, value)
    for entity in state.block_entities:
        block.add_entity(entity.copy())
    return block.name


def _restore_state(document, entity, state):
    attributes = dict(state.attributes)
    name = _restored_block(document, state)
    if name is not None:
        attributes["geometry"] = name
    _assign(entity, attributes, state.xdata)


def _validate_dimension(document, entity):
    if entity.dxftype() != "DIMENSION" or int(entity.dxf.dimtype) & 7 not in (0, 1, 4, 5):
        raise ValueError("Select a native linear, aligned, radial or angular Architecture dimension.")
    normal = entity.dxf.get("extrusion", (0, 0, 1))
    if (not all(math.isfinite(value) for value in normal)
            or abs(normal[0]) > 1e-9 or abs(normal[1]) > 1e-9 or abs(normal[2]) <= 1e-12):
        raise ValueError("Architecture dimension points must lie in the XY plane.")
    kind = int(entity.dxf.dimtype) & 7
    if kind == 4:
        center, rim = _point(entity.dxf.defpoint), _point(entity.dxf.defpoint4)
        radial_dimension_geometry(center, math.dist(center,rim), rim)
        _point(entity.dxf.text_midpoint)
    else:
        for name in ("defpoint", "defpoint2", "defpoint3", "text_midpoint"):
            _point(entity.dxf.get(name))
    if kind == 5:
        angular_dimension_geometry(entity.dxf.defpoint4, entity.dxf.defpoint2,
                                   entity.dxf.defpoint3, entity.dxf.defpoint,
                                   region_free=False)
    if annotative.representations(entity):
        raise ValueError("Native annotation representations cannot be resized as Architecture dimensions.")
    override = entity.override()
    style_name = override.get("dimtxsty", "Standard")
    if style_name not in document.doc.styles or document.doc.styles.get(style_name).dxf.get("height", 0):
        raise ValueError("Architecture dimension text needs a style with zero fixed height.")
    return override


@dataclass(frozen=True)
class DimensionChange:
    entity: object
    overrides: dict
    tags: tuple
    old: DimensionState
    fingerprint: tuple
    render: bool
    text: str | None = None
    invalid_slope: bool = False


@dataclass
class DimensionUpdatePlan:
    changes: tuple
    statuses: dict
    warnings: tuple
    _drawing: object
    _settings: tuple
    _handles: tuple
    _applied: bool = False
    _finalized: bool = False
    _created_blocks: set = field(default_factory=set)
    _created_layers: set = field(default_factory=set)

    @property
    def changed_entities(self):
        return tuple(change.entity for change in self.changes)


def _handles(document):
    return tuple(entity.dxf.handle for entity in document.doc.modelspace()
                 if entity.is_alive and entity.dxftype() == "DIMENSION" and entity.has_xdata(APPID))


def dimension_update_plan(document, *, _candidates=None):
    """Read-only plan for this plugin's native dimensions, never foreign ones."""
    changes, statuses = [], {}
    invalid_slopes, locked_slopes = set(), set()
    candidates = (document.doc.modelspace() if _candidates is None
                  else _candidates.tagged(APPID))
    for entity in candidates:
        if entity.dxftype() != "DIMENSION" or not entity.has_xdata(APPID):
            continue
        handle = entity.dxf.handle
        data = dimension_data(entity)
        slope = data is not None and data.get("kind") == "slope"
        try:
            if data is None:
                raise ValueError("Invalid Architecture dimension metadata.")
            text_type = _saved_text_type(data)
            factor = annotations.metres_per_unit(document, data["metres_per_unit"])
            current = _validate_dimension(document, entity)
            if slope and int(entity.dxf.dimtype) & 7 != 5:
                raise ValueError("Invalid Architecture dimension metadata.")
            desired = _sizes(document, factor, text_type=text_type)
            render = any(not math.isclose(float(current.get(key, 0)), value, rel_tol=1e-12, abs_tol=0)
                         for key, value in desired.items())
            text = slope_percentage_text(entity.get_measurement()) if slope else None
            if text is not None and (entity.dxf.get("text", "<>") != text
                                     or not _block_has_text(entity, text)):
                render = True
            old_tags = _tags(entity)
            tags = _payload(_metadata(document, factor, data, text_type=text_type), old_tags)
            needs_update = render or tags != old_tags
            if needs_update and _locked(document, entity):
                statuses[handle] = "locked"
                if slope:
                    locked_slopes.add(handle)
                continue
            statuses[handle] = "valid"
            if needs_update:
                changes.append(DimensionChange(entity, desired, tags, _snapshot(document, entity),
                                               _fingerprint(document, entity), render, text))
        except (ValueError, TypeError, ArithmeticError, AttributeError, KeyError):
            statuses[handle] = "invalid"
            if slope:
                invalid_slopes.add(handle)
                if _locked(document, entity):
                    statuses[handle] = "locked"
                    locked_slopes.add(handle)
                elif (entity.dxf.get("text", "<>") != INVALID_SLOPE_TEXT
                      or not _block_has_text(entity, INVALID_SLOPE_TEXT)):
                    # Do not keep an apparently valid numeric percentage after
                    # a ray collapses. The native definition remains untouched;
                    # a private copy of its last graphics carries the marker.
                    changes.append(DimensionChange(
                        entity, {}, _tags(entity), _snapshot(document, entity),
                        _fingerprint(document, entity), True, INVALID_SLOPE_TEXT, True))
    warnings = []
    if any(status == "locked" and handle not in locked_slopes for handle, status in statuses.items()):
        warnings.append("Some Architecture dimensions are on locked layers and could not be resized.")
    if locked_slopes:
        warnings.append("Some Architecture slope dimensions are on locked layers and could not be updated.")
    if any(status == "invalid" and handle not in invalid_slopes for handle, status in statuses.items()):
        warnings.append("Some Architecture dimensions have invalid geometry, units or text styles.")
    if invalid_slopes - locked_slopes:
        warnings.append("Some Architecture slope dimensions have invalid geometry, units or text styles; their labels show — %.")
    return DimensionUpdatePlan(tuple(changes), statuses, tuple(warnings), document.doc,
                               annotations.annotation_settings(document),
                               _handles(document) if _candidates is None else
                               tuple(e.dxf.handle for e in candidates if e.is_alive
                                     and e.dxftype() == "DIMENSION" and e.has_xdata(APPID)))


def _block_has_text(entity, text):
    """Compare actual block text too: native undo may restore an older block."""
    name = entity.dxf.get("geometry", "")
    if name not in entity.doc.blocks:
        return False
    labels = [item for item in entity.doc.blocks.get(name)
              if item.dxftype() in ("TEXT", "MTEXT")]
    return bool(labels) and all(item.plain_text() == text for item in labels)


def _invalid_slope_candidate(document, change):
    """Replace a stale number without asking the renderer to use bad rays.

    The copy is private even when a foreign dimension shares the old block;
    the normal transaction snapshot can restore it exactly on failure/undo.
    """
    state = change.old
    attributes = {key: value for key, value in state.attributes.items()
                  if key not in ("handle", "owner", "geometry")}
    candidate = Dimension.new(dxfattribs=attributes, doc=document.doc)
    candidate.xdata = deepcopy(state.xdata)
    candidate.dxf.text = change.text
    block = document.doc.blocks.new_anonymous_block(type_char="D")
    for target, attrs in ((block.block, state.block_attributes),
                          (block.block_record, state.block_record_attributes)):
        for key, value in attrs.items():
            if key not in ("handle", "owner", "name"):
                target.dxf.set(key, value)
    labels = []
    for entity in state.block_entities:
        clone = entity.copy()
        block.add_entity(clone)
        if clone.dxftype() == "MTEXT":
            clone.text = change.text
            labels.append(clone)
        elif clone.dxftype() == "TEXT":
            clone.dxf.text = change.text
            labels.append(clone)
    if not labels:
        position = (0., 0.)
        for name in ("text_midpoint", "defpoint", "defpoint4"):
            try:
                position = _point(candidate.dxf.get(name))
                break
            except (ValueError, TypeError, ArithmeticError, AttributeError):
                continue
        try:
            height = float(candidate.override().get("dimtxt", 1.))
            if not math.isfinite(height) or height <= 0:
                height = 1.
        except (ValueError, TypeError, ArithmeticError, AttributeError):
            height = 1.
        block.add_mtext(change.text, dxfattribs={"insert": position, "char_height": height,
                                               "layer": "0", "color": 0})
    candidate.dxf.geometry = block.name
    candidate.set_xdata(APPID, change.tags)
    return candidate


def _render_candidate(document, change):
    from core.ezdxf_patches import upright_dimension

    if change.invalid_slope:
        return _invalid_slope_candidate(document, change)
    source = change.entity
    attributes = {key: value for key, value in source.dxf.all_existing_dxf_attribs().items()
                  if key not in ("handle", "owner", "geometry")}
    candidate = Dimension.new(dxfattribs=attributes, doc=document.doc)
    candidate.xdata = deepcopy(source.xdata)
    if change.text is not None:
        candidate.dxf.text = change.text
    upright_dimension(candidate)
    override = candidate.override()
    override.update(change.overrides)
    manual = bool(int(source.dxf.dimtype) & 128)
    old_text = next((tuple(entity.dxf.insert) for entity in source.virtual_entities()
                     if entity.dxftype() in ("TEXT", "MTEXT")), None) if manual else None
    if manual:
        override.user_location_override(candidate.dxf.text_midpoint)
    install_arch_dimension_reading()
    override.render()
    cad_actions._stamp_dim_block_byblock(document, candidate)
    if old_text is not None:
        new_text = cad_actions._block_text_insert(document, candidate.dxf.geometry)
        if new_text is not None:
            cad_actions._shift_block_text(document, candidate, old_text[0] - new_text[0], old_text[1] - new_text[1])
    candidate.set_xdata(APPID, change.tags)
    return candidate


def apply_dimension_updates(document, plan, *, keep_old_blocks=False):
    """Apply atomically; optionally retain original blocks until finalization."""
    if (plan._applied or document.doc is not plan._drawing
            or annotations.annotation_settings(document) != plan._settings or _handles(document) != plan._handles
            or any(not _on_model(document, change.entity)
                   or _fingerprint(document, change.entity) != change.fingerprint for change in plan.changes)):
        raise ValueError("An Architecture dimension changed before it could be resized.")
    if any(_locked(document, change.entity) for change in plan.changes):
        raise ValueError("An Architecture dimension layer became locked before resizing.")
    drawing, dirty, revision = document.doc, document.dirty, document.revision
    blocks, layers = _block_names(drawing), {entry.dxf.name for entry in drawing.layers}
    applied = []
    try:
        for change in plan.changes:
            candidate = _render_candidate(document, change) if change.render else None
            applied.append(change)
            if candidate is not None:
                _assign(change.entity, candidate.dxf.all_existing_dxf_attribs(), candidate.xdata)
            else:
                change.entity.set_xdata(APPID, change.tags)
    except Exception:
        for change in reversed(applied):
            _restore_state(document, change.entity, change.old)
        _drop_blocks(drawing, _block_names(drawing) - blocks)
        _drop_layers(drawing, {entry.dxf.name for entry in drawing.layers} - layers)
        document.dirty, document.revision = dirty, revision
        raise
    plan._created_blocks = _block_names(drawing) - blocks
    plan._created_layers = {entry.dxf.name for entry in drawing.layers} - layers
    plan._finalized = False
    plan._applied = True
    if not keep_old_blocks:
        finalize_dimension_updates(document, plan)
    if plan.changes:
        document.dirty = True
    return plan.changed_entities


def finalize_dimension_updates(document, plan):
    """Release unreferenced old blocks after a successful larger transaction."""
    if document.doc is not plan._drawing:
        raise ValueError("An Architecture dimension changed before it could be resized.")
    if plan._applied and not plan._finalized:
        _drop_blocks(document.doc, (change.old.block_name for change in plan.changes))
        plan._finalized = True


def restore_dimension_updates(document, plan):
    """Restore old graphics/settings, independent of the current work scale.

    Before finalization the original block objects survive intact. After
    finalization (normal undo), stored native primitives rebuild an exact
    drawing of the old dimension without modifying any shared block.
    """
    if document.doc is not plan._drawing:
        raise ValueError("An Architecture dimension changed before it could be resized.")
    if not plan._applied:
        return ()
    current = set(plan._created_blocks)
    for change in reversed(plan.changes):
        if change.entity.is_alive:
            current.add(change.entity.dxf.get("geometry", ""))
            _restore_state(document, change.entity, change.old)
    _drop_blocks(document.doc, current)
    _drop_layers(document.doc, plan._created_layers)
    plan._applied = False
    if plan.changes:
        document.dirty = True
    return plan.changed_entities
