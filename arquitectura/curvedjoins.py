# SPDX-License-Identifier: GPL-3.0-or-later
"""Analytical local junctions between concentric ARC and parallel LINE walls.

The four current faces are the only replaced entities. Circular faces stay
native arcs; cursor sampling is used solely for the selection preview.
"""
from __future__ import annotations

import math

from . import actions, linejoins as lj, linework as lw

_TAU = 2 * math.pi
_SELECT = "Select a LINE or ARC representing a wall face."
_ARC_PAIR = "Select two concentric ARC faces with a shared angular span."
_TANGENT = "The straight wall must cross both curved wall faces away from tangency."
_AMBIGUOUS = "Two intersections are possible. Pick both walls nearer the junction to clean."
_OBSTRUCTION = "An opening or another entity occupies the curved junction. Select clear wall segments."
_TOO_FAR = "The walls are too far apart. Bring their ends closer before cleaning."


def _wrapped(angle):
    return (angle + math.pi) % _TAU - math.pi


def _arc(entity):
    if entity is None or not getattr(entity, "is_alive", False) or entity.dxftype() != "ARC":
        raise ValueError(_ARC_PAIR)
    normal = entity.dxf.extrusion
    if (not all(math.isfinite(v) for v in normal)
            or abs(normal.x) > 1e-10 or abs(normal.y) > 1e-10
            or abs(abs(normal.z) - 1) > 1e-10
            or abs(float(entity.dxf.get("thickness", 0))) > 1e-9):
        raise ValueError("Curved wall faces must lie in XY with zero extrusion thickness.")
    center = lw._point(entity.ocs().to_wcs(entity.dxf.center))
    radius = lw._length(entity.dxf.radius, "Curved wall radius")
    start, end = float(entity.dxf.start_angle), float(entity.dxf.end_angle)
    if not math.isfinite(start) or not math.isfinite(end):
        raise ValueError(_ARC_PAIR)
    sweep = math.radians((end - start) % 360)
    epsilon = lw._epsilon((center,), radius)
    if radius * sweep <= epsilon or sweep >= _TAU:
        raise ValueError(_ARC_PAIR)
    first = lw._point(entity.start_point if normal.z > 0 else entity.end_point)
    last = lw._point(entity.end_point if normal.z > 0 else entity.start_point)
    if not all(math.isfinite(c + s*radius) for c in center for s in (-1, 1)):
        raise ValueError("Curved wall geometry exceeds the supported numeric range.")
    angle = math.atan2(first[1] - center[1], first[0] - center[0])
    return {"kind": "arc", "center": center, "radius": radius, "angle": angle,
            "sweep": sweep, "start": first, "end": last, "epsilon": epsilon}


def _angular_overlap(a, b, epsilon=0.):
    """Positive common angle of two CCW intervals, accounting for wrapping."""
    start = a["angle"]
    other = start + _wrapped(b["angle"] - start)
    return max((min(start+a["sweep"], other+b["sweep"]+turn*_TAU)
                - max(start, other+turn*_TAU) for turn in (-1, 0, 1)), default=0.) > epsilon


def _angle_on(arc, angle, epsilon):
    relative = (angle - arc["angle"]) % _TAU
    slack = epsilon / arc["radius"]
    return relative <= arc["sweep"] + slack or _TAU-relative <= slack


def arc_pair_info(document, first, second):
    actions._check_modelspace(document)
    if first is second:
        raise ValueError("Select two different wall faces.")
    for face in (first, second):
        lw._check_target(document, face)
    a, b = _arc(first), _arc(second)
    epsilon = max(a["epsilon"], b["epsilon"])
    if (math.dist(a["center"], b["center"]) > epsilon
            or abs(a["radius"] - b["radius"]) <= epsilon
            or not _angular_overlap(a, b, epsilon / min(a["radius"], b["radius"]))):
        raise ValueError(_ARC_PAIR)
    return {"kind": "arc", "faces": (first, second), "arcs": (a, b),
            "circle": a["center"], "radius": (a["radius"]+b["radius"])/2,
            "thickness": abs(a["radius"]-b["radius"]), "epsilon": epsilon}


