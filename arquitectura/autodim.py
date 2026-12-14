# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations
import math
from .editing import AtomicCommand
from .geometry import point2
from .dimensions import add_arch_dimension, add_arch_radius_dimension
from .autodim_curves import CircularEdge, circular_runs, projected_arc_edges
from .room_tolerance import JOIN_TOLERANCE_M, MIN_AUTODIM_EDGE_M, nearly_rectangular, simplify_straight_ring


# Physical separation in metres, independent of the drawing units.
DEFAULT_AUTODIM_OFFSET_M = 0.25


def closed_vertices(entity):
    if entity is None or not getattr(entity, 'is_alive', False):
        raise ValueError('Select a closed polyline enclosure.')
    kind = entity.dxftype()
    if kind == 'LWPOLYLINE':
        if not entity.closed:
            raise ValueError('Select a closed polyline enclosure.')
        raw = list(entity.get_points('xyb'))
        if len(raw) < 3:
            raise ValueError('The enclosure needs at least three vertices.')
        if any(abs(float(p[2])) > 1e-12 for p in raw):
            raise ValueError('Automatic dimensioning currently requires straight enclosure sides.')
        return tuple((float(p[0]), float(p[1])) for p in raw)
    if kind == 'POLYLINE' and entity.is_2d_polyline and entity.is_closed:
        if any(abs(float(v.dxf.get('bulge', 0.0))) > 1e-12 for v in entity.vertices):
            raise ValueError('Automatic dimensioning currently requires straight enclosure sides.')
        pts = tuple(point2(v) for v in entity.points_in_wcs())
        if len(pts) < 3:
            raise ValueError('The enclosure needs at least three vertices.')
        return pts
    raise ValueError('Select a closed polyline enclosure.')


def _automatic_dimension_commands_from_points(document, pts, metres_per_unit, offset_m=DEFAULT_AUTODIM_OFFSET_M, *,
                                              bulges=(), outside=False, traced_room=False, skip_arcs=()):
    pts = tuple((float(p[0]), float(p[1])) for p in pts)
    if not any(bulges):
        from .stair_dimensions import straight_corners
        pts = straight_corners(pts)
    if len(pts)<(2 if any(bulges) else 3):raise ValueError('The enclosure needs at least three vertices.')
    origin = pts[0]
    local = [(x - origin[0], y - origin[1]) for x, y in pts]
    area2 = math.fsum(a[0]*b[1]-b[0]*a[1] for a, b in zip(local, local[1:]+local[:1]))
    if not bulges and abs(area2) <= 1e-12:
        raise ValueError('The enclosure has zero area.')
    factor = float(metres_per_unit)
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError('Drawing units are invalid.')
    offset = float(offset_m) / factor * (-1 if outside else 1)
    commands=[]
    edges=tuple(zip(pts, pts[1:]+pts[:1]))
    circles = projected_arc_edges(document, pts, factor) if traced_room else {}
    if any(bulges):
        from core.dimassoc import _bulge_arc
        for i,b in enumerate(bulges):
            if not b:
                continue
            cx,cy,r,start,sweep = _bulge_arc(*edges[i], b)
            # Include the true circular segment in the orientation, rather
            # than choosing an interior side from the polygon of its chords.
            area2 += r*r*(sweep-math.sin(sweep))
            if i not in skip_arcs:
                circles[i]=CircularEdge((cx,cy),r,start,sweep)
            else:
                circles.pop(i,None)
    runs = {indices[0]: arc for indices,arc in circular_runs(circles,len(pts),factor)}
    if len(pts)==4 and not any(bulges) and not circles:
        directions=[(b[0]-a[0], b[1]-a[1]) for a,b in edges]
        lengths=[math.hypot(*v) for v in directions]
        exact_rectangle = min(lengths)>1e-12 and all(
            abs(a[0]*b[0]+a[1]*b[1]) <= 1e-8*l*m
            for a,b,l,m in zip(directions,directions[1:]+directions[:1],lengths,lengths[1:]+lengths[:1]))
        if exact_rectangle or (traced_room and nearly_rectangular(pts, factor)):
            edges=edges[:2]
    for index, (p1,p2) in enumerate(edges):
        if index in circles:
            if index in runs:
                arc=runs[index]
                angle=arc.start+arc.sweep/2
                # The interior is toward the centre for a convex arc, away
                # from it for a concave one. Never cross the centre of a
                # tiny radius when applying the physical 25 cm setback.
                inward=(arc.sweep>0)==(area2>0)
                distance=arc.radius+(-offset if inward else offset)
                if distance<=arc.radius*0.1:
                    distance=arc.radius*0.5
                location=(arc.center[0]+distance*math.cos(angle),
                          arc.center[1]+distance*math.sin(angle))
                commands.append(add_arch_radius_dimension(document,arc.center,arc.radius,location,
                                                          metres_per_unit=factor))
            continue
        if bulges and bulges[index]:
            continue
        dx,dy=p2[0]-p1[0],p2[1]-p1[1]
        length=math.hypot(dx,dy)
        if length <= 1e-12 or (traced_room and length * factor < MIN_AUTODIM_EDGE_M):
            continue
        # CCW polygon: inside is left side. CW: inside is right side.
        if area2 > 0:
            nx,ny=-dy/length,dx/length
        else:
            nx,ny=dy/length,-dx/length
        mid=((p1[0]+p2[0])/2,(p1[1]+p2[1])/2)
        loc=(mid[0]+nx*offset,mid[1]+ny*offset)
        commands.append(add_arch_dimension(document,p1,p2,loc,mode='aligned',metres_per_unit=factor,text_type='normal'))
    if not commands:
        raise ValueError('The enclosure has no dimensionable sides.')
    return commands


