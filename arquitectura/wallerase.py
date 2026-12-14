# SPDX-License-Identifier: GPL-3.0-or-later
"""Restore surviving Architecture walls when an intersecting wall is erased."""
from __future__ import annotations

import math

from . import linework as lw


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _wall_id(entity):
    data = lw._data(entity)
    if (entity.dxftype() == "LINE" and data and data.get("type") == "parallel_face"
            and isinstance(data.get("wall_id"), str) and data.get("face") in (0, 1)):
        return data["wall_id"], data["face"]
    return None


def _selected_wall_info(document, entities):
    """Return one representative geometry for each fully represented selected wall."""
    groups = {}
    for entity in entities:
        key = _wall_id(entity)
        if key is not None:
            groups.setdefault(key[0], {0: [], 1: []})[key[1]].append(entity)
    result = {}
    for wall_id, faces in groups.items():
        # Requiring both faces prevents a single accidentally erased face from
        # triggering reconstruction of unrelated nearby geometry.
        if not faces[0] or not faces[1]:
            continue
        best = None
        for first in faces[0]:
            for second in faces[1]:
                try:
                    info = lw._pair_geometry(first, second)
                except ValueError:
                    continue
                if best is None or info["length"] > best["length"]:
                    best = info
        if best is not None:
            result[wall_id] = best
    return result


def _line_frame(entity):
    a, b = lw._line_points(entity)
    length = math.dist(a, b)
    u = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    return a, b, u, length


def _same_support(first, second, epsilon):
    a, _b, u, _ = _line_frame(first)
    c, d, v, _ = _line_frame(second)
    if abs(_cross(u, v)) > 1e-8:
        return False
    return abs(_cross(_sub(c, a), u)) <= epsilon and abs(_cross(_sub(d, a), u)) <= epsilon


def _candidate_groups(document, excluded_ids):
    groups = {}
    for entity in document.doc.modelspace():
        key = _wall_id(entity)
        if key is None or key[0] in excluded_ids:
            continue
        groups.setdefault(key, []).append(entity)
    return groups


def _merged_face(document, segments, deleted, *, epsilon):
    """Return ((old1, old2), merged) when deleted wall explains one face gap."""
    if len(segments) < 2:
        return None
    for i, first in enumerate(segments):
        for second in segments[i + 1:]:
            if not _same_support(first, second, epsilon):
                continue
            try:
                if not lw._same_style(first, second, document.doc.dxfversion):
                    continue
            except Exception:
                continue
            a, b, u, _ = _line_frame(first)
            c, d = lw._line_points(second)
            # Infinite crossing of this surviving face with the deleted wall
            # centerline.  The erased wall's centreline is midway between its
            # two faces and parallel to deleted['u'].
            del_center = (deleted["origin"][0] + deleted["n"][0] * deleted["thickness"] / 2,
                          deleted["origin"][1] + deleted["n"][1] * deleted["thickness"] / 2)
            denom = _cross(u, deleted["u"])
            if abs(denom) <= 1e-8:
                continue
            station_cross = _cross(_sub(del_center, a), deleted["u"]) / denom
            vals1 = sorted((_dot(_sub(a, a), u), _dot(_sub(b, a), u)))
            vals2 = sorted((_dot(_sub(c, a), u), _dot(_sub(d, a), u)))
            left, right = sorted((vals1, vals2), key=lambda interval: interval[0])
            gap_low, gap_high = left[1], right[0]
            if gap_high <= gap_low + epsilon:
                continue
            # The missing interval must actually contain the deleted wall
            # crossing; this is what prevents nearby door/window gaps closing.
            if not gap_low - epsilon <= station_cross <= gap_high + epsilon:
                continue
            expected = deleted["thickness"] / max(abs(denom), 1e-12)
            if gap_high - gap_low > expected * 1.6 + epsilon * 8:
                continue
            # Preserve endpoint orientation and every non-geometric attribute.
            points = [a, b, c, d]
            stations = [_dot(_sub(p, a), u) for p in points]
            lo = points[stations.index(min(stations))]
            hi = points[stations.index(max(stations))]
            source_a, source_b = lw._line_points(first)
            if _dot(_sub(source_b, source_a), u) < 0:
                lo, hi = hi, lo
            return (first, second), lw._copy_line(first, lo, hi)
    return None