def wall_pair_info(document, first, second):
    if any(face is None or not getattr(face, "is_alive", False)
           or not hasattr(face, "dxftype") for face in (first, second)):
        raise ValueError(_SELECT)
    if first.dxftype() == second.dxftype() == "ARC":
        return arc_pair_info(document, first, second)
    if first.dxftype() == second.dxftype() == "LINE":
        info = lj._wall(document, (first, second))
        return {**info, "kind": "line", "faces": (first, second)}
    raise ValueError("Each wall needs either two parallel LINE faces or two concentric ARC faces.")


def find_wall_face(document, first, point=None):
    lw._check_target(document, first)
    if first.dxftype() == "LINE":
        return lw.find_parallel_face(document, first, point)
    if first.dxftype() != "ARC":
        raise ValueError(_SELECT)
    actions._check_modelspace(document)
    lw._check_target(document, first)
    _arc(first)
    data = lw._data(first)
    if not data or data.get("type") != "curved_face" or not data.get("wall_id"):
        return None
    point = lw._point(point) if point is not None else None
    candidates = []
    for candidate in document.doc.modelspace().query("ARC"):
        if candidate is first:
            continue
        other = lw._data(candidate)
        if (not other or other.get("type") != "curved_face"
                or other.get("wall_id") != data["wall_id"]
                or other.get("face") == data.get("face")):
            continue
        try:
            info = arc_pair_info(document, first, candidate)
        except ValueError:
            continue
        if point is not None:
            center = info["circle"]
            angle = math.atan2(point[1]-center[1], point[0]-center[0])
            if not all(_angle_on(arc, angle, info["epsilon"]) for arc in info["arcs"]):
                continue
        candidates.append(candidate)
    return candidates[0] if len(candidates) == 1 else None


def _circle_line(center, radius, origin, u, epsilon):
    """Two support intersections, ordered along the line, or no safe crossing."""
    relative = lj._sub(origin, center)
    offset = lj._cross(u, relative)
    ratio = abs(offset) / radius
    if not math.isfinite(ratio) or ratio >= 1:
        raise ValueError(_TANGENT)
    half = radius * math.sqrt((1-ratio)*(1+ratio))
    if half <= epsilon:
        raise ValueError(_TANGENT)
    foot = lj._sub(relative, lj._mul(u, lj._dot(relative, u)))
    return [lj._add(center, lj._add(foot, lj._mul(u, sign*half))) for sign in (-1, 1)]


def _arc_interval(arc, angle, radius):
    start = _wrapped(arc["angle"] - angle)
    intervals = [(start+turn*_TAU, start+arc["sweep"]+turn*_TAU) for turn in (-1, 0, 1)]
    low, high = min(intervals, key=lambda pair: (max(pair[0], -pair[1], 0), abs(sum(pair))))
    return low*radius, high*radius


