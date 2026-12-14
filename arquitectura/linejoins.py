# SPDX-License-Identifier: GPL-3.0-or-later
"""Local L, T and X junctions of four current, native wall-face LINEs.

No complete wall is reconstructed from its tags.  The selected lines are the
only geometry replaced, and all new pieces retain their source DXF attributes.
Intersections use a frame at the junction so large survey coordinates do not
consume the precision of small wall details.
"""
from __future__ import annotations

import math

from . import actions, linework as lw


_OBSTRUCTION = "An opening, pillar or another entity occupies the junction. Select clear wall segments."


def _add(a, b):
    return a[0] + b[0], a[1] + b[1]


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def _mul(a, value):
    return a[0] * value, a[1] * value


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _wall(document, pair):
    try:
        first, second = pair
    except (TypeError, ValueError) as exc:
        raise ValueError("Select two wall faces for each wall.") from exc
    for face in (first, second):
        if _architectural_annotation(face):
            raise ValueError("Select wall faces, not annotation lines.")
        data = lw._data(face)
        if data and data.get("type") == "line_jamb":
            raise ValueError("Select wall faces, not opening jambs.")
    info = lw.pair_info(document, first, second)
    center = _add(info["origin"], _mul(info["n"], info["thickness"] / 2))
    return {**info, "lines": (first, second), "center": center}


def _face_through(wall, epsilon):
    return [low < min(cuts) - epsilon and high > max(cuts) + epsilon
            for (low, high), cuts in zip(wall["intervals"], wall["cuts"])]


def _through(wall, epsilon):
    return all(_face_through(wall, epsilon))


def _arm(wall, point, center, epsilon):
    positive = all(high > max(cuts) + epsilon
                   for (_, high), cuts in zip(wall["intervals"], wall["cuts"]))
    negative = all(low < min(cuts) - epsilon
                   for (low, _), cuts in zip(wall["intervals"], wall["cuts"]))
    if positive and negative:
        if point is not None:
            station = _dot(_sub(lw._point(point), center), wall["u"])
            lower = min(value for cuts in wall["cuts"] for value in cuts)
            upper = max(value for cuts in wall["cuts"] for value in cuts)
            if station > upper + epsilon:
                return 1
            if station < lower - epsilon:
                return -1
        raise ValueError("Pick the part of each wall that should remain beyond the junction.")
    if positive:
        return 1
    if negative:
        return -1
    raise ValueError("The selected wall faces are too short for this junction.")


def _at(wall, index, station, center, epsilon):
    # Retain exact original coordinates when a face end has not moved.
    a, b = lw._line_points(wall["lines"][index])
    for point in (a, b):
        if abs(_dot(_sub(point, center), wall["u"]) - station) <= epsilon:
            return point
    offset = (-.5 if index == 0 else .5) * wall["thickness"]
    return _add(center, _add(_mul(wall["u"], station), _mul(wall["n"], offset)))


def _difference(old, new, epsilon):
    """Intervals whose occupancy changes, excluding numerical point slivers."""
    values = sorted({*old, *(v for interval in new for v in interval)})
    result = []
    for low, high in zip(values, values[1:]):
        if high - low <= epsilon:
            continue
        middle = (low + high) / 2
        before = old[0] < middle < old[1]
        after = any(a < middle < b for a, b in new)
        if before != after:
            if result and abs(result[-1][1] - low) <= epsilon:
                result[-1] = result[-1][0], high
            else:
                result.append((low, high))
    return result


def _segments_touch(a, b, c, d, epsilon):
    """Inclusive finite segment intersection, including collinear overlap."""
    u, v = _sub(b, a), _sub(d, c)
    lu, lv = math.hypot(*u), math.hypot(*v)
    if lu <= epsilon or lv <= epsilon:
        return False
    un, vn = _mul(u, 1 / lu), _mul(v, 1 / lv)
    offset = _sub(c, a)
    cross = _cross(un, vn)
    if abs(cross) <= 1e-10:
        if abs(_cross(offset, un)) > epsilon:
            return False
        low, high = sorted((_dot(offset, un), _dot(_sub(d, a), un)))
        return min(lu, high) >= max(0., low) - epsilon
    s = _cross(offset, vn) / cross
    t = _cross(offset, un) / cross
    return -epsilon <= s <= lu + epsilon and -epsilon <= t <= lv + epsilon


