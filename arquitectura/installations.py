# SPDX-License-Identifier: GPL-3.0-or-later
"""Native parallel lines for plumbing and drainage plans.

Installation paths deliberately carry no architectural-wall metadata. Their
line types are fixed per line, while widths are drawing-unit lengths. Plumbing
has three explicit line colors; drainage inherits its layer color.
Drainage input points describe its centerline; plumbing uses its first line
as the guide and places the other two on the chosen side.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from ezdxf.entities import Line

from core.commands import Command
from .actions import _check_modelspace
from . import actions
from .geometry import point2, _segments_intersect
from .linechains import chain_faces
from .linework import _epsilon


LAYERS = {"plumbing": "ARQ-FONTANERIA", "drainage": "ARQ-SANEAMIENTO"}
LAYER_COLORS = {"plumbing": 190, "drainage": 140}
PLUMBING_LINETYPE = "ARQ-FONTANERIA-DISCONTINUA"
DRAINAGE_LINETYPE = "ARQ-SANEAMIENTO-DISCONTINUA"
# Metres before the entity's scale converts the pattern to drawing units.
PLUMBING_PATTERN = (.15, .10, -.05)
# Drainage uses the same simple base pattern, scaled to a dash equal to its
# chosen line spacing and a gap of half that spacing, in any drawing units.
DRAINAGE_PATTERN = PLUMBING_PATTERN
_RANGE_ERROR = "Installation geometry exceeds the supported numeric range."
_CHAIN_ERRORS = {
    "Wall coordinates exceed the supported numeric range.": _RANGE_ERROR,
    "Wall path segments must have nonzero length.": "Installation path segments must have nonzero length.",
    "A wall chain cannot reverse over itself.": "An installation path cannot reverse over itself.",
    "This corner is too acute for a safe wall miter.": "This corner is too acute for the installation offsets.",
    "The wall thickness collapses a chain segment.": "The installation spacing collapses a path segment.",
    "Wall chain faces cannot cross or touch themselves.": "Installation paths cannot cross or touch themselves.",
    "The two wall chain faces cross; reduce thickness or change the path.": "The installation lines cross; reduce spacing or change the path.",
}


def _positive(value, message="The installation spacing must be finite and greater than zero."):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(message) from exc
    if isinstance(value, bool) or not math.isfinite(result) or result <= 0:
        raise ValueError(message)
    return result


def _point(value):
    try:
        if isinstance(value[0], bool) or isinstance(value[1], bool):
            raise ValueError("A point needs two finite coordinates.")
        point = point2(value)
        if len(value) > 2:
            try:
                z = float(value[2])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("Installation points must lie in the XY plane (Z = 0).") from exc
            if isinstance(value[2], bool) or not math.isfinite(z) or abs(z) > 1e-9:
                raise ValueError("Installation points must lie in the XY plane (Z = 0).")
        return point
    except (TypeError, IndexError, KeyError, OverflowError) as exc:
        raise ValueError("A point needs two finite coordinates.") from exc


@dataclass(frozen=True)
class InstallationGeometry:
    kind: str
    points: tuple
    spacing: float
    side: int
    closed: bool
    paths: tuple

    @property
    def segments(self):
        """The two or three actual lines for each consecutive path segment."""
        return tuple(path[index] for index in range(len(self.paths[0]))
                     for path in self.paths)

    @property
    def colors(self):
        return (190, 1, 5) if self.kind == "plumbing" else (256, 256)


def installation_geometry(points, spacing, *, kind="plumbing", side=1, closed=False,
                          centered=True):
    """Mitered installation paths with an optional drainage reference face.

    Drainage defaults to its historical centered placement.  With
    ``centered=False``, ``side=-1`` offsets the two faces to the right and
    ``side=1`` offsets them to the left of the direction of drawing.
    """
    if kind not in LAYERS:
        raise ValueError("Choose Plumbing or Drainage for the installation.")
    if isinstance(side, bool) or side not in (-1, 1):
        raise ValueError("The installation side must be 1 or -1.")
    if kind == "drainage" and centered:
        side = 1  # Retain the historical side-independent centered default.
    spacing = _positive(spacing)
    try:
        points = tuple(_point(point) for point in points)
    except TypeError as exc:
        raise ValueError("Choose more path points before finishing the chain.") from exc
    if closed and len(points) > 1 and points[-1] == points[0]:
        points = points[:-1]
    count = 3 if kind == "plumbing" else 2
    total = spacing * (count - 1)
    if not math.isfinite(total):
        raise ValueError(_RANGE_ERROR)
    try:
        outer = chain_faces(points, total, side=side,
                            centered=(kind == "drainage" and centered), closed=closed)
        paths = [tuple(pair[0] for pair in outer)]
        if kind == "plumbing":
            middle = chain_faces(points, spacing, side=side, closed=closed)
            paths.append(tuple(pair[1] for pair in middle))
        paths.append(tuple(pair[1] for pair in outer))
    except (ArithmeticError, ValueError) as exc:
        raise ValueError(_CHAIN_ERRORS.get(str(exc), str(exc))) from exc
    all_points = tuple(point for path in paths for segment in path for point in segment)
    span = max(total, *(math.dist(points[0], point) for point in points))
    epsilon = _epsilon(all_points, span)
    if spacing <= epsilon:
        raise ValueError("The installation spacing is too small at this drawing scale.")
    if not all(math.isfinite(value) for point in all_points for value in point):
        raise ValueError(_RANGE_ERROR)
    # The pair-of-faces engine validates guide/middle and guide/outer. Check
    # the remaining middle/outer pair too, including nonadjacent segments.
    if len(paths) == 3:
        origin = points[0]
        def local(segment):
            return tuple((p[0] - origin[0], p[1] - origin[1]) for p in segment)
        for first in paths[1]:
            for second in paths[2]:
                if _segments_intersect(*local(first), *local(second), epsilon):
                    raise ValueError("The installation lines cross; reduce spacing or change the path.")
    return InstallationGeometry(kind, points, spacing, int(side), bool(closed), tuple(paths))


def installation_side(points, point):
    """Return the side of the first directed guide segment, without writes."""
    if len(points) < 2:
        raise ValueError("Choose more path points before finishing the chain.")
    first, last, point = _point(points[0]), _point(points[1]), _point(point)
    length = math.dist(first, last)
    if not math.isfinite(length) or length <= 0:
        raise ValueError("Installation path segments must have nonzero length.")
    normal = -(last[1] - first[1]) / length, (last[0] - first[0]) / length
    try:
        distance = math.fsum((point[i] - first[i]) * normal[i] for i in (0, 1))
    except (ValueError, ArithmeticError) as exc:
        raise ValueError(_RANGE_ERROR) from exc
    if not math.isfinite(distance):
        raise ValueError(_RANGE_ERROR)
    if abs(distance) <= _epsilon((first, last, point), length):
        raise ValueError("Choose a point away from the first installation guide segment.")
    return 1 if distance > 0 else -1


def check_installation_layer(document, kind):
    if kind not in LAYERS:
        raise ValueError("Choose Plumbing or Drainage for the installation.")
    layer = LAYERS[kind]
    if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
        raise ValueError("The installation layer is locked.")


def plumbing_spacing(document, meters_per_unit=None):
    """Five physical centimetres, asking callers to resolve undefined units."""
    if meters_per_unit is None:
        from core.units import MM_PER_INSUNIT, insunits
        code = insunits(document.doc)
        if code == 0 or code not in MM_PER_INSUNIT:
            raise ValueError("Define drawing units before creating Plumbing.")
        meters_per_unit = MM_PER_INSUNIT[code] / 1000.
    meters_per_unit = _positive(meters_per_unit, "Meters per unit must be finite and greater than zero.")
    return _positive(.05 / meters_per_unit)


def _matches_pattern(entry):
    if entry.pattern_tags.is_complex_type():
        return False
    tags = entry.pattern_tags.tags
    lengths = tuple(float(tag.value) for tag in tags if tag.code == 49)
    total = next((float(tag.value) for tag in tags if tag.code == 40), None)
    return (len(lengths) == 2 and total is not None
            and all(math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-15)
                    for a, b in zip((total, *lengths), PLUMBING_PATTERN)))


def _available_linetype(drawing, kind="plumbing"):
    base = PLUMBING_LINETYPE if kind == "plumbing" else DRAINAGE_LINETYPE
    for index in range(1000):
        name = base if index == 0 else f"{base}_{index}"
        if name not in drawing.linetypes or _matches_pattern(drawing.linetypes.get(name)):
            return name
    raise ValueError("No free linetype name is available for Plumbing." if kind == "plumbing"
                     else "No free linetype name is available for Drainage.")


class AddInstallationCommand(Command):
    """Insert one complete path atomically and retain LINE handles on redo."""

    needs_regen = True
    touches_blocks = False

    def __init__(self, document, points, spacing, *, kind, side=1, closed=False,
                 centered=True):
        _check_modelspace(document)
        check_installation_layer(document, kind)
        self.geometry = installation_geometry(points, spacing, kind=kind, side=side,
                                              closed=closed, centered=centered)
        self.name = "Plumbing" if kind == "plumbing" else "Drainage"
        self._drawing = document.doc
        self.layer = LAYERS[kind]
        self.space(document)
        self.linetype = _available_linetype(self._drawing, kind)
        pattern_scale = self.geometry.spacing / (.05 if kind == "plumbing" else .10)
        self.entities = tuple(
            Line.new(dxfattribs={"start": first, "end": last, "layer": self.layer,
                                "color": self.geometry.colors[index % len(self.geometry.paths)],
                                "linetype": (self.linetype if self._dashed(index)
                                             else "CONTINUOUS"),
                                "ltscale": pattern_scale if self._dashed(index) else 1.,
                                "lineweight": -1})
            for index, (first, last) in enumerate(self.geometry.segments))
        self._owned_layer = self._owned_linetype = None
        self._applied = self._ever_applied = False

    def _dashed(self, index):
        return self.geometry.kind == "drainage" or index % 3 == 1

    def _check_drawing(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Create the installation in its original Model drawing.")

    def _ensure_resources(self, created):
        drawing = self._drawing
        if self.layer not in drawing.layers:
            created.append((drawing.layers, self.layer))
            entry = drawing.layers.add(self.layer, color=LAYER_COLORS[self.geometry.kind], lineweight=actions.LAYER_LINEWEIGHTS[self.layer])
            self._owned_layer = entry, dict(entry.dxfattribs())
        else:
            actions.apply_architecture_layer_lineweight(drawing, self.layer)
        self.linetype = _available_linetype(drawing, self.geometry.kind)
        for index, entity in enumerate(self.entities):
            if self._dashed(index):
                entity.dxf.linetype = self.linetype
        if self.linetype not in drawing.linetypes:
            created.append((drawing.linetypes, self.linetype))
            description = ("Plumbing: 10 cm dash and 5 cm gap; entity scale follows drawing units"
                           if self.geometry.kind == "plumbing" else
                           "Drainage: dash equals line spacing; gap equals half spacing")
            entry = drawing.linetypes.add(self.linetype, pattern=PLUMBING_PATTERN,
                                         description=description)
            self._owned_linetype = entry

    def _release_unused_resources(self):
        drawing = self._drawing
        if self._owned_layer is not None:
            entry, attributes = self._owned_layer
            if (entry.is_alive and self.layer in drawing.layers
                    and drawing.layers.get(self.layer) is entry
                    and entry.dxfattribs() == attributes):
                used = {str(entity.dxf.get("layer", "0")).upper()
                        for block in drawing.blocks for entity in block}
                used.add(str(drawing.header.get("$CLAYER", "0")).upper())
                for block in drawing.blocks:
                    for entity in block:
                        if entity.dxftype() == "VIEWPORT":
                            used.update(str(name).upper() for name in entity.frozen_layers)
                if self.layer.upper() not in used:
                    drawing.layers.remove(self.layer)
        entry = self._owned_linetype
        if entry is not None and entry.is_alive:
            from core.cleanup import used_linetypes
            name = entry.dxf.name
            if (name in drawing.linetypes and drawing.linetypes.get(name) is entry
                    and _matches_pattern(entry) and name.upper() not in used_linetypes(drawing)):
                drawing.linetypes.remove(name)

    def do(self, document):
        self._check_drawing(document)
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        if not self._ever_applied:
            _check_modelspace(document)
        check_installation_layer(document, self.geometry.kind)
        for entity in self.entities:
            if (not entity.is_alive or entity.dxf.get("owner") is not None
                    or entity.doc not in (None, self._drawing)):
                raise ValueError("The installation lines are unavailable for this operation.")
            handle = entity.dxf.handle
            if handle is not None and self._drawing.entitydb.get(handle) is not entity:
                raise ValueError("The installation lines are unavailable for this operation.")
        before = tuple((entity.doc, entity.dxfattribs()) for entity in self.entities)
        old_resources = self._owned_layer, self._owned_linetype, self.linetype
        dirty, revision = document.dirty, document.revision
        placed, created = [], []
        try:
            self._ensure_resources(created)
            for entity in self.entities:
                placed.append(entity)
                self._space.add_entity(entity)
        except Exception:
            for entity in reversed(placed):
                if entity.is_alive and entity.dxf.get("owner") == self._space.block_record_handle:
                    self._space.unlink_entity(entity)
            for entity, (old_doc, attributes) in zip(self.entities, before):
                if old_doc is None and entity.doc is self._drawing:
                    self._drawing.entitydb.discard(entity)
                    entity.doc = None
                for key in tuple(entity.dxfattribs()):
                    if key not in attributes:
                        entity.dxf.discard(key)
                entity.dxf.update(attributes)
            for table, name in reversed(created):
                if name in table:
                    table.remove(name)
            self._owned_layer, self._owned_linetype, self.linetype = old_resources
            document.dirty, document.revision = dirty, revision
            raise
        self._applied = self._ever_applied = True
        self.removed_handles = []
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        self._check_drawing(document)
        for entity in self.entities:
            if (not entity.is_alive or entity.doc is not self._drawing
                    or entity.dxf.get("owner") != self._space.block_record_handle):
                raise ValueError("The installation lines are unavailable for this operation.")
        removed = []
        dirty, revision = document.dirty, document.revision
        try:
            for entity in reversed(self.entities):
                removed.append(entity)
                self._space.unlink_entity(entity)
        except Exception:
            for entity in reversed(removed):
                if entity.is_alive and entity.dxf.get("owner") is None:
                    self._space.add_entity(entity)
            document.dirty, document.revision = dirty, revision
            raise
        self._release_unused_resources()
        self.removed_handles = [entity.dxf.handle for entity in self.entities]
        self._applied = False
        document.dirty = True


def add_plumbing(document, points, *, meters_per_unit=None, side=1, closed=False):
    return AddInstallationCommand(document, points, plumbing_spacing(document, meters_per_unit),
                                  kind="plumbing", side=side, closed=closed)


def add_drainage(document, points, spacing, *, side=1, closed=False, centered=True):
    return AddInstallationCommand(document, points, spacing, kind="drainage", side=side,
                                  closed=closed, centered=centered)
