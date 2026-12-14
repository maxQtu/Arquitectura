# SPDX-License-Identifier: GPL-3.0-or-later
"""Three-point walls represented by two concentric native DXF ARC entities.

The supplied points describe one face.  Its companion lies at a constant
radial offset, on the inner or outer side chosen by the user.  The drawing's
ARC geometry remains authoritative after ordinary CAD edits.
"""
from __future__ import annotations

import math
import uuid

from ezdxf.entities import Arc

from . import actions
from .geometry import point2
from .linework import _NativeCommand, _epsilon, _length, _side, _tag


def _point(value):
    try:
        if isinstance(value[0], bool) or isinstance(value[1], bool):
            raise ValueError("A point needs two finite coordinates.")
        result = point2(value)
        if len(value) > 2:
            try:
                z = float(value[2])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("Curved wall points must lie in the XY plane (Z = 0).") from exc
            if not math.isfinite(z) or abs(z) > 1e-9:
                raise ValueError("Curved wall points must lie in the XY plane (Z = 0).")
    except (TypeError, IndexError, KeyError, OverflowError) as exc:
        raise ValueError("A point needs two finite coordinates.") from exc
    return result


def arc_geometry(start, end, middle):
    """Return the circular arc from ``start`` through ``middle`` to ``end``.

    Input order matches the tool: start, end, then an intermediate point on
    the arc.  The returned angles are DXF's counterclockwise angles; their
    endpoints are swapped when necessary to include the intermediate point.
    ``sweep`` is positive degrees and may exceed 180 degrees.
    """
    start, end, middle = _point(start), _point(end), _point(middle)
    lengths = (math.dist(start, end), math.dist(start, middle), math.dist(end, middle))
    span = max(lengths)
    if not math.isfinite(span):
        raise ValueError("Curved wall geometry exceeds the supported numeric range.")
    epsilon = _epsilon((start, end, middle), span)
    if min(lengths) <= epsilon:
        raise ValueError("A curved wall needs three different points.")

    # Translate before calculating squared lengths, then normalise. Squaring
    # survey coordinates directly loses the small differences that define
    # the circle, and squaring unusually large local lengths can overflow.
    bx, by = (end[0] - start[0]) / span, (end[1] - start[1]) / span
    mx, my = (middle[0] - start[0]) / span, (middle[1] - start[1]) / span
    cross = bx * my - by * mx
    # Twice triangle area / longest side is its smallest altitude.
    if abs(cross) * span <= epsilon:
        raise ValueError("The intermediate point must not lie on the straight line between the endpoints.")
    b2, m2 = bx * bx + by * by, mx * mx + my * my
    denominator = 2 * cross
    relative_x = ((b2 * my - m2 * by) / denominator) * span
    relative_y = ((bx * m2 - mx * b2) / denominator) * span
    center = start[0] + relative_x, start[1] + relative_y
    radius = math.hypot(relative_x, relative_y)
    if (not math.isfinite(radius) or radius <= 0
            or not all(math.isfinite(c + sign * radius)
                       for c in center for sign in (-1, 1))):
        raise ValueError("Curved wall geometry exceeds the supported numeric range.")
    epsilon = max(epsilon, radius * 5e-14)

    # Use translated vectors for the angles as well. In a shallow arc the
    # circle center can be far from the supplied points.
    def angle(point):
        x = (point[0] - start[0]) - relative_x
        y = (point[1] - start[1]) - relative_y
        return math.degrees(math.atan2(y, x)) % 360.0

    first, last, between = angle(start), angle(end), angle(middle)
    if (between - first) % 360.0 > (last - first) % 360.0:
        first, last = last, first
    sweep = (last - first) % 360.0
    if not 0 < (between - first) % 360.0 < sweep < 360.0:
        raise ValueError("Curved wall geometry exceeds the supported numeric range.")

    # The native ARC must be able to represent all three supplied points at
    # the working precision, not merely a finite theoretical circumcircle.
    for point in (start, middle, end):
        radians = math.radians(angle(point))
        represented = (center[0] + radius * math.cos(radians),
                       center[1] + radius * math.sin(radians))
        if math.dist(point, represented) > epsilon * 4:
            raise ValueError("Curved wall geometry exceeds the supported numeric range.")
    return {"center": center, "radius": radius,
            "start_angle": first, "end_angle": last, "sweep": sweep,
            "epsilon": epsilon}


def curved_wall_geometry(start, end, middle, thickness, side=1):
    """Two circular faces; ``side=1`` grows outward, ``-1`` inward.

    No resources or DXF objects are created here, so this function can be
    used directly by the cursor preview.
    """
    reference = arc_geometry(start, end, middle)
    thickness = _length(thickness, "Wall thickness")
    side = _side(side)
    radius = reference["radius"] + side * thickness
    if side == -1 and radius <= reference["epsilon"]:
        raise ValueError("The wall thickness must be smaller than the radius on the inner side.")
    if not math.isfinite(radius):
        raise ValueError("Curved wall geometry exceeds the supported numeric range.")
    if thickness <= reference["epsilon"] or radius == reference["radius"]:
        raise ValueError("The wall thickness is too small at this drawing scale.")
    if not all(math.isfinite(c + sign * radius)
               for c in reference["center"] for sign in (-1, 1)):
        raise ValueError("Curved wall geometry exceeds the supported numeric range.")
    companion = {**reference, "radius": radius}
    return reference, companion


def add_curved_wall(document, start, end, middle, thickness, side=1):
    """Create two native ARC faces as one undoable Model-space operation."""
    actions._check_modelspace(document)
    geometry = curved_wall_geometry(start, end, middle, thickness, side)
    wall_id = uuid.uuid4().hex
    faces = []
    for index, face in enumerate(geometry):
        arc = Arc.new(dxfattribs={
            "layer": actions.LAYERS["wall"][0],
            "center": face["center"], "radius": face["radius"],
            "start_angle": face["start_angle"], "end_angle": face["end_angle"],
        })
        _tag(arc, {"schema": 2, "type": "curved_face", "wall_id": wall_id, "face": index})
        faces.append(arc)
    command = _NativeCommand(document, "Curved wall", (), faces, ("wall",), faces=faces)
    command.touches_blocks = False
    return command