def heal_walls_after_erase(document, entities):
    """Build one replacement command that closes junction cuts left by erased walls.

    Returns ``None`` when no unambiguous Architecture wall repair is needed.
    The caller should execute this in the same composite undo record as ERASE.
    """
    selected = _selected_wall_info(document, entities)
    if not selected:
        return None
    groups = _candidate_groups(document, set(selected))
    old, new = [], []
    used = set()
    for deleted in selected.values():
        epsilon = max(float(deleted.get("epsilon", 1e-9)), 1e-9)
        for _key, segments in groups.items():
            available = [entity for entity in segments if id(entity) not in used]
            repair = _merged_face(document, available, deleted, epsilon=epsilon)
            if repair is None:
                continue
            pair, merged = repair
            old.extend(pair)
            new.append(merged)
            used.update(map(id, pair))
    if not old:
        return None
    return lw._NativeCommand(document, "Heal wall after erase", old, new, (), faces=tuple(new))


def capture_erased_wall_geometry(document, entities):
    """Snapshot selected straight walls for topology repair after native erase."""
    return tuple(_selected_wall_info(document, entities).values())


def _center_endpoints(info):
    offset = (info["n"][0] * info["thickness"] / 2,
              info["n"][1] * info["thickness"] / 2)
    return ((info["start"][0] + offset[0], info["start"][1] + offset[1]),
            (info["end"][0] + offset[0], info["end"][1] + offset[1]))


def _distance_to_pair(pair, point):
    """Distance from point to the finite centreline of a straight wall pair."""
    a = (pair["start"][0] + pair["n"][0] * pair["thickness"] / 2,
         pair["start"][1] + pair["n"][1] * pair["thickness"] / 2)
    b = (pair["end"][0] + pair["n"][0] * pair["thickness"] / 2,
         pair["end"][1] + pair["n"][1] * pair["thickness"] / 2)
    ab = _sub(b, a)
    length2 = _dot(ab, ab)
    if length2 <= 1e-24:
        return math.dist(a, point)
    t = max(0.0, min(1.0, _dot(_sub(point, a), ab) / length2))
    nearest = (a[0] + ab[0] * t, a[1] + ab[1] * t)
    return math.dist(nearest, point)


def _post_erase_l_repairs(document, deleted_infos):
    """Build safe T-to-L repairs after one arm of a T junction was erased.

    At an erased wall endpoint we require exactly one collinear surviving wall
    and exactly one non-parallel wall close to the old junction.  This makes
    the inference specific to the former T arm and avoids changing unrelated
    nearby wall geometry.
    """
    from . import autowalljoins as awj
    from . import curvedjoins as cj

    repairs = []
    used = set()
    for deleted in deleted_infos:
        for junction in _center_endpoints(deleted):
            epsilon = max(float(deleted.get("epsilon", 1e-9)), 1e-9)
            nearby = []
            for pair in awj._pairs(document):
                if pair.get("kind") != "line":
                    continue
                reach = 2.5 * max(float(deleted["thickness"]), float(pair["thickness"])) + epsilon * 8
                distance = _distance_to_pair(pair, junction)
                if distance <= reach:
                    nearby.append((distance, pair))
            parallel = sorted((item for item in nearby
                               if abs(_cross(item[1]["u"], deleted["u"])) <= 1e-8),
                              key=lambda item: item[0])
            crossing = sorted((item for item in nearby
                               if abs(_cross(item[1]["u"], deleted["u"])) > 1e-6),
                              key=lambda item: item[0])
            if not parallel or not crossing:
                continue
            # Require a unique local continuation and branch.  If another wall
            # is equally plausible, leave the drawing unchanged.
            p_dist, p_wall = parallel[0]
            c_dist, c_wall = crossing[0]
            if len(parallel) > 1 and parallel[1][0] <= p_dist + epsilon * 8:
                continue
            if len(crossing) > 1 and crossing[1][0] <= c_dist + epsilon * 8:
                continue
            key = tuple(sorted((p_wall["key"], c_wall["key"]), key=repr))
            if key in used:
                continue
            try:
                operation = cj.clean_wall_junction(
                    document, p_wall["faces"], c_wall["faces"], mode="L",
                    first_point=awj._middle(p_wall), second_point=awj._middle(c_wall))
            except (ValueError, KeyError, AttributeError, TypeError, ArithmeticError):
                continue
            repairs.append(operation)
            used.add(key)
    return repairs


