# SPDX-License-Identifier: GPL-3.0-or-later
"""Logical grips for straight Architecture walls.

Phase 5 of the wall-object model keeps ordinary DXF LINE entities as the
portable representation, but exposes one logical grip set for every tagged
straight wall: start, move and end. End grips stretch the wall along its own
axis; the middle grip translates the complete wall and its associated
carpentry. After a committed grip edit, the connected straight-wall network is
rebuilt from logical wall geometry and its safe L/T/X junctions are recalculated
automatically in the same undo step.
"""
from __future__ import annotations

import math

from core.actions import SnapshotCommand
from core.commands import Command

from . import linework as lw


WALL_START = "arch_wall_start"
WALL_MOVE = "arch_wall_move"
WALL_END = "arch_wall_end"


def _pt(value):
    return float(value.x), float(value.y)


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def _add(a, b):
    return a[0] + b[0], a[1] + b[1]


def _mul(a, k):
    return a[0] * k, a[1] * k


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _unit(a):
    length = math.hypot(*a)
    if length <= 1e-12:
        raise ValueError("The wall has no usable direction.")
    return a[0] / length, a[1] / length


def _line_endpoints(entity):
    return _pt(entity.dxf.start), _pt(entity.dxf.end)


def _set_endpoint(entity, which, point):
    value = (float(point[0]), float(point[1]), 0.0)
    if which == 0:
        entity.dxf.start = value
    else:
        entity.dxf.end = value


def _wall_data(entity):
    if entity is None or not getattr(entity, "is_alive", False) or entity.dxftype() != "LINE":
        return None
    data = lw._data(entity)
    if (not data or data.get("type") != "parallel_face"
            or data.get("face") not in (0, 1)
            or not isinstance(data.get("wall_id"), str) or not data.get("wall_id")):
        return None
    return data


def _parallel_offset(entity, origin, u):
    a, b = _line_endpoints(entity)
    v = _unit(_sub(b, a))
    if abs(_cross(u, v)) > 1e-8:
        return None
    n = (-u[1], u[0])
    oa = _dot(_sub(a, origin), n)
    ob = _dot(_sub(b, origin), n)
    if abs(oa - ob) > max(1e-8, math.dist(a, b) * 1e-8):
        return None
    return (oa + ob) / 2.0


def _station(point, origin, u):
    return _dot(_sub(point, origin), u)


def _local_wall_record(entity, *, candidates=None):
    """Return the physical straight wall around ``entity``.

    ``wall_id`` is only an identity hint: COPY may duplicate it.  The record
    therefore also requires collinear support lines and chooses the nearest
    overlapping opposite face.  That keeps logical grips local to the picked
    wall instead of moving a translated copy that happens to retain XDATA.
    """
    data = _wall_data(entity)
    if data is None or entity.doc is None:
        return None
    wall_id, selected_face = data["wall_id"], data["face"]
    a, b = _line_endpoints(entity)
    u = _unit(_sub(b, a))
    origin = a
    eps = max(1e-8, math.dist(a, b) * 1e-8)

    same_candidates = []
    opposite_candidates = []
    if candidates is None:
        candidates = entity.doc.modelspace().query("LINE")
    for candidate in candidates:
        cdata = _wall_data(candidate)
        if cdata is None or cdata.get("wall_id") != wall_id:
            continue
        offset = _parallel_offset(candidate, origin, u)
        if offset is None:
            continue
        ca, cb = _line_endpoints(candidate)
        low, high = sorted((_station(ca, origin, u), _station(cb, origin, u)))
        item = (candidate, offset, low, high)
        if cdata.get("face") == selected_face and abs(offset) <= eps:
            same_candidates.append(item)
        elif cdata.get("face") != selected_face and abs(offset) > eps:
            opposite_candidates.append(item)

    if not same_candidates or not opposite_candidates:
        return None
    same_low = min(item[2] for item in same_candidates)
    same_high = max(item[3] for item in same_candidates)

    # Pick the nearest opposite support that overlaps the selected wall span.
    supports = []
    for item in opposite_candidates:
        overlap = min(same_high, item[3]) - max(same_low, item[2])
        if overlap > -eps:
            supports.append(item)
    if not supports:
        return None
    chosen = min(supports, key=lambda item: abs(item[1]))
    offset = chosen[1]
    support_tol = max(eps, abs(offset) * 1e-7)
    opposite = [item for item in opposite_candidates if abs(item[1] - offset) <= support_tol]
    if not opposite:
        return None

    # Keep metadata face numbers stable even when the picked entity is face 1.
    groups = {selected_face: [item[0] for item in same_candidates],
              1 - selected_face: [item[0] for item in opposite]}
    station_groups = {
        selected_face: [(item[2], item[3], item[0]) for item in same_candidates],
        1 - selected_face: [(item[2], item[3], item[0]) for item in opposite],
    }
    selected_ext = (same_low, same_high)
    other_low = min(item[2] for item in opposite)
    other_high = max(item[3] for item in opposite)
    other_ext = (other_low, other_high)

    n_left = (-u[1], u[0])
    n = n_left if offset > 0 else (-n_left[0], -n_left[1])
    thickness = abs(offset)
    # The centerline lies midway between the selected support and its partner.
    center_origin = _add(origin, _mul(n_left, offset / 2.0))
    axis_low = (selected_ext[0] + other_ext[0]) / 2.0
    axis_high = (selected_ext[1] + other_ext[1]) / 2.0
    if axis_high - axis_low <= eps:
        return None
    start = _add(center_origin, _mul(u, axis_low))
    end = _add(center_origin, _mul(u, axis_high))
    return {
        "wall_id": wall_id,
        "groups": groups,
        "station_groups": station_groups,
        "entities": groups[0] + groups[1],
        "origin": origin,
        "center_origin": center_origin,
        "u": u,
        "n": n,
        "thickness": thickness,
        "axis_low": axis_low,
        "axis_high": axis_high,
        "start": start,
        "end": end,
        "mid": ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0),
        "eps": eps,
    }



