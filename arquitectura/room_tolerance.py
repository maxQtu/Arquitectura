# SPDX-License-Identifier: GPL-3.0-or-later
"""Physical, deliberately small tolerances for derived room geometry.

These are not drafting/snap tolerances and never move source DXF entities.
The wider rectangle criterion only chooses how many dimensions to draw.
"""
from __future__ import annotations

import math

JOIN_TOLERANCE_M = 0.00001       # 0.01 mm: graph joints and redundant vertices
RECTANGLE_DEVIATION_M = 0.002    # 2 mm: approximate orthogonality for annotation only
MIN_AUTODIM_EDGE_M = 0.001       # 1 mm: do not label microscopic residual sides


def simplify_straight_ring(points, tolerance):
    """Remove only nearly collinear, forward-running vertices of a closed ring.

    Every original vertex between the retained ends must still lie within
    tolerance of the replacement segment. This prevents accumulating error
    by repeatedly simplifying a long chain. Never remove the last three
    vertices, and never move a retained vertex.
    """
    points = tuple(points)
    if len(points) <= 3 or tolerance <= 0:
        return points
    kept = list(range(len(points)))
    n = len(points)
    while len(kept) > 3:
        for k, i in enumerate(kept):
            prev, nxt = kept[k - 1], kept[(k + 1) % len(kept)]
            a, b, c = points[prev], points[i], points[nxt]
            dx, dy = c[0] - a[0], c[1] - a[1]
            length = math.hypot(dx, dy)
            if length <= tolerance:
                continue
            ux, uy = dx / length, dy / length
            # No backtracking around a genuine corner or narrow recess.
            if ((b[0]-a[0])*ux + (b[1]-a[1])*uy < 0 or
                (c[0]-b[0])*ux + (c[1]-b[1])*uy < 0):
                continue
            last_station = 0.0
            valid = True
            j = (prev + 1) % n
            while j != nxt:
                x, y = points[j][0] - a[0], points[j][1] - a[1]
                station = x*ux + y*uy
                deviation = abs(x*uy - y*ux)
                if (station < last_station - tolerance or station > length + tolerance
                        or math.hypot(deviation, max(0., -station, station-length)) > tolerance):
                    valid = False
                    break
                last_station = max(last_station, station)
                j = (j + 1) % n
            if valid:
                kept.pop(k)
                break
        else:
            break
    return tuple(points[i] for i in kept)


def nearly_rectangular(points, metres_per_unit):
    """Four actual sides with opposite lengths and corner errors <= 2 mm.

    Test both adjacent projections, not just an angle: a long wall with a
    meaningful taper is not silently treated as a rectangle. No rectification
    of the measured endpoints takes place.
    """
    if len(points) != 4:
        return False
    tolerance = RECTANGLE_DEVIATION_M / metres_per_unit
    edges = [(b[0]-a[0], b[1]-a[1]) for a,b in zip(points, points[1:]+points[:1])]
    lengths = [math.hypot(*v) for v in edges]
    if min(lengths) <= 10 * tolerance:
        return False
    if any(abs(lengths[i]-lengths[i+2]) > tolerance for i in (0,1)):
        return False
    for i, (a,b) in enumerate(zip(edges, edges[1:]+edges[:1])):
        dot = abs(a[0]*b[0]+a[1]*b[1])
        if dot / min(lengths[i], lengths[(i+1)%4]) > tolerance:
            return False
    # Exclude folded/self-crossing quads; all turns must have the same sign.
    turns = [a[0]*b[1]-a[1]*b[0] for a,b in zip(edges, edges[1:]+edges[:1])]
    return all(t > 0 for t in turns) or all(t < 0 for t in turns)
