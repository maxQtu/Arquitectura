# SPDX-License-Identifier: GPL-3.0-or-later
"""Offset a user-drawn path into two native, mitered wall faces.

Only the newly drawn chain is joined. Existing drawing geometry is never
reconstructed from old metadata, nor changed by a global cleanup pass.
"""
from __future__ import annotations

import math

from .geometry import point2, positive, _segments_intersect


def chain_faces(points, thickness, *, side=1, centered=False, closed=False):
    """Return ``[((first_start, first_end), (second_start, second_end)), ...]``.

    The original path is the first face unless ``centered`` is true. Corners
    are intersections of the offset supporting lines, at any ordinary angle.
    Self intersections, reversed or collapsed offsets and excessive miters
    are rejected instead of producing misleading architectural geometry.
    """
    path = [point2(point) for point in points]
    thickness = positive(thickness, "Wall thickness")
    if side not in (-1, 1):
        raise ValueError("Wall side must be 1 or -1.")
    if closed and len(path) > 1 and path[-1] == path[0]:
        path.pop()
    if len(path) < (3 if closed else 2):
        raise ValueError("Choose more path points before finishing the chain.")
    if len(path) > 100:
        raise ValueError("A chain supports at most 100 path points in this version.")
    origin = path[0]
    path = [(x - origin[0], y - origin[1]) for x, y in path]
    span = max(thickness, *(abs(c) for p in path for c in p))
    if not math.isfinite(span) or not math.isfinite(span * span):
        raise ValueError("Wall coordinates exceed the supported numeric range.")
    tol = max(span * 1e-10, 1e-12)
    count = len(path) if closed else len(path) - 1
    directions, normals = [], []
    for index in range(count):
        a, b = path[index], path[(index + 1) % len(path)]
        length = math.dist(a, b)
        if length <= tol:
            raise ValueError("Wall path segments must have nonzero length.")
        direction = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        directions.append(direction)
        normals.append((-direction[1], direction[0]))

    def offset(distance):
        out = []
        for index, point in enumerate(path):
            if not closed and index in (0, len(path) - 1):
                n = normals[0 if index == 0 else -1]
                delta = (distance * n[0], distance * n[1])
            else:
                previous = (index - 1) % count
                following = index % count
                before, after = directions[previous], directions[following]
                dot = before[0] * after[0] + before[1] * after[1]
                if 1 + dot < 1e-8:
                    raise ValueError("A wall chain cannot reverse over itself.")
                n0, n1 = normals[previous], normals[following]
                delta = (distance * (n0[0] + n1[0]) / (1 + dot),
                         distance * (n0[1] + n1[1]) / (1 + dot))
                if math.hypot(*delta) > 10 * thickness:
                    raise ValueError("This corner is too acute for a safe wall miter.")
            out.append((point[0] + delta[0], point[1] + delta[1]))
        return out

    distances = (-side * thickness / 2, side * thickness / 2) if centered else (0, side * thickness)
    faces = [offset(distance) for distance in distances]
    all_segments = []
    for face in faces:
        segments = [(face[i], face[(i + 1) % len(face)]) for i in range(count)]
        for index, (a, b) in enumerate(segments):
            u = directions[index]
            if (b[0] - a[0]) * u[0] + (b[1] - a[1]) * u[1] <= tol:
                raise ValueError("The wall thickness collapses a chain segment.")
            for other in range(index + 1, count):
                if other == index + 1 or (closed and index == 0 and other == count - 1):
                    continue
                if _segments_intersect(a, b, *segments[other], tol):
                    raise ValueError("Wall chain faces cannot cross or touch themselves.")
        all_segments.append(segments)
    for first in all_segments[0]:
        for second in all_segments[1]:
            if _segments_intersect(*first, *second, tol):
                raise ValueError("The two wall chain faces cross; reduce thickness or change the path.")

    def world(segment):
        return tuple((p[0] + origin[0], p[1] + origin[1]) for p in segment)

    return [(world(first), world(second))
            for first, second in zip(*all_segments)]




