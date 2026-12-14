# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only room tracing from visible, native model-space wall geometry.

The host's planar-graph tracer supplies topology, and its circular-edge
reconstruction restores exact DXF bulges.  Work happens on detached entities
translated to the picked point, never on the drawing. Door/window gaps are
closed only in that temporary boundary set, after their current jambs and
adjacent faces have been checked; the carpentry symbol is not a room boundary.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from ezdxf.entities import Arc, Circle, Line, LWPolyline

from core import hatch_trace, ocs
from core.hatch_boundary import _exact_junctions

from . import actions, linework
from .room_tolerance import JOIN_TOLERANCE_M, simplify_straight_ring
from .helplines import HELP_LAYERS


_CURVES = frozenset(("LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE"))
_CARPENTRY_LAYERS = frozenset(("ARQ-PUERTAS", "ARQ-VENTANAS", "ARQ-CARPINTERIAS"))
_IGNORED_LAYERS = _CARPENTRY_LAYERS | frozenset(HELP_LAYERS) | frozenset((
    "ARQ-ESTANCIAS", "NO IMPRIME", "ARQ-PROYECCIONES-1", "ARQ-PROYECCIONES-2", "ARQ-ROTULOS", "ARQ-FONTANERIA", "ARQ-SANEAMIENTO",
    "ARQ-CUBIERTAS", "ARQ-ZONAS-NIVEL", "ARQ-PROY-ESCALERAS", "ARQ-PROY-RAMPAS",
    "ARQ-SIMBOLOS-SECCION-2D", "ARQ-ROTURA-DETALLE-2D",
))
_NO_REGION = "No closed room boundary was found. Close the wall gaps or use boundary points."
_ON_BOUNDARY = "Pick a point strictly inside the room, away from its boundary."
_BAD_OPENING = "A door or window has damaged or ambiguous wall edges; repair it before detecting the room."
_COMPLEX = "The drawing is too complex for automatic room detection. Use boundary points."
_UNSUPPORTED = "Automatic room detection supports straight and circular boundaries, not ellipses or splines."
_AMBIGUOUS = "The curved room boundary cannot be identified unambiguously. Check overlapping wall geometry."


@dataclass(frozen=True)
class RoomBoundary:
    points: tuple[tuple[float, float], ...]
    bulges: tuple[float, ...]
    stair_arcs: frozenset[int] = frozenset()


def _visible(drawing, entity):
    if not entity.is_alive or bool(entity.dxf.get("invisible", 0)):
        return False
    name = entity.dxf.get("layer", "0")
    if name in drawing.layers:
        layer = drawing.layers.get(name)
        if layer.is_off() or layer.is_frozen():
            return False
    return True


def _payload(entity):
    return (linework._data(entity) or actions._data(entity) or {}) if entity.has_xdata(actions.APPID) else {}


def is_carpentry_symbol(entity):
    from .axis_scene_dxf import projection_opening_id

    return (entity.dxf.get("layer", "0").upper() in _CARPENTRY_LAYERS
            or projection_opening_id(entity) is not None
            or _payload(entity).get("type") in ("door", "window", "line_opening"))


def _dimension_stair_outline(entity, outlines):
    from ezdxf.math.transformtools import NonUniformScalingError
    from .stair_dimensions import stair_dimension_outline

    try:
        outline, spiral = stair_dimension_outline(entity)
    except (ValueError, TypeError, IndexError, NonUniformScalingError):
        return
    if outline is not None:
        outlines.append((outline, spiral))


def _ignore_for_room(entity, layer, payload_type, ignore_pillars):
    """Return True for annotation/non-boundary geometry.

    Automatic dimensioning sets ``ignore_pillars=True``.  Pillars are normally
    identified by Architecture XDATA, but placed/XREF drawings may come from
    files where that metadata was stripped or predates the current schema.
    The dedicated ARQ-PILARES layer is therefore also authoritative in this
    mode, including while traversing nested XREFs.
    """
    if layer in _IGNORED_LAYERS or layer.casefold().startswith("arq-ref-planta-") or layer.casefold() in ("arq-barandillas", "arq-forjados") or entity.has_xdata("INGECAD_ARCH_SLAB"):
        return True
    if payload_type in ("room", "room-label", "pillar-fill", "pillar-axis"):
        return True
    if ignore_pillars and (payload_type == "pillar" or layer == "ARQ-PILARES"):
        return True
    return entity.has_xdata("INGECAD_ARCH_PLANT_REFERENCE") or entity.has_xdata("INGECAD_ARQ_QUANTITIES") or entity.has_xdata("INGECAD_ARCH_PLANT_PROJECTION") or entity.has_xdata("INGECAD_ARCH_PROJECTION_BOUNDARY")


def _point(value):
    return linework._point(value)


def _planar(entity):
    if entity.dxftype() == "LINE":
        return
    normal = entity.dxf.get("extrusion", (0, 0, 1))
    if (not all(math.isfinite(float(c)) for c in normal)
            or abs(normal[0]) > 1e-9 or abs(normal[1]) > 1e-9
            or abs(normal[2]) < 1e-12):
        raise ValueError("Automatic room boundaries must lie in the XY plane (Z = 0).")
    if abs(float(entity.dxf.get("thickness", 0))) > 1e-9:
        raise ValueError("Automatic room boundaries must have zero extrusion thickness.")


def _local_curve(entity, origin):
    """Normalize supported native geometry to detached, +Z XY entities."""
    _planar(entity)
    kind = entity.dxftype()

    def local(value):
        x, y = _point(value)
        return x - origin[0], y - origin[1]

    if kind == "LINE":
        a, b = linework._line_points(entity)
        return Line.new(dxfattribs={"start": local(a), "end": local(b)})
    if kind in ("ARC", "CIRCLE"):
        center = entity.ocs().to_wcs(entity.dxf.center)
        r = linework._length(entity.dxf.radius, "Boundary radius")
        attrs = {"center": local(center), "radius": r}
        if kind == "ARC":
            a0, a1 = ocs.angles_wcs(entity)
            if not all(math.isfinite(a) for a in (a0, a1)):
                raise ValueError("Boundary angles must be finite.")
            attrs.update(start_angle=a0, end_angle=a1)
            return Arc.new(dxfattribs=attrs)
        return Circle.new(dxfattribs=attrs)
    if kind == "POLYLINE":
        if entity.get_mode() != "AcDb2dPolyline":
            raise ValueError("Automatic room boundaries must be planar 2D entities.")
        if abs(float(entity.dxf.get("elevation", (0, 0, 0))[2])) > 1e-9:
            raise ValueError("Automatic room boundaries must lie in the XY plane (Z = 0).")
        rows = [(v.dxf.location.x, v.dxf.location.y, float(v.dxf.get("bulge", 0)))
                for v in entity.vertices]
        closed = bool(entity.is_closed)
    else:
        if abs(float(entity.dxf.get("elevation", 0))) > 1e-9:
            raise ValueError("Automatic room boundaries must lie in the XY plane (Z = 0).")
        rows = list(entity.get_points("xyb"))
        closed = bool(entity.closed)
    rows = ocs.bulge_vertices_wcs(entity, rows)
    if not all(math.isfinite(float(v)) for row in rows for v in row):
        raise ValueError("Point coordinates and boundary bulges must be finite.")
    result = LWPolyline.new()
    result.set_points([(x - origin[0], y - origin[1], b) for x, y, b in rows], format="xyb")
    result.closed = closed
    return result


