# SPDX-License-Identifier: GPL-3.0-or-later
"""Three-point curved, solid scale arrow; model-space CAD SOLIDs, never HATCH.

Point order in the user interface is start -> arrow tip -> point on the arc.
The middle point determines the side and sweep, including major (>180 deg) arcs.
"""
from __future__ import annotations

import math

from ezdxf.entities import Solid

from .arrowesc import (
    ARROW_LENGTH_MM, ARROW_HALF_WIDTH_MM, ARROW_SHAFT_HALF_WIDTH_MM,
    AddScaleArrowCommand, _paper_units, _point,
)

_TWOPI = math.tau


def three_point_arc(start, end, middle):
    """Return (center, radius, start_angle, sweep, direction) through 3 points.

    Direction is +1 (CCW) or -1 (CW) for the directed path start ->
    middle -> end.  Reject ill-conditioned/collinear circles rather than
    writing a huge or misleading curve into the drawing.
    """
    a, b, m = _point(start), _point(end), _point(middle)
    px, py = m[0] - a[0], m[1] - a[1]
    qx, qy = b[0] - a[0], b[1] - a[1]
    lp, lq = math.hypot(px, py), math.hypot(qx, qy)
    if min(lp, lq, math.hypot(b[0] - m[0], b[1] - m[1])) <= 1e-9:
        raise ValueError("The arc requires three different points.")
    cross = px * qy - py * qx
    if not math.isfinite(cross) or abs(cross) <= 1e-5 * lp * lq:
        raise ValueError("The three arc points must not be collinear.")
    pp, qq = px * px + py * py, qx * qx + qy * qy
    cx = a[0] + (pp * qy - qq * py) / (2.0 * cross)
    cy = a[1] + (qq * px - pp * qx) / (2.0 * cross)
    radius = math.hypot(a[0] - cx, a[1] - cy)
    if not all(math.isfinite(v) for v in (cx, cy, radius)) or radius <= 1e-9:
        raise ValueError("The selected points do not define a valid arc.")
    begin = math.atan2(a[1] - cy, a[0] - cx)
    halfway = math.atan2(m[1] - cy, m[0] - cx)
    finish = math.atan2(b[1] - cy, b[0] - cx)
    direction = 1 if cross > 0 else -1
    if direction == 1:
        sweep = (finish - begin) % _TWOPI
        progress = (halfway - begin) % _TWOPI
    else:
        sweep = (begin - finish) % _TWOPI
        progress = (begin - halfway) % _TWOPI
    if not (1e-9 < progress < sweep < _TWOPI):
        raise ValueError("The point on the arc is not between its ends.")
    return (cx, cy), radius, begin, sweep, direction


def curved_filled_arrow_shapes(document, start, end, middle):
    """Return shaft SOLID quads and triangular tip in DXF vertex order.

    The shaft is a chain of narrow solid quadrilaterals approximating the
    two concentric arc boundaries with a visually smooth curve.  Its tip is
    a separate SOLID, oriented along the tangent at the final point.
    """
    center, radius, begin, sweep, direction = three_point_arc(start, end, middle)
    arc_length = radius * sweep
    # The same nominal paper dimensions as ARCHSCALEARROWFILLED.  Limit
    # arrowhead length/width for extremely short or tightly curved arcs.
    head_length = min(_paper_units(document, ARROW_LENGTH_MM),
                      arc_length * 0.45, radius * 0.80)
    half_head = min(_paper_units(document, ARROW_HALF_WIDTH_MM),
                    arc_length * 0.35, radius * 0.35)
    half_shaft = min(_paper_units(document, ARROW_SHAFT_HALF_WIDTH_MM),
                     half_head / 3.0, radius * 0.20)
    if not all(math.isfinite(v) and v > 0 for v in
               (head_length, half_head, half_shaft)):
        raise ValueError("The curved arrow dimensions are invalid.")
    shaft_sweep = sweep - head_length / radius
    if shaft_sweep <= 1e-9:
        raise ValueError("The curved arrow is too short.")

    # Limit the sagitta to 0.08 printed mm and model segment length to
    # 1.5 printed mm, with a practical performance ceiling for long arcs.
    sagitta = max(_paper_units(document, 0.08), 1e-12)
    max_chord = max(_paper_units(document, 1.5), 1e-12)
    if sagitta >= radius:
        sagitta_angle = shaft_sweep
    else:
        sagitta_angle = 2 * math.acos(max(-1.0, min(1.0, 1 - sagitta / radius)))
    segments = min(256, max(8, math.ceil(shaft_sweep / max(sagitta_angle, 1e-9)),
                             math.ceil(radius * shaft_sweep / max_chord)))

    def sides(angle):
        ca, sa = math.cos(angle), math.sin(angle)
        px, py = center[0] + radius * ca, center[1] + radius * sa
        # Left normal of the path tangent.  For counterclockwise travel it
        # faces inward, for clockwise travel outward.
        nx, ny = -direction * ca, -direction * sa
        return ((px + nx * half_shaft, py + ny * half_shaft),
                (px - nx * half_shaft, py - ny * half_shaft))

    samples = [sides(begin + direction * shaft_sweep * i / segments)
               for i in range(segments + 1)]
    quads = tuple((samples[i][0], samples[i][1],
                   samples[i + 1][0], samples[i + 1][1])
                  for i in range(segments))

    back_angle = begin + direction * shaft_sweep
    ux, uy = math.cos(back_angle), math.sin(back_angle)
    back = (center[0] + radius * ux, center[1] + radius * uy)
    nx, ny = -direction * ux, -direction * uy
    head_left = (back[0] + nx * half_head, back[1] + ny * half_head)
    head_right = (back[0] - nx * half_head, back[1] - ny * half_head)
    tip = _point(end)
    head = (head_left, tip, head_right, head_right)
    return quads, head


def curved_filled_arrow_entities(document, start, end, middle):
    """Detached SOLIDs, suitable for live preview and reversible command."""
    quads, head = curved_filled_arrow_shapes(document, start, end, middle)
    return tuple(Solid.new(dxfattribs={
        'vtx0': quad[0], 'vtx1': quad[1],
        'vtx2': quad[2], 'vtx3': quad[3],
    }) for quad in (*quads, head))


def curved_filled_arrow_outline(document, start, end, middle):
    """Clean fallback preview for hosts without preview_entities support."""
    quads, head = curved_filled_arrow_shapes(document, start, end, middle)
    segments = [(quads[0][0], quads[0][1])]
    for quad in quads:
        segments.extend(((quad[0], quad[2]), (quad[1], quad[3])))
    segments.extend(((quads[-1][2], head[0]),
                     (quads[-1][3], head[2]),
                     (head[0], head[1]), (head[2], head[1])))
    return segments


class AddCurvedFilledScaleArrowCommand(AddScaleArrowCommand):
    """Reuse the proven scale-arrow layer, DXF, undo and redo machinery."""
    name = "Curved filled scale arrow"

    def __init__(self, document, start, end, middle):
        self._middle = _point(middle)
        super().__init__(document, start, end)

    def _make_entities(self, document, start, end):
        return curved_filled_arrow_entities(document, start, end, self._middle)
