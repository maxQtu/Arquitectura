# SPDX-License-Identifier: GPL-3.0-or-later
"""Equal-pitch sloped roofs over simple straight-sided polygons, in plan.

Convex roofs use the lower envelope of their supporting planes. Concave
roofs use an embedded straight-skeleton wavefront solver, including split
events at reflex corners: a global minimum of distances is wrong there.
Every solution is checked as a planar partition with consistent plane
heights before it is used by a preview or drawing command.

All public coordinates and lengths use drawing units. Heights are relative
to the common eave level and are information only: the drawing remains 2D.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

from .geometry import point2, _segments_intersect


_RANGE = "Roof geometry exceeds the supported numeric range."
_CONTOUR = "A sloped roof needs a simple polygon with at least three effective straight sides."
_SELECT = "Select a closed straight-sided polyline in Model space for the roof."
_OFFSET = "The roof overhang closes an inlet or makes the eaves cross. Reduce the overhang."
_RESOLVE = "The roof could not be resolved reliably for this contour. Simplify the contour or reduce the overhang."
MAX_ROOF_VERTICES = 128
_LIMIT = "A sloped roof supports at most 128 effective sides."


def _number(value, message, *, positive=False):
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(message) from exc
    if isinstance(value, bool) or not math.isfinite(number) or number < 0 or (positive and number == 0):
        raise ValueError(message)
    return number


def _point(value):
    try:
        if isinstance(value[0], bool) or isinstance(value[1], bool):
            raise ValueError("Roof points need finite XY coordinates with Z = 0.")
        result = point2(value)
        if len(value) > 2:
            z = float(value[2])
            if isinstance(value[2], bool) or not math.isfinite(z) or abs(z) > 1e-9:
                raise ValueError("Roof points need finite XY coordinates with Z = 0.")
        return result
    except (TypeError, IndexError, KeyError, OverflowError) as exc:
        raise ValueError("Roof points need finite XY coordinates with Z = 0.") from exc


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def _dot(a, b):
    return math.fsum((a[0] * b[0], a[1] * b[1]))


def _cross(a, b):
    return math.fsum((a[0] * b[1], -a[1] * b[0]))


def _at(p, direction, distance):
    return (math.fsum((p[0], direction[0] * distance)),
            math.fsum((p[1], direction[1] * distance)))


def _edges(points):
    return tuple(zip(points, points[1:] + points[:1]))


def _area2(points):
    origin = points[0]
    local = tuple(_sub(p, origin) for p in points)
    return math.fsum(_cross(a, b) for a, b in _edges(local))


def _centroid(points):
    origin = points[0]
    local = tuple(_sub(p, origin) for p in points)
    crosses = tuple(_cross(a, b) for a, b in _edges(local))
    area2 = math.fsum(crosses)
    if area2 <= 0:
        raise ValueError(_RANGE)
    return tuple(origin[k] + math.fsum((a[k] + b[k]) * (cross / area2 / 3.)
                 for (a, b), cross in zip(_edges(local), crosses)) for k in (0, 1))


def _clean(points, epsilon):
    result = []
    for point in points:
        if not result or math.dist(point, result[-1]) > epsilon:
            result.append(point)
    if len(result) > 1 and math.dist(result[0], result[-1]) <= epsilon:
        result.pop()
    changed = True
    while changed and len(result) > 3:
        changed = False
        for i, point in enumerate(result):
            before, after = result[i - 1], result[(i + 1) % len(result)]
            u, v = _sub(point, before), _sub(after, point)
            if abs(_cross(u, v)) <= epsilon * max(math.hypot(*u), math.hypot(*v)) and _dot(u, v) >= 0:
                result.pop(i)
                changed = True
                break
    return tuple(result)


def _clip(points, normal, constant, epsilon):
    out = []
    for a, b in _edges(points):
        fa, fb = _dot(normal, a) - constant, _dot(normal, b) - constant
        inside_a, inside_b = fa <= epsilon, fb <= epsilon
        if inside_a:
            out.append(a)
        if inside_a != inside_b:
            denominator = fa - fb
            if denominator == 0:
                raise ValueError(_RANGE)
            t = max(0., min(1., fa / denominator))
            out.append(_at(a, _sub(b, a), t))
    return _clean(out, epsilon * 2)


def _rise(run, percent):
    if run <= 0:
        return 0.
    mantissa, exponent = math.frexp(run)
    percent_m, percent_e = math.frexp(percent)
    try:
        height = math.ldexp(mantissa * percent_m / 100., exponent + percent_e)
    except OverflowError as exc:
        raise ValueError(_RANGE) from exc
    if not math.isfinite(height) or height <= 0:
        raise ValueError(_RANGE)
    return height


def _ray_limit(points, origin, direction, epsilon):
    """First actual boundary intersection, also for a concave roof face."""
    limit = math.inf
    for a, b in _edges(points):
        edge = _sub(b, a)
        denominator = _cross(direction, edge)
        if abs(denominator) <= epsilon * max(1., math.hypot(*edge)):
            continue
        delta = _sub(a, origin)
        distance = _cross(delta, edge) / denominator
        along = _cross(delta, direction) / denominator
        if distance > epsilon and -epsilon <= along <= 1. + epsilon:
            limit = min(limit, distance)
    if not math.isfinite(limit) or limit <= epsilon:
        raise ValueError(_RANGE)
    return limit


def _point_segment_distance(p, a, b):
    edge = _sub(b, a)
    squared = _dot(edge, edge)
    if squared <= 0:
        return math.dist(p, a)
    t = max(0., min(1., _dot(_sub(p, a), edge) / squared))
    return math.dist(p, _at(a, edge, t))


def _contains(points, p, epsilon, *, strict=False):
    if any(_point_segment_distance(p, a, b) <= epsilon for a, b in _edges(points)):
        return not strict
    inside = False
    for a, b in _edges(points):
        if (a[1] > p[1]) != (b[1] > p[1]):
            x = a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x > p[0]:
                inside = not inside
    return inside


def _interior_point(points, epsilon):
    center = _centroid(points)
    if _contains(points, center, epsilon * 8, strict=True):
        return center
    # A concave face's centroid can be outside it. Horizontal sections
    # between vertex levels always contain an interior interval when its
    # area is nonzero; choose one with room on all sides.
    levels = sorted(set(p[1] for p in points))
    best, clearance = None, 0.
    for low, high in zip(levels, levels[1:]):
        if high - low <= epsilon * 8:
            continue
        y = (low + high) / 2
        xs = sorted(a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
                    for a, b in _edges(points) if (a[1] > y) != (b[1] > y))
        for left, right in zip(xs[::2], xs[1::2]):
            p = ((left + right) / 2, y)
            distance = min(_point_segment_distance(p, a, b) for a, b in _edges(points))
            if distance > clearance and _contains(points, p, epsilon * 8, strict=True):
                best, clearance = p, distance
    if best is None:
        raise ValueError(_RESOLVE)
    return best


def _simple(points, epsilon, message):
    if len(points) < 3 or _area2(points) <= epsilon * epsilon * 16:
        raise ValueError(message)
    edges = _edges(points)
    for i, (a, b) in enumerate(edges):
        if math.dist(a, b) <= epsilon * 8:
            raise ValueError(message)
        before = points[i - 1]
        u, v = _sub(a, before), _sub(b, a)
        if abs(_cross(u, v)) <= epsilon * max(math.hypot(*u), math.hypot(*v)) and _dot(u, v) < 0:
            raise ValueError(message)
        for j in range(i + 1, len(edges)):
            if j == i + 1 or (i == 0 and j == len(edges) - 1):
                continue
            if _segments_intersect(a, b, *edges[j], epsilon):
                raise ValueError(message)


def _dedup_indices(indices):
    result = []
    for index in indices:
        if not result or index != result[-1]:
            result.append(index)
    if len(result) > 1 and result[0] == result[-1]:
        result.pop()
    return tuple(result)


@dataclass(frozen=True)
class RoofFace:
    index: int
    points: tuple
    edge: tuple
    normal: tuple
    centroid: tuple
    arrow_segments: tuple
    label_point: tuple
    slope_percent: float | None = None
    height_offset: float = 0.

    @property
    def reference_edge(self):
        return self.edge

    @property
    def outward(self):
        return -self.normal[0], -self.normal[1]


@dataclass(frozen=True)
class RoofNode:
    point: tuple
    height: float


@dataclass(frozen=True)
class RoofGeometry:
    points: tuple
    eaves: tuple
    faces: tuple
    hips: tuple
    ridges: tuple
    valleys: tuple
    nodes: tuple
    ridge_levels: tuple
    max_height: float
    overhang: float
    slope_percent: float
    epsilon: float
    _origin: tuple = field(repr=False)
    _scale: float = field(repr=False)
    _normals: tuple = field(repr=False)
    _constants: tuple = field(repr=False)
    _local_faces: tuple = field(repr=False)
    holes: tuple = ()
    eave_slopes: tuple = ()
    mixed: object = None
    mixed_factor: float = 1.
    mixed_depth: float = 0.
    straight_gable: bool = False

    @property
    def inner_segments(self):
        return self.hips + self.ridges + self.valleys

    @property
    def segments(self):
        return _edges(self.eaves) + tuple(ab for ring in self.holes for ab in _edges(ring)) + self.inner_segments

    @property
    def arrow_segments(self):
        return tuple(segment for face in self.faces for segment in face.arrow_segments)

    @property
    def label_points(self):
        return tuple(face.label_point for face in self.faces)

    def face_slope(self, face):
        return self.slope_percent if face.slope_percent is None else face.slope_percent

    def face_height(self, face, point):
        return face.height_offset + _dot(_sub(point, face.edge[0]), face.normal)*self.face_slope(face)/100.

    def height_at(self, point):
        point = _point(point)
        if any(_contains(ring,point,self.epsilon*8,strict=True) for ring in self.holes):
            raise ValueError("El punto esta en un hueco de cubierta.")
        local = tuple((point[k] - self._origin[k]) / self._scale for k in (0, 1))
        if self.mixed is not None or self.straight_gable:
            heights=[self.face_height(f,point) for f in self.faces if _contains(f.points,point,self.epsilon*16)]
            if not heights: raise ValueError("Punto fuera de los faldones de cubierta.")
            if max(heights)-min(heights)>self.epsilon*192: raise ValueError(_RESOLVE)
            return math.fsum(heights)/len(heights)
        if self.eave_slopes and any(f.slope_percent is not None for f in self.faces):
            heights = [max(0., _dot(n, local)-c)*self._scale*self.face_slope(face)/100.
                       for face,ring,n,c in zip(self.faces,self._local_faces,self._normals,self._constants)
                       if _contains(ring,local,self.epsilon/self._scale*8)]
            if not heights:
                raise ValueError("Choose a point inside the roof eaves to calculate its height.")
            if max(heights)-min(heights)>self.epsilon*192:
                raise ValueError(_RESOLVE)
            return math.fsum(heights)/len(heights)
        distances = [_dot(n, local) - c
                     for face, n, c in zip(self._local_faces, self._normals, self._constants)
                     if _contains(face, local, self.epsilon / self._scale * 8)]
        if not distances:
            raise ValueError("Choose a point inside the roof eaves to calculate its height.")
        if max(distances) - min(distances) > self.epsilon / self._scale * 64:
            raise ValueError(_RESOLVE)
        return _rise(max(0., math.fsum(distances) / len(distances)) * self._scale, self.slope_percent)


def _partition(eaves, normals, constants, convex, epsilon, holes=()):
    """Return a validated planar face graph, including concave split events."""
    rings=(eaves,)+tuple(holes)
    vertices=[p for ring in rings for p in ring]
    count=len(vertices)
    times = [0.] * count
    edge_indices=[]
    start=0
    for ring in rings:
        edge_indices.extend((start+i,start+(i+1)%len(ring)) for i in range(len(ring)))
        start+=len(ring)
    def in_domain(p,tol):
        return _contains(eaves,p,tol) and not any(_contains(r,p,tol,strict=True) for r in holes)

    def canonical(point, distance):
        for index, existing in enumerate(vertices):
            if math.dist(point, existing) <= epsilon * 8:
                if abs(times[index] - distance) > epsilon * 64:
                    raise ValueError(_RESOLVE)
                return index
        if not all(math.isfinite(v) for v in (*point, distance)) or distance < -epsilon * 8:
            raise ValueError(_RESOLVE)
        vertices.append(point)
        times.append(max(0., distance))
        return len(vertices) - 1

    face_ids = []
    if convex and not holes:
        for i in range(count):
            face = eaves
            for j in range(count):
                if i != j:
                    face = _clip(face, _sub(normals[i], normals[j]), constants[i] - constants[j], epsilon)
                    if len(face) < 3:
                        raise ValueError(_RESOLVE)
            face_ids.append(_dedup_indices(canonical(p, max(0., min(_dot(n, p) - c
                            for n, c in zip(normals, constants)))) for p in face))
    else:
        # Work at a fixed scale so the embedded solver's absolute epsilons
        # are independent of metres, millimetres and UTM coordinate origins.
        from ._straight_skeleton import compute_skeleton

        kernel_origin = eaves[0]
        span = max(max(p[k] for p in eaves) - min(p[k] for p in eaves) for k in (0, 1))
        factor = 1000. / span
        kernel_points = [tuple((p[k] - kernel_origin[k]) * factor for k in (0, 1)) for p in eaves]
        epsilon = max(epsilon, 2e-5 / factor)
        try:
            kernel_holes=[ [tuple((p[k]-kernel_origin[k])*factor for k in (0,1)) for p in ring] for ring in holes]
            skeleton = compute_skeleton(kernel_points,kernel_holes)
            mapped = {}
            for node in skeleton.nodes:
                point = tuple(math.fsum((kernel_origin[k], node.position[k] / factor)) for k in (0, 1))
                mapped[node._skn_id] = canonical(point, node.time / factor)
            face_ids = [_dedup_indices(mapped[index] for index in face) for face in skeleton.get_faces()]
        except Exception as exc:
            raise ValueError(_RESOLVE) from exc
    if len(face_ids) != count or len(vertices) > count * 4:
        raise ValueError(_RESOLVE)

    # Split a collinear graph edge at every existing junction. A simultaneous
    # event can put the junction explicitly in one face and omit it in its
    # neighbour; both still describe the same boundary and need one CAD edge.
    expanded = []
    for ids in face_ids:
        out = []
        for first, last in _edges(ids):
            a, b = vertices[first], vertices[last]
            direction = _sub(b, a)
            length = math.hypot(*direction)
            if length <= epsilon * 8:
                continue
            candidates = [(0., first)]
            for index, p in enumerate(vertices):
                if index in (first, last):
                    continue
                along = _dot(_sub(p, a), direction) / (length * length)
                if epsilon / length < along < 1. - epsilon / length and _point_segment_distance(p, a, b) <= epsilon * 8:
                    expected = times[first] + along * (times[last] - times[first])
                    if abs(expected - times[index]) > epsilon * 64:
                        raise ValueError(_RESOLVE)
                    candidates.append((along, index))
            out.extend(index for _, index in sorted(candidates))
        expanded.append(_dedup_indices(out))
    face_ids = expanded
    incidences = {}
    local_faces = []
    for index, ids in enumerate(face_ids):
        if len(ids) < 3 or len(set(ids)) != len(ids):
            raise ValueError(_RESOLVE)
        # The generating eave must occur once, in the footprint's direction.
        starts = [k for k, edge in enumerate(_edges(ids)) if edge == edge_indices[index]]
        if len(starts) != 1:
            raise ValueError(_RESOLVE)
        at = starts[0]
        ids = ids[at:] + ids[:at]
        face_ids[index] = ids
        face = tuple(vertices[i] for i in ids)
        _simple(face, epsilon, _RESOLVE)
        for vertex in ids:
            distance = _dot(normals[index], vertices[vertex]) - constants[index]
            if distance < -epsilon * 64 or abs(distance - times[vertex]) > epsilon * 64:
                raise ValueError(_RESOLVE)
            if not in_domain(vertices[vertex], epsilon * 16):
                raise ValueError(_RESOLVE)
        local_faces.append(face)
        for a, b in _edges(ids):
            incidences.setdefault(tuple(sorted((a, b))), []).append((index, a, b))
    boundary = {tuple(sorted(ab)) for ab in edge_indices}
    for edge, owners in incidences.items():
        if edge in boundary:
            if len(owners) != 1:
                raise ValueError(_RESOLVE)
        elif len(owners) != 2 or owners[0][1:] != tuple(reversed(owners[1][1:])):
            raise ValueError(_RESOLVE)
        midpoint = tuple((vertices[edge[0]][k] + vertices[edge[1]][k]) / 2 for k in (0, 1))
        if not in_domain(midpoint, epsilon * 16):
            raise ValueError(_RESOLVE)
    if not boundary.issubset(incidences):
        raise ValueError(_RESOLVE)
    graph_edges = tuple(incidences)
    for i, (a, b) in enumerate(graph_edges):
        for c, d in graph_edges[i + 1:]:
            if len({a, b, c, d}) < 4:
                continue
            if _segments_intersect(vertices[a], vertices[b], vertices[c], vertices[d], epsilon * 4):
                raise ValueError(_RESOLVE)
    used = {i for edge in graph_edges for i in edge}
    if len(used) != len(vertices) or len(vertices) - len(graph_edges) + count != 1-len(holes):
        raise ValueError(_RESOLVE)
    total_area = math.fsum(_area2(face) for face in local_faces)
    if not math.isclose(total_area, _area2(eaves)+sum(_area2(r) for r in holes), rel_tol=2e-7, abs_tol=epsilon * count * 16):
        raise ValueError(_RESOLVE)
    # Event priorities are rounded by the wavefront solver. They establish
    # topology, but reported heights should follow the actual shared planes
    # rather than inherit that queue rounding.
    for vertex in range(count, len(vertices)):
        levels = [_dot(normals[i], vertices[vertex]) - constants[i]
                  for i, ids in enumerate(face_ids) if vertex in ids]
        if not levels:
            raise ValueError(_RESOLVE)
        times[vertex] = max(0., math.fsum(levels) / len(levels))
    return tuple(vertices), tuple(times), tuple(local_faces), incidences, boundary, epsilon


def slope_annotation(face, normal, epsilon):
    """Common closed, compact downhill arrow and label position for all roof types."""
    center = _interior_point(face, epsilon)
    outward = -normal[0], -normal[1]
    forward = _ray_limit(face, center, outward, epsilon)
    backward = _ray_limit(face, center, normal, epsilon)
    tip = _at(center, outward, forward * .65)
    arrow_length = forward * .65
    transverse = -outward[1], outward[0]

    neck = _at(tip, normal, arrow_length * .28)
    head_half_width = min(
        arrow_length * .17,
        _ray_limit(face, neck, transverse, epsilon) * .4,
        _ray_limit(face, neck, (-transverse[0], -transverse[1]), epsilon) * .4,
    )
    shaft_half_width = min(
        head_half_width * .42,
        _ray_limit(face, center, transverse, epsilon) * .25,
        _ray_limit(face, center, (-transverse[0], -transverse[1]), epsilon) * .25,
    )
    head_left = _at(neck, transverse, head_half_width)
    head_right = _at(neck, transverse, -head_half_width)
    neck_left = _at(neck, transverse, shaft_half_width)
    neck_right = _at(neck, transverse, -shaft_half_width)
    # Short shaft, matching the compact roof-arrow style used in
    # architectural annotations: keep the head unchanged and move
    # the tail halfway toward the neck.
    tail_center = _at(center, outward, arrow_length * .36)
    tail_left = _at(tail_center, transverse, shaft_half_width)
    tail_right = _at(tail_center, transverse, -shaft_half_width)
    local_arrow = (
        (tip, head_left),
        (head_left, neck_left),
        (neck_left, tail_left),
        (tail_left, tail_right),
        (tail_right, neck_right),
        (neck_right, head_right),
        (head_right, tip),
    )
    label = _at(center, normal, backward * .35)
    if any(not _contains(face, p, epsilon * 8) for segment in local_arrow for p in segment) or not _contains(face, label, epsilon * 8):
        raise ValueError(_RESOLVE)
    if any(_segments_intersect(a, b, c, d, epsilon)
           for a, b in local_arrow for c, d in _edges(face)):
        raise ValueError(_RESOLVE)
    return local_arrow, label


def roof_geometry(points, *, overhang=0., slope_percent=30., holes=()):
    """Solve one plane per effective eave of a simple polygon, without writes.

    Convex and concave outlines with interior voids are supported.
    Topology-changing overhangs and invalid or intersecting holes are rejected. Collinear intermediate vertices are removed from
    this independent geometric copy. Heights are relative to the common eave
    level zero, while all points returned for drawing remain two-dimensional.
    """
    overhang = _number(overhang, "The roof overhang must be finite and zero or greater.")
    slope_percent = _number(slope_percent, "The roof slope must be finite and greater than zero.", positive=True)
    try:
        points = tuple(_point(p) for p in points)
    except TypeError as exc:
        raise ValueError(_CONTOUR) from exc
    if len(points) > 1 and points[-1] == points[0]:
        points = points[:-1]
    if len(points) < 3:
        raise ValueError(_CONTOUR)
    try:
        origin = points[0]
        scale = max(max(p[k] for p in points) - min(p[k] for p in points) for k in (0, 1))
        if not math.isfinite(scale * scale) or scale <= 0:
            raise ValueError(_CONTOUR)
        epsilon = max(1e-10, max(math.ulp(v) for p in points for v in p) * 8 / scale)
        if epsilon > 1e-4:
            raise ValueError(_RANGE)
        local = tuple(tuple((p[k] - origin[k]) / scale for k in (0, 1)) for p in points)
        if any(math.dist(a, b) <= epsilon * 8 for a, b in _edges(local)):
            raise ValueError(_CONTOUR)
        if _area2(local) < 0:
            local = (local[0],) + tuple(reversed(local[1:]))
        local = _clean(local, epsilon * 2)
        count = len(local)
        if count > MAX_ROOF_VERTICES:
            raise ValueError(_LIMIT)
        if count < 3:
            raise ValueError(_CONTOUR)
        _simple(local, epsilon, _CONTOUR)

        def world(p):
            result = tuple(math.fsum((origin[k], p[k] * scale)) for k in (0, 1))
            if not all(math.isfinite(v) for v in result):
                raise ValueError(_RANGE)
            return result

        points = tuple(world(p) for p in local)
        normals, constants = [], []
        turns = []
        for i, (a, b) in enumerate(_edges(local)):
            dx, dy = _sub(b, a)
            length = math.hypot(dx, dy)
            normal = -dy / length, dx / length
            normals.append(normal)
            constants.append(_dot(normal, a) - overhang / scale)
            turns.append(_cross(_sub(a, local[i - 1]), _sub(b, a)))
        normals, constants = tuple(normals), tuple(constants)
        convex = all(turn > 0 for turn in turns)
        eaves = []
        for i in range(count):
            first, second = normals[i - 1], normals[i]
            a, b = constants[i - 1], constants[i]
            determinant = _cross(first, second)
            if abs(determinant) <= epsilon:
                raise ValueError(_CONTOUR)
            eaves.append(((a * second[1] - first[1] * b) / determinant,
                          (first[0] * b - a * second[0]) / determinant))
        eaves = tuple(eaves)
        if not all(math.isfinite(v) for p in eaves for v in p):
            raise ValueError(_RANGE)
        epsilon = max(epsilon, max(abs(v) for p in eaves for v in p) * 1e-10)
        for original, offset in zip(_edges(local), _edges(eaves)):
            if _dot(_sub(original[1], original[0]), _sub(offset[1], offset[0])) <= epsilon * epsilon:
                raise ValueError(_OFFSET)
        _simple(eaves, epsilon, _OFFSET if overhang else _CONTOUR)
        if overhang and any(not _contains(eaves, p, epsilon * 8) for p in local):
            raise ValueError(_OFFSET)

        from .roof_openings import validate_holes
        holes=validate_holes(points,holes)
        local_holes=tuple(tuple(((p[0]-origin[0])/scale,(p[1]-origin[1])/scale) for p in reversed(ring)) for ring in holes)
        all_edges=_edges(eaves)+tuple(ab for ring in local_holes for ab in _edges(ring))
        if local_holes:
            if len(all_edges)>MAX_ROOF_VERTICES: raise ValueError(_LIMIT)
            # Hole boundaries are inner eaves, with their actual opening width.
            # The exterior overhang never reduces the size of a courtyard.
            normals=list(normals); constants=list(constants)
            for a,b in all_edges[count:]:
                dx,dy=_sub(b,a); length=math.hypot(dx,dy); n=(-dy/length,dx/length)
                normals.append(n); constants.append(_dot(n,a))
            normals,constants=tuple(normals),tuple(constants)
        vertices, times, local_faces, incidences, boundary, epsilon = _partition(
            eaves, normals, constants, convex, epsilon,local_holes)
        hips, ridges, valleys = [], [], []
        for edge, owners in incidences.items():
            if edge in boundary:
                continue
            i, a, b = owners[0]
            j = owners[1][0]
            direction = _sub(vertices[b], vertices[a])
            length = math.hypot(*direction)
            if length <= epsilon * 8:
                continue
            left = -direction[1] / length, direction[0] / length
            # In face i, compare its plane to the extension of neighbouring
            # plane j. A lower plane gives a convex crest, a higher one a
            # concave valley. This also classifies valleys after split events.
            fold = _dot(_sub(normals[i], normals[j]), left)
            if abs(fold) <= epsilon * 16:
                continue  # Coplanar seam, not a physical roof crease.
            segment = vertices[a], vertices[b]
            if fold > 0:
                valleys.append(segment)
            elif min(times[a], times[b]) <= epsilon * 8:
                hips.append(segment)
            else:
                ridges.append(segment)
        nodes = [RoofNode(world(p), _rise(t * scale, slope_percent))
                 for p, t in zip(vertices, times) if t > epsilon * 8]
        if not nodes:
            raise ValueError(_RESOLVE)
        faces = []
        for i, face in enumerate(local_faces):
            local_arrow, label = slope_annotation(face, normals[i], epsilon)
            faces.append(RoofFace(i, tuple(world(p) for p in face),
                                  tuple(world(p) for p in all_edges[i]), normals[i],
                                  world(_centroid(face)),
                                  tuple(tuple(world(p) for p in segment) for segment in local_arrow), world(label)))
        world_segments = lambda segments: tuple(tuple(world(p) for p in s) for s in segments)
        level = lambda p: next(t for q, t in zip(vertices, times) if q is p or q == p)
        result = RoofGeometry(
            points, tuple(world(p) for p in eaves), tuple(faces),
            world_segments(hips), world_segments(ridges), world_segments(valleys), tuple(nodes),
            tuple(tuple(_rise(level(p) * scale, slope_percent) for p in segment) for segment in ridges),
            max(node.height for node in nodes), overhang, slope_percent, epsilon * scale,
            origin, scale, normals, constants, local_faces, holes,
        )
        if any(math.dist(a, b) <= result.epsilon for a, b in result.segments + result.arrow_segments):
            raise ValueError(_RANGE)
        return result
    except (ArithmeticError, OverflowError) as exc:
        raise ValueError(_RANGE) from exc


def roof_polyline_points(document, entity, *, require_closed=True, with_bulges=False):
    """Read a Model polyline without calculating a roof.

    A locked source layer is allowed because this is a read-only reference.
    PLINE can close a contour either with its DXF flag or by drawing its last
    point onto the first. Both represent the same boundary. Recognize that
    geometric closure in this copy, leaving source vertices and flags intact.
    Only numerical coincidence is accepted: this does not bridge open gaps.

    Return finite WCS XY vertices with no repeated closing vertex. When
    requested, return each vertex with its outgoing bulge in WCS XY.
    """
    from .actions import _check_modelspace

    _check_modelspace(document)
    model = document.doc.modelspace()
    if (entity is None or not getattr(entity, "is_alive", False)
            or entity.doc is not document.doc
            or entity.dxf.get("owner") != model.block_record_handle
            or not entity.dxf.get("handle")
            or document.doc.entitydb.get(entity.dxf.handle) is not entity):
        raise ValueError(_SELECT)
    kind = entity.dxftype()
    if kind not in ("LWPOLYLINE", "POLYLINE"):
        raise ValueError(_SELECT)
    thickness = float(entity.dxf.get("thickness", 0.))
    if not math.isfinite(thickness) or abs(thickness) > 1e-9:
        raise ValueError(_SELECT)
    normal = entity.dxf.get("extrusion", (0., 0., 1.))
    if (not all(math.isfinite(float(v)) for v in normal)
            or abs(normal[0]) > 1e-9 or abs(normal[1]) > 1e-9 or abs(normal[2]) <= 1e-12):
        raise ValueError(_SELECT)
    if kind == "LWPOLYLINE":
        closed = entity.closed
        bulges = tuple(float(p[4]) for p in entity.get_points("xyseb"))
        points = tuple(entity.vertices_in_wcs())
    else:
        if (not entity.is_2d_polyline
                or entity.dxf.get("flags", 0) & (2 | 4)
                or entity.dxf.get("smooth_type", 0)
                or any(vertex.dxf.get("flags", 0) & (1 | 2 | 8 | 16 | 32 | 64 | 128)
                       for vertex in entity.vertices)):
            raise ValueError(_SELECT)
        elevation = entity.dxf.get("elevation", (0., 0., 0.))
        if (not all(math.isfinite(float(v)) for v in elevation) or abs(elevation[2]) > 1e-9
                or any(not all(math.isfinite(float(v)) for v in vertex.dxf.location)
                       or abs(vertex.dxf.location.z) > 1e-9 for vertex in entity.vertices)):
            raise ValueError(_SELECT)
        closed = entity.is_closed
        bulges = tuple(float(vertex.dxf.get("bulge", 0.)) for vertex in entity.vertices)
        points = tuple(entity.points_in_wcs())
    if any(not math.isfinite(b) for b in bulges):
        raise ValueError(_SELECT)
    if not with_bulges and any(bulges):
        raise ValueError("Roof contours must have straight sides; curved segments are not supported.")
    points = tuple(_point(point) for point in points)
    minimum=2 if with_bulges else 3
    if len(points) < minimum:
        raise ValueError(_SELECT)
    span = max(max(p[k] for p in points) - min(p[k] for p in points) for k in (0, 1))
    if not math.isfinite(span):
        raise ValueError(_RANGE)
    tolerance = max(span * 1e-10, max(math.ulp(v) for p in points for v in p) * 8)
    coincident = math.dist(points[0], points[-1]) <= tolerance
    if require_closed and not closed and not coincident:
        raise ValueError(_SELECT)
    if coincident:
        points = points[:-1]
    if len(points) < minimum:
        raise ValueError(_SELECT)
    if with_bulges:
        sign=1. if normal[2]>0. else -1.
        return tuple((point,sign*bulge) for point,bulge in zip(points,bulges))
    return points


def roof_from_polyline(document, entity, *, overhang=0., slope_percent=30.):
    """Read an independent Model contour; never change or tag its source."""
    points = roof_polyline_points(document, entity)
    return roof_geometry(points, overhang=overhang, slope_percent=slope_percent)
