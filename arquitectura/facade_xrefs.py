# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only developed facade sources in attached references."""
from dataclasses import replace
import math
from .axis_scene import WallScene
from .axis_walls import AxisWall, scaled_layers
from .axis_scene_dxf import (read_scene, is_axis_projection, projection_wall_id,
                             projection_opening_id, selected_axis_ids)
from .nested_xrefs import _resolved_key
from .roomdetect import _visible


def _transform(point, matrices):
    p = (point[0], point[1], 0.0)
    for matrix in matrices:
        p = matrix.transform(p)
    return float(p[0]), float(p[1])


def _similarity(matrices):
    o, x, y = (_transform(p, matrices) for p in ((0, 0), (1, 0), (0, 1)))
    u = (x[0]-o[0], x[1]-o[1]); v = (y[0]-o[0], y[1]-o[1])
    a, b = math.hypot(*u), math.hypot(*v)
    if min(a,b) <= 1e-10 or abs(a-b) > 1e-7*max(a,b) or abs(u[0]*v[0]+u[1]*v[1]) > 1e-7*a*b:
        raise ValueError('El alzado de XREF requiere escala uniforme en planta.')
    return a, 1 if u[0]*v[1]-u[1]*v[0]>0 else -1


def transformed_scene(source, matrices):
    scale, sign = _similarity(matrices)
    walls = [replace(w, start=_transform(w.start, matrices), end=_transform(w.end, matrices),
                     thickness=w.thickness*scale, layers=scaled_layers(w.layers, scale), start_skew=w.start_skew*scale*sign,
                     end_skew=w.end_skew*scale*sign)
             for w in source.walls if isinstance(w, AxisWall)]
    scene = WallScene(walls, tolerance=max(source.tolerance*scale, 1e-7))
    ids = {w.wall_id for w in walls}
    scene.openings = {k:replace(o, width=o.width*scale) for k,o in source.openings.items()
                      if o.wall_id in ids}
    return scene


def _distance(p,a,b):
    d = (b[0]-a[0],b[1]-a[1]); l = d[0]**2+d[1]**2
    t = max(0., min(1., ((p[0]-a[0])*d[0]+(p[1]-a[1])*d[1])/l)) if l else 0.
    return math.hypot(p[0]-a[0]-t*d[0], p[1]-a[1]-t*d[1])


def _sources(owner, insert, matrices=(), chain=(), visited=frozenset(), depth=0):
    from core import xrefs
    if depth > 8 or not xrefs.is_xref_insert(insert) or not _visible(owner.doc, insert):
        return
    block = insert.doc.blocks.get(insert.dxf.name)
    if block is None or (depth and xrefs.is_overlay(block)):
        return
    key = _resolved_key(owner, block)
    if key in visited:
        return
    child = xrefs.referenced_for_insert(owner, insert)
    if child is None:
        return
    matrices = (insert.matrix44(),) + matrices
    chain = chain + ((str(insert.dxf.handle), key),)
    model = child.doc.modelspace()
    source = read_scene(child.doc)
    if source.walls:
        yield chain, source, matrices, model
    for entity in model.query('INSERT'):
        yield from _sources(child, entity, matrices, chain, visited | {key}, depth+1)


def pick_xref_wall(document, insert, point, tolerance):
    """Resolve a clicked real contour in the picked INSERT, never its bbox."""
    candidates = []
    for key, source, matrices, model in _sources(document, insert):
        for entity in model.query('LINE'):
            if not _visible(model.doc, entity) or not is_axis_projection(entity) or projection_opening_id(entity):
                continue
            distance = _distance(point, _transform(entity.dxf.start, matrices),
                                 _transform(entity.dxf.end, matrices))
            if distance > tolerance:
                continue
            try:
                ids = (projection_wall_id(entity),) if projection_wall_id(entity) else selected_axis_ids(source, (entity,))
                if len(ids) != 1 or not isinstance(source.get(ids[0]), AxisWall):
                    continue
            except (ValueError, KeyError):
                continue
            candidates.append((distance,key,ids[0],source,matrices))
    if not candidates:
        raise ValueError('Selecciona una cara de un muro inteligente recto de la XREF.')
    candidates.sort(key=lambda c:c[0])
    best = candidates[0]
    if any(c[1:3]!=best[1:3] and abs(c[0]-best[0]) <= max(tolerance*0.02,1e-8) for c in candidates[1:]):
        raise ValueError('Muro ambiguo en XREF; selecciona otra cara.')
    return best[1], best[2], transformed_scene(best[3], best[4])
