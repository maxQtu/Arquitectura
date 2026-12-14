# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan footprints for dimensioning catalogue stairs."""

import math

from ezdxf.entities import LWPolyline

from .intelligent_stairs import APPID as MODEL, stair_from_tags
from .spiral_stairs import APPID as SPIRAL, PLAN_APPID as SPIRAL_2D, landing_sides, radial, spiral_data
from .stair_plan import APPID as PLAN, plan_stair_data
from .stair_railings import offset_path


def straight_corners(points, *, remove_backtracking=False, preserve=()):
    """Keep actual corners, not junctions along the same wall face."""
    if len(points) < 3:
        return tuple(points)
    tol = max(1e-10, 4 * max(math.ulp(c) for point in points for c in point))
    corners = list(points)
    while len(corners) >= 3:
        for index, b in enumerate(corners):
            if b in preserve:
                continue
            a, c = corners[index - 1], corners[(index + 1) % len(corners)]
            ux, uy = b[0] - a[0], b[1] - a[1]
            vx, vy = c[0] - b[0], c[1] - b[1]
            before, after = math.hypot(ux, uy), math.hypot(vx, vy)
            if (min(before, after) <= tol or
                (abs(ux * vy - uy * vx) <= tol * max(before, after)
                 and (remove_backtracking or ux * vx + uy * vy >= 0))):
                corners.pop(index)
                break
        else:
            break
    return tuple(corners)


def _spiral_vertices(spiral):
    settings = spiral.settings
    angles = spiral.angles
    end = angles[-2] if spiral.landing else angles[-1]
    start = max(0., angles[-1] - math.tau)
    sweep = end - start
    direction = settings.direction
    radius = settings.radius_m / spiral.factor
    arc_start = spiral.bearing + direction * start
    count = max(2, math.ceil(sweep / math.pi))
    step = direction * sweep / count
    bulge = math.tan(step / 4)
    vertices = [(*radial(radius, arc_start + i * step), bulge) for i in range(count)]
    if not spiral.landing and math.isclose(sweep, math.tau, abs_tol=1e-9):
        return vertices
    if spiral.landing:
        outside, inside = landing_sides(settings, spiral.bearing, spiral.landing, angles, spiral.factor)
        vertices.extend((*p, 0.) for p in (outside[0], outside[1], inside[1]))
    else:
        vertices.append((*radial(radius, arc_start + count * step), 0.))
    # The centre lies inside the post. Suppress the internal tread/post
    # joints and close the footprint of the sector around it.
    if not spiral.landing or angles[-1] < math.tau - 1e-9:
        vertices.append((0., 0., 0.))
    return vertices


def stair_dimension_outline(insert):
    """Return a detached closed footprint, and whether it is a spiral."""
    if insert.dxftype() != 'INSERT':
        return None, False
    block = insert.block()
    if block is None:
        return None, False
    record = block.block_record
    spiral = record.has_xdata(SPIRAL) or record.has_xdata(SPIRAL_2D)
    if spiral:
        vertices = _spiral_vertices(spiral_data(insert.doc, insert))
    else:
        if record.has_xdata(PLAN):
            model, _, _ = plan_stair_data(insert, record)
        elif record.has_xdata(MODEL):
            model = stair_from_tags(insert, record.get_xdata(MODEL))
        else:
            return None, False
        route = (model.route[0][0], *(b for _, b in model.route))
        left = offset_path(route, model.width / 2)
        right = offset_path(route, -model.width / 2)
        points = straight_corners(left + right[::-1], remove_backtracking=True)
        if len(points) < 3:
            return None, False
        vertices = [(*p, 0.) for p in points]

    outline = LWPolyline.new()
    outline.set_points(vertices, format='xyb')
    outline.closed = True
    outline.transform(insert.matrix44())
    return outline, spiral
