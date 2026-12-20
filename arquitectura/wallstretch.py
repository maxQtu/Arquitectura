# SPDX-License-Identifier: GPL-3.0-or-later
"""Wall-aware native STRETCH for straight Architecture wall pairs.

IngeCAD stretches LINE vertices independently.  A crossing that catches only
one face of a two-line wall can therefore make the two faces non-parallel.
This optional plugin patch keeps simple tagged wall pairs at constant
thickness and re-mitres a two-wall L corner when both joined ends move.
"""
from __future__ import annotations

import math

from . import linework as lw


def _pt(entity, index):
    value = entity.dxf.start if index == 0 else entity.dxf.end
    return (float(value.x), float(value.y))


def _setpt(entity, index, point):
    value = (*point, 0.0)
    if index == 0:
        entity.dxf.start = value
    else:
        entity.dxf.end = value


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def _add(a, b):
    return a[0] + b[0], a[1] + b[1]


def _mul(a, k):
    return a[0] * k, a[1] * k


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _unit(a):
    length = math.hypot(*a)
    if length <= 1e-12:
        raise ValueError("A stretched wall cannot collapse to zero length.")
    return a[0] / length, a[1] / length


def _intersection(p, u, q, v):
    den = _cross(u, v)
    if abs(den) <= 1e-10:
        return None
    t = _cross(_sub(q, p), v) / den
    return _add(p, _mul(u, t))


def _aligned_end_indices(entity, u):
    a, b = _pt(entity, 0), _pt(entity, 1)
    if _dot(_sub(b, a), u) >= 0:
        return (0, 1)
    return (1, 0)


def _simple_pairs(document):
    """Return wall_id -> (face0, face1) for unfragmented straight walls."""
    groups = {}
    for entity in document.doc.modelspace().query("LINE"):
        data = lw._data(entity)
        if not data or data.get("type") != "parallel_face" or not data.get("wall_id"):
            continue
        face = data.get("face")
        if face not in (0, 1):
            continue
        groups.setdefault(data["wall_id"], {0: [], 1: []})[face].append(entity)
    return {wall_id: (faces[0][0], faces[1][0])
            for wall_id, faces in groups.items()
            if len(faces[0]) == len(faces[1]) == 1}


def _pair_record(first, second, rects, selected_ids, inside):
    info = lw._pair_geometry(first, second)
    u, n, thickness = info["u"], info["n"], info["thickness"]
    idx0 = _aligned_end_indices(first, u)
    idx1 = _aligned_end_indices(second, u)
    # Average the two longitudinal end stations.  For a mitred corner the
    # inner/outer faces end on opposite sides of the axis intersection, and
    # this average recovers the wall-axis endpoint.
    origin = _pt(first, idx0[0])
    stations0 = [_dot(_sub(_pt(first, idx0[i]), origin), u) for i in (0, 1)]
    stations1 = [_dot(_sub(_pt(second, idx1[i]), origin), u) for i in (0, 1)]
    center_origin = _add(origin, _mul(n, thickness / 2.0))
    centers = [_add(center_origin, _mul(u, (stations0[i] + stations1[i]) / 2.0))
               for i in (0, 1)]
    moved = []
    for side in (0, 1):
        hit = ((id(first) in selected_ids and inside(_pt(first, idx0[side]), rects))
               or (id(second) in selected_ids and inside(_pt(second, idx1[side]), rects)))
        moved.append(hit)
    return {
        "faces": (first, second), "indices": (idx0, idx1), "u": u, "n": n,
        "thickness": thickness, "centers": centers, "moved": tuple(moved),
        # Mitred ends are not rectangular wall-axis offsets. Remember their
        # individual face positions before native STRETCH changes anything.
        "original_ends": tuple(tuple(_pt(face, index) for index in indices)
                               for face, indices in ((first, idx0), (second, idx1))),
    }