def _candidate(walls, junction, root, epsilon, reach):
    prepared = []
    for source in walls:
        wall = dict(source)
        if wall["kind"] == "line":
            wall["intervals"] = [tuple(sorted(lj._dot(lj._sub(p, junction), wall["u"])
                                                    for p in lw._line_points(face)))
                                 for face in wall["faces"]]
        else:
            c = wall["circle"]
            angle = math.atan2(junction[1]-c[1], junction[0]-c[0])
            radial = math.cos(angle), math.sin(angle)
            wall["angle"] = angle
            wall["u"] = -radial[1], radial[0]
            direction = 1 if wall["arcs"][1]["radius"] > wall["arcs"][0]["radius"] else -1
            wall["n"] = lj._mul(radial, direction)
            wall["intervals"] = [_arc_interval(arc, angle, wall["radius"]) for arc in wall["arcs"]]
        wall["junction"] = junction
        wall["cuts"] = [[None, None], [None, None]]
        prepared.append(wall)
    straight = next(wall for wall in prepared if wall["kind"] == "line")
    curved = next(wall for wall in prepared if wall["kind"] == "arc")
    for i, line in enumerate(straight["faces"]):
        origin = lw._line_points(line)[0]
        for j, arc in enumerate(curved["arcs"]):
            corner = _circle_line(arc["center"], arc["radius"], origin, straight["u"], epsilon)[root]
            angle = math.atan2(corner[1]-curved["circle"][1], corner[0]-curved["circle"][0])
            angular = _wrapped(angle-curved["angle"])
            if (math.dist(corner, junction) > reach+epsilon
                    or abs(angular) >= math.pi/2):
                raise ValueError("This wall angle is too acute for a safe curved junction.")
            straight["cuts"][i][j] = lj._dot(lj._sub(corner, junction), straight["u"])
            curved["cuts"][j][i] = angular*curved["radius"]
    for wall in prepared:
        for index, ((low, high), cuts) in enumerate(zip(wall["intervals"], wall["cuts"])):
            metric = wall["arcs"][index]["radius"] / wall["radius"] if wall["kind"] == "arc" else 1
            if max(min(cuts)-high, low-max(cuts), 0)*metric > reach+epsilon:
                raise ValueError(_TOO_FAR)
    return prepared


def _choose_candidates(candidates, points, epsilon):
    if len(candidates) == 1:
        return candidates[0]
    votes = []
    for point in points:
        if point is None:
            continue
        point = lw._point(point)
        distances = [math.dist(point, walls[0]["junction"]) for walls in candidates]
        ordered = sorted(range(len(distances)), key=distances.__getitem__)
        if distances[ordered[1]] - distances[ordered[0]] > epsilon*4:
            votes.append(ordered[0])
    if not votes or len(set(votes)) != 1:
        raise ValueError(_AMBIGUOUS)
    return candidates[votes[0]]


def _station(wall, point):
    point = lw._point(point)
    if wall["kind"] == "line":
        return lj._dot(lj._sub(point, wall["junction"]), wall["u"])
    c = wall["circle"]
    if math.dist(point, c) <= wall["epsilon"]:
        raise ValueError("Pick the part of each wall that should remain beyond the junction.")
    angle = _wrapped(math.atan2(point[1]-c[1], point[0]-c[0])-wall["angle"])
    middle = sum(sum(pair) for pair in wall["intervals"])/(4*wall["radius"])
    angle += round((middle-angle)/_TAU)*_TAU
    return angle*wall["radius"]


def _arm(wall, point, epsilon):
    positive = all(high > max(cuts)+epsilon for (_, high), cuts in zip(wall["intervals"], wall["cuts"]))
    negative = all(low < min(cuts)-epsilon for (low, _), cuts in zip(wall["intervals"], wall["cuts"]))
    if positive and negative:
        station = _station(wall, point) if point is not None else 0
        if point is not None and station > max(v for cuts in wall["cuts"] for v in cuts)+epsilon:
            return 1
        if point is not None and station < min(v for cuts in wall["cuts"] for v in cuts)-epsilon:
            return -1
        raise ValueError("Pick the part of each wall that should remain beyond the junction.")
    if positive:
        return 1
    if negative:
        return -1
    raise ValueError("The selected wall faces are too short for this junction.")


def _at(wall, index, station):
    if wall["kind"] == "line":
        return lj._add(wall["junction"], lj._add(lj._mul(wall["u"], station),
                       lj._mul(wall["n"], (index-.5)*wall["thickness"])))
    arc = wall["arcs"][index]
    angle = wall["angle"] + station/wall["radius"]
    return lj._add(arc["center"], (arc["radius"]*math.cos(angle), arc["radius"]*math.sin(angle)))