def _current_opening_info(document, entity):
    """Read only the geometry needed to close an existing opening.

    Room detection is intentionally more tolerant than carpentry editing.  A
    saved drawing can contain a perfectly valid wall gap whose symbol block
    was produced by an older Architecture release.  Requiring that historical
    block to match the current symbol recipe made point-in-room detection fail
    after reopening otherwise healthy drawings.  The room tracer never edits
    the opening, so it validates only persistent placement/dimension metadata
    and then proves the actual jamb/wall geometry independently.
    """
    data = linework._data(entity)
    if not data or data.get("type") != "line_opening":
        raise ValueError(_BAD_OPENING)
    try:
        width = linework._length(data["width"], "Opening width")
        thickness = linework._length(data["thickness"], "Wall thickness")
        if data["kind"] not in ("door", "window") or data["hinge"] not in ("left", "right"):
            raise ValueError(_BAD_OPENING)
        linework._side(data["side"])
        if not isinstance(data["opening_id"], str) or not data["opening_id"]:
            raise ValueError(_BAD_OPENING)
        if entity.dxf.name not in document.doc.blocks:
            raise ValueError(_BAD_OPENING)
        matrix, scale = actions._frame(entity)
        origin = matrix.transform((0, 0, 0))
        x, y = matrix.transform((1, 0, 0)) - origin, matrix.transform((0, 1, 0)) - origin
        return {**data, "center": _point(origin), "width": width * scale,
                "thickness": thickness * scale,
                "u": (x.x / scale, x.y / scale), "n": (y.x / scale, y.y / scale)}
    except (KeyError, TypeError, AttributeError, OverflowError, ValueError) as exc:
        raise ValueError(_BAD_OPENING) from exc


def _opening_closures(document, entity, lines):
    """Two temporary face spans, supported by the actual surrounding lines."""
    try:
        info = _current_opening_info(document, entity)
        center, u, n = info["center"], info["u"], info["n"]
        width, thickness = info["width"], info["thickness"]
        tol = linework._epsilon((center,), max(width, thickness))
        corners = []
        for offset in (-thickness / 2, thickness / 2):
            base = linework._plus(center, n, offset)
            corners.append((linework._plus(base, u, -width / 2),
                            linework._plus(base, u, width / 2)))
        jambs = []
        for i in range(2):
            hits = [line for line in lines
                    if linework._matches_segment(line, corners[0][i], corners[1][i], tol)]
            if len(hits) != 1:
                raise ValueError(_BAD_OPENING)
            # Geometry is authoritative for read-only room tracing.  Older
            # saved files may have lost or predate the current jamb XDATA, but
            # an exact, unique jamb segment plus the surrounding face checks
            # below is sufficient to prove that the opening still closes this
            # wall gap.  Editing/removing carpentry remains strict elsewhere.
            jambs.append(hits[0])
        used = list(jambs)
        for left, right in corners:
            adjacent = []
            for corner, direction in ((left, -1), (right, 1)):
                hits = []
                for line in lines:
                    if line in jambs:
                        continue
                    a, b = linework._line_points(line)
                    other = b if math.dist(a, corner) <= tol else a if math.dist(b, corner) <= tol else None
                    if other is None:
                        continue
                    delta = linework._delta(other, corner)
                    if abs(linework._dot(delta, n)) <= tol and linework._dot(delta, u) * direction > tol:
                        hits.append(line)
                if len(hits) != 1:
                    raise ValueError(_BAD_OPENING)
                adjacent.append(hits[0])
            for line in lines:
                if line in jambs or line in adjacent:
                    continue
                a, b = linework._line_points(line)
                if abs(linework._dot(linework._delta(a, left), n)) > tol or \
                        abs(linework._dot(linework._delta(b, left), n)) > tol:
                    continue
                low, high = sorted((linework._dot(linework._delta(a, left), u),
                                    linework._dot(linework._delta(b, left), u)))
                if min(high, width) - max(low, 0) > tol:
                    raise ValueError(_BAD_OPENING)
            used.extend(adjacent)
        if len({id(line) for line in used}) != 6:
            raise ValueError(_BAD_OPENING)
        return corners
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise ValueError(_BAD_OPENING) from exc




def _opening_closures_tolerant(document, entity):
    """Return virtual face spans from valid opening metadata only.

    Used by read-only quick queries when the saved wall/jamb geometry no
    longer matches the stricter editing topology exactly.  No DXF is changed.
    """
    info = _current_opening_info(document, entity)
    center, u, n = info["center"], info["u"], info["n"]
    width, thickness = info["width"], info["thickness"]
    corners = []
    for offset in (-thickness / 2, thickness / 2):
        base = linework._plus(center, n, offset)
        corners.append((linework._plus(base, u, -width / 2),
                        linework._plus(base, u, width / 2)))
    return corners