def _all_local_wall_records(document, candidates=None):
    """Return each physical straight logical wall once, even after fragmentation."""
    records = []
    seen = set()
    if candidates is None:
        candidates = document.doc.modelspace().query("LINE")
    by_id = {}
    tagged = []
    for entity in candidates:
        data = _wall_data(entity)
        if data is not None:
            wall_id = data["wall_id"]
            by_id.setdefault(wall_id, []).append(entity)
            tagged.append((entity,wall_id))
    for entity,wall_id in tagged:
        record = _local_wall_record(entity,candidates=by_id[wall_id])
        if record is None:
            continue
        handles = frozenset(item.dxf.get("handle") or id(item) for item in record["entities"])
        if handles in seen:
            continue
        seen.add(handles)
        records.append(record)
    return records


def _record_handles(record):
    return frozenset(item.dxf.get("handle") or id(item) for item in record["entities"])


def _axis_intersection(first, second):
    den = _cross(first["u"], second["u"])
    if abs(den) <= 1e-9:
        return None
    delta = _sub(second["center_origin"], first["center_origin"])
    t = _cross(delta, second["u"]) / den
    return _add(first["center_origin"], _mul(first["u"], t))


def _records_touch(first, second):
    """Conservative physical-contact test for two straight logical walls."""
    point = _axis_intersection(first, second)
    if point is None:
        return False
    allowance = (first["thickness"] + second["thickness"]) / 2.0
    allowance += max(first["eps"], second["eps"]) * 16
    for record in (first, second):
        station = _station(point, record["center_origin"], record["u"])
        if station < record["axis_low"] - allowance or station > record["axis_high"] + allowance:
            return False
    return True


def _connected_component(document, seed_entity):
    seed = _local_wall_record(seed_entity)
    if seed is None:
        return []
    records = _all_local_wall_records(document)
    seed_handles = _record_handles(seed)
    start = next((i for i, rec in enumerate(records) if _record_handles(rec) == seed_handles), None)
    if start is None:
        return [seed]
    pending = [start]
    selected = {start}
    while pending:
        idx = pending.pop()
        for other, record in enumerate(records):
            if other in selected:
                continue
            if _records_touch(records[idx], record):
                selected.add(other)
                pending.append(other)
    return [records[i] for i in sorted(selected)]


def _subtract_intervals(low, high, cuts, eps):
    intervals = [(low, high)]
    for cut_low, cut_high in sorted(cuts):
        new = []
        for a, b in intervals:
            if cut_high <= a + eps or cut_low >= b - eps:
                new.append((a, b))
                continue
            if cut_low > a + eps:
                new.append((a, min(b, cut_low)))
            if cut_high < b - eps:
                new.append((max(a, cut_high), b))
        intervals = new
    return [(a, b) for a, b in intervals if b - a > eps]