def capture_erased_wall_faces(document, entities):
    """Snapshot individually selected straight wall faces for post-erase repair.

    Only faces whose opposite face is *not* selected are returned.  A complete
    two-face wall deletion is handled by :func:`heal_walls_after_erase` instead.
    """
    selected = []
    grouped = {}
    for entity in entities:
        key = _wall_id(entity)
        if key is None:
            continue
        grouped.setdefault(key[0], {0: [], 1: []})[key[1]].append(entity)
    for wall_id, faces in grouped.items():
        if faces[0] and faces[1]:
            continue
        index = 0 if faces[0] else 1
        for entity in faces[index]:
            try:
                a, b, u, length = _line_frame(entity)
            except (ValueError, ZeroDivisionError):
                continue
            selected.append({
                "wall_id": wall_id, "face": index, "start": a, "end": b,
                "u": u, "length": length, "layer": entity.dxf.layer,
                "epsilon": 1e-8, "entity": entity,
            })
    return tuple(selected)




def _unique_crossing_pair_at(document, snapshot, point):
    """Return the unique non-parallel wall pair touching ``point`` locally."""
    from . import autowalljoins as awj

    options = []
    base_eps = max(float(snapshot.get("epsilon", 1e-8)), 1e-8)
    for pair in awj._pairs(document):
        if pair.get("kind") != "line" or pair["key"][1] == snapshot["wall_id"]:
            continue
        if abs(_cross(pair["u"], snapshot["u"])) <= 1e-6:
            continue
        distance = _pair_endpoint_distance(pair, point)
        reach = 1.25 * max(float(pair["thickness"]), 1e-9) + base_eps * 8
        if distance <= reach:
            options.append((distance, pair))
    if not options:
        return None
    options.sort(key=lambda item: item[0])
    best_distance, best = options[0]
    if len(options) > 1 and options[1][0] <= best_distance + base_eps * 8:
        return None
    return best


def _opposite_face_for_snapshot(document, snapshot):
    """Find the unique opposite face covering the selected face span."""
    source = snapshot.get("entity")
    if source is None:
        return None
    candidates = []
    for entity in document.doc.modelspace():
        key = _wall_id(entity)
        if key != (snapshot["wall_id"], 1 - snapshot["face"]):
            continue
        try:
            info = lw._pair_geometry(source, entity)
        except (ValueError, ArithmeticError, ZeroDivisionError):
            continue
        # The partner must overlap essentially the complete selected segment;
        # a tiny local fragment is not enough to infer a removable wall bridge.
        overlap = float(info.get("length", 0.0))
        epsilon = max(float(info.get("epsilon", 1e-9)), float(snapshot.get("epsilon", 1e-8)))
        if overlap + epsilon * 8 < snapshot["length"]:
            continue
        candidates.append((abs(overlap - snapshot["length"]), entity))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    if len(candidates) > 1 and abs(candidates[1][0] - candidates[0][0]) <= snapshot["epsilon"] * 8:
        return None
    return candidates[0][1]


def _trim_opposite_face_command(document, snapshot, opposite):
    """Remove from ``opposite`` the longitudinal span of the erased face."""
    c, d = lw._line_points(opposite)
    u = snapshot["u"]
    origin = snapshot["start"]
    epsilon = max(float(snapshot.get("epsilon", 1e-8)), 1e-8)
    sc = _dot(_sub(c, origin), u)
    sd = _dot(_sub(d, origin), u)
    low, high = sorted((sc, sd))
    cut_low, cut_high = 0.0, float(snapshot["length"])
    if low > cut_low + epsilon * 8 or high < cut_high - epsilon * 8:
        return None

    # Convert a station on the selected-face axis to the corresponding point
    # on the opposite support line.  Projection along u preserves the offset.
    def at(station):
        return (c[0] + u[0] * (station - sc), c[1] + u[1] * (station - sc))

    intervals = []
    if low < cut_low - epsilon:
        intervals.append((low, min(high, cut_low)))
    if high > cut_high + epsilon:
        intervals.append((max(low, cut_high), high))
    replacements = []
    forward = sd >= sc
    for a_station, b_station in intervals:
        if b_station - a_station <= epsilon:
            continue
        a, b = at(a_station), at(b_station)
        if not forward:
            a, b = b, a
        replacements.append(lw._copy_line(opposite, a, b))
    return lw._NativeCommand(document, "Trim opposite wall face after erase",
                             (opposite,), tuple(replacements), (), faces=tuple(replacements))


