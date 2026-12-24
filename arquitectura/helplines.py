# SPDX-License-Identifier: GPL-3.0-or-later
"""Native Architecture construction guides, with legacy LINE support."""
from __future__ import annotations
from .textos import _t

import math

from core import actions as cad_actions
from ezdxf.entities import Circle, Line, XLine

from .actions import _check_modelspace
from .annotations import unit_factor


HELP_LAYER = "ARQ-LINEAS DE AYUDA"
# Only these reserved layer names are recognized; arbitrary similarly named
# user layers are never silently taken over.
HELP_GROUPS = (
    ("General", HELP_LAYER, 221),
    ("Estructura", HELP_LAYER + " - ESTRUCTURA", 140),
    ("Distribución", HELP_LAYER + " - DISTRIBUCION", 94),
    ("Fachadas", HELP_LAYER + " - FACHADAS", 32),
    ("Replanteo", HELP_LAYER + " - REPLANTEO", 200),
)
HELP_LAYERS = tuple(layer for _, layer, _ in HELP_GROUPS)
_HELP_NAMES = {layer.casefold(): layer for layer in HELP_LAYERS}
_HELP_COLORS = {layer: color for _, layer, color in HELP_GROUPS}
HELP_COLOR = 221
HELP_LINETYPE = "CONTINUOUS"
HELP_HALF_LENGTH_M = 5000.0  # legacy DXF R12 and headless preview fallback
# The host counts additive commands, not extra_entities, for its overlay merge
# threshold. Large batches request a single regen instead of keeping hundreds
# of extra guides in the overlay indefinitely.
_MAX_INCREMENTAL_GUIDES = 50
_HELP_PLOT_APPID = "INGECAD_ARCH_HELP_PLOT"
_HELP_PLOT_MARKER = "DEFAULT_NONPLOT_V1"


def canonical_help_layer(name):
    return _HELP_NAMES.get(str(name).casefold())


def is_help_layer(name):
    return canonical_help_layer(name) is not None


def active_help_layer(document):
    return canonical_help_layer(getattr(document, "_arq_active_help_layer", HELP_LAYER)) or HELP_LAYER


def set_active_help_layer(document, name):
    layer = canonical_help_layer(name)
    if layer is None:
        raise ValueError("Grupo de líneas de ayuda desconocido.")
    document._arq_active_help_layer = layer


def help_group_label(name):
    layer = canonical_help_layer(name)
    return next((label for label, key, _ in HELP_GROUPS if key == layer), "General")


def layer_visible(document, name):
    layers = document.doc.layers
    if name not in layers:
        return True
    layer = layers.get(name)
    return not (layer.is_off() or layer.is_frozen())


def existing_help_layers(document):
    return tuple(name for name in HELP_LAYERS if name in document.doc.layers)


def visible_help_layers(document):
    return frozenset(name for name in HELP_LAYERS if layer_visible(document, name))


def set_help_layer_nonplot_default(drawing, name=HELP_LAYER):
    """Set the help layer to No Plot once, without overriding user choices.

    Earlier releases created ARQ-LINEAS DE AYUDA as a normal plotting layer.
    A private marker in the LAYER table record migrates those drawings only
    once.  After migration, a user can explicitly turn Plot back on from the
    layer manager; reopening the DXF or drawing more help lines preserves it.
    """
    if not is_help_layer(name) or name not in drawing.layers:
        return False
    layer = drawing.layers.get(name)
    if layer.has_xdata(_HELP_PLOT_APPID):
        return False
    if _HELP_PLOT_APPID not in drawing.appids:
        drawing.appids.add(_HELP_PLOT_APPID)
    layer.dxf.plot = 0
    layer.set_xdata(_HELP_PLOT_APPID, [(1000, _HELP_PLOT_MARKER)])
    return True


