# SPDX-License-Identifier: GPL-3.0-or-later
"""An ordered column of native texts, moved in one reversible operation.

Bounds are measured from the same glyph renderer as the canvas.  In
particular, a wrapped or formatted MTEXT is not a one-line char_height box.
The coordinate frame is fixed when the plan is made; the first entity is
never edited and all other edits are translations in the drawing's XY plane.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

from ezdxf.addons.drawing.backend import Backend
from ezdxf.math import BoundingBox2d

from core.commands import Command
from core.ucs import Ucs, WORLD


Bounds = tuple[float, float, float, float]
Point = tuple[float, float]


def _frame(value):
    value = WORLD if value is None else value
    if not isinstance(value, Ucs) or not all(
            math.isfinite(float(v)) for v in (value.ox, value.oy, value.angle)):
        raise ValueError("The text alignment coordinate system is invalid.")
    return value


def _current_space(document):
    if document is None or getattr(document, "doc", None) is None:
        raise ValueError("Open a drawing before aligning texts.")
    space = document.current_space()
    if not (space.is_modelspace or space.is_any_paperspace):
        raise ValueError("Select independent texts in Model or paper space.")
    return space


def _point(value):
    try:
        x, y, z = (float(v) for v in value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Text geometry must be finite and lie in the XY plane.") from exc
    if not all(math.isfinite(v) for v in (x, y, z)) or abs(z) > 1e-9:
        raise ValueError("Text geometry must be finite and lie in the XY plane.")
    return x, y


def _identity(document, entity, space):
    if (entity is None or not getattr(entity, "is_alive", False)
            or entity.dxftype() not in ("TEXT", "MTEXT")):
        raise ValueError("Select an independent TEXT or MTEXT entity.")
    handle = entity.dxf.get("handle")
    if (entity.doc is not document.doc
            or entity.dxf.get("owner") != space.block_record_handle
            or not handle or document.doc.entitydb.get(handle) is not entity):
        raise ValueError("Select independent texts in the current drawing space.")


def _validate(document, entity, space):
    _identity(document, entity, space)
    layer_name = entity.dxf.get("layer", "0")
    if layer_name not in document.doc.layers:
        raise ValueError("The selected text layer is missing.")
    if document.doc.layers.get(layer_name).is_locked():
        raise ValueError("Texts on locked layers cannot be aligned.")
    style = entity.dxf.get("style", "Standard")
    if style not in document.doc.styles:
        raise ValueError("The selected text style is missing.")

    from .quantities import quantity_data

    if (quantity_data(entity) or {}).get("type") == "vertex-number":
        raise ValueError("Vertex numbers follow their polygon; select independent texts instead.")

    _point(entity.dxf.insert)
    extrusion = entity.dxf.get("extrusion", (0, 0, 1))
    if (not all(math.isfinite(float(v)) for v in extrusion)
            or abs(extrusion[0]) > 1e-9 or abs(extrusion[1]) > 1e-9
            or extrusion[2] <= 0):
        raise ValueError("Text geometry must be finite and lie in the XY plane.")
    for value in entity.dxf.all_existing_dxf_attribs().values():
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Text geometry must be finite and lie in the XY plane.")
    height_name = "height" if entity.dxftype() == "TEXT" else "char_height"
    height = float(entity.dxf.get(height_name, 0.0))
    if not math.isfinite(height) or height <= 0:
        raise ValueError("Text height must be finite and greater than zero.")

    if entity.dxftype() == "TEXT":
        if entity.dxf.hasattr("align_point"):
            _point(entity.dxf.align_point)
        if (abs(float(entity.dxf.get("thickness", 0))) > 1e-9
                or float(entity.dxf.get("width", 1.0)) <= 0):
            raise ValueError("Text geometry must be finite and lie in the XY plane.")
    else:
        if float(entity.dxf.get("width", 0.0)) < 0:
            raise ValueError("The selected text cannot be measured reliably.")
        if entity.dxf.hasattr("text_direction"):
            direction = _point(entity.dxf.text_direction)
            if math.hypot(*direction) <= 1e-12:
                raise ValueError("The selected text cannot be measured reliably.")
        columns = getattr(entity, "_columns", None)
        if columns is not None and (columns.linked_columns or columns.linked_handles):
            raise ValueError("Linked MTEXT columns cannot be aligned as independent texts.")

    # A nondefault AutoCAD annotation representation has its own insertion
    # point in an external context object. Moving only the entity would leave
    # what the user sees in place. Architecture's own labels are ordinary
    # TEXTs and remain fully supported, with their associations untouched.
    from core import annotative

    if space.is_modelspace:
        rep = annotative.representation_for(
            entity, annotative.current_scale(document.doc),
            annotative.all_visible(space))
        if rep is not None:
            raise ValueError("Select texts displayed at their default annotation representation.")


def _freeze(value):
    """An immutable, exact comparison of DXF state, without exporting it.

    Exporting old MTEXT columns can itself write XDATA.  Likewise copying an
    entity normally copies its extension dictionary into the live document.
    Neither operation belongs in a selection or a preview.
    """
    if value is None or isinstance(value, (str, bytes, int, float, bool)):
        return value
    if isinstance(value, dict):
        return tuple(sorted((key, _freeze(item)) for key, item in value.items()))
    if hasattr(value, "code") and hasattr(value, "value"):
        return value.code, _freeze(value.value)
    if isinstance(value, (list, tuple, set, frozenset)):
        items = tuple(_freeze(item) for item in value)
        return tuple(sorted(items)) if isinstance(value, (set, frozenset)) else items
    if hasattr(value, "__iter__"):
        return tuple(_freeze(item) for item in value)
    return _freeze(vars(value))


def _signature(entity):
    columns = getattr(entity, "_columns", None)
    extension = getattr(entity, "extension_dict", None)
    return (
        _freeze(entity.dxf.all_existing_dxf_attribs()),
        entity.text if entity.dxftype() == "MTEXT" else None,
        _freeze(columns), _freeze(entity.xdata), _freeze(entity.appdata),
        _freeze(entity.reactors), entity.proxy_graphic,
        extension.handle if extension is not None else None,
    )


def _resources(document, entities, space):
    from core import annotative

    def records(table, names):
        out = []
        for name in sorted(set(names)):
            if name not in table:
                out.append((name, None))
                continue
            record = table.get(name)
            out.append((name, id(record),
                        _freeze(record.dxf.all_existing_dxf_attribs()),
                        _freeze(record.xdata)))
        return tuple(out)

    return (
        document.doc.dxfversion,
        records(document.doc.styles, (e.dxf.get("style", "Standard") for e in entities)),
        records(document.doc.layers, (e.dxf.get("layer", "0") for e in entities)),
        _freeze(annotative.current_scale(document.doc)),
        annotative.all_visible(space),
        tuple(_freeze(annotative.representations(e)) for e in entities),
        tuple(document.doc.header.get(key) for key in
              ("$LTSCALE", "$INSUNITS", "$MEASUREMENT", "$DWGCODEPAGE")),
    )


@dataclass(frozen=True)
class _State:
    attributes: dict
    text: str | None
    columns: object
    xdata: object
    appdata: object
    reactors: object
    proxy_graphic: bytes | None


def _snapshot(entity):
    return _State(
        copy.deepcopy(entity.dxf.all_existing_dxf_attribs()),
        entity.text if entity.dxftype() == "MTEXT" else None,
        copy.deepcopy(getattr(entity, "_columns", None)),
        copy.deepcopy(entity.xdata), copy.deepcopy(entity.appdata),
        copy.deepcopy(entity.reactors), entity.proxy_graphic,
    )


def _restore(entity, state):
    for key in tuple(entity.dxf.all_existing_dxf_attribs()):
        if key not in state.attributes:
            entity.dxf.discard(key)
    for key, value in state.attributes.items():
        entity.dxf.set(key, value)
    if entity.dxftype() == "MTEXT":
        entity.text = state.text
        entity._columns = copy.deepcopy(state.columns)
    entity.xdata = copy.deepcopy(state.xdata)
    entity.appdata = copy.deepcopy(state.appdata)
    entity.reactors = copy.deepcopy(state.reactors)
    entity.proxy_graphic = state.proxy_graphic


class _BoundsBackend(Backend):
    """Measure frontend primitives without the optional recording backend.

    IngeCAD's frozen application includes Backend because its canvas uses it.
    It need not include ezdxf's Recorder, which the application never imports
    and a plugin loaded as data cannot add to an already-built executable.

    Transform every vertex/control point to the chosen UCS *before* finding
    its bounds. Bezier control polygons conservatively contain their glyphs;
    transforming an already axis-aligned box would inflate a rotated column.
    No path or glyph from the renderer's font cache is modified.
    """

    def __init__(self, frame):
        super().__init__()
        self.frame = frame
        self.bounds = BoundingBox2d()
        self.vertex_count = 0

    def _extend(self, vertices):
        points = [self.frame.to_ucs(float(v[0]), float(v[1])) for v in vertices]
        if not all(math.isfinite(value) for point in points for value in point):
            raise ValueError("The selected text cannot be measured reliably.")
        if points:
            self.bounds.extend(points)
            self.vertex_count += len(points)

    def set_background(self, color):
        pass

    def draw_point(self, pos, properties):
        self._extend((pos,))

    def draw_line(self, start, end, properties):
        self._extend((start, end))

    def draw_solid_lines(self, lines, properties):
        self._extend(point for line in lines for point in line)

    def draw_path(self, path, properties):
        self._extend(path.control_vertices())

    def draw_filled_paths(self, paths, properties):
        for path in paths:
            if len(path):
                self._extend(path.control_vertices())

    def draw_filled_polygon(self, points, properties):
        self._extend(points.vertices())

    def draw_image(self, image_data, properties):
        # Native TEXT/MTEXT renders as glyphs, lines and polygons. An image
        # would mean unsupported content, not a safely measured text box.
        raise ValueError("The selected text cannot be measured reliably.")

    def clear(self):
        self.bounds = BoundingBox2d()
        self.vertex_count = 0


def _measure(document, entity, frame, space, context=None, *, validate=True):
    from core import annotative
    from render.backend import TolerantFrontend, TolerantRenderContext, frontend_config

    if validate:
        _validate(document, entity, space)
    backend = _BoundsBackend(frame)
    if context is None:
        context = TolerantRenderContext(document.doc)
        context.set_current_layout(space)

    class MeasuredFrontend(TolerantFrontend):
        def draw_complex_mtext(self, text, properties):
            try:
                return super().draw_complex_mtext(text, properties)
            except Exception:
                # Frontend catches a LayoutError itself, potentially after
                # part of a text was emitted. A partial box is not safe.
                self.measurement_failed = True
                raise

        def skip_entity(self, entity, reason):
            self.measurement_failed = True
            return super().skip_entity(entity, reason)

    frontend = MeasuredFrontend(context, backend, frontend_config(0.01, document))
    frontend.measurement_failed = False
    frontend._host_document = document
    frontend._anno_show_all = annotative.all_visible(space)
    effective_heights = []
    draw_text = frontend.pipeline.draw_text

    def measured_text(text, transform, properties, cap_height, dxftype="TEXT"):
        if text.strip():
            vertical = transform.transform_direction((0.0, 1.0, 0.0))
            height = float(cap_height) * math.hypot(vertical.x, vertical.y)
            if not math.isfinite(height) or height <= 0:
                raise ValueError("The selected text cannot be measured reliably.")
            effective_heights.append(height)
            count = backend.vertex_count
            draw_text(text, transform, properties, cap_height, dxftype)
            if backend.vertex_count == count:
                frontend.measurement_failed = True
        else:
            draw_text(text, transform, properties, cap_height, dxftype)

    # This is an instance-local measuring hook on a new, private pipeline,
    # not a patch to the renderer used by the canvas or another worker.
    frontend.pipeline.draw_text = measured_text
    try:
        frontend.draw_entities((entity,))
        box = backend.bounds
        if (frontend.measurement_failed or frontend.skipped
                or not effective_heights or not box.has_data):
            raise ValueError("The selected text cannot be measured reliably.")
        bounds = (float(box.extmin.x), float(box.extmin.y),
                  float(box.extmax.x), float(box.extmax.y))
        if (not all(math.isfinite(v) for v in bounds)
                or bounds[2] < bounds[0] or bounds[3] < bounds[1]):
            raise ValueError("The selected text cannot be measured reliably.")
        return bounds, max(effective_heights)
    except (ValueError, TypeError, ArithmeticError) as exc:
        raise ValueError("The selected text cannot be measured reliably.") from exc


def text_bounds(document, entity, *, frame=None) -> Bounds:
    """Validate one native text and return (left, bottom, right, top) in UCS.

    The box contains actual rendered paths, including wrapping, diacritics,
    inline sizes, rotations and background masks. No drawing state is changed.
    """
    return _measure(document, entity, _frame(frame), _current_space(document))[0]


@dataclass(frozen=True)
class AlignmentPlan:
    entities: tuple
    offsets: tuple[Point, ...]
    bounds: tuple[Bounds, ...]
    targets: tuple[Bounds, ...]
    gaps: tuple[float, ...]
    heights: tuple[float, ...]
    preview_segments: tuple[tuple[Point, Point], ...]
    frame: Ucs
    _document: object = field(repr=False, compare=False)
    _drawing: object = field(repr=False, compare=False)
    _space: object = field(repr=False, compare=False)
    _signatures: tuple = field(repr=False, compare=False)
    _resources: tuple = field(repr=False, compare=False)
    _states: tuple = field(repr=False, compare=False)


def plan_alignment(document, entities, *, frame=None) -> AlignmentPlan:
    """Plan a descending column in click order, leaving its first text fixed."""
    entities = tuple(entities)
    if len(entities) < 2:
        raise ValueError("Select at least two texts to align.")
    if len({id(e) for e in entities}) != len(entities):
        raise ValueError("Select each text only once.")
    frame, space = _frame(frame), _current_space(document)
    from render.backend import TolerantRenderContext

    context = TolerantRenderContext(document.doc)
    context.set_current_layout(space)
    measurements = tuple(_measure(document, e, frame, space, context) for e in entities)
    bounds = tuple(item[0] for item in measurements)
    heights = tuple(item[1] for item in measurements)
    offsets = [(0.0, 0.0)]
    targets = [bounds[0]]
    gaps = []
    for index, box in enumerate(bounds[1:], 1):
        gap = 0.5 * max(heights[index - 1], heights[index])
        dx = bounds[0][0] - box[0]
        dy = targets[-1][1] - gap - box[3]
        offset = frame.vector_to_world(dx, dy)
        target = (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)
        if (not all(math.isfinite(v) for v in (*offset, *target, gap))
                or target[2] < target[0] or target[3] < target[1]
                or target[3] >= targets[-1][1]):
            raise ValueError("The text alignment is outside the supported coordinate range.")
        # Also check what would be written, not only the projected box.
        for name in ("insert", "align_point"):
            if entities[index].dxf.hasattr(name):
                x, y = _point(entities[index].dxf.get(name))
                if not all(math.isfinite(v) for v in (x + offset[0], y + offset[1])):
                    raise ValueError("The text alignment is outside the supported coordinate range.")
        offsets.append(offset)
        targets.append(target)
        gaps.append(gap)
    segments = []
    for left, bottom, right, top in targets:
        corners = tuple(frame.to_world(*p) for p in
                        ((left, bottom), (right, bottom), (right, top), (left, top)))
        if not all(math.isfinite(v) for point in corners for v in point):
            raise ValueError("The text alignment is outside the supported coordinate range.")
        segments.extend((corners[i], corners[(i + 1) % 4]) for i in range(4))
    return AlignmentPlan(
        entities, tuple(offsets), bounds, tuple(targets), tuple(gaps), heights,
        tuple(segments), frame, document, document.doc, space,
        tuple(_signature(e) for e in entities), _resources(document, entities, space),
        tuple(_snapshot(e) for e in entities),
    )


def _translate_entity(entity, dx, dy):
    """A pure translation; MTEXT.transform also rewrites rotation and height."""
    for name in ("insert", "align_point"):
        if entity.dxf.hasattr(name):
            point = entity.dxf.get(name)
            entity.dxf.set(name, (point.x + dx, point.y + dy, point.z))


class AlignTextsCommand(Command):
    name = "ARQALINEARTEXTO"
    needs_regen = True

    def __init__(self, plan):
        self.plan = plan
        self.entities = plan.entities
        self._space = plan._space
        self._after = None
        self._applied = False

    def _check_document(self, document):
        if document is not self.plan._document or document.doc is not self.plan._drawing:
            raise ValueError("The drawing changed; select the texts again.")
        for entity in self.entities:
            _identity(document, entity, self._space)

    def _restore_all(self, states):
        # The reference text is not touched even by Undo/Redo.
        for entity, state in zip(self.entities[1:], states[1:]):
            _restore(entity, state)

    def do(self, document):
        self._check_document(document)
        if self._applied:
            raise ValueError("This text alignment has already been applied.")
        if self._after is None:
            if document.current_space() is not self._space:
                raise ValueError("The drawing space changed; select the texts again.")
            for entity in self.entities:
                _validate(document, entity, self._space)
            if (tuple(_signature(e) for e in self.entities) != self.plan._signatures
                    or _resources(document, self.entities, self._space) != self.plan._resources):
                raise ValueError("The texts or their styles changed; select them again.")
        before = tuple(_snapshot(e) for e in self.entities)
        dirty, revision = document.dirty, document.revision
        try:
            if self._after is None:
                for entity, (dx, dy) in zip(self.entities[1:], self.plan.offsets[1:]):
                    if dx != 0.0 or dy != 0.0:
                        _translate_entity(entity, dx, dy)
                after = tuple(_snapshot(e) for e in self.entities)
            else:
                self._restore_all(self._after)
                after = self._after
        except Exception:
            self._restore_all(before)
            document._dirty, document.revision = dirty, revision
            raise
        self._after = after
        self._applied = True
        document.dirty = True

    def undo(self, document):
        self._check_document(document)
        if not self._applied:
            return
        current = tuple(_snapshot(e) for e in self.entities)
        dirty, revision = document.dirty, document.revision
        try:
            self._restore_all(self.plan._states)
        except Exception:
            self._restore_all(current)
            document._dirty, document.revision = dirty, revision
            raise
        self._applied = False
        document.dirty = True


def align_texts(document, entities, *, frame=None) -> AlignTextsCommand:
    """Prepare a single history command; preparation never changes the DXF."""
    return AlignTextsCommand(plan_alignment(document, entities, frame=frame))