def prepare_single_face_bridge_repairs(document, snapshots):
    """Prepare safe repairs for a one-face wall span bounded by two junctions.

    This is the topology in the user's three reference images: one face of a
    wall span is selected between two transverse walls.  Deleting that face is
    interpreted as removing the bounded span itself.  The opposite face is
    trimmed over the same interval, through-junction cuts are closed, and the
    remaining endpoint cleaner can rebuild an L where a wall continues.

    Returns ``(commands, handled_ids)``.  ``handled_ids`` identifies snapshots
    for which the opposite-face removal is safe; all other snapshots keep the
    older one-endpoint behaviour.
    """
    commands = []
    handled = set()
    for snapshot in snapshots:
        first_cross = _unique_crossing_pair_at(document, snapshot, snapshot["start"])
        second_cross = _unique_crossing_pair_at(document, snapshot, snapshot["end"])
        if first_cross is None or second_cross is None:
            continue
        # Both ends must be genuinely bounded.  If both detections resolve to
        # the same tiny wall pair, geometry is ambiguous and we leave it alone.
        if first_cross["key"] == second_cross["key"]:
            continue
        opposite = _opposite_face_for_snapshot(document, snapshot)
        if opposite is None:
            continue
        trim = _trim_opposite_face_command(document, snapshot, opposite)
        if trim is None:
            continue
        # Treat the selected face + its opposite as the wall span being
        # removed.  This pre-builds closures only where a transverse wall has
        # two surviving collinear fragments (e.g. the lower through-wall in
        # the reference image); a one-sided corner is intentionally untouched.
        transverse = heal_walls_after_erase(document, (snapshot["entity"], opposite))
        commands.append(trim)
        if transverse is not None:
            commands.append(transverse)
        handled.add(id(snapshot))
    return commands, handled


def _point_segment_distance(point, a, b):
    ab = _sub(b, a)
    length2 = _dot(ab, ab)
    if length2 <= 1e-24:
        return math.dist(point, a)
    t = max(0.0, min(1.0, _dot(_sub(point, a), ab) / length2))
    nearest = (a[0] + ab[0] * t, a[1] + ab[1] * t)
    return math.dist(point, nearest)


def _face_on_support(face, snapshot, epsilon):
    if face.dxftype() != "LINE":
        return False
    a, b, u, _ = _line_frame(face)
    if abs(_cross(u, snapshot["u"])) > 1e-8:
        return False
    origin = snapshot["start"]
    return (abs(_cross(_sub(a, origin), snapshot["u"])) <= epsilon
            and abs(_cross(_sub(b, origin), snapshot["u"])) <= epsilon)


def _pair_endpoint_distance(pair, point):
    result = float("inf")
    for face in pair["faces"]:
        a, b = lw._line_points(face)
        result = min(result, math.dist(point, a), math.dist(point, b))
    return result