def _rebuild_pair(record, dx, dy):
    c0, c1 = record["centers"]
    moved = record["moved"]
    shift = (dx, dy)
    if moved[0]:
        c0 = _add(c0, shift)
    if moved[1]:
        c1 = _add(c1, shift)
    u = _unit(_sub(c1, c0))
    n = (-u[1], u[0])
    # Keep face 1 on the same signed side as before.  lw._pair_geometry's n
    # points from face 0 to face 1, so align the new normal with that vector.
    if _dot(n, record["n"]) < 0:
        n = (-n[0], -n[1])
    half = record["thickness"] / 2.0
    endpoints = (
        (_add(c0, _mul(n, -half)), _add(c1, _mul(n, -half))),
        (_add(c0, _mul(n, half)), _add(c1, _mul(n, half))),
    )
    # When a wall stays on its original axis, never square off its existing
    # mitres: the old face ends must be kept as-is (or translated with the
    # stretching window). Reconstructing from the averaged axis stations
    # loses the two different mitre projections and produces corner stubs.
    if "original_ends" in record and abs(_cross(u, record["u"])) <= 1e-9:
        endpoints = tuple(
            tuple(_add(original, shift) if moved[side] else original
                  for side, original in enumerate(face_ends))
            for face_ends in record["original_ends"]
        )
    for face_i, entity in enumerate(record["faces"]):
        indices = record["indices"][face_i]
        _setpt(entity, indices[0], endpoints[face_i][0])
        _setpt(entity, indices[1], endpoints[face_i][1])
    record["new_centers"] = (c0, c1)
    record["new_u"] = u
    record["new_n"] = n




def _pair_axis_record(first, second):
    """Geometry record for a stationary simple wall pair."""
    info = lw._pair_geometry(first, second)
    u, n, thickness = info["u"], info["n"], info["thickness"]
    idx0 = _aligned_end_indices(first, u)
    idx1 = _aligned_end_indices(second, u)
    origin = _pt(first, idx0[0])
    stations0 = [_dot(_sub(_pt(first, idx0[i]), origin), u) for i in (0, 1)]
    stations1 = [_dot(_sub(_pt(second, idx1[i]), origin), u) for i in (0, 1)]
    center_origin = _add(origin, _mul(n, thickness / 2.0))
    centers = [_add(center_origin, _mul(u, (stations0[i] + stations1[i]) / 2.0))
               for i in (0, 1)]
    return {
        "faces": (first, second), "indices": (idx0, idx1), "u": u, "n": n,
        "thickness": thickness, "centers": centers, "moved": (False, False),
        "new_centers": tuple(centers), "new_u": u, "new_n": n,
    }


def _connected_axis_ends(a, b):
    """Return connected axis-end pairs before STRETCH for two wall pairs."""
    if abs(_cross(a["u"], b["u"])) <= 1e-8:
        return []
    join = _intersection(a["centers"][0], a["u"], b["centers"][0], b["u"])
    if join is None:
        return []
    tol = max(a["thickness"], b["thickness"]) * 2.5 + 1e-8
    result = []
    for sa, ca in enumerate(a["centers"]):
        if math.dist(ca, join) > tol:
            continue
        for sb, cb in enumerate(b["centers"]):
            if math.dist(cb, join) <= tol:
                result.append((sa, sb))
    return result


def _remitre_link(a, b, side_a, side_b):
    """Keep a pre-existing perpendicular wall connection after STRETCH."""
    ua, ub = a["new_u"], b["new_u"]
    if abs(_cross(ua, ub)) <= 1e-8:
        return False
    ca = a["new_centers"][side_a]
    cb = b["new_centers"][side_b]
    axis_join = _intersection(ca, ua, cb, ub)
    if axis_join is None:
        return False

    # Reconnect only when the two *current* logical ends still meet locally.
    # This is stronger than the old one-sided distance guard and supports the
    # normal STRETCH pattern where one connected wall moves completely while
    # the perpendicular wall moves only its joined end.  If just one wall is
    # dragged far away, its new end is no longer local to the other and the
    # old connection is deliberately not resurrected.
    tol = max(a["thickness"], b["thickness"]) * 3.0 + 1e-8
    if math.dist(ca, axis_join) > tol or math.dist(cb, axis_join) > tol:
        return False

    def face_line(record, face_i):
        entity = record["faces"][face_i]
        indices = record["indices"][face_i]
        p = _pt(entity, indices[0])
        q = _pt(entity, indices[1])
        return p, _unit(_sub(q, p))

    intersections = {}
    for i in (0, 1):
        pa, va = face_line(a, i)
        for j in (0, 1):
            pb, vb = face_line(b, j)
            intersections[i, j] = _intersection(pa, va, pb, vb)
    if any(value is None for value in intersections.values()):
        return False

    def endpoint(record, face_i, side):
        return _pt(record["faces"][face_i], record["indices"][face_i][side])

    choices = [((0, 0), (1, 1)), ((0, 1), (1, 0))]
    best = None
    for choice in choices:
        score = 0.0
        for i, j in choice:
            p = intersections[i, j]
            score += math.dist(p, endpoint(a, i, side_a)) + math.dist(p, endpoint(b, j, side_b))
        if best is None or score < best[0]:
            best = (score, choice)
    for i, j in best[1]:
        p = intersections[i, j]
        _setpt(a["faces"][i], a["indices"][i][side_a], p)
        _setpt(b["faces"][j], b["indices"][j][side_b], p)
    return True