def _piece(wall, index, low, high):
    if wall["kind"] == "line":
        return {"kind": "line", "start": _at(wall, index, low), "end": _at(wall, index, high)}
    arc = wall["arcs"][index]
    return {"kind": "arc", "center": arc["center"], "radius": arc["radius"],
            "angle": wall["angle"]+low/wall["radius"], "sweep": (high-low)/wall["radius"],
            "start": _at(wall, index, low), "end": _at(wall, index, high)}


def _copy_piece(wall, index, low, high, epsilon):
    source = wall["faces"][index]
    if wall["kind"] == "line":
        a, b = _at(wall, index, low), _at(wall, index, high)
        original = lw._line_points(source)
        # Preserve unchanged native coordinates and endpoint direction.
        for p in original:
            if abs(lj._dot(lj._sub(p, wall["junction"]), wall["u"])-low) <= epsilon:
                a = p
            if abs(lj._dot(lj._sub(p, wall["junction"]), wall["u"])-high) <= epsilon:
                b = p
        if lj._dot(lj._sub(original[1], original[0]), wall["u"]) < 0:
            a, b = b, a
        return lw._copy_line(source, a, b)
    result = source.copy()
    first, last = (wall["angle"]+station/wall["radius"] for station in (low, high))
    ocs = source.ocs()

    def native_angle(angle):
        vector = ocs.from_wcs((math.cos(angle), math.sin(angle), 0))
        return math.degrees(math.atan2(vector.y, vector.x)) % 360

    start, end = native_angle(first), native_angle(last)
    original_low, original_high = wall["intervals"][index]
    backwards = source.dxf.extrusion.z < 0
    if abs(low-original_low) <= epsilon:
        start = source.dxf.end_angle if backwards else source.dxf.start_angle
    if abs(high-original_high) <= epsilon:
        end = source.dxf.start_angle if backwards else source.dxf.end_angle
    result.dxf.start_angle, result.dxf.end_angle = (end, start) if backwards else (start, end)
    return result


def _touches(first, second, epsilon):
    if first["kind"] == second["kind"] == "line":
        return lj._segments_touch(first["start"], first["end"], second["start"], second["end"], epsilon)
    if "line" in (first["kind"], second["kind"]):
        line, arc = (first, second) if first["kind"] == "line" else (second, first)
        vector = lj._sub(line["end"], line["start"])
        length = math.hypot(*vector)
        if length <= epsilon:
            return False
        u = lj._mul(vector, 1/length)
        # Inclusive tangency is an obstruction, even though it cannot define
        # a clean crossing between the selected walls.
        relative = lj._sub(line["start"], arc["center"])
        offset = lj._cross(u, relative)
        if abs(offset) > arc["radius"]+epsilon:
            return False
        ratio = min(1., abs(offset)/arc["radius"])
        half = arc["radius"]*math.sqrt((1-ratio)*(1+ratio))
        foot = lj._sub(relative, lj._mul(u, lj._dot(relative, u)))
        for sign in (-1, 1):
            local = lj._add(foot, lj._mul(u, sign*half))
            point = lj._add(arc["center"], local)
            station = lj._dot(lj._sub(point, line["start"]), u)
            if -epsilon <= station <= length+epsilon and _angle_on(arc, math.atan2(local[1], local[0]), epsilon):
                return True
        return False
    a, b = first, second
    delta = lj._sub(b["center"], a["center"])
    distance = math.hypot(*delta)
    if distance <= epsilon:
        if abs(a["radius"]-b["radius"]) > epsilon:
            return False
        return (_angular_overlap(a, b, -epsilon/min(a["radius"], b["radius"]))
                or _angle_on(a, b["angle"], epsilon))
    r, other = a["radius"], b["radius"]
    if distance > r+other+epsilon or distance < abs(r-other)-epsilon:
        return False
    scale = max(r, other, distance)
    rn, sn, dn = r/scale, other/scale, distance/scale
    x = ((rn-sn)*(rn+sn)+dn*dn)/(2*dn)*scale
    h2 = (r-x)*(r+x)
    if h2 < -epsilon*max(r, distance):
        return False
    h = math.sqrt(max(0., h2))
    u = lj._mul(delta, 1/distance)
    for sign in (-1, 1):
        point = lj._add(a["center"], lj._add(lj._mul(u, x), (-u[1]*h*sign, u[0]*h*sign)))
        if all(_angle_on(arc, math.atan2(point[1]-arc["center"][1], point[0]-arc["center"][0]), epsilon)
               for arc in (a, b)):
            return True
    return False