def _normalize_wall_command(document, record):
    """Heal junction cuts while preserving hosted opening gaps.

    The result is the raw logical wall representation from which junctions can
    be recalculated deterministically. This intentionally affects only the
    local physical wall represented by ``record``; copied walls that retained
    the same wall_id are not touched.
    """
    openings = []
    for _entity, info in _hosted_opening_infos(record):
        center = _station(info["center"], record["origin"], record["u"])
        openings.append((center - info["width"] / 2.0, center + info["width"] / 2.0))
    eps = max(record["eps"], record["thickness"] * 1e-7, 1e-9)
    spans = _subtract_intervals(record["axis_low"], record["axis_high"], openings, eps)
    if not spans:
        raise ValueError("The logical wall has no drawable span after its openings.")
    nleft = (-record["u"][1], record["u"][0])
    new = []
    for face in (0, 1):
        group = record["groups"].get(face) or []
        if not group:
            raise ValueError("The logical wall is missing one face.")
        source = group[0]
        a, _b = _line_endpoints(source)
        offset = _dot(_sub(a, record["origin"]), nleft)
        for low, high in spans:
            start = _add(record["origin"], _add(_mul(record["u"], low), _mul(nleft, offset)))
            end = _add(record["origin"], _add(_mul(record["u"], high), _mul(nleft, offset)))
            new.append(lw._copy_line(source, start, end))
    return lw._NativeCommand(document, "Rebuild logical wall", record["entities"], new, ("wall",), faces=new)


def _record_for_any_handle(document, handles):
    for handle in handles:
        entity = document.doc.entitydb.get(handle) if isinstance(handle, str) else None
        if entity is not None and getattr(entity, "is_alive", False):
            record = _local_wall_record(entity)
            if record is not None:
                return record
    return None

def logical_wall_faces(entity, *, candidates=None):
    record = _local_wall_record(entity, candidates=candidates)
    return [] if record is None else list(record["entities"])


def _opening_entities(record):
    """Return carpentry hosted by this logical wall, including its jambs.

    Phase 4 makes the explicit ``host_wall_id`` authoritative for new and
    rehydrated openings.  Geometry remains a conservative fallback for older
    drawings and also prevents a copied wall with duplicated XDATA from
    capturing a remote opening.
    """
    entities = []
    opening_ids = set()
    doc = record["entities"][0].doc if record["entities"] else None
    if doc is None:
        return entities
    u, n = record["u"], record["n"]
    origin = record["origin"]
    low = min(record["axis_low"], record["axis_high"])
    high = max(record["axis_low"], record["axis_high"])
    eps = max(record["eps"], record["thickness"] * 1e-6)

    for candidate in doc.modelspace().query("INSERT"):
        if not lw.is_line_opening(candidate):
            continue
        data = lw._data(candidate) or {}
        explicit_host = data.get("host_wall_id")
        if explicit_host not in (None, record["wall_id"]):
            continue
        try:
            info = lw._read_opening(type("D", (), {"doc": doc})(), candidate,
                                    validate_symbol=False)
        except Exception:
            continue
        # Even explicit hosts are spatially verified so copied wall IDs remain
        # local to the physical wall selected by the user.
        if abs(_cross(info["u"], u)) > 1e-7:
            continue
        if abs(info["thickness"] - record["thickness"]) > max(eps, record["thickness"] * 1e-5):
            continue
        rel = _sub(info["center"], origin)
        transverse = abs(_dot(rel, n))
        if abs(transverse - record["thickness"] / 2.0) > max(eps, record["thickness"] * 1e-4):
            continue
        station = _station(info["center"], origin, u)
        if not low - info["width"] <= station <= high + info["width"]:
            continue
        # Old drawings are upgraded lazily in memory the first time the
        # logical wall touches their carpentry.
        if explicit_host is None:
            upgraded = dict(data)
            upgraded["host_wall_id"] = record["wall_id"]
            lw._tag(candidate, upgraded)
        entities.append(candidate)
        if data.get("opening_id"):
            opening_ids.add(data["opening_id"])

    if opening_ids:
        for candidate in doc.modelspace().query("LINE"):
            data = lw._data(candidate)
            if not data or data.get("type") != "line_jamb" or data.get("opening_id") not in opening_ids:
                continue
            if data.get("host_wall_id") not in (None, record["wall_id"]):
                continue
            if data.get("host_wall_id") is None:
                upgraded = dict(data)
                upgraded["host_wall_id"] = record["wall_id"]
                lw._tag(candidate, upgraded)
            entities.append(candidate)
    return entities


def _hosted_opening_infos(record):
    """Return validated hosted opening symbols and their current geometry."""
    doc = record["entities"][0].doc if record["entities"] else None
    if doc is None:
        return []
    result = []
    for entity in _opening_entities(record):
        if entity.dxftype() != "INSERT":
            continue
        try:
            info = lw._read_opening(type("D", (), {"doc": doc})(), entity,
                                    validate_symbol=False)
        except Exception:
            continue
        result.append((entity, info))
    return result