def _post_erase_single_face_repairs(document, snapshots):
    """Repair the exact one-face deletion illustrated by an X/T junction.

    The deleted face identifies both retained arms: the collinear complete wall
    whose corresponding face continues on the same support, and the crossing
    complete wall whose face endpoint touched the deleted face endpoint.  Those
    two walls are then rebuilt as an L.  Ambiguous local geometry is ignored.
    """
    from . import autowalljoins as awj
    from . import curvedjoins as cj

    pairs = [pair for pair in awj._pairs(document) if pair.get("kind") == "line"]
    repairs = []
    used = set()
    for snap in snapshots:
        base_eps = max(float(snap.get("epsilon", 1e-8)), 1e-8)
        # Candidate junction endpoint: one that is actually touched by a
        # non-parallel surviving wall face.
        endpoint_options = []
        for endpoint in (snap["start"], snap["end"]):
            crossing = []
            for pair in pairs:
                if abs(_cross(pair["u"], snap["u"])) <= 1e-6:
                    continue
                d = _pair_endpoint_distance(pair, endpoint)
                reach = 1.25 * max(float(pair["thickness"]), 1e-9) + base_eps * 8
                if d <= reach:
                    crossing.append((d, pair))
            if crossing:
                crossing.sort(key=lambda item: item[0])
                endpoint_options.append((crossing[0][0], endpoint, crossing))
        if not endpoint_options:
            continue
        endpoint_options.sort(key=lambda item: item[0])
        best_d, junction, crossing = endpoint_options[0]
        if len(endpoint_options) > 1 and endpoint_options[1][0] <= best_d + base_eps * 8:
            continue

        # Crossing branch: require a unique closest pair at the exact deleted
        # face corner.  This chooses left vs right in the user's first image.
        c_dist, c_wall = crossing[0]
        if len(crossing) > 1 and crossing[1][0] <= c_dist + base_eps * 8:
            continue

        # Collinear continuation: one of its faces must lie on the same support
        # line as the erased face.  The nearest complete pair on the opposite
        # side of the junction is the retained continuation.
        collinear = []
        for pair in pairs:
            if abs(_cross(pair["u"], snap["u"])) > 1e-8:
                continue
            eps = max(base_eps, float(pair.get("epsilon", base_eps)))
            if not any(_face_on_support(face, snap, eps * 8) for face in pair["faces"]):
                continue
            d = _distance_to_pair(pair, junction)
            reach = 2.5 * max(float(pair["thickness"]), 1e-9) + eps * 8
            if d <= reach:
                collinear.append((d, pair))
        if not collinear:
            continue
        collinear.sort(key=lambda item: item[0])
        p_dist, p_wall = collinear[0]
        if len(collinear) > 1 and collinear[1][0] <= p_dist + base_eps * 8:
            continue

        key = tuple(sorted((repr(p_wall["key"]), repr(c_wall["key"]))))
        if key in used:
            continue
        try:
            operation = cj.clean_wall_junction(
                document, p_wall["faces"], c_wall["faces"], mode="L",
                first_point=awj._middle(p_wall), second_point=awj._middle(c_wall))
        except (ValueError, KeyError, AttributeError, TypeError, ArithmeticError):
            continue
        repairs.append(operation)
        used.add(key)
    return repairs


class PostEraseSingleFaceHeal:
    """Command executed after ERASE for a single selected wall face."""
    name = "Heal single wall face after erase"
    needs_regen = True
    touches_blocks = False

    def __init__(self, snapshots):
        self.snapshots = tuple(snapshots)
        self.commands = []
        self.removed_handles = []
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        self.commands = _post_erase_single_face_repairs(document, self.snapshots)
        done = []
        try:
            for command in self.commands:
                command.do(document)
                done.append(command)
        except Exception:
            for command in reversed(done):
                command.undo(document)
            self.commands = []
            raise
        self.removed_handles = list(dict.fromkeys(
            handle for command in done
            for handle in (getattr(command, "removed_handles", ()) or ())
            if handle is not None
        ))
        self._applied = True

    def undo(self, document):
        if not self._applied:
            return
        removed = []
        for command in reversed(self.commands):
            command.undo(document)
            removed.extend(getattr(command, "removed_handles", ()) or ())
        self.removed_handles = list(dict.fromkeys(handle for handle in removed if handle is not None))
        self._applied = False


class PostEraseTJunctionHeal:
    """Command executed after ERASE to turn a former T into the correct L."""
    name = "Heal T junction after erase"
    needs_regen = True
    touches_blocks = False

    def __init__(self, deleted_infos):
        self.deleted_infos = tuple(deleted_infos)
        self.commands = []
        self.removed_handles = []
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        self.commands = _post_erase_l_repairs(document, self.deleted_infos)
        done = []
        try:
            for command in self.commands:
                command.do(document)
                done.append(command)
        except Exception:
            for command in reversed(done):
                command.undo(document)
            self.commands = []
            raise
        self.removed_handles = list(dict.fromkeys(
            handle for command in done
            for handle in (getattr(command, "removed_handles", ()) or ())
            if handle is not None
        ))
        self._applied = True

    def undo(self, document):
        if not self._applied:
            return
        removed = []
        for command in reversed(self.commands):
            command.undo(document)
            removed.extend(getattr(command, "removed_handles", ()) or ())
        self.removed_handles = list(dict.fromkeys(handle for handle in removed if handle is not None))
        self._applied = False