def _touches_rectangle(a, b, center, u, n, width, thickness, epsilon):
    a = _sub(a, center)
    b = _sub(b, center)
    p, q = (_dot(a, u), _dot(a, n)), (_dot(b, u), _dot(b, n))
    low, high = 0., 1.
    for start, end, half in zip(p, q, (width / 2, thickness / 2)):
        delta = end - start
        if abs(delta) <= epsilon:
            if abs(start) > half + epsilon:
                return False
            continue
        enter, leave = sorted(((-half - epsilon - start) / delta,
                               (half + epsilon - start) / delta))
        low, high = max(low, enter), min(high, leave)
        if high < low:
            return False
    return True


def _architectural_annotation(entity):
    """Ignore architectural annotations and dedicated construction guides.

    Help lines are regular DXF LINE entities so the obstruction checks must
    exclude their dedicated layer explicitly. Never ignore arbitrary LINE
    entities, walls or opening geometry merely because they cross the join.
    """
    from .helplines import is_help_layer
    if is_help_layer(entity.dxf.get("layer", "0")):
        return True
    from .pillarassoc import detail_data
    from .quantities import quantity_data

    pillar = detail_data(entity)
    quantity = quantity_data(entity)
    return (bool(pillar and isinstance(pillar.get("pillar_id"), str) and pillar["pillar_id"])
            or bool(quantity and isinstance(quantity.get("group_id"), str) and quantity["group_id"]))


def _pillar_touches(entity, pieces, epsilon):
    """A changed LINE/ARC may neither cross nor lie inside a native pillar.

    This reads the actual outline, not its derived fill or extending axes.
    Circular intersections are analytical; curved polylines keep their bulges.
    """
    from .pillars import is_pillar
    if not is_pillar(entity):
        return False
    from .pillarassoc import detail_geometry
    from .curvedjoins import _touches
    from .roomgeometry import room_boundary_geometry

    try:
        data = detail_geometry(entity)
        if "circle" in data:
            center, radius = data["circle"]
            boundary = [{"kind": "arc", "center": center, "radius": radius,
                         "angle": 0., "sweep": math.tau,
                         "start": (center[0]+radius, center[1]),
                         "end": (center[0]+radius, center[1])}]
            contains = lambda p: math.dist(p, center) <= radius+epsilon
        else:
            geometry = room_boundary_geometry(data["points"], data["bulges"])
            contains = lambda p: geometry.contains(p, strict=False)
            boundary = []
            for index, edge in enumerate(geometry._edges):
                a = geometry.points[index]
                b = geometry.points[(index+1) % len(geometry.points)]
                if not edge.bulge:
                    boundary.append({"kind": "line", "start": a, "end": b})
                else:
                    center = (geometry._origin[0]+edge.center[0]*geometry._scale,
                              geometry._origin[1]+edge.center[1]*geometry._scale)
                    if edge.bulge < 0:
                        a, b = b, a
                    boundary.append({"kind": "arc", "center": center,
                                     "radius": edge.radius*geometry._scale,
                                     "angle": math.atan2(a[1]-center[1], a[0]-center[0]),
                                     "sweep": abs(edge.theta), "start": a, "end": b})
    except (ValueError, TypeError, ArithmeticError, AttributeError, IndexError):
        # An invalid edited outline is not safe to cut through. Its finite
        # bounding rectangle is a conservative local obstruction, so a bad
        # pillar elsewhere does not prevent an unrelated junction.
        from ezdxf import bbox
        try:
            box = bbox.extents([entity], fast=True)
            if not box.has_data:
                return False
            x0, y0, _ = box.extmin
            x1, y1, _ = box.extmax
            if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
                return False
        except Exception:
            return False
        corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
        boundary = [{"kind": "line", "start": a, "end": b}
                    for a, b in zip(corners, corners[1:]+corners[:1])]
        contains = lambda p: x0-epsilon <= p[0] <= x1+epsilon and y0-epsilon <= p[1] <= y1+epsilon
    return any(contains(piece["start"]) or contains(piece["end"])
               or any(_touches(piece, edge, epsilon) for edge in boundary)
               for piece in pieces)