def _validate_stretch_against_openings(record, role, target):
    """Reject shortening a logical wall through hosted carpentry."""
    u = record["u"]
    origin = record["origin"]
    eps = max(record["eps"], record["thickness"] * 1e-6)
    for _entity, info in _hosted_opening_infos(record):
        station = _station(info["center"], origin, u)
        low = station - info["width"] / 2.0
        high = station + info["width"] / 2.0
        if role == WALL_START and target >= low - eps:
            raise ValueError("The wall end cannot pass a hosted door or window.")
        if role == WALL_END and target <= high + eps:
            raise ValueError("The wall end cannot pass a hosted door or window.")


def _translate_entity(entity, delta):
    dx, dy = delta
    if entity.dxftype() == "LINE":
        a, b = _line_endpoints(entity)
        entity.dxf.start = (a[0] + dx, a[1] + dy, 0.0)
        entity.dxf.end = (b[0] + dx, b[1] + dy, 0.0)
    elif entity.dxftype() == "INSERT":
        p = entity.dxf.insert
        entity.dxf.insert = (float(p.x) + dx, float(p.y) + dy, float(p.z))


def _stretch_faces(record, role, point):
    if role not in (WALL_START, WALL_END):
        return
    u = record["u"]
    target = _station(point, record["center_origin"], u)
    # ``origin`` and ``center_origin`` differ only transversely, so the same
    # station value is valid for hosted opening checks.
    _validate_stretch_against_openings(record, role, target)
    old_axis = record["axis_low"] if role == WALL_START else record["axis_high"]
    delta = target - old_axis
    if abs(delta) <= record["eps"]:
        return
    if role == WALL_START and target >= record["axis_high"] - record["eps"]:
        raise ValueError("The wall cannot be shortened past its opposite end.")
    if role == WALL_END and target <= record["axis_low"] + record["eps"]:
        raise ValueError("The wall cannot be shortened past its opposite end.")

    for _face, pieces in record["station_groups"].items():
        face_low = min(p[0] for p in pieces)
        face_high = max(p[1] for p in pieces)
        extreme = face_low if role == WALL_START else face_high
        for low, high, entity in pieces:
            a, b = _line_endpoints(entity)
            sa, sb = _station(a, record["origin"], u), _station(b, record["origin"], u)
            for idx, station in ((0, sa), (1, sb)):
                if abs(station - extreme) > max(record["eps"], 1e-8):
                    continue
                other = sb if idx == 0 else sa
                new_station = station + delta
                if role == WALL_START and new_station >= other - record["eps"]:
                    raise ValueError("The wall end cannot pass an opening or wall fragment.")
                if role == WALL_END and new_station <= other + record["eps"]:
                    raise ValueError("The wall end cannot pass an opening or wall fragment.")
                _set_endpoint(entity, idx, _add((a if idx == 0 else b), _mul(u, delta)))


def _apply_faces(entity, role, point):
    record = _local_wall_record(entity)
    if record is None:
        raise ValueError("The selected wall cannot be edited as one logical wall.")
    if role == WALL_MOVE:
        delta = _sub(point, record["mid"])
        for item in record["entities"]:
            _translate_entity(item, delta)
    else:
        _stretch_faces(record, role, point)
    return record


def _apply_complete_wall(entity, role, point):
    record = _local_wall_record(entity)
    if record is None:
        raise ValueError("The selected wall cannot be edited as one logical wall.")
    extras = _opening_entities(record) if role == WALL_MOVE else []
    if role == WALL_MOVE:
        delta = _sub(point, record["mid"])
        for item in record["entities"] + extras:
            _translate_entity(item, delta)
    else:
        _stretch_faces(record, role, point)
    return record["entities"] + extras


