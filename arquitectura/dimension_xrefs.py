# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only, on-demand access to the planar curves of placed drawings.

Use the source DXF's entities and metadata rather than flattened rendering
geometry. This preserves exact circular curves and carpentry classification.
No external drawing is edited and no callback is installed.
"""
from __future__ import annotations

import math
from ezdxf.math import Matrix44
from core import xrefs

MAX_DEPTH = 8


def layer_visible(drawing, name):
    if name not in drawing.layers:
        return True
    layer = drawing.layers.get(name)
    return not (layer.is_off() or layer.is_frozen())


def visible(drawing, entity, overrides=()):
    from .roomdetect import _visible
    return _visible(drawing, entity) and all(
        layer_visible(owner, prefix + entity.dxf.get('layer', '0'))
        for owner, prefix in overrides)


def planar_matrix(matrix):
    """Only map XY planes to XY; never silently project tilted/raised XREFs."""
    origin = matrix.transform((0, 0, 0))
    u = matrix.transform_direction((1, 0, 0))
    v = matrix.transform_direction((0, 1, 0))
    if not all(math.isfinite(c) for p in (origin, u, v) for c in p):
        return False
    return (abs(origin.z) <= 1e-9 and abs(u.z) <= 1e-9*max(u.magnitude, 1e-30)
            and abs(v.z) <= 1e-9*max(v.magnitude, 1e-30))


def placed_drawings(owner, insert, *, outer=None, overrides=(), depth=0, visited=frozenset()):
    """Yield (source Document, source-to-host matrix, layer override rules).

    Locked layers are readable. Unloaded/missing attachments, invisible layers,
    nested overlays and cyclic references are not included. Ordinary INSERTs
    are intentionally not exploded: their symbols are not wall boundaries.
    """
    if (depth > MAX_DEPTH or not xrefs.is_xref_insert(insert)
            or insert.dxf.get("handle") in (getattr(owner, "_isolated_hidden", ()) or ())
            or not visible(owner.doc, insert, overrides)):
        return
    block = owner.doc.blocks.get(insert.dxf.name)
    if depth and xrefs.is_overlay(block):
        return
    source = xrefs.referenced_for_insert(owner, insert)
    if source is None or id(source) in visited:
        return
    next_visited = visited | {id(owner), id(source)}
    if source is owner:
        return
    name = insert.dxf.name + '|'
    # Top-level renderer also consults root|layer for nested geometry. Honor
    # both that rule and explicit nested layer names in each owning drawing.
    rules = (*overrides, *((drawing, prefix + name) for drawing, prefix in overrides),
             (owner.doc, name))
    # Stable deduplication keeps deeply nested chains from multiplying rules.
    rules = tuple(dict.fromkeys(rules))
    instances = insert.multi_insert() if insert.mcount > 1 else (insert,)
    for instance in instances:
        try:
            matrix = instance.matrix44()
            if outer is not None:
                matrix = Matrix44.chain(matrix, outer)
            if not planar_matrix(matrix):
                continue
        except (ValueError, TypeError, ArithmeticError, AttributeError):
            continue
        yield source, matrix, rules
        for child in source.doc.modelspace():
            if child.dxftype() != 'INSERT':
                continue
            yield from placed_drawings(source, child, outer=matrix, overrides=rules,
                                       depth=depth+1, visited=next_visited)


def pick_outline(document, point, tolerance, *, insert=None, with_room=False):
    """Find an explicitly picked straight closed polyline inside a placement.

    The native picker returns the entire XREF INSERT. Resolve the real outline
    at the same aperture, not an arbitrary polygon somewhere in that drawing.
    Return host-space vertices; source geometry is never transformed in place.
    """
    from .autodim import closed_vertices
    from .roomdetect import _local_curve, is_carpentry_symbol
    from .stair_dimensions import straight_corners
    from .dimensions import _point
    from .actions import _data

    if point is None or tolerance is None:
        return None
    point = _point(point)
    tolerance = float(tolerance)
    if not math.isfinite(tolerance) or tolerance < 0:
        return None
    tolerance = max(tolerance, 4*max(math.ulp(x) for x in point), 1e-12)
    choices = (insert,) if insert is not None else document.doc.modelspace().query('INSERT')
    best = None
    ambiguous = False
    epsilon = max(tolerance*1e-7, 4*max(math.ulp(x) for x in point))
    for ref in choices:
        for source, matrix, overrides in placed_drawings(document, ref):
            for entity in source.doc.modelspace():
                if entity.dxftype() not in ('LWPOLYLINE', 'POLYLINE'):
                    continue
                if not visible(source.doc, entity, overrides) or is_carpentry_symbol(entity):
                    continue
                try:
                    local = closed_vertices(_local_curve(entity, (0., 0.)))
                    pts = straight_corners(tuple(_point(matrix.transform(p)) for p in local))
                    if len(pts) < 3:
                        continue
                    distance = min(_segment_distance(point, a, b)
                                   for a, b in zip(pts, pts[1:]+pts[:1]))
                except (ValueError, TypeError, ArithmeticError, AttributeError, IndexError):
                    continue
                if distance > tolerance:
                    continue
                if best is None or distance < best[0]-epsilon:
                    best, ambiguous = (distance, pts, (_data(entity) or {}).get("type") == "room"), False
                elif abs(distance-best[0]) <= epsilon and frozenset(pts) != frozenset(best[1]):
                    ambiguous = True
    if ambiguous:
        raise ValueError('Several placed outlines coincide here. Pick an unambiguous edge.')
    return (best[1:] if with_room else best[1]) if best else None


def _segment_distance(p, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    length = math.hypot(dx, dy)
    if not length:
        return math.dist(p, a)
    ux, uy = dx/length, dy/length
    t = min(length, max(0., (p[0]-a[0])*ux+(p[1]-a[1])*uy))
    return math.hypot(p[0]-a[0]-t*ux, p[1]-a[1]-t*uy)