def _point(value):
    try:
        x, y = float(value[0]), float(value[1])
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError("Choose a valid point for the help line.") from exc
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError("Choose a valid point for the help line.")
    return (x, y, 0.0)


def _unit_vector(value):
    try:
        x, y = float(value[0]), float(value[1])
    except (TypeError, ValueError, IndexError) as exc:
        raise ValueError("Choose a valid direction for the help line.") from exc
    length = math.hypot(x, y)
    if not math.isfinite(length) or length <= 1e-12:
        raise ValueError("The help line direction must have a non-zero length.")
    return (x / length, y / length, 0.0)


def is_help_entity(entity):
    """Native construction guides, including finite circles and legacy LINE."""
    return (entity is not None and entity.is_alive
            and entity.dxftype() in ("LINE", "XLINE", "CIRCLE")
            and is_help_layer(entity.dxf.get("layer", "0")))


def guide_geometry(entity):
    """Anchor, unit direction, finite length (None for XLINE)."""
    if not is_help_entity(entity) or entity.dxftype() == "CIRCLE":
        raise ValueError("Selecciona una línea de ayuda recta.")
    a = _point(entity.dxf.start)[:2]
    if entity.dxftype() == "XLINE":
        return a, _unit_vector(entity.dxf.unit_vector)[:2], None
    b = _point(entity.dxf.end)[:2]
    d = (b[0] - a[0], b[1] - a[1])
    return a, _unit_vector(d)[:2], math.hypot(*d)


def circle_geometry(entity):
    """Planar WCS centre and radius; the native DXF stores the exact circle."""
    from core import ocs
    if entity.dxftype() != "CIRCLE" or not ocs.is_planar(entity):
        raise ValueError("Selecciona un círculo de ayuda en planta.")
    x, y, radius = ocs.circle_wcs(entity)
    center = _point((x, y))[:2]
    return center, _circle_radius(center, radius)


def _circle_radius(center, radius):
    try:
        radius = float(radius)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Introduce un radio positivo y finito.") from exc
    if (not math.isfinite(radius) or radius <= 0.0
            or any(not math.isfinite(v + radius) or not math.isfinite(v - radius)
                   or v + radius == v or v - radius == v for v in center[:2])):
        raise ValueError("Introduce un radio positivo y representable en el dibujo.")
    return radius


def nearest_help_line(document, point, tolerance, candidates=None):
    """Pick only top-level visible guides, even over architectural objects.

    Unlike a finite proxy for XLINE, distance is evaluated on the true
    infinite axis. Legacy LINE respects both real endpoints.
    """
    p = _point(point)[:2]
    if not math.isfinite(tolerance) or tolerance < 0:
        return None
    visible = visible_help_layers(document)
    from core.isolate import hidden_handles
    hidden = hidden_handles(document)
    space = document.doc.modelspace()
    owner = space.block_record_handle
    best = None
    for e in space if candidates is None else candidates:
        if (not is_help_entity(e) or e.dxf.get("owner") != owner
                or e.dxf.handle in hidden
                or canonical_help_layer(e.dxf.layer) not in visible):
            continue
        try:
            if e.dxftype() == "CIRCLE":
                center, radius = circle_geometry(e)
                dist = abs(math.dist(p, center) - radius)
            else:
                a, d, length = guide_geometry(e)
                rx, ry = p[0] - a[0], p[1] - a[1]
                if length is None:
                    dist = abs(rx * d[1] - ry * d[0])
                else:
                    t = max(0.0, min(length, rx * d[0] + ry * d[1]))
                    dist = math.hypot(rx - t * d[0], ry - t * d[1])
        except (ValueError, TypeError, AttributeError):
            continue
        if dist <= tolerance and (best is None or dist < best[0]):
            best = (dist, e)
    return best[1] if best is not None else None


def _layer_locked(document, name=None):
    name = active_help_layer(document) if name is None else name
    return name in document.doc.layers and document.doc.layers.get(name).is_locked()