def _foreign_geometry(entity):
    if entity.dxftype() == "LINE":
        a, b = lw._line_points(entity)
        return {"kind": "line", "start": a, "end": b}
    if entity.dxftype() == "ARC":
        return _arc(entity)
    if entity.dxftype() == "CIRCLE":
        normal = entity.dxf.extrusion
        if abs(normal.x)+abs(normal.y) > 1e-10 or abs(abs(normal.z)-1) > 1e-10:
            return None
        center = lw._point(entity.ocs().to_wcs(entity.dxf.center))
        radius = lw._length(entity.dxf.radius, "Circle radius")
        return {"kind": "arc", "center": center, "radius": radius, "angle": 0.,
                "sweep": _TAU, "start": (center[0]+radius, center[1]), "end": (center[0]+radius, center[1])}
    return None


def _opening_touches(entity, changed, epsilon):
    try:
        data = lw._data(entity)
        width = lw._length(data["width"], "Opening width")
        depth = lw._length(data["thickness"], "Wall thickness")
        matrix, scale = actions._frame(entity)
        center = lw._point(matrix.transform((0, 0, 0)))
        corners = [lw._point(matrix.transform((x*width/2, y*depth/2, 0)))
                   for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        edges = [{"kind": "line", "start": a, "end": b}
                 for a, b in zip(corners, corners[1:]+corners[:1])]
        x = matrix.transform((1, 0, 0))-matrix.transform((0, 0, 0))
        y = matrix.transform((0, 1, 0))-matrix.transform((0, 0, 0))
        u, n = (x.x/scale, x.y/scale), (y.x/scale, y.y/scale)
        for piece in changed:
            if any(_touches(piece, edge, epsilon) for edge in edges):
                return True
            for point in (piece["start"], piece["end"]):
                relative = lj._sub(point, center)
                if (abs(lj._dot(relative, u)) <= width*scale/2+epsilon
                        and abs(lj._dot(relative, n)) <= depth*scale/2+epsilon):
                    return True
        return False
    except (ValueError, KeyError, TypeError, ArithmeticError):
        center = lw._point(entity.dxf.insert)
        for piece in changed:
            if piece["kind"] == "line":
                a, b = piece["start"], piece["end"]
                if (min(a[0], b[0])-epsilon <= center[0] <= max(a[0], b[0])+epsilon
                        and min(a[1], b[1])-epsilon <= center[1] <= max(a[1], b[1])+epsilon):
                    return True
            elif (abs(math.dist(center, piece["center"])-piece["radius"]) <= epsilon
                  and _angle_on(piece, math.atan2(center[1]-piece["center"][1], center[0]-piece["center"][0]), epsilon)):
                return True
        return False


def _same_support_overlap(first, second, epsilon):
    if first["kind"] != second["kind"]:
        return False
    if first["kind"] == "arc":
        return (math.dist(first["center"], second["center"]) <= epsilon
                and abs(first["radius"]-second["radius"]) <= epsilon
                and _angular_overlap(first, second, epsilon/first["radius"]))
    d = lj._sub(first["end"], first["start"])
    length = math.hypot(*d)
    u = lj._mul(d, 1/length)
    offsets = [lj._sub(p, first["start"]) for p in (second["start"], second["end"])]
    if any(abs(lj._cross(offset, u)) > epsilon for offset in offsets):
        return False
    low, high = sorted(lj._dot(offset, u) for offset in offsets)
    return min(length, high)-max(0, low) > epsilon


def _check_neighborhood(document, selected, changed, auto_regions, epsilon):
    selected_ids = {id(entity) for entity in selected}
    line_changes = [(piece["start"], piece["end"]) for piece in changed
                    if piece.get("kind") == "line"]
    if line_changes:
        selected_ids.update(lj._benign_corner_neighbor_ids(
            document, selected, line_changes, epsilon))
    for entity in document.doc.modelspace():
        if id(entity) in selected_ids or lj._architectural_annotation(entity):
            continue
        if lj._pillar_touches(entity, changed, epsilon):
            raise ValueError(_OBSTRUCTION)
        if lw.is_line_opening(entity) and _opening_touches(entity, changed, epsilon):
            raise ValueError(_OBSTRUCTION)
        try:
            other = _foreign_geometry(entity)
        except (ValueError, TypeError, ArithmeticError):
            continue
        if other is None:
            continue
        if any(_touches(piece, other, epsilon) for piece in changed):
            raise ValueError(_OBSTRUCTION)
        if any(_same_support_overlap(piece, other, epsilon) for piece in auto_regions):
            raise ValueError("Other wall fragments continue beyond this junction. Choose the junction type explicitly.")


class _MixedJunctionCommand(lw._NativeCommand):
    def __init__(self, document, old, new, mode, changed, auto_regions, epsilon):
        super().__init__(document, "Clean curved and straight wall junction", old, new, (), faces=new)
        self.junction_mode = mode
        self.changed_curves = tuple(changed)
        self.auto_regions = tuple(auto_regions)
        self.epsilon = epsilon
        self.touches_blocks = False

    def _resolve(self, document):
        super()._resolve(document)
        _check_neighborhood(document, self.old, self.changed_curves, self.auto_regions, self.epsilon)


def clean_wall_junction(document, first_pair, second_pair, *, mode="auto", first_point=None, second_point=None):
    """Clean LINE/LINE or ARC/LINE walls; preserve exact native face geometry."""
    actions._check_modelspace(document)
    try:
        first_pair, second_pair = tuple(first_pair), tuple(second_pair)
        if len(first_pair) != 2 or len(second_pair) != 2:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise ValueError("Select two wall faces for each wall.") from exc
    walls = [wall_pair_info(document, *pair) for pair in (first_pair, second_pair)]
    if all(wall["kind"] == "line" for wall in walls):
        return lj.clean_line_junction(document, first_pair, second_pair, mode=mode,
                                      first_point=first_point, second_point=second_point)
    if all(wall["kind"] == "arc" for wall in walls):
        raise ValueError("Select one straight wall and one curved wall for this junction.")
    mode = str(mode).upper()
    if mode not in ("AUTO", "L", "T", "X"):
        raise ValueError("Junction type must be Auto, L, T or X.")
    selected = tuple(face for wall in walls for face in wall["faces"])
    if len({id(face) for face in selected}) != 4:
        raise ValueError("Select two different walls with four different faces.")
    straight = next(wall for wall in walls if wall["kind"] == "line")
    curved = next(wall for wall in walls if wall["kind"] == "arc")
    epsilon = max(wall["epsilon"] for wall in walls)
    reach = 10*max(wall["thickness"] for wall in walls)
    roots = _circle_line(curved["circle"], curved["radius"], straight["center"], straight["u"], epsilon)
    candidates, errors = [], []
    for index, junction in enumerate(roots):
        try:
            candidates.append(_candidate(walls, junction, index, epsilon, reach))
        except ValueError as exc:
            errors.append(exc)
    if not candidates:
        raise errors[0]
    points = [first_point, second_point]
    walls = _choose_candidates(candidates, points, epsilon)
    through = [lj._through(wall, epsilon) for wall in walls]
    automatic = mode == "AUTO"
    if automatic:
        if any(sum(lj._face_through(wall, epsilon)) == 1 for wall in walls):
            raise ValueError("The selected faces describe a partial junction. Choose the junction type explicitly.")
        mode = "X" if all(through) else "T" if any(through) else "L"
        if mode == "T" and through[1]:
            walls.reverse()
            through.reverse()
            points.reverse()
    desired = [[[(low, high)] for low, high in wall["intervals"]] for wall in walls]
    auto_regions = []
    if mode == "X":
        if not all(through):
            raise ValueError("A cross junction needs both walls to continue on both sides.")
        for k, wall in enumerate(walls):
            for i, (low, high) in enumerate(wall["intervals"]):
                cut_low, cut_high = sorted(wall["cuts"][i])
                desired[k][i] = [(low, cut_low), (cut_high, high)]
    elif mode == "T":
        if not through[0]:
            raise ValueError("For a T junction, select the continuous wall first.")
        main, branch = walls
        sign = _arm(branch, points[1], epsilon)
        near = 1 if lj._dot(main["n"], lj._mul(branch["u"], sign)) > 0 else 0
        low, high = main["intervals"][near]
        cut_low, cut_high = sorted(main["cuts"][near])
        desired[0][near] = [(low, cut_low), (cut_high, high)]
        for i, (low, high) in enumerate(branch["intervals"]):
            station = branch["cuts"][i][near]
            desired[1][i] = [(station, high)] if sign > 0 else [(low, station)]
    else:
        signs = [_arm(wall, point, epsilon) for wall, point in zip(walls, points)]
        a, b = walls
        inner_a = 1 if lj._dot(a["n"], lj._mul(b["u"], signs[1])) > 0 else 0
        inner_b = 1 if lj._dot(b["n"], lj._mul(a["u"], signs[0])) > 0 else 0
        for i in (0, 1):
            j = inner_b if i == inner_a else 1-inner_b
            for k, index, other in ((0, i, j), (1, j, i)):
                low, high = walls[k]["intervals"][index]
                cut = walls[k]["cuts"][index][other]
                desired[k][index] = [(cut, high)] if signs[k] > 0 else [(low, cut)]
        if automatic:
            radius = 2*max(wall["thickness"] for wall in walls)
            for wall, sign in zip(walls, signs):
                for index, cuts in enumerate(wall["cuts"]):
                    low, high = (min(cuts)-radius, min(cuts)) if sign > 0 else (max(cuts), max(cuts)+radius)
                    auto_regions.append(_piece(wall, index, low, high))
    new, changed = [], []
    for wall, intervals in zip(walls, desired):
        for index, pieces in enumerate(intervals):
            old_low, old_high = wall["intervals"][index]
            metric = wall["arcs"][index]["radius"]/wall["radius"] if wall["kind"] == "arc" else 1
            for low, high in pieces:
                if (high-low)*metric <= epsilon:
                    raise ValueError("The selected wall faces are too short for this junction.")
                if wall["kind"] == "arc" and (high-low)/wall["radius"] >= _TAU-epsilon/wall["radius"]:
                    raise ValueError("A cleaned curved face cannot wrap around a full circle.")
                if max(old_low-low, high-old_high)*metric > reach+epsilon:
                    raise ValueError(_TOO_FAR)
                new.append(_copy_piece(wall, index, low, high, epsilon))
            changed.extend(_piece(wall, index, low, high)
                           for low, high in lj._difference((old_low, old_high), pieces, epsilon))
    if not changed:
        raise ValueError("This wall junction is already clean.")
    _check_neighborhood(document, selected, changed, auto_regions, epsilon)
    return _MixedJunctionCommand(document, selected, new, mode, changed, auto_regions, epsilon)


def preview_face(face):
    """Selection highlight only; committed curved faces are never flattened."""
    if face.dxftype() == "LINE":
        return [lw._line_points(face)]
    arc = _arc(face)
    count = min(256, max(4, math.ceil(math.degrees(arc["sweep"])/3)))
    points = [lj._add(arc["center"], (arc["radius"]*math.cos(arc["angle"]+i*arc["sweep"]/count),
                                     arc["radius"]*math.sin(arc["angle"]+i*arc["sweep"]/count)))
              for i in range(count+1)]
    return list(zip(points, points[1:]))