def _axis_opening_closures(document, sources):
    """Temporarily bridge gaps in axis-first wall faces for room tracing.

    The authoritative openings live in an XRECORD, not in INSERT symbols.
    Only close a gap when its two projected jambs and all four surrounding
    face ends actually exist in visible model-space geometry. This avoids
    treating a broken/stale wall projection as a valid closed enclosure.
    The drawing and its edit history remain untouched.
    """
    from .axis_scene_dxf import (read_scene, is_axis_projection,
                                 projection_opening_id, projection_wall_id)
    from .axis_walls import CurvedAxisWall

    scene = read_scene(document.doc)
    if not scene.openings:
        return [], []

    wall_ids = {opening.wall_id for opening in scene.openings.values()}
    by_wall = {}
    for entity in sources:
        if (entity.dxftype() == 'LINE' and is_axis_projection(entity)
                and projection_opening_id(entity) is None):
            owner = projection_wall_id(entity)
            if owner in wall_ids:
                try:
                    endpoints = linework._line_points(entity)
                except ValueError:
                    continue
                by_wall.setdefault(owner, []).append(endpoints)

    closures, issues = [], []
    for opening in scene.openings.values():
        lines = by_wall.get(opening.wall_id, ())
        # Hidden/frozen/off wall layers are not boundary candidates.
        if not lines:
            continue
        wall = scene.get(opening.wall_id)
        if isinstance(wall, CurvedAxisWall):
            continue  # Straight hosted openings only, as in scene.projection.
        length = math.dist(wall.start, wall.end)
        ux, uy = ((wall.end[0] - wall.start[0]) / length,
                  (wall.end[1] - wall.start[1]) / length)
        nx, ny = -uy, ux
        center = opening.station * length
        low, high = center - opening.width / 2, center + opening.width / 2

        def position(t, n):
            return (wall.start[0] + ux*t + nx*n,
                    wall.start[1] + uy*t + ny*n)

        spans = [(position(low, n), position(high, n))
                 for n in (-wall.thickness/2, wall.thickness/2)]
        jambs = [(spans[0][i], spans[1][i]) for i in (0, 1)]
        tol = linework._epsilon(tuple(p for segment in spans for p in segment),
                                max(opening.width, wall.thickness))
        matched_jambs = []
        valid = True
        for a, b in jambs:
            hits = [index for index,(c,d) in enumerate(lines)
                    if ((math.dist(a,c) <= tol and math.dist(b,d) <= tol)
                        or (math.dist(a,d) <= tol and math.dist(b,c) <= tol))]
            if len(hits) != 1:
                valid = False
                break
            matched_jambs.append(hits[0])
        if valid:
            remaining = [segment for index,segment in enumerate(lines) if index not in matched_jambs]
            for a, b in spans:
                for corner, sign in ((a, -1), (b, 1)):
                    hits = 0
                    for first,second in remaining:
                        other = (second if math.dist(first, corner) <= tol
                                 else first if math.dist(second, corner) <= tol
                                 else None)
                        if other is None:
                            continue
                        dx, dy = other[0]-corner[0], other[1]-corner[1]
                        if abs(dx*nx + dy*ny) <= tol and (dx*ux+dy*uy)*sign > tol:
                            hits += 1
                    if hits != 1:
                        valid = False
                        break
                if not valid:
                    break
        if valid:
            closures.extend(spans)
        else:
            xmin = min(p[0] for segment in spans for p in segment)
            ymin = min(p[1] for segment in spans for p in segment)
            xmax = max(p[0] for segment in spans for p in segment)
            ymax = max(p[1] for segment in spans for p in segment)
            issues.append(((xmin, ymin, xmax, ymax), _BAD_OPENING, False))
    return closures, issues