def _check_layer_unlocked(document, name):
    if _layer_locked(document, name):
        raise ValueError(_t('La capa {a0} está bloqueada.', a0=name))


def help_line_segment(document, point, direction):
    """Return the exact finite LINE endpoints used for a help line.

    Used when the drawing predates XLINE, or as the fallback when the tool
    context cannot expose a viewport (for example, in headless tests).
    """
    anchor = _point(point)
    vector = _unit_vector(direction)
    factor = unit_factor(document)
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError("Drawing units are invalid for help-line creation.")
    half = HELP_HALF_LENGTH_M / factor
    start = (anchor[0] - vector[0] * half, anchor[1] - vector[1] * half)
    end = (anchor[0] + vector[0] * half, anchor[1] + vector[1] * half)
    return start, end


def native_help_lines(document):
    """XLINE is available from DXF R2000; keep LINE in earlier formats."""
    return document.doc.dxfversion >= XLine.MIN_DXF_VERSION_FOR_EXPORT



def visible_help_segment(document, point, direction, rect=None):
    """Clip a guide in float64 to a world-space view rectangle.

    Return None when it misses the view. For old DXFs restrict the same
    calculation to the real finite segment. Without a view, keep the legacy
    finite preview as a fallback for headless contexts.
    """
    if rect is None:
        return help_line_segment(document, point, direction)
    x, y, _ = _point(point)
    ux, uy, _ = _unit_vector(direction)
    if native_help_lines(document):
        lo, hi = -math.inf, math.inf
    else:
        half = HELP_HALF_LENGTH_M / unit_factor(document)
        lo, hi = -half, half
    return _clip_segment((x, y), (ux, uy), rect, lo, hi)


def _clip_segment(anchor, direction, rect, lo, hi):
    x, y = anchor
    ux, uy = direction
    for a, d, lower, upper in ((x, ux, rect[0], rect[2]),
                                (y, uy, rect[1], rect[3])):
        if d == 0.0:
            if a < lower or a > upper:
                return None
            continue
        t1, t2 = (lower - a) / d, (upper - a) / d
        lo, hi = max(lo, min(t1, t2)), min(hi, max(t1, t2))
        if lo > hi:
            return None
    if not math.isfinite(lo) or not math.isfinite(hi):
        return None
    return ((x + lo * ux, y + lo * uy), (x + hi * ux, y + hi * uy))


def visible_existing_guide(document, entity, rect=None):
    anchor, direction, length = guide_geometry(entity)
    if length is None:
        return visible_help_segment(document, anchor, direction, rect)
    if rect is None:
        return (anchor, (anchor[0] + length * direction[0],
                         anchor[1] + length * direction[1]))
    return _clip_segment(anchor, direction, rect, 0.0, length)


def _new_circle(document, center, radius, layer=HELP_LAYER):
    center = _point(center)
    radius = _circle_radius(center, radius)
    return _dress_guide(document, Circle.new(dxfattribs={
        "center": center, "radius": radius}), layer)


def _new_entity(document, point, direction, layer=HELP_LAYER):
    anchor = _point(point)
    vector = _unit_vector(direction)
    if native_help_lines(document):
        entity = XLine.new(dxfattribs={"start": anchor, "unit_vector": vector})
    else:
        start, end = help_line_segment(document, anchor, vector)
        entity = Line.new(dxfattribs={"start": (*start, 0.0), "end": (*end, 0.0)})
    return _dress_guide(document, entity, layer)


def _dress_guide(document, entity, layer):
    cad_actions.dress_new_entity(document, entity, layer)
    entity.dxf.layer = layer
    entity.dxf.color = 256
    entity.dxf.linetype = HELP_LINETYPE
    # Guides should not inherit the active wall's heavy lineweight.
    entity.dxf.lineweight = 0
    if entity.dxf.hasattr("true_color"):
        entity.dxf.discard("true_color")
    return entity