def _remitre_two_wall_corner(records):
    """Rebuild a moved two-wall L corner after the parallel-pair repair."""
    moving = [r for r in records if sum(r["moved"]) == 1]
    if len(moving) != 2:
        return
    a, b = moving
    ua, ub = a["new_u"], b["new_u"]
    if abs(_cross(ua, ub)) <= 1e-8:
        return
    side_a = 0 if a["moved"][0] else 1
    side_b = 0 if b["moved"][0] else 1
    ca = a["new_centers"][side_a]
    cb = b["new_centers"][side_b]
    axis_join = _intersection(ca, ua, cb, ub)
    if axis_join is None:
        return
    # Only treat a real shared corner.  If the two moved axis ends are not
    # close to the same intersection, these are unrelated walls selected in
    # one STRETCH and must not be joined.
    tol = max(a["thickness"], b["thickness"]) * 2.5 + 1e-8
    if math.dist(ca, axis_join) > tol or math.dist(cb, axis_join) > tol:
        return

    def face_line(record, face_i):
        entity = record["faces"][face_i]
        indices = record["indices"][face_i]
        p = _pt(entity, indices[0])
        q = _pt(entity, indices[1])
        return p, _unit(_sub(q, p))

    intersections = {}
    for i in (0, 1):
        pa, va = face_line(a, i)
        for j in (0, 1):
            pb, vb = face_line(b, j)
            intersections[i, j] = _intersection(pa, va, pb, vb)
    if any(value is None for value in intersections.values()):
        return

    # Two one-to-one pairings are possible.  Choose the one whose corner
    # points lie closest to the provisional perpendicular wall ends.
    def provisional(record, face_i):
        entity = record["faces"][face_i]
        return _pt(entity, record["indices"][face_i][0 if record["moved"][0] else 1])

    choices = [((0, 0), (1, 1)), ((0, 1), (1, 0))]
    best = None
    for choice in choices:
        score = 0.0
        for i, j in choice:
            p = intersections[i, j]
            score += math.dist(p, provisional(a, i)) + math.dist(p, provisional(b, j))
        if best is None or score < best[0]:
            best = (score, choice)
    for i, j in best[1]:
        p = intersections[i, j]
        _setpt(a["faces"][i], a["indices"][i][side_a], p)
        _setpt(b["faces"][j], b["indices"][j][side_b], p)