class LogicalWallGripCommand(Command):
    name = "Edit Architecture wall"
    needs_regen = True
    touches_blocks = False

    def __init__(self, entity, role, point):
        self.handle = entity.dxf.get("handle")
        self.role = role
        self.point = (float(point[0]), float(point[1]))
        self.snapshot = None
        self.rebuild_commands = []
        self.clean_commands = []
        self._applied = False

    def _entity(self, document):
        if not self.handle:
            return None
        return document.doc.entitydb.get(self.handle)

    @staticmethod
    def _unique_entities(items):
        unique, seen = [], set()
        for item in items:
            handle = item.dxf.get("handle") or id(item)
            if handle in seen:
                continue
            seen.add(handle)
            unique.append(item)
        return unique

    def _redo(self, document):
        self.snapshot.do(document)
        applied = []
        try:
            for command in self.rebuild_commands + self.clean_commands:
                command.do(document)
                applied.append(command)
        except Exception:
            for command in reversed(applied):
                command.undo(document)
            self.snapshot.undo(document)
            raise
        self._applied = True
        document.dirty = True

    def do(self, document):
        if self.snapshot is not None:
            if self._applied:
                raise ValueError("This architectural operation is already applied.")
            self._redo(document)
            return
        entity = self._entity(document)
        if entity is None or not entity.is_alive:
            raise ValueError("The Architecture wall no longer exists.")

        # Phase 5 records the complete connected straight-wall component before
        # the grip move. Old junction cuts on those walls must be healed after
        # the edit; otherwise moving a previously cleaned T would leave a hole
        # behind in its former receiving wall.
        pre_component = _connected_component(document, entity)
        pre_handles = set().union(*(_record_handles(r) for r in pre_component)) if pre_component else set()

        record = _local_wall_record(entity)
        if record is None:
            raise ValueError("The selected wall cannot be edited as one logical wall.")
        affected = list(record["entities"])
        if self.role == WALL_MOVE:
            affected.extend(_opening_entities(record))
        snap = SnapshotCommand(self._unique_entities(affected))

        rebuilds, cleans = [], []
        try:
            _apply_complete_wall(entity, self.role, self.point)
            snap.commit(document)
            snap.name = self.name

            moved = self._entity(document)
            if moved is None or not moved.is_alive:
                raise ValueError("The edited Architecture wall is unavailable.")
            post_component = _connected_component(document, moved)
            post_handles = set().union(*(_record_handles(r) for r in post_component)) if post_component else set()
            target_handles = pre_handles | post_handles

            # Re-resolve the union in its edited position. This catches both
            # old neighbours that need healing and new neighbours that the wall
            # has just reached. Expand once more through current connectivity so
            # rebuilding a neighbour never destroys one of its other junctions.
            current_records = _all_local_wall_records(document)
            seeds = [r for r in current_records if _record_handles(r) & target_handles]
            expanded_handles = set(target_handles)
            for seed in list(seeds):
                rep = seed["entities"][0]
                for rec in _connected_component(document, rep):
                    expanded_handles.update(_record_handles(rec))
            current_records = [r for r in _all_local_wall_records(document)
                               if _record_handles(r) & expanded_handles]

            # Heal every straight wall in the affected connected component back
            # to raw logical faces (opening gaps are preserved), then recalculate
            # safe junctions from that canonical representation.
            rebuilt_reps = []
            for rec in current_records:
                command = _normalize_wall_command(document, rec)
                command.do(document)
                rebuilds.append(command)
                rebuilt_reps.append(command.entities[0])

            from . import autowalljoins as aw
            seen_physical = set()
            for rep in rebuilt_reps:
                if not rep.is_alive:
                    continue
                rec = _local_wall_record(rep)
                if rec is None:
                    continue
                key = _record_handles(rec)
                if key in seen_physical:
                    continue
                seen_physical.add(key)
                command = aw.prepare_clean_logical_wall(document, rep)
                command.do(document)
                cleans.append(command)
        except Exception:
            for command in reversed(cleans):
                try:
                    command.undo(document)
                except Exception:
                    pass
            for command in reversed(rebuilds):
                try:
                    command.undo(document)
                except Exception:
                    pass
            snap.undo(document)
            raise

        self.snapshot = snap
        self.rebuild_commands = rebuilds
        self.clean_commands = cleans
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if self.snapshot is None or not self._applied:
            return
        for command in reversed(self.clean_commands):
            command.undo(document)
        for command in reversed(self.rebuild_commands):
            command.undo(document)
        self.snapshot.undo(document)
        self._applied = False
        document.dirty = True


class LogicalWallGripHandler:
    """Official IngeCAD 0.8 grip handler for Architecture LINE wall faces."""

    def grips(self, entity):
        record = _local_wall_record(entity)
        if record is None:
            return None  # ordinary LINE: keep IngeCAD's native grips
        return [
            (*record["start"], WALL_START),
            (*record["mid"], WALL_MOVE),
            (*record["end"], WALL_END),
        ]

    def move(self, entity, index, role, point):
        if role not in (WALL_START, WALL_MOVE, WALL_END):
            return False
        try:
            _apply_faces(entity, role, point)
        except ValueError:
            # A rejected live position simply leaves the last valid preview.
            return True
        return True

    def drop(self, ctx, entity, index, role, point):
        if role not in (WALL_START, WALL_MOVE, WALL_END) or ctx is None or ctx.document is None:
            return None
        return LogicalWallGripCommand(entity, role, point)


WALL_GRIP_HANDLER = LogicalWallGripHandler()