def _segment_distance(point, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    square = dx * dx + dy * dy
    if square <= 0:
        return math.dist(point, a)
    t = max(0.0, min(1.0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / square))
    return math.hypot(a[0] + t * dx - point[0], a[1] + t * dy - point[1])


def _bounds(entities):
    """Conservative bounds used only to reject nearby unsupported geometry."""
    from ezdxf.bbox import extents
    try:
        box = extents(entities, fast=True)
        if not box.has_data:
            return None
        values = box.extmin.x, box.extmin.y, box.extmax.x, box.extmax.y
        return values if all(math.isfinite(v) for v in values) else None
    except Exception:
        return None


def _overlaps(a, b):
    # A malformed object without reliable bounds cannot be declared remote.
    return a is None or b is None or not (
        a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def _closed_planar_obstacle(entity):
    """Only sound, closed unsupported curves can be ignored as islands."""
    try:
        if entity.dxftype() == "ELLIPSE":
            normal = entity.dxf.extrusion
            if (not all(math.isfinite(float(v)) for v in normal)
                    or abs(normal.x) > 1e-9 or abs(normal.y) > 1e-9
                    or abs(normal.z) < 1e-12):
                return False
            _point(entity.dxf.center)
            axis = _point(entity.dxf.major_axis)
            ratio = float(entity.dxf.ratio)
            start, end = float(entity.dxf.start_param), float(entity.dxf.end_param)
            return (math.hypot(*axis) > 0 and math.isfinite(ratio) and 0 < ratio <= 1
                    and math.isfinite(start) and math.isfinite(end)
                    and end - start >= math.tau - 1e-9)
        if entity.dxftype() == "SPLINE" and entity.closed:
            points = list(entity.construction_tool().control_points)
            if not points:
                return False
            for point in points:
                _point(point)
            return (all(math.isfinite(float(w)) and float(w) > 0 for w in entity.weights)
                    and all(math.isfinite(float(k)) for k in entity.knots))
    except (ValueError, TypeError, AttributeError, OverflowError):
        return False
    return False


def _unsupported_bounds(entity, may_ignore):
    if may_ignore and entity.dxftype() == "SPLINE":
        # A positive-weight B-spline stays in its control-point convex hull.
        # The host's path-derived box can extrapolate a periodic spline far
        # past that hull; use this exact conservative bound for obstacles.
        points = entity.construction_tool().control_points
        return (min(p.x for p in points), min(p.y for p in points),
                max(p.x for p in points), max(p.y for p in points))
    return _bounds([entity])


def _box_strictly_inside(bounds, geometry, origin):
    """A conservative obstacle box must fit wholly inside the exact outline.

    Checking only its corners is insufficient for a concave room. Analytic
    intersections between the box edges and the room also rule out an inlet
    crossing the box, including inlets bounded by circular arcs.
    """
    if bounds is None or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        return False
    x0, y0, x1, y1 = bounds
    corners = [(x0 - origin[0], y0 - origin[1]), (x1 - origin[0], y0 - origin[1]),
               (x1 - origin[0], y1 - origin[1]), (x0 - origin[0], y1 - origin[1])]
    if not all(geometry.contains(point, strict=True) for point in corners):
        return False
    from .roomgeometry import _Edge, _intersections
    normalized = [geometry._local(point) for point in corners]
    for a, b in zip(normalized, normalized[1:] + normalized[:1]):
        box_edge = _Edge(a, b, 0.0)
        for room_edge in geometry._edges:
            points, overlap = _intersections(box_edge, room_edge)
            if points or overlap:
                return False
    return True


def _on_curve(entity, tol):
    """Exact boundary hit at the local origin, including circular sides."""
    if isinstance(entity,tuple):
        return _segment_distance((0,0),*entity) <= tol
    kind = entity.dxftype()
    if kind == "LINE":
        a, b = entity.dxf.start, entity.dxf.end
        return _segment_distance((0, 0), (a.x, a.y), (b.x, b.y)) <= tol
    if kind in ("ARC", "CIRCLE"):
        c, r = entity.dxf.center, entity.dxf.radius
        if abs(math.hypot(c.x, c.y) - r) > tol:
            return False
        if kind == "CIRCLE":
            return True
        angle = math.atan2(-c.y, -c.x)
        a0, a1 = math.radians(entity.dxf.start_angle), math.radians(entity.dxf.end_angle)
        return (angle - a0) % math.tau <= (a1 - a0) % math.tau + tol / r
    from core.dimassoc import _bulge_arc
    rows = list(entity.get_points("xyb"))
    for i in range(len(rows) if entity.closed else len(rows) - 1):
        p, q = rows[i], rows[(i + 1) % len(rows)]
        if abs(p[2]) < 1e-12:
            if _segment_distance((0, 0), p[:2], q[:2]) <= tol:
                return True
        else:
            cx, cy, radius, start, sweep = _bulge_arc(p[:2], q[:2], p[2])
            if abs(math.hypot(cx, cy) - radius) <= tol:
                angle = math.atan2(-cy, -cx)
                relative = (angle - start) % math.tau if sweep > 0 else (start - angle) % math.tau
                if relative <= abs(sweep) + tol / radius:
                    return True
    return False


def _inside_native_solid(point, sources):
    """Do not let the wall's own thickness or a tagged pillar become a room."""
    pairs = {}
    for entity in sources:
        data = _payload(entity)
        if data.get("type") == "pillar":
            local = _local_curve(entity, point)
            if local.dxftype() == "CIRCLE":
                if math.hypot(local.dxf.center.x, local.dxf.center.y) < local.dxf.radius:
                    return True
            else:
                rows = list(local.get_points("xy"))
                if hatch_trace.point_in_polygon(rows, (0, 0)):
                    return True
        if (data.get("type") in ("parallel_face", "curved_face")
                and isinstance(data.get("wall_id"), str) and data.get("wall_id")
                and data.get("face") in (0, 1)):
            pairs.setdefault(data.get("wall_id"), []).append(entity)
    for faces in pairs.values():
        # COPY preserves wall_id, and openings split a face into fragments.
        # Such an ID no longer identifies one pair: never invent a solid
        # across independent copies just because two tags still agree.
        if len(faces) != 2:
            continue
        for i, first in enumerate(faces):
            for second in faces[i + 1:]:
                if _payload(first).get("face") == _payload(second).get("face"):
                    continue
                if first.dxftype() == second.dxftype() == "LINE":
                    try:
                        info = linework._pair_geometry(first, second)
                    except ValueError:
                        continue
                    delta = linework._delta(point, info["origin"])
                    station, offset = linework._dot(delta, info["u"]), linework._dot(delta, info["n"])
                    if info["lower"] < station < info["upper"] and 0 < offset < info["thickness"]:
                        return True
                elif first.dxftype() == second.dxftype() == "ARC":
                    a, b = _local_curve(first, point), _local_curve(second, point)
                    ca, cb = a.dxf.center, b.dxf.center
                    if math.dist(ca, cb) > max(a.dxf.radius, b.dxf.radius) * 1e-9:
                        continue
                    distance = math.hypot(ca.x, ca.y)
                    lo, hi = sorted((a.dxf.radius, b.dxf.radius))
                    angle = math.degrees(math.atan2(-ca.y, -ca.x))
                    if lo < distance < hi and all(
                        (angle - e.dxf.start_angle) % 360 < (e.dxf.end_angle - e.dxf.start_angle) % 360
                        for e in (a, b)
                    ):
                        return True
    return False


def _primitives(entities):
    """Split virtual polylines, so every chord has exactly one curve source."""
    from core.dimassoc import _bulge_arc
    for entity in entities:
        if isinstance(entity,tuple) or entity.dxftype() != "LWPOLYLINE":
            yield entity
            continue
        rows = list(entity.get_points("xyb"))
        for i in range(len(rows) if entity.closed else len(rows) - 1):
            a, b = rows[i], rows[(i + 1) % len(rows)]
            if abs(a[2]) < 1e-12:
                if a[:2] != b[:2]:
                    yield Line.new(dxfattribs={"start": a[:2], "end": b[:2]})
                continue
            cx, cy, radius, start, sweep = _bulge_arc(a[:2], b[:2], a[2])
            low, high = (start, start + sweep) if sweep > 0 else (start + sweep, start)
            yield Arc.new(dxfattribs={"center": (cx, cy), "radius": radius,
                                      "start_angle": math.degrees(low),
                                      "end_angle": math.degrees(high)})


def _segments_with_sources(entities):
    rows, sources = [], []
    for primitive in _primitives(entities):
        if isinstance(primitive,tuple):
            rows.append((*primitive[0],*primitive[1]))
            sources.append(None)
        else:
            chords = hatch_trace.segments_of([primitive])
            rows.extend(chords)
            support = None
            if primitive.dxftype() in ("ARC", "CIRCLE"):
                center = primitive.dxf.center
                support = (center.x, center.y, primitive.dxf.radius)
            sources.extend([support] * len(chords))
        if len(sources) > hatch_trace.MAX_SEGMENTS:
            raise ValueError(_COMPLEX)
    return np.asarray(rows,dtype=float).reshape(-1,4), sources


def _same_support(a, b, tol):
    if a is None or b is None:
        return a is b
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def _edge_sources(loop, segments, sources, tol):
    """Recover provenance from containing source chords, not radial proximity.

    Nearby concentric wall faces can both lie within the host's Bézier slack.
    Choosing the first/nearest circle there changes the measured room with
    entity order. A graph edge is a subsegment of its original chord, which
    identifies the correct circular support even when the faces are close.
    """
    x1, y1, x2, y2 = segments.T
    dx, dy = x2 - x1, y2 - y1
    lengths = np.hypot(dx, dy)
    square = lengths * lengths
    epsilon = tol * 4
    edge_sources = []
    for a, b in zip(loop, loop[1:] + loop[:1]):
        with np.errstate(divide="ignore", invalid="ignore"):
            cross_a = np.abs(dx * (a[1] - y1) - dy * (a[0] - x1)) / lengths
            cross_b = np.abs(dx * (b[1] - y1) - dy * (b[0] - x1)) / lengths
            ta = ((a[0] - x1) * dx + (a[1] - y1) * dy) / square
            tb = ((b[0] - x1) * dx + (b[1] - y1) * dy) / square
            pad = epsilon / lengths
        matches = np.flatnonzero((cross_a <= epsilon) & (cross_b <= epsilon)
                                 & (ta >= -pad) & (ta <= 1 + pad)
                                 & (tb >= -pad) & (tb <= 1 + pad))
        if not len(matches):
            raise ValueError(_AMBIGUOUS)
        support = sources[int(matches[0])]
        if any(not _same_support(support, sources[int(i)], tol) for i in matches[1:]):
            raise ValueError(_AMBIGUOUS)
        edge_sources.append(support)
    return edge_sources


def _restore_circular_edges(loop, edge, tol):
    """Collapse each sourced arc run and recover its exact endpoint joins."""
    original = list(loop)
    loop = _exact_junctions(loop, edge)
    n = len(loop)
    # Bézier chords can cross a nearby line/circle even though the exact
    # supports do not intersect. The host's junction helper may then retain
    # a chord point or clamp an imaginary circle intersection. A valid output
    # polyline alone is insufficient: its inferred circle could be different
    # from the wall. Validate the recovered run ends against their sources.
    for i, point in enumerate(loop):
        before, after = edge[i - 1], edge[i]
        if not _same_support(before, after, tol):
            for support in (before, after):
                if support is None:
                    continue
                cx, cy, radius = support
                epsilon = max(tol * 8, radius * 1e-11,
                              16 * max(math.ulp(v) for v in (*point, cx, cy, radius)))
                if abs(math.hypot(point[0] - cx, point[1] - cy) - radius) > epsilon:
                    raise ValueError(_AMBIGUOUS)
        if after is None:
            a, b = original[i], original[(i + 1) % n]
            dx, dy = b[0] - a[0], b[1] - a[1]
            length = math.hypot(dx, dy)
            if length <= tol:
                raise ValueError(_AMBIGUOUS)
            epsilon = max(tol * 8, length * 1e-11)
            for p in (point, loop[(i + 1) % n]):
                if abs(dx * (p[1] - a[1]) - dy * (p[0] - a[0])) / length > epsilon:
                    raise ValueError(_AMBIGUOUS)
    if all(edge[i] is not None and _same_support(edge[i], edge[0], tol) for i in range(n)):
        cx, cy, radius = edge[0]
        angle = math.atan2(loop[0][1] - cy, loop[0][0] - cx)
        # The traced bounded face runs counter-clockwise.
        return [(cx + radius * math.cos(angle), cy + radius * math.sin(angle), 1.0),
                (cx - radius * math.cos(angle), cy - radius * math.sin(angle), 1.0)]
    start = next((i for i in range(n) if not _same_support(edge[i], edge[i - 1], tol)), 0)
    order = [(start + k) % n for k in range(n)]
    rows = []
    k = 0
    while k < n:
        i = order[k]
        support = edge[i]
        if support is None:
            rows.append((*loop[i], 0.0))
            k += 1
            continue
        run = [i]
        while k + len(run) < n and _same_support(edge[order[k + len(run)]], support, tol):
            run.append(order[k + len(run)])
        cx, cy, _radius = support
        sweep = 0.0
        for j in run:
            a, b = loop[j], loop[(j + 1) % n]
            turn = math.atan2(b[1] - cy, b[0] - cx) - math.atan2(a[1] - cy, a[0] - cx)
            sweep += (turn + math.pi) % math.tau - math.pi
        a, b = loop[run[0]], loop[(run[-1] + 1) % n]
        exact = math.atan2(b[1] - cy, b[0] - cx) - math.atan2(a[1] - cy, a[0] - cx)
        sweep += (exact - sweep + math.pi) % math.tau - math.pi
        rows.append((*a, math.tan(sweep / 4)))
        k += len(run)
    return rows


class _RoomGraph(hatch_trace._Graph):
    """Use a radial distance for virtual room joins, rather than a square."""
    def _node(self, x, y):
        cell = self.tol * 4.0
        cx, cy = int(math.floor(x / cell)), int(math.floor(y / cell))
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for idx in self._grid.get((cx + dx, cy + dy), ()):
                    px, py = self.nodes[idx]
                    if math.hypot(px - x, py - y) <= self.tol:
                        return idx
        idx = len(self.nodes)
        self.nodes.append((x, y))
        self._grid[(cx, cy)].append(idx)
        return idx


def _trace(entities, point, *, join_tolerance=0.0):
    """Use a local numeric tolerance plus an optional physical room allowance.

    Keep the historical exact circular reconstruction for curved boundaries;
    the widened tolerance is for straight wall joints only. Patio tracing
    retains its previous behavior by omitting join_tolerance.
    """
    segments, sources = _segments_with_sources(entities)
    if len(segments) > hatch_trace.MAX_SEGMENTS:
        raise ValueError(_COMPLEX)
    if len(segments) < 3 or not np.isfinite(segments).all():
        raise ValueError(_NO_REGION)
    starts = segments[:,:2]
    vectors = segments[:,2:] - starts
    lengths_sq = np.einsum("ij,ij->i",vectors,vectors)
    with np.errstate(divide="ignore",invalid="ignore"):
        t = np.divide(-np.einsum("ij,ij->i",starts,vectors),lengths_sq,
                      out=np.zeros(len(segments)),where=lengths_sq > 0)
    distances = np.linalg.norm(starts + np.clip(t,0,1)[:,None]*vectors,axis=1)
    positive = distances[distances > 0]
    nearby = float(positive.min()) if len(positive) else 1.0
    # The pick's own world precision matters; a remote drawing object must
    # not enlarge the snapping tolerance and silently bridge a local gap.
    numeric_tol = max(1e-10, nearby * 1e-9, 4 * max(math.ulp(c) for c in point))
    tol = max(numeric_tol, join_tolerance)
    relaxed = tol > numeric_tol
    graph_type = _RoomGraph if relaxed else hatch_trace._Graph
    if any(_on_curve(entity, tol) for entity in entities):
        raise ValueError(_ON_BOUNDARY)
    def restore(outer):
        try:
            edge = _edge_sources(outer, segments, sources, tol)
        except ValueError:
            if relaxed and any(s is not None for s in sources):
                return _trace(entities, point)
            raise
        if relaxed and any(s is not None for s in edge):
            return _trace(entities, point)
        return _restore_circular_edges(outer, edge, tol)

    if len(segments) > 1024:
        # Any omitted chord lies outside this box. A face wholly in its
        # interior is identical to the face in the full arrangement.
        radius = max(4.,12.*nearby)
        lo = np.minimum(starts,segments[:,2:])
        hi = np.maximum(starts,segments[:,2:])
        mask = np.all((lo <= radius+tol) & (hi >= -radius-tol),axis=1)
        if 3 <= np.count_nonzero(mask) < len(segments):
            nearby_segments = segments[mask]
            graph = graph_type(hatch_trace._split_at_crossings(nearby_segments,tol),tol)
            try:
                outer = _enclosing_face(graph)
            except ValueError:
                pass
            else:
                if all(max(abs(x),abs(y)) < radius-8*tol for x,y in outer):
                    return restore(outer)
    graph = graph_type(hatch_trace._split_at_crossings(segments, tol), tol)
    try:
        outer = _enclosing_face(graph)
    except ValueError:
        if relaxed and any(s is not None for s in sources):
            return _trace(entities, point)
        raise
    return restore(outer)


def _enclosing_face(graph):
    """Nearest enclosing face, skipping disconnected obstacles along the ray.

    The first hit may be the outside of a pillar. Its clockwise face is not
    the room; its opposite side may be positive but does not contain the pick.
    Continue to the first positive face that does contain it. Nothing is
    deleted from the graph, so inner wall faces and attached pillars still
    delimit the room. Previously visited directed faces avoid repeated walks.
    """
    hits = []
    for a, b in graph.edges:
        ax, ay = graph.nodes[a]
        bx, by = graph.nodes[b]
        if (ay > 0) == (by > 0):
            continue
        x = ax - (bx - ax) * ay / (by - ay)
        if x > 0:
            hits.append((x, (b, a) if ay > by else (a, b)))
    seen = set()
    for _distance, edge in sorted(hits):
        if edge in seen:
            continue
        cycle = graph.walk_face(*edge)
        if cycle is None or len(cycle) < 3:
            continue
        seen.update(zip(cycle, cycle[1:] + cycle[:1]))
        polygon = hatch_trace._dedupe(graph.polygon(cycle))
        if hatch_trace.signed_area(polygon) > 0 and hatch_trace.point_in_polygon(polygon, (0, 0)):
            return polygon
    raise ValueError(_NO_REGION)




def _copy_through_transforms(entity, transforms):
    """Detached copy of *entity* transformed from its source XREF to host WCS."""
    try:
        copy = entity if entity.dxf.handle is None else entity.copy()
        for matrix in transforms:
            copy.transform(matrix)
        return copy
    except Exception:
        return None


def _box_through_transforms(bounds, transforms):
    """Map a source-XREF error box into the host drawing's coordinates.

    Error regions are not DXF entities.  All four corners are transformed
    because INSERTs may rotate, mirror or scale the referenced drawing.
    Returning None on an untransformable box is intentionally conservative:
    the caller must not silently classify that error as far from the room.
    """
    if bounds is None:
        return None
    try:
        x0, y0, x1, y1 = bounds
        corners = [(x, y, 0) for x in (x0, x1) for y in (y0, y1)]
        for matrix in transforms:
            corners = [matrix.transform(point) for point in corners]
        xs = [float(point[0]) for point in corners]
        ys = [float(point[1]) for point in corners]
        if not all(math.isfinite(value) for value in xs + ys):
            return None
        return min(xs), min(ys), max(xs), max(ys)
    except (TypeError, ValueError, IndexError, OverflowError, AttributeError):
        return None


def _xref_cycle_key(document, block):
    """Stable path key used only to stop circular nested XREF traversal."""
    try:
        from core import xrefs
        from pathlib import Path
        path = xrefs.resolve_path(getattr(document, "path", None), xrefs.xref_path_of(block))
        if path is not None:
            return str(Path(path).resolve()).casefold()
    except Exception:
        pass
    return f"doc:{id(document)}:{getattr(block, 'name', '')}".casefold()


def _append_peto(insert, contours, solids, outer_transforms=()):
    """Use the masonry footprint, excluding the coping overhang and rails."""
    from .annotations import unit_factor
    from .railings import APPID, PREFIX, railing_data
    from .railing_peto import paths as peto_paths

    if not insert.has_xdata(APPID) and not insert.dxf.name.startswith(PREFIX):
        return
    try:
        factor = unit_factor(insert.doc)
        railing = railing_data(insert,insert.block(),factor)
        if railing is None or railing.kind != "peto":
            return
        paths = peto_paths(railing,factor)
    except (ValueError,TypeError,AttributeError,ArithmeticError,KeyError,IndexError):
        return
    for instance in insert.multi_insert() if insert.mcount > 1 else (insert,):
        rings = []
        try:
            transforms = (instance.matrix44(),*outer_transforms)
            for path,_closed in paths:
                points = [(x,y,0.) for x,y in path]
                for matrix in transforms:
                    points = list(matrix.transform_vertices(points))
                rings.append(tuple(_point(point) for point in points))
        except (ValueError,TypeError,AttributeError,ArithmeticError):
            continue
        solids.append(rings)
        for ring in rings:
            boundary = LWPolyline.new()
            boundary.set_points(ring,format="xy")
            boundary.closed = True
            contours.append(boundary)


def _xref_room_content(owner_document, insert, outer_transforms=(), depth=0, visited=frozenset(), ignore_pillars=False, tolerant_openings=False, *, dimension_stairs=None, peto_solids=None):
    """Boundary curves and temporary opening closures from one attached XREF.

    The returned entities are detached copies already transformed into the host
    drawing's WCS.  Door/window gaps are closed in the referenced document
    *before* transforming, so their Architecture metadata and jamb geometry are
    validated against the file that owns them.  This includes axis-first
    openings saved in the source XRECORD.  Nested attached XREFs are
    followed recursively; overlays are visible only at the top level.
    """
    from core import xrefs

    if depth > 8 or not xrefs.is_xref_insert(insert):
        return [], [], []
    try:
        block = insert.doc.blocks.get(insert.dxf.name)
    except Exception:
        block = None
    if block is None:
        return [], [], []
    if depth > 0 and xrefs.is_overlay(block):
        return [], [], []

    key = _xref_cycle_key(owner_document, block)
    if key in visited:
        return [], [], []
    xdoc = xrefs.referenced_for_insert(owner_document, insert)
    if xdoc is None:
        return [], [], []
    try:
        matrix = insert.matrix44()
    except Exception:
        return [], [], []
    transforms = (matrix,) + tuple(outer_transforms)
    next_visited = visited | {key}

    drawing = xdoc.doc
    model = drawing.modelspace()
    raw_sources, raw_openings, nested, stair_outlines, peto_contours = [], [], [], [], []
    issues = []
    for entity in model:
        if entity.dxf.get("owner") != model.block_record_handle or not _visible(drawing, entity):
            continue
        if entity.dxftype() == "INSERT" and xrefs.is_xref_insert(entity):
            nested.append(entity)
            continue
        if linework.is_line_opening(entity):
            raw_openings.append(entity)
            continue
        if entity.dxftype() == "INSERT" and peto_solids is not None:
            _append_peto(entity,peto_contours,peto_solids,transforms)
        if dimension_stairs is not None:
            if entity.dxftype() == "INSERT":
                _dimension_stair_outline(entity, stair_outlines)
                continue
            if is_carpentry_symbol(entity):
                continue
        layer = entity.dxf.get("layer", "0").upper()
        payload_type = _payload(entity).get("type")
        if _ignore_for_room(entity, layer, payload_type, ignore_pillars):
            continue
        if entity.dxftype() in ("ELLIPSE", "SPLINE"):
            copy = _copy_through_transforms(entity, transforms)
            may_ignore = _closed_planar_obstacle(copy) if copy is not None else False
            issues.append((_unsupported_bounds(copy, may_ignore) if copy is not None else None,
                           _UNSUPPORTED, may_ignore))
            continue
        if entity.dxftype() in _CURVES:
            raw_sources.append(entity)

    sources = []
    for entity in raw_sources:
        copy = _copy_through_transforms(entity, transforms)
        if copy is not None:
            sources.append(copy)
        else:
            issues.append((None, "An XREF boundary could not be transformed into the host drawing.", False))
    sources.extend(peto_contours)

    for outline, spiral in stair_outlines:
        transformed = _copy_through_transforms(outline, transforms)
        if transformed is not None:
            dimension_stairs.append((transformed, spiral))

    closures = []
    raw_lines = [entity for entity in raw_sources if entity.dxftype() == "LINE"]
    for opening in raw_openings:
        try:
            spans = _opening_closures(xdoc, opening, raw_lines)
        except ValueError:
            if tolerant_openings:
                try:
                    spans = _opening_closures_tolerant(xdoc, opening)
                except ValueError:
                    spans = None
            else:
                spans = None
            if spans is None:
                identifier = _payload(opening).get("opening_id")
                jambs = [line for line in raw_lines if _payload(line).get("type") == "line_jamb"
                         and _payload(line).get("opening_id") == identifier]
                objects = [opening] + jambs
                transformed = [c for c in (_copy_through_transforms(e, transforms) for e in objects) if c is not None]
                issues.append((_bounds(transformed), _BAD_OPENING, False))
                continue
        for a, b in spans:
            closure = Line.new(dxfattribs={"start": a, "end": b})
            transformed = _copy_through_transforms(closure, transforms)
            if transformed is not None:
                closures.append(transformed)

    # The axis-first engine (dev32) stores opening metadata in an XRECORD,
    # rather than in the legacy line_opening INSERTs handled above.  Source
    # projections alone have *gaps* in both wall faces.  Trace them against
    # the source document while the authoritative scene and the original
    # jamb/face topology are still available, then transform only the virtual
    # closure spans into host WCS.  Never write to either DXF or its XREF.
    axis_spans, axis_issues = _axis_opening_closures(xdoc, raw_sources)
    for first, second in axis_spans:
        closure = Line.new(dxfattribs={"start": first, "end": second})
        transformed = _copy_through_transforms(closure, transforms)
        if transformed is None:
            issues.append((None, "An XREF opening closure could not be transformed into the host drawing.", False))
        else:
            closures.append(transformed)
    for bounds, message, may_ignore in axis_issues:
        issues.append((_box_through_transforms(bounds, transforms), message, may_ignore))

    for child in nested:
        child_sources, child_closures, child_issues = _xref_room_content(
            xdoc, child, transforms, depth + 1, frozenset(next_visited), ignore_pillars, tolerant_openings,
            dimension_stairs=dimension_stairs,peto_solids=peto_solids)
        sources.extend(child_sources)
        closures.extend(child_closures)
        issues.extend(child_issues)
    return sources, closures, issues

def room_boundary_at(document, point, *, ignore_pillars=False, tolerant_openings=False,
                     dimension_stairs=None, include_petos=False):
    """Detect one closed room, without modifying DXF, resources or history.

    Native source layers may be locked, but must be on and thawed. Existing
    room contours and texts are ignored. Smart parapet footprints may be
    included when measuring or dimensioning the space between solid faces.
    Plain imported lines and planar circular/polyline geometry are accepted.
    Detached interior islands are ignored, so the associated area is the
    gross area of the enclosing outline. Attached pillars remain inlets.
    Unsupported curves can be ignored only as closed planar obstacles with
    conservative bounds wholly inside the detected, exact room outline.
    """
    actions._check_modelspace(document)
    point = _point(point)
    drawing = document.doc
    model = drawing.modelspace()
    sources, openings, issues, xref_inserts = [], [], [], []
    peto_solids = [] if include_petos else None
    for entity in model:
        kind = entity.dxftype()
        if kind not in _CURVES and kind not in ("INSERT", "ELLIPSE", "SPLINE"):
            continue
        layer = entity.dxf.get("layer", "0").upper()
        if kind != "INSERT" and (layer in _IGNORED_LAYERS or (ignore_pillars and layer == "ARQ-PILARES")):
            continue
        if entity.dxf.get("owner") != model.block_record_handle or not _visible(drawing, entity):
            continue
        if linework.is_line_opening(entity):
            openings.append(entity)
            continue
        if kind == "INSERT":
            from core import xrefs
            if xrefs.is_xref_insert(entity):
                xref_inserts.append(entity)
            else:
                if peto_solids is not None:
                    _append_peto(entity,sources,peto_solids)
                if dimension_stairs is not None:
                    _dimension_stair_outline(entity, dimension_stairs)
            continue
        if dimension_stairs is not None and is_carpentry_symbol(entity):
            continue
        payload_type = _payload(entity).get("type")
        if _ignore_for_room(entity, layer, payload_type, ignore_pillars):
            continue
        if kind in ("ELLIPSE", "SPLINE"):
            may_ignore = _closed_planar_obstacle(entity)
            issues.append((_unsupported_bounds(entity, may_ignore), _UNSUPPORTED, may_ignore))
            continue
        if entity.dxftype() in _CURVES:
            sources.append(entity)

    xref_closures = []
    for insert in xref_inserts:
        extra_sources, extra_closures, extra_issues = _xref_room_content(
            document, insert, ignore_pillars=ignore_pillars, tolerant_openings=tolerant_openings,
            dimension_stairs=dimension_stairs,peto_solids=peto_solids)
        sources.extend(extra_sources)
        xref_closures.extend(extra_closures)
        issues.extend(extra_issues)

    if any(sum(hatch_trace.point_in_polygon(ring,point) for ring in rings) % 2
           for rings in peto_solids or ()):
        raise ValueError("Indica un punto fuera del espesor del peto.")

    valid_sources, virtual = [], []
    for entity in sources:
        try:
            if entity.dxftype() == "LINE":
                local = tuple((x-point[0],y-point[1]) for x,y in linework._line_points(entity))
            else:
                local = _local_curve(entity, point)
        except (ValueError, TypeError, OverflowError) as exc:
            issues.append((_bounds([entity]), str(exc), False))
            continue
        valid_sources.append(entity)
        virtual.append(local)
    sources = valid_sources
    if _inside_native_solid(point, sources):
        raise ValueError("Pick inside the room, not inside a wall or pillar.")
    lines = [entity for entity in sources if entity.dxftype() == "LINE"]
    closures = []
    for closure in xref_closures:
        try:
            virtual.append(_local_curve(closure, point))
            closures.append(closure)
        except (ValueError, TypeError, OverflowError) as exc:
            issues.append((_bounds([closure]), str(exc), False))
    for opening in openings:
        try:
            spans = _opening_closures(document, opening, lines)
        except ValueError:
            if tolerant_openings:
                try:
                    spans = _opening_closures_tolerant(document, opening)
                except ValueError:
                    spans = None
            else:
                spans = None
            if spans is None:
                identifier = _payload(opening).get("opening_id")
                jambs = [line for line in lines if _payload(line).get("type") == "line_jamb"
                         and _payload(line).get("opening_id") == identifier]
                issues.append((_bounds([opening] + jambs), _BAD_OPENING, False))
                continue
        for a, b in spans:
            # Coincident or overlapping copied openings are ambiguous even
            # though their temporary closing spans might otherwise dedupe.
            if any(linework._matches_segment(line, a, b, linework._epsilon((a, b)))
                   for line in closures):
                issues.append((_bounds([opening]), _BAD_OPENING, False))
                continue
            closure = Line.new(dxfattribs={"start": a, "end": b})
            closures.append(closure)
            virtual.append(_local_curve(closure, point))
    # Axis-first windows/doors are not INSERT entities: their metadata lives
    # in WallScene and their visible strokes are replaceable LINE projections.
    axis_spans, axis_issues = _axis_opening_closures(document, sources)
    issues.extend(axis_issues)
    for first, second in axis_spans:
        virtual.append(tuple((x-point[0],y-point[1]) for x,y in (first,second)))
    stair_supports, valid_stairs = [], []
    for outline, spiral in dimension_stairs or ():
        try:
            local = _local_curve(outline, point)
        except (ValueError, TypeError, OverflowError):
            continue
        valid_stairs.append((outline, spiral))
        virtual.append(local)
        if spiral:
            stair_supports.extend((arc.dxf.center.x, arc.dxf.center.y, arc.dxf.radius)
                                  for arc in _primitives([local]) if arc.dxftype() == "ARC")

    if dimension_stairs is not None:
        dimension_stairs[:] = valid_stairs
    from .annotations import unit_factor
    join_tolerance = JOIN_TOLERANCE_M / unit_factor(document)
    try:
        rows = _trace(virtual, point, join_tolerance=join_tolerance)
    except ValueError as exc:
        if str(exc) == _NO_REGION:
            for bounds, message, _may_ignore in issues:
                if _overlaps(bounds, (point[0], point[1], point[0], point[1])):
                    raise ValueError(message) from exc
        raise
    if len(rows) > 4096:
        raise ValueError(_COMPLEX)
    from .roomgeometry import room_boundary_geometry
    # Validate the actual circular result, not the approximate graph chords.
    geometry = room_boundary_geometry([(x, y) for x, y, _ in rows],
                                      [bulge for _, _, bulge in rows])
    if not geometry.contains((0, 0), strict=True):
        raise ValueError(_ON_BOUNDARY)
    # Validate both the unsimplified and simplified ring. Preserve circular
    # edges and fall back to the original valid geometry if simplification
    # would affect containment or introduce a self-intersection.
    if not any(geometry.bulges):
        corners = simplify_straight_ring(geometry.points, join_tolerance)
        if len(corners) != len(geometry.points):
            try:
                simplified = room_boundary_geometry(corners)
            except ValueError:
                pass
            else:
                if simplified.contains((0, 0), strict=True):
                    geometry = simplified
    stair_arcs = set()
    if stair_supports and any(geometry.bulges):
        from core.dimassoc import _bulge_arc

        for i, bulge in enumerate(geometry.bulges):
            if bulge:
                a, b = geometry.points[i], geometry.points[(i + 1) % len(geometry.points)]
                circle = _bulge_arc(a, b, bulge)[:3]
                if any(_same_support(circle, support, 1e-8) for support in stair_supports):
                    stair_arcs.add(i)
    result = RoomBoundary(tuple((x + point[0], y + point[1]) for x, y in geometry.points),
                          tuple(geometry.bulges), frozenset(stair_arcs))
    outline = LWPolyline.new()
    outline.set_points([(x, y, b) for (x, y), b in zip(result.points, result.bulges)], format="xyb")
    outline.closed = True
    bounds = _bounds([outline])
    for issue_bounds, message, may_ignore in issues:
        if _overlaps(bounds, issue_bounds):
            if may_ignore and _box_strictly_inside(issue_bounds, geometry, point):
                continue
            raise ValueError(message)
    return result


def add_room_at_point(document, point, label="Estancia", metres_per_unit=1.0, text_height=None):
    """Prepare the same associated polygon/label operation as manual rooms."""
    boundary = room_boundary_at(document, point, include_petos=True)
    return actions.add_room(document, boundary.points, label=label,
                            metres_per_unit=metres_per_unit, text_height=text_height,
                            bulges=boundary.bulges, label_point=_point(point))