def _benign_corner_neighbor_ids(document, selected, changed, epsilon):
    """Return tagged wall-face LINE ids that form an existing clean corner.

    A wall that is already joined in an L has a second perpendicular wall whose
    two faces end exactly on the selected receiver faces.  When another wall is
    extended/cleaned into that same corner, those two existing faces are not an
    obstruction; they are part of the junction that is intentionally being
    reused.  Only complete tagged parallel-face pairs attached endpoint-to-endpoint
    are accepted here, so arbitrary crossing geometry remains protected.
    """
    selected = tuple(selected)
    selected_ids = {id(entity) for entity in selected}
    selected_endpoints = []
    selected_dirs = []
    selected_wall_ids = set()
    for entity in selected:
        if entity.dxftype() != "LINE":
            continue
        try:
            a, b = lw._line_points(entity)
        except ValueError:
            continue
        selected_endpoints.extend((a, b))
        vector = _sub(b, a)
        length = math.hypot(*vector)
        if length > epsilon:
            selected_dirs.append(_mul(vector, 1 / length))
        data = lw._data(entity) or {}
        if data.get("wall_id"):
            selected_wall_ids.add(data["wall_id"])
    if not selected_endpoints or not selected_dirs:
        return set()

    groups = {}
    for entity in document.doc.modelspace().query("LINE"):
        if id(entity) in selected_ids or _architectural_annotation(entity):
            continue
        data = lw._data(entity) or {}
        if data.get("type") != "parallel_face" or not data.get("wall_id"):
            continue
        if data["wall_id"] in selected_wall_ids:
            continue
        groups.setdefault(data["wall_id"], []).append(entity)

    allowed = set()
    for faces in groups.values():
        for i, first in enumerate(faces):
            for second in faces[i + 1:]:
                d1, d2 = lw._data(first) or {}, lw._data(second) or {}
                if d1.get("face") == d2.get("face"):
                    continue
                try:
                    info = lw.pair_info(document, first, second)
                    endpoints = [lw._line_points(first), lw._line_points(second)]
                except ValueError:
                    continue
                u = info["u"]
                if not any(abs(_dot(u, direction)) <= 1e-8 for direction in selected_dirs):
                    continue
                # Each face of the existing neighbour must terminate exactly on
                # some selected face endpoint.  This is the signature of the
                # already-clean L shown to the user.
                attachments = []
                for pair in endpoints:
                    matches = [p for p in pair
                               if any(math.dist(p, q) <= epsilon for q in selected_endpoints)]
                    if not matches:
                        break
                    attachments.append(matches)
                if len(attachments) != 2:
                    continue

                # If this neighbour meets any changed segment, the contact must
                # also be endpoint-to-endpoint; an interior crossing is still a
                # genuine obstruction.
                safe = True
                for pair in endpoints:
                    a, b = pair
                    for c, d in changed:
                        if not _segments_touch(a, b, c, d, epsilon):
                            continue
                        if not any(math.dist(p, q) <= epsilon
                                   for p in pair for q in (c, d)):
                            safe = False
                            break
                    if not safe:
                        break
                if safe:
                    allowed.update((id(first), id(second)))
    return allowed


def _check_neighborhood(document, selected, changed, epsilon):
    selected_ids = {id(entity) for entity in selected}
    selected_ids.update(_benign_corner_neighbor_ids(document, selected, changed, epsilon))
    curves = [{"kind": "line", "start": a, "end": b} for a, b in changed]
    for entity in document.doc.modelspace():
        if id(entity) in selected_ids or _architectural_annotation(entity):
            continue
        if _pillar_touches(entity, curves, epsilon):
            raise ValueError(_OBSTRUCTION)
        if entity.dxftype() == "LINE":
            try:
                a, b = lw._line_points(entity)
            except ValueError:
                continue
            if any(_segments_touch(a, b, c, d, epsilon) for c, d in changed):
                raise ValueError(_OBSTRUCTION)
        elif lw.is_line_opening(entity):
            # Protection uses the physical gap rectangle even if a user has
            # edited the symbol block or locked its layer.  Both conditions
            # must not make an existing opening disappear from this check.
            data = lw._data(entity)
            try:
                width = lw._length(data["width"], "Opening width")
                thickness = lw._length(data["thickness"], "Wall thickness")
                matrix, scale = actions._frame(entity)
                origin = matrix.transform((0, 0, 0))
                center = lw._point(origin)
                x = matrix.transform((1, 0, 0)) - origin
                y = matrix.transform((0, 1, 0)) - origin
                u, n = (x.x / scale, x.y / scale), (y.x / scale, y.y / scale)
                occupied = any(_touches_rectangle(a, b, center, u, n, width * scale,
                                                  thickness * scale, epsilon)
                               for a, b in changed)
            except (ValueError, KeyError, TypeError, ArithmeticError):
                # A damaged local symbol cannot safely be treated as empty.
                center = lw._point(entity.dxf.insert)
                occupied = any(min(a[0], b[0]) - epsilon <= center[0] <= max(a[0], b[0]) + epsilon
                               and min(a[1], b[1]) - epsilon <= center[1] <= max(a[1], b[1]) + epsilon
                               for a, b in changed)
            if occupied:
                raise ValueError(_OBSTRUCTION)