class _AddHelpLinesCommand(cad_actions.AddEntityCommand):
    """One native additive command, including an atomic Dividir2 batch.

    IngeCAD 0.8.0 discovers ``entity`` and ``extra_entities`` from its
    AddEntityCommand type, so snap, pick and overlay updates are incremental.
    History transitions deliberately request a regen: after a base-scene merge
    the 0.8.0 history path may retain hidden base handles, and undo can happen
    in a different layout. Correctness is more important than a fast U/REDO.
    """

    touches_blocks = False

    def __init__(self, document, placements, name, *, layer=None, entity_factory=_new_entity):
        _check_modelspace(document)
        # Pin the group to the history command, not the later UI selection.
        self.help_layer = active_help_layer(document) if layer is None else canonical_help_layer(layer)
        if self.help_layer is None:
            raise ValueError("Grupo de líneas de ayuda desconocido.")
        _check_layer_unlocked(document, self.help_layer)
        if not layer_visible(document, self.help_layer):
            raise ValueError("Muestra el grupo activo de líneas de ayuda antes de dibujar.")
        super().__init__(name, factory=None, layer=self.help_layer)
        self._drawing = document.doc
        self.space(document)
        self.entities = tuple(entity_factory(document, point, direction, self.help_layer)
                              for point, direction in placements)
        if not self.entities:
            raise ValueError("At least one help line is required.")
        self.entity = self.entities[0]
        self.extra_entities = self.entities[1:]
        self.needs_regen = len(self.entities) > _MAX_INCREMENTAL_GUIDES
        self._applied = False
        self._executed_once = False
        self._created_layer = False
        self.removed_handles = []

    def _check_drawing(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Create the help line in its original drawing.")

    def _ensure_resources(self, document):
        drawing = document.doc
        name = self.help_layer
        if name not in drawing.layers:
            drawing.layers.add(name, color=_HELP_COLORS[name])
            self._created_layer = True
        else:
            _check_layer_unlocked(document, name)
        # Do not overwrite an existing layer's user-defined color or true color.
        set_help_layer_nonplot_default(drawing, name)

    def do(self, document):
        self._check_drawing(document)
        if self._applied:
            raise ValueError("This help line is already applied.")
        # The target space was pinned at construction; a history redo may be
        # invoked from another tab, but must restore to the original model.
        if not self._executed_once:
            _check_modelspace(document)
            if not layer_visible(document, self.help_layer):
                raise ValueError("Muestra el grupo activo de líneas de ayuda antes de dibujar.")
        space = self.space(document)
        if any(not e.is_alive or e.dxf.get("owner") is not None
               or e.doc not in (None, self._drawing) for e in self.entities):
            raise ValueError("The help line is unavailable for this operation.")
        added = []
        try:
            self._ensure_resources(document)
            for entity in self.entities:
                space.add_entity(entity)
                added.append(entity)
        except Exception:
            for entity in reversed(added):
                space.unlink_entity(entity)
            self._release_unused_resources(document)
            raise
        if self._executed_once:
            self.needs_regen = True
        self._applied = self._executed_once = True
        self.removed_handles = []
        document.dirty = True

    def _release_unused_resources(self, document):
        drawing = document.doc
        name = self.help_layer
        if self._created_layer and name in drawing.layers:
            used = any(canonical_help_layer(e.dxf.get("layer", "0")) == name
                       for block in drawing.blocks for e in block)
            if not used and canonical_help_layer(drawing.header.get("$CLAYER", "0")) != name:
                drawing.layers.remove(name)
                self._created_layer = False

    def undo(self, document):
        if not self._applied:
            return
        self._check_drawing(document)
        space = self.space(document)
        if any(not e.is_alive or e.doc is not self._drawing
               or e.dxf.get("owner") != space.block_record_handle for e in self.entities):
            raise ValueError("The help line is unavailable for this operation.")
        removed = []
        try:
            for entity in self.entities:
                space.unlink_entity(entity)
                removed.append(entity)
        except Exception:
            for entity in removed:
                space.add_entity(entity)
            raise
        self.removed_handles = [e.dxf.handle for e in removed if e.dxf.handle]
        self._applied = False
        self.needs_regen = True
        self._release_unused_resources(document)
        document.dirty = True


class AddHelpLineCommand(_AddHelpLinesCommand):
    """Create a native XLINE (LINE for old DXF versions)."""

    def __init__(self, document, point, axis=None, direction=None):
        if direction is None:
            if axis not in ("x", "y"):
                raise ValueError("Help line axis must be X or Y.")
            direction = (1.0, 0.0) if axis == "x" else (0.0, 1.0)
        self.axis = axis
        super().__init__(document, [(point, direction)], "Architecture help line")


class AddHelpCircleCommand(_AddHelpLinesCommand):
    """A true DXF CIRCLE in the active guide group, with native history."""

    def __init__(self, document, center, radius):
        super().__init__(document, [(center, radius)], "Círculo de ayuda",
                         entity_factory=_new_circle)


def add_help_circle(document, center, radius):
    return AddHelpCircleCommand(document, center, radius)


class DeleteHelpLinesCommand(cad_actions.EraseCommand):
    """Erase the dedicated layer's entities via the native incremental path."""

    name = "Delete Architecture help lines"
    touches_blocks = False

    def __init__(self, document, entities=None, layer=None):
        _check_modelspace(document)
        self._drawing = document.doc
        self.space(document)
        if entities is None:
            # Preserve the old delete-all semantics, now across reserved groups.
            if layer is not None and not is_help_layer(layer):
                raise ValueError("Grupo de líneas de ayuda desconocido.")
            self._target_layers = (canonical_help_layer(layer),) if layer is not None else HELP_LAYERS
            entities = [e for e in self._space
                        if canonical_help_layer(e.dxf.get("layer", "0")) in self._target_layers]
        else:
            entities = tuple(entities)
            if not entities or any(not is_help_entity(e) or e.doc is not self._drawing
                    or e.dxf.get("owner") != self._space.block_record_handle for e in entities):
                raise ValueError("Selecciona una línea de ayuda del dibujo actual.")
            self.name = "Delete selected Architecture help line"
            self._target_layers = tuple({canonical_help_layer(e.dxf.layer) for e in entities})
        for name in self._target_layers:
            _check_layer_unlocked(document, name)
        super().__init__(entities)
        self._applied = False
        self._executed_once = False
        self.needs_regen = False
        self.removed_handles = []

    def do(self, document):
        from core import groups

        if document.doc is not self._drawing:
            raise ValueError("Delete the help lines in their original drawing.")
        if self._applied:
            raise ValueError("The help lines are already deleted.")
        for name in self._target_layers:
            _check_layer_unlocked(document, name)
        if not self._executed_once:
            _check_modelspace(document)
        if any(not e.is_alive or e.doc is not self._drawing
               or e.dxf.get("owner") != self._space.block_record_handle for e in self.entities):
            raise ValueError("The help line is unavailable for this operation.")
        removed = []
        self._groups = groups.drop_members(document, self.entities)
        try:
            for entity in self.entities:
                self._space.unlink_entity(entity)
                removed.append(entity)
        except Exception:
            for entity in removed:
                self._space.add_entity(entity)
            groups.restore_members(self._groups)
            raise
        self.needs_regen = self._executed_once
        self._applied = self._executed_once = True
        self.removed_handles = [e.dxf.handle for e in removed if e.dxf.handle]
        document.dirty = True

    def undo(self, document):
        from core import groups

        if not self._applied:
            return
        if document.doc is not self._drawing:
            raise ValueError("Restore the help lines in their original drawing.")
        if any(not e.is_alive or e.doc is not self._drawing
               or e.dxf.get("owner") is not None for e in self.entities):
            raise ValueError("The help line is unavailable for this operation.")
        restored = []
        try:
            for entity in self.entities:
                self._space.add_entity(entity)
                restored.append(entity)
            groups.restore_members(self._groups)
        except Exception:
            for entity in reversed(restored):
                self._space.unlink_entity(entity)
            raise
        self._applied = False
        self.needs_regen = True
        self.removed_handles = []
        document.dirty = True


def add_help_line(document, point, axis):
    return AddHelpLineCommand(document, point, axis=axis)


def add_help_line_direction(document, point, direction):
    return AddHelpLineCommand(document, point, direction=direction)



def symmetric_directions(direction):
    """Two undirected guide axes mirrored about the vertical (world Y) axis.

    Horizontal and vertical axes reflect onto themselves; keep just one.
    """
    x, y, _ = _unit_vector(direction)
    original = (x, y)
    if abs(x) <= 1e-12 or abs(y) <= 1e-12:
        return (original,)
    return original, (-x, y)


def add_symmetric_help_lines(document, point, direction):
    """Create the pair in the active guide group as one undoable operation."""
    return _AddHelpLinesCommand(document,
        [(point, vector) for vector in symmetric_directions(direction)],
        "Líneas de ayuda simétricas")


def add_help_divisions(document, first, second, divisions):
    """Create N-1 equally spaced help lines perpendicular to two picked points."""
    if isinstance(divisions, bool) or not isinstance(divisions, int) or divisions < 2:
        raise ValueError("The number of divisions must be an integer of at least 2.")
    a = _point(first)
    b = _point(second)
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if not math.isfinite(length) or length <= 1e-12:
        raise ValueError("Choose two different points for Dividir2.")
    perpendicular = (-dy / length, dx / length)
    placements = [((a[0] + dx * index / divisions, a[1] + dy * index / divisions),
                   perpendicular) for index in range(1, divisions)]
    return _AddHelpLinesCommand(document, placements, "Divide2 Architecture help lines")

def delete_help_lines(document, layer=None):
    return DeleteHelpLinesCommand(document, layer=layer)


def delete_help_line(document, entity):
    return DeleteHelpLinesCommand(document, (entity,))


MAX_PARALLEL_GUIDES = 500


def parallel_placements(anchor, direction, distances, side_point):
    """Offsets measured successively from the reference, toward one side."""
    ax, ay, _ = _point(anchor)
    ux, uy, _ = _unit_vector(direction)
    px, py, _ = _point(side_point)
    nx, ny = -uy, ux
    side = (px - ax) * nx + (py - ay) * ny
    if not math.isfinite(side) or abs(side) <= 1e-12:
        raise ValueError("Indica claramente un lado de la referencia.")
    sign = 1.0 if side > 0 else -1.0
    values = tuple(distances)
    if not 1 <= len(values) <= MAX_PARALLEL_GUIDES:
        raise ValueError("Introduce entre 1 y 500 líneas de ayuda.")
    total = 0.0
    previous = (ax, ay)
    placements = []
    for value in values:
        d = float(value)
        if not math.isfinite(d) or d <= 1e-12:
            raise ValueError("Las distancias deben ser positivas y finitas.")
        new_total = total + d
        if not math.isfinite(new_total) or new_total <= total:
            raise ValueError("La distancia acumulada no es representable.")
        total = new_total
        p = _point((ax + nx * total * sign, ay + ny * total * sign))[:2]
        if p == previous:
            raise ValueError("Distancia demasiado pequeña para las coordenadas del dibujo.")
        previous = p
        placements.append((p, (ux, uy)))
    return tuple(placements)


def add_help_parallels(document, anchor, direction, distances, side_point):
    return _AddHelpLinesCommand(document,
        parallel_placements(anchor, direction, distances, side_point),
        "Multiple parallel Architecture help lines")