def install_wall_stretch(host=None) -> None:
    """Patch IngeCAD 0.7.0 STRETCH once for managed straight wall pairs."""
    try:
        from core import modify
    except ImportError:
        return
    if getattr(modify, "_arquitectura_wall_stretch", False):
        return

    NativeStretch = modify.StretchCommand
    native_factory = modify.stretch_entities
    native_preview = modify.stretch_preview

    class ArchitectureStretchCommand(NativeStretch):
        def __init__(self, entities, rects, dx, dy):
            original = list(entities)
            selected_ids = {id(e) for e in original}
            document = None
            for entity in original:
                if getattr(entity, "doc", None) is not None:
                    document = type("_Doc", (), {"doc": entity.doc})()
                    break
            records = []
            links = []
            augmented = list(original)
            if document is not None:
                try:
                    all_pairs = list(_simple_pairs(document).values())
                    stationary = []
                    for first, second in all_pairs:
                        if id(first) not in selected_ids and id(second) not in selected_ids:
                            stationary.append(_pair_axis_record(first, second))
                            continue
                        record = _pair_record(first, second, rects, selected_ids, modify._inside)
                        if not any(record["moved"]):
                            continue
                        records.append(record)
                        for face in (first, second):
                            if all(face is not e for e in augmented):
                                augmented.append(face)
                    # Preserve every pre-existing logical L connection that
                    # involves at least one wall affected by STRETCH.  Earlier
                    # versions only remembered moving-wall -> stationary-wall
                    # links.  That misses the common CAD case where a crossing
                    # window catches one wall completely (it moves as a whole)
                    # and only the joined end of the perpendicular wall.
                    affected_ids = {id(record) for record in records}
                    all_records = records + stationary
                    for index, record in enumerate(all_records):
                        for other in all_records[index + 1:]:
                            if id(record) not in affected_ids and id(other) not in affected_ids:
                                continue
                            for side_a, side_b in _connected_axis_ends(record, other):
                                links.append((record, other, side_a, side_b))
                except Exception:
                    records = []
                    links = []
                    augmented = original
            super().__init__(augmented, rects, dx, dy)
            self._arquitectura_records = records
            self._arquitectura_links = links
            self._arquitectura_link_original = {
                id(face): (face, _pt(face, 0), _pt(face, 1))
                for first_record, second_record, _side_a, _side_b in links
                for face in (*first_record["faces"], *second_record["faces"])
            }
            self._arquitectura_original_ids = selected_ids

        def do(self, document):
            super().do(document)
            try:
                for record in self._arquitectura_records:
                    _rebuild_pair(record, self.dx, self.dy)
                _remitre_two_wall_corner(self._arquitectura_records)
                for record, other, side_a, side_b in self._arquitectura_links:
                    _remitre_link(record, other, side_a, side_b)
                if self._arquitectura_records:
                    document.dirty = True
            except Exception:
                # Native STRETCH must remain usable even for damaged or
                # manually edited architectural tags.
                pass

        def undo(self, document):
            super().undo(document)
            try:
                for face, start, end in self._arquitectura_link_original.values():
                    if getattr(face, "is_alive", True):
                        _setpt(face, 0, start)
                        _setpt(face, 1, end)
                if self._arquitectura_link_original:
                    document.dirty = True
            except Exception:
                pass

    from .actividad import plugin_is_active

    def stretch_entities(entities, rects, dx, dy):
        if not plugin_is_active():
            return native_factory(entities, rects, dx, dy)
        return ArchitectureStretchCommand(entities, rects, dx, dy)

    def stretch_preview(entities, rects, dx, dy, tolerance):
        if not plugin_is_active():
            return native_preview(entities, rects, dx, dy, tolerance)
        original = list(entities)
        if not original:
            return native_preview(original, rects, dx, dy, tolerance)
        doc = next((getattr(e, "doc", None) for e in original if getattr(e, "doc", None) is not None), None)
        if doc is None:
            return native_preview(original, rects, dx, dy, tolerance)
        wrapper = type("_Doc", (), {"doc": doc})()
        selected_ids = {id(e) for e in original}
        managed = []
        records = []
        try:
            for first, second in _simple_pairs(wrapper).values():
                if id(first) not in selected_ids and id(second) not in selected_ids:
                    continue
                record = _pair_record(first, second, rects, selected_ids, modify._inside)
                if not any(record["moved"]):
                    continue
                copies = (first.copy(), second.copy())
                copy_record = dict(record)
                copy_record["faces"] = copies
                copy_record["indices"] = (
                    _aligned_end_indices(copies[0], record["u"]),
                    _aligned_end_indices(copies[1], record["u"]),
                )
                for copy in copies:
                    modify.stretch_entity(copy, rects, dx, dy)
                records.append(copy_record)
                managed.extend((first, second))
            for record in records:
                _rebuild_pair(record, dx, dy)
            _remitre_two_wall_corner(records)
        except Exception:
            return native_preview(original, rects, dx, dy, tolerance)
        if not records:
            return native_preview(original, rects, dx, dy, tolerance)
        managed_ids = {id(e) for e in managed}
        segments = native_preview([e for e in original if id(e) not in managed_ids],
                                  rects, dx, dy, tolerance)
        for record in records:
            for entity in record["faces"]:
                segments.append((_pt(entity, 0), _pt(entity, 1)))
        return segments

    modify.ArchitectureStretchCommand = ArchitectureStretchCommand
    modify.stretch_entities = stretch_entities
    modify.stretch_preview = stretch_preview
    modify._arquitectura_native_stretch_entities = native_factory
    modify._arquitectura_native_stretch_preview = native_preview
    modify._arquitectura_wall_stretch = True