def _check_auto_continuations(document, selected, regions, epsilon):
    """Do not infer an L from two selected arms of a previously cut cross.

    A small native TRIM gap can remove the direct endpoint obstruction while
    leaving clear evidence of another arm a short distance beyond the join.
    Explicit L remains an intentional choice; automatic classification must
    not silently reconnect that partial crossing.
    """
    if not regions:
        return
    selected_ids = {id(entity) for entity in selected}
    for entity in document.doc.modelspace().query("LINE"):
        if id(entity) in selected_ids or _architectural_annotation(entity):
            continue
        try:
            a, b = lw._line_points(entity)
        except ValueError:
            continue
        for origin, u, low, high in regions:
            p, q = _sub(a, origin), _sub(b, origin)
            if abs(_cross(p, u)) > epsilon or abs(_cross(q, u)) > epsilon:
                continue
            first, last = sorted((_dot(p, u), _dot(q, u)))
            if min(last, high) - max(first, low) > epsilon:
                raise ValueError("Other wall fragments continue beyond this junction. Choose the junction type explicitly.")


class _JunctionCommand(lw._NativeCommand):
    def __init__(self, document, old, new, mode, changed, epsilon, auto_regions):
        super().__init__(document, "Clean parallel wall junction", old, new, (), faces=new)
        self.junction_mode = mode
        self.changed_segments = tuple(changed)
        self.epsilon = epsilon
        self.auto_regions = tuple(auto_regions)

    def _resolve(self, document):
        super()._resolve(document)
        _check_neighborhood(document, self.old, self.changed_segments, self.epsilon)
        _check_auto_continuations(document, self.old, self.auto_regions, self.epsilon)