def _closed_dimension_boundary(entity):
    """Retain native arc edges when the explicitly chosen enclosure has them."""
    try:
        return closed_vertices(entity), ()
    except ValueError:
        if (entity is None or not getattr(entity, 'is_alive', False)
                or entity.dxftype() not in ('LWPOLYLINE','POLYLINE')):
            raise
        from .roomdetect import _local_curve
        from .roomgeometry import room_boundary_geometry
        outline = _local_curve(entity,(0.,0.))
        if not outline.closed:
            raise ValueError('Select a closed polyline enclosure.')
        rows = list(outline.get_points('xyb'))
        if not any(row[2] for row in rows):
            raise
        geometry = room_boundary_geometry([row[:2] for row in rows], [row[2] for row in rows])
        return geometry.points,geometry.bulges


def automatic_dimension_commands(document, entity, metres_per_unit, offset_m=DEFAULT_AUTODIM_OFFSET_M):
    from .actions import _data
    points, bulges = _closed_dimension_boundary(entity)
    is_room = (_data(entity) or {}).get("type") == "room"
    factor = float(metres_per_unit)
    if is_room and not any(bulges) and math.isfinite(factor) and factor > 0:
        points = simplify_straight_ring(points, JOIN_TOLERANCE_M / factor)
    return _automatic_dimension_commands_from_points(
        document, points, metres_per_unit, offset_m, bulges=bulges, traced_room=is_room)


def automatic_dimensions(document, entity, metres_per_unit, offset_m=DEFAULT_AUTODIM_OFFSET_M):
    return AtomicCommand('Automatic Architecture dimensions', automatic_dimension_commands(document,entity,metres_per_unit,offset_m))



def automatic_exterior_dimensions(document, entity, metres_per_unit, offset_m=DEFAULT_AUTODIM_OFFSET_M, *,
                                  point=None, tolerance=None):
    """Dimension the exterior of a selected closed native or straight placed contour.

    This is explicit 2D drafting, never a building envelope inference.
    Native circular edges are retained in selected closed polylines.
    """
    from .roomdetect import _local_curve, _visible, is_carpentry_symbol
    from .stair_dimensions import straight_corners
    from core import xrefs
    from .special_autodim import pick, commands
    special=pick(document,entity,point,tolerance)
    if special is not None:
        return AtomicCommand("Exterior Architecture dimensions",commands(document,special,metres_per_unit,offset_m))
    if entity is None or xrefs.is_xref_insert(entity):
        from .dimension_xrefs import pick_outline
        picked = pick_outline(document, point, tolerance, insert=entity, with_room=True)
        if picked is not None:
            points, is_room = picked
            return AtomicCommand('Exterior Architecture dimensions',
                                 _automatic_dimension_commands_from_points(
                                     document,points,metres_per_unit,offset_m,outside=True,traced_room=is_room))
    if (entity is None or not _visible(document.doc, entity) or entity.doc is not document.doc
            or entity.dxf.get('owner') != document.doc.modelspace().block_record_handle
            or is_carpentry_symbol(entity)
            or entity.dxftype() not in ('LWPOLYLINE','POLYLINE')):
        raise ValueError('Select a visible straight closed outline in Model space or a placed drawing.')
    try:
        outline = _local_curve(entity,(0.,0.))
        vertices, bulges = _closed_dimension_boundary(outline)
        pts = vertices if any(bulges) else straight_corners(vertices)
    except ValueError as exc:
        raise ValueError('Select a visible closed outline in Model space or a placed drawing.') from exc
    if len(pts)<(2 if any(bulges) else 3):
        raise ValueError('Select a visible closed outline in Model space or a placed drawing.')
    return AtomicCommand('Exterior Architecture dimensions',
                         _automatic_dimension_commands_from_points(
                             document,pts,metres_per_unit,offset_m,bulges=bulges,outside=True))

