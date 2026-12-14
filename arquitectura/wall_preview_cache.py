# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, exact-content preview snapshots and conservative local wall unions.

Only transient one-wall previews use this module. The authoritative union,
opening checks, and undo commands continue down their complete-scene paths.
"""
from __future__ import annotations

import math
import weakref
from collections import defaultdict
from .axis_walls import (AxisWall, CurvedAxisWall, _BoxIndex,
                         _corner_miter_polygons, _boundary_from_polygons)
from .special_walls import is_shunt

# For small/very dense drawings the original complete calculation is simpler.
_MIN_STATIC = 24
_MAX_LOCAL = 64


def _box(poly):
    return (min(x for x, y in poly), min(y for x, y in poly),
            max(x for x, y in poly), max(y for x, y in poly))


def _reach(wall):
    if isinstance(wall, CurvedAxisWall):
        return _box(wall.polygon())
    if not isinstance(wall, AxisWall):
        raise ValueError('Unsupported wall type')
    # The miter kernel admits a cap shift strictly below .45 of the axis
    # length, including inner miters. Oblique caps obey the same bound.
    # Half a length + a full thickness in *both* directions deliberately
    # overbounds all those footprints and both original endpoint positions.
    a, b = wall.start, wall.end
    pad = .5 * math.dist(a, b) + wall.thickness
    return (min(a[0], b[0])-pad, min(a[1], b[1])-pad,
            max(a[0], b[0])+pad, max(a[1], b[1])+pad)


def _inside_box(inner, outer):
    return (outer[0] <= inner[0] <= inner[2] <= outer[2]
            and outer[1] <= inner[1] <= inner[3] <= outer[3])


def _by_owner(edges):
    result = defaultdict(list)
    for a, b, owner in edges:
        result[owner].append((a, b))
    return {owner: tuple(segments) for owner, segments in result.items()}


class PreparedWallBoundary:
    """One moving wall + an immutable scene snapshot; all output is full outline.

    Reuse distant disconnected groups only if their conservative reaches
    are disjoint, and the complete union would use identical origin/probe.
    Otherwise use the existing complete algorithm, including mixed wall
    classes and large connected components. Never approximate intersections.
    """
    def __init__(self, scene, wall_id):
        self.scene = scene
        self.wall_id = wall_id
        self.walls = scene.walls
        self.ids = tuple(w.wall_id for w in self.walls)
        self.original = scene.get(wall_id)
        self.static = tuple(w for w in self.walls if w.wall_id != wall_id)
        self.static_ids = tuple(w.wall_id for w in self.static)
        self.static_order = {w.wall_id: i for i, w in enumerate(self.static)}
        self.order = {w.wall_id: i for i, w in enumerate(self.walls)}
        self.tol = scene.tolerance
        self.last = None
        self.base = None
        self.index = None
        self.used_local = False  # diagnostic, not part of the drawing
        classes = {(is_shunt(w), w.height_m is None) for w in self.walls}
        if len(self.static) < _MIN_STATIC or len(classes) != 1:
            return
        self.wall_class = next(iter(classes))
        try:
            self.boxes = tuple(_reach(w) for w in self.static)
            self.scale = max(abs(v) for box in self.boxes for v in box)
            if not math.isfinite(self.scale) or self.scale > 1e12:
                return
            self.index = _BoxIndex(self.boxes)
        except (ValueError, ArithmeticError):
            self.index = None

    def _local_indices(self, candidate_box, margin):
        # A local group must contain every transitive possible contact, not
        # just immediate neighbours, because of cap miters and edge splitting.
        found = set(self.index.query(candidate_box, margin))
        todo = list(found)
        limit = min(_MAX_LOCAL, len(self.static)//2)
        while todo:
            if len(found) > limit:
                return None
            i = todo.pop()
            for j in self.index.query(self.boxes[i], margin):
                if j not in found:
                    found.add(j)
                    todo.append(j)
        return found if len(found) <= limit else None

    def _prepare_base(self):
        polygons = _corner_miter_polygons(self.static, self.tol)
        boxes = tuple(_box(p) for p in polygons)
        if not all(_inside_box(b, reach) for b, reach in zip(boxes, self.boxes)):
            self.index = None
            return False
        self.base_origin = (min(b[0] for b in boxes), min(b[1] for b in boxes))
        self.base_probe = min(self.tol * 32, min(w.thickness for w in self.static)/1000)
        self.minima = tuple(tuple(sorted((box[k], i) for i, box in enumerate(boxes)))
                            for k in (0, 1))
        self.base = _by_owner(_boundary_from_polygons(self.static, polygons, self.tol,
                                                    with_owner=True))
        return True

    def _local(self, candidate):
        if self.index is None or (is_shunt(candidate), candidate.height_m is None) != self.wall_class:
            return None
        candidate_box = _reach(candidate)
        scale = max(self.scale, *(abs(v) for v in candidate_box))
        if not math.isfinite(scale) or scale > 1e12:
            return None
        # Margin exceeds both the union's cut/probe reach and subtraction
        # round-off at the global origin. At extreme ranges use the full path.
        margin = 64*self.tol + 128*math.ulp(max(1., scale*2))
        if not math.isfinite(margin):
            return None
        active = self._local_indices(candidate_box, margin)
        if active is None:
            return None
        if self.base is None and not self._prepare_base():
            return None
        if min(self.base_probe, candidate.thickness/1000) != self.base_probe:
            return None
        walls = [self.static[i] for i in active] + [candidate]
        walls.sort(key=lambda w: self.order[w.wall_id])
        polygons = _corner_miter_polygons(walls, self.tol)
        boxes = tuple(_box(p) for p in polygons)
        for w, b in zip(walls, boxes):
            bound = candidate_box if w.wall_id == self.wall_id else self.boxes[self.static_order[w.wall_id]]
            if not _inside_box(b, bound):
                return None
        # The original kernel normalizes all points by the minimum coordinate.
        # Changing that origin could change even distant float results. Do
        # not reuse their edges unless both minima are exactly unchanged.
        origin = tuple(min(min(b[k] for b in boxes),
                           next(v for v, i in self.minima[k] if i not in active))
                       for k in (0, 1))
        if origin != self.base_origin:
            return None
        local = _by_owner(_boundary_from_polygons(walls, polygons, self.tol,
                          with_owner=True, origin=origin, probe=self.base_probe))
        active_ids = {w.wall_id for w in walls}
        # Match the original per-wall and per-edge ordering, even for walls
        # with no exposed segments. The active contour replaces the base one.
        self.used_local = True
        return tuple(seg for wid in self.ids
                     for seg in (local if wid in active_ids else self.base).get(wid, ()))

    def preview(self, candidate):
        if candidate.wall_id != self.wall_id:
            raise ValueError('Preview wall identity changed')
        if self.last is not None and self.last[0] == candidate:
            return self.last[1]
        self.used_local = False
        try:
            segments = self._local(candidate)
        except (ValueError, ArithmeticError):
            segments = None
        if segments is None:
            segments = tuple(self.scene.preview({self.wall_id: candidate}))
        self.last = (candidate, segments)
        return segments


class WallPreviewCache:
    """One exact XRECORD snapshot and one prepared wall, never a global cache."""
    def __init__(self):
        self.clear()

    def clear(self):
        self.snapshot = None
        self.boundary = None

    def read(self, doc):
        from ezdxf.lldxf.types import DXFTag
        from .axis_scene_dxf import _RECORD, _drawing_metres_per_unit, read_scene
        record = doc.rootdict.get(_RECORD)
        if record is None or record.dxftype() != 'XRECORD':
            self.clear()
            return read_scene(doc)
        tags = tuple(record.tags)
        scale = _drawing_metres_per_unit(doc)
        old = self.snapshot
        if old is not None and old[0]() is doc and old[1] == scale and old[2] == tags:
            return old[3]
        self.clear()
        scene = read_scene(doc)
        if tags and all(type(t) is DXFTag and t.code == 1 and isinstance(t.value, str) for t in tags):
            self.snapshot = (weakref.ref(doc), scale, tags, scene)
        return scene

    def preview(self, scene, candidate):
        if (self.boundary is None or self.boundary.scene is not scene
                or self.boundary.wall_id != candidate.wall_id):
            self.boundary = PreparedWallBoundary(scene, candidate.wall_id)
        return self.boundary.preview(candidate)