def clean_line_junction(document, first_pair, second_pair, *, mode="auto",
                        first_point=None, second_point=None):
    """Build an atomic native-LINE L, T or X junction operation.

    ``auto`` examines the actual selected spans.  For explicit ``T``, the
    first pair is the through wall.  A point on each wall selects its retained
    arm where explicit L/T would otherwise have two possible results.

    New extensions are limited to ten times the larger wall thickness; acute
    mitres with a greater corner reach are rejected.  Already-clean or unsafe
    junctions raise ValueError without changing the drawing or its resources.
    """
    actions._check_modelspace(document)
    mode = str(mode).upper()
    if mode not in ("AUTO", "L", "T", "X"):
        raise ValueError("Junction type must be Auto, L, T or X.")
    automatic = mode == "AUTO"
    walls = [_wall(document, first_pair), _wall(document, second_pair)]
    selected = tuple(face for wall in walls for face in wall["lines"])
    if len({id(entity) for entity in selected}) != 4:
        raise ValueError("Select two different walls with four different faces.")
    a, b = walls
    cross = _cross(a["u"], b["u"])
    if abs(cross) < 1e-8:
        raise ValueError("The walls must intersect; parallel walls cannot form this junction.")
    center = _add(a["center"], _mul(a["u"], _cross(_sub(b["center"], a["center"]), b["u"]) / cross))
    epsilon = max(a["epsilon"], b["epsilon"], lw._epsilon((center,)))
    reach = 10 * max(a["thickness"], b["thickness"])
    for wall in walls:
        wall["intervals"] = [tuple(sorted(_dot(_sub(point, center), wall["u"])
                                          for point in lw._line_points(line)))
                             for line in wall["lines"]]
        wall["cuts"] = [[], []]
    for i in (0, 1):
        p = _mul(a["n"], (i - .5) * a["thickness"])
        for j in (0, 1):
            q = _mul(b["n"], (j - .5) * b["thickness"])
            corner = _add(p, _mul(a["u"], _cross(_sub(q, p), b["u"]) / cross))
            if math.hypot(*corner) > reach + epsilon:
                raise ValueError("This wall angle is too acute for a safe junction.")
            a["cuts"][i].append(_dot(corner, a["u"]))
            b["cuts"][j].append(_dot(corner, b["u"]))
    through = [_through(wall, epsilon) for wall in walls]
    points = [first_point, second_point]
    if mode == "AUTO":
        # After cleaning a T, the continuous face can still span the join
        # while the picked fragment of its other face ends at the branch.
        # That is not evidence of an L: turning it into one would delete a
        # valid far arm, including when an adjacent fragment was later trimmed
        # slightly away and no longer touches the immediate changed interval.
        if any(sum(_face_through(wall, epsilon)) == 1 for wall in walls):
            raise ValueError("The selected faces describe a partial junction. Choose the junction type explicitly.")
        mode = "X" if all(through) else "T" if any(through) else "L"
        if mode == "T" and through[1]:
            walls.reverse()
            points.reverse()
            through.reverse()
    desired = [[[(low, high)] for low, high in wall["intervals"]] for wall in walls]
    auto_regions = []
    if mode == "X":
        if not all(through):
            raise ValueError("A cross junction needs both walls to continue on both sides.")
        for k, wall in enumerate(walls):
            for index, (low, high) in enumerate(wall["intervals"]):
                cut_low, cut_high = sorted(wall["cuts"][index])
                desired[k][index] = [(low, cut_low), (cut_high, high)]
    elif mode == "T":
        if not through[0]:
            raise ValueError("For a T junction, select the continuous wall first.")
        main, branch = walls
        sign = _arm(branch, points[1], center, epsilon)
        ray = _mul(branch["u"], sign)
        near = 1 if _dot(main["n"], ray) > 0 else 0
        low, high = main["intervals"][near]
        cut_low, cut_high = sorted(main["cuts"][near])
        desired[0][near] = [(low, cut_low), (cut_high, high)]
        for index, (low, high) in enumerate(branch["intervals"]):
            station = branch["cuts"][index][near]
            desired[1][index] = [(station, high)] if sign > 0 else [(low, station)]
    else:
        signs = [_arm(wall, point, center, epsilon) for wall, point in zip(walls, points)]
        if automatic:
            radius = 2 * max(wall["thickness"] for wall in walls)
            for wall, sign in zip(walls, signs):
                for index, cuts in enumerate(wall["cuts"]):
                    origin = _add(center, _mul(wall["n"], (index - .5) * wall["thickness"]))
                    low, high = (min(cuts) - radius, min(cuts)) if sign > 0 else (max(cuts), max(cuts) + radius)
                    auto_regions.append((origin, wall["u"], low, high))
        a, b = walls
        inner_a = 1 if _dot(a["n"], _mul(b["u"], signs[1])) > 0 else 0
        inner_b = 1 if _dot(b["n"], _mul(a["u"], signs[0])) > 0 else 0
        for i in (0, 1):
            j = inner_b if i == inner_a else 1 - inner_b
            for k, index, other in ((0, i, j), (1, j, i)):
                low, high = walls[k]["intervals"][index]
                station = walls[k]["cuts"][index][other]
                desired[k][index] = [(station, high)] if signs[k] > 0 else [(low, station)]
    new, changed = [], []
    for wall, intervals in zip(walls, desired):
        for index, pieces in enumerate(intervals):
            old_low, old_high = wall["intervals"][index]
            for low, high in pieces:
                if high - low <= epsilon:
                    raise ValueError("The selected wall faces are too short for this junction.")
                if old_low - low > reach + epsilon or high - old_high > reach + epsilon:
                    raise ValueError("The walls are too far apart. Bring their ends closer before cleaning.")
                start, end = _at(wall, index, low, center, epsilon), _at(wall, index, high, center, epsilon)
                source = wall["lines"][index]
                if _dot(_sub(lw._line_points(source)[1], lw._line_points(source)[0]), wall["u"]) < 0:
                    start, end = end, start
                new.append(lw._copy_line(source, start, end))
            changed.extend((_at(wall, index, low, center, epsilon),
                            _at(wall, index, high, center, epsilon))
                           for low, high in _difference((old_low, old_high), pieces, epsilon))
    if not changed:
        raise ValueError("This wall junction is already clean.")
    _check_neighborhood(document, selected, changed, epsilon)
    _check_auto_continuations(document, selected, auto_regions, epsilon)
    return _JunctionCommand(document, selected, new, mode, changed, epsilon, auto_regions)