def _stair_commands(document, outline, spiral, metres_per_unit, offset_m):
    from .roomdetect import _local_curve
    from .stair_dimensions import straight_corners

    outline = _local_curve(outline, (0., 0.))
    if not spiral:
        return _automatic_dimension_commands_from_points(
            document, straight_corners(tuple(outline.get_points("xy"))),
            metres_per_unit, offset_m, outside=True)

    from ezdxf.math import BoundingBox2d
    from .annotations import metres_per_unit as dimension_units
    from .roomdetect import _primitives

    bounds = BoundingBox2d()
    for edge in _primitives([outline]):
        if edge.dxftype() == "ARC":
            arc_bounds = edge.construction_tool().bounding_box
            bounds.extend((arc_bounds.extmin, arc_bounds.extmax))
        else:
            bounds.extend((edge.dxf.start, edge.dxf.end))
    x0, y0 = bounds.extmin
    x1, y1 = bounds.extmax
    offset = offset_m / dimension_units(document, metres_per_unit)
    # Overall plan width and depth. The extreme points can lie on the arc
    # or the straight landing, depending on the insertion angle.
    return [
        add_arch_dimension(document, (x0, y0), (x1, y0), ((x0 + x1) / 2, y0 - offset),
                           metres_per_unit=metres_per_unit),
        add_arch_dimension(document, (x0, y0), (x0, y1), (x0 - offset, (y0 + y1) / 2),
                           metres_per_unit=metres_per_unit),
    ]


def automatic_dimensions_at_point(document, point, metres_per_unit, offset_m=DEFAULT_AUTODIM_OFFSET_M, *,
                                  entity=None, tolerance=None):
    from ezdxf.math.transformtools import NonUniformScalingError
    from .roomdetect import _local_curve, _visible, is_carpentry_symbol, room_boundary_at
    from .roomgeometry import room_boundary_geometry
    from .stair_dimensions import stair_dimension_outline, straight_corners

    from core import xrefs
    from .special_autodim import pick, commands as special_commands
    special=pick(document,entity,point,tolerance)
    if special is not None:
        return AtomicCommand("Automatic Architecture dimensions",special_commands(document,special,metres_per_unit,offset_m))
    if entity is not None and xrefs.is_xref_insert(entity):
        from .dimension_xrefs import pick_outline
        picked = pick_outline(document, point, tolerance, insert=entity, with_room=True)
        if picked is not None:
            points, is_room = picked
            return AtomicCommand('Automatic Architecture dimensions',
                                 _automatic_dimension_commands_from_points(
                                     document,points,metres_per_unit,offset_m,traced_room=is_room))

    if entity is not None and _visible(document.doc, entity) and not is_carpentry_symbol(entity):
        try:
            outline, spiral = stair_dimension_outline(entity)
        except NonUniformScalingError:
            outline = None
        if outline is not None:
            return AtomicCommand('Automatic Architecture dimensions',
                                 _stair_commands(document, outline, spiral, metres_per_unit, offset_m))
        try:
            _closed_dimension_boundary(entity)
        except ValueError:
            pass
        else:
            return automatic_dimensions(document, entity, metres_per_unit, offset_m)

    stair_outlines = []
    boundary = room_boundary_at(document, point, ignore_pillars=True,
                                dimension_stairs=stair_outlines, include_petos=True)
    stair_footprints = []
    for outline, spiral in reversed(stair_outlines):
        rows = list(_local_curve(outline, (0., 0.)).get_points("xyb"))
        try:
            footprint = room_boundary_geometry([row[:2] for row in rows], [row[2] for row in rows])
        except ValueError:
            continue
        if footprint.contains(point):
            return AtomicCommand('Automatic Architecture dimensions',
                                 _stair_commands(document, outline, spiral, metres_per_unit, offset_m))
        stair_footprints.append((outline, spiral, footprint))

    curved = {i for i, bulge in enumerate(boundary.bulges) if abs(bulge) > 1e-12}
    points = boundary.points
    endpoints = {points[index] for i in curved for index in (i, (i + 1) % len(points))}
    arc_bulges = {points[i]: boundary.bulges[i] for i in curved}
    stair_points = {points[i] for i in boundary.stair_arcs}
    corners = straight_corners(points, preserve=endpoints)
    commands = _automatic_dimension_commands_from_points(
        document, corners, metres_per_unit, offset_m,
        bulges=tuple(arc_bulges.get(p, 0.) for p in corners) if curved else (),
        traced_room=True, skip_arcs={i for i,p in enumerate(corners) if p in stair_points},
    )
    if stair_footprints:
        enclosure = room_boundary_geometry(boundary.points, boundary.bulges)
        for outline, spiral, footprint in stair_footprints:
            if enclosure.contains_outline(footprint.points, footprint.bulges):
                commands.extend(_stair_commands(document, outline, spiral, metres_per_unit, offset_m))
    return AtomicCommand('Automatic Architecture dimensions', commands)