def chain_faces_by_axis(points, thickness, modes, *, closed=False):
    """Walls with a *fixed insertion axis for each completed path segment*.

    ``modes`` is recorded on each click, not read from the current Tab mode.
    At a corner, adjacent face supporting lines meet at their miter.  The
    common/reference path is unchanged, including when modes differ.
    """
    path = [point2(point) for point in points]
    if closed and len(path) > 1 and path[0] == path[-1]:
        path.pop()
    count = len(path) if closed else len(path) - 1
    if count < (3 if closed else 1) or len(modes) != count:
        raise ValueError("A wall alignment is required for every segment.")
    if any(mode not in (0, 1, 2) for mode in modes):
        raise ValueError("Unknown wall insertion reference.")
    thickness = positive(thickness, "Wall thickness")
    # Preserve the original robust implementation for ordinary paths.
    if len(set(modes)) == 1:
        mode = modes[0]
        return chain_faces(path, thickness, side=-1 if mode == 2 else 1,
                           centered=mode == 1, closed=closed)
    # Validate the insertion path and its tight corners before computing
    # offsets with different alignment per segment.
    chain_faces(path, thickness, side=1, centered=True, closed=closed)
    origin = path[0]
    path = [(x-origin[0], y-origin[1]) for x, y in path]
    normals, directions = [], []
    for i in range(count):
        a, b = path[i], path[(i+1) % len(path)]
        length = math.dist(a, b)
        if length < 1e-10:
            raise ValueError("A wall segment cannot have zero length.")
        u = ((b[0]-a[0])/length, (b[1]-a[1])/length)
        directions.append(u)
        normals.append((-u[1], u[0]))
    offsets = [((0., thickness) if mode == 0 else
                (-thickness/2, thickness/2) if mode == 1 else
                (-thickness, 0.)) for mode in modes]
    ends = [[None, None] for _ in range(count)]
    starts = [[None, None] for _ in range(count)]
    for i in range(count):
        a, b = path[i], path[(i+1) % len(path)]
        n = normals[i]
        for face in (0,1):
            offset = offsets[i][face]
            starts[i][face] = (a[0]+n[0]*offset, a[1]+n[1]*offset)
            ends[i][face] = (b[0]+n[0]*offset, b[1]+n[1]*offset)
    for j in range(count if closed else count-1):
        nxt = (j+1) % count
        pivot = path[nxt]
        before, after = directions[j], directions[nxt]
        cross = before[0]*after[1] - before[1]*after[0]
        dot = before[0]*after[0] + before[1]*after[1]
        if dot < -0.999999:
            raise ValueError("A wall chain cannot reverse over itself.")
        if abs(cross) <= 1e-8:
            if offsets[j] != offsets[nxt]:
                # A straight continuation has no miter intersection.  Do
                # not silently create disconnected wall faces.
                raise ValueError(
                    "Changing the wall axis on a straight line requires a corner; "
                    "finish this wall and start a new chain at that point.")
            # Same offsets and a straight continuation: no adjustment.
            continue
        for face in (0,1):
            a = ends[j][face]
            b = starts[nxt][face]
            delta = (b[0]-a[0], b[1]-a[1])
            t = (delta[0]*after[1] - delta[1]*after[0]) / cross
            intersection = (a[0]+before[0]*t, a[1]+before[1]*t)
            if math.dist(intersection, pivot) > 10*thickness:
                raise ValueError("This corner is too acute for a safe wall miter.")
            ends[j][face] = intersection
            starts[nxt][face] = intersection
    result = []
    for i in range(count):
        pair=[]
        for face in (0,1):
            a,b=starts[i][face],ends[i][face]
            if math.dist(a,b) < 1e-10:
                raise ValueError("The wall thickness collapses a chain segment.")
            pair.append(((a[0]+origin[0],a[1]+origin[1]),
                         (b[0]+origin[0],b[1]+origin[1])))
        result.append(tuple(pair))
    return result

def add_parallel_chain(document, points, thickness, *, side=1, centered=False, closed=False):
    from .linework import add_wall_faces

    return add_wall_faces(document, chain_faces(points, thickness, side=side,
                                                centered=centered, closed=closed))
