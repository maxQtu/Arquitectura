# SPDX-License-Identifier: GPL-3.0-or-later
"""Validated JOIN of contiguous straight axes or coaxial circular wall arcs."""
from __future__ import annotations
import math
from .axis_walls import AxisWall, CurvedAxisWall, compatible_heights


def _joined_curved(walls, tolerance):
    """Union CCW circular intervals; exactly one uncovered circular gap is required.

    Work in modulo-360 space to preserve continuity across the 0/360 seam.
    A complete circle cannot be represented by CurvedAxisWall (sweep < 360).
    """
    first = walls[0]
    angular_tol = math.degrees(tolerance / first.radius)
    for wall in walls[1:]:
        if (math.dist(wall.center, first.center) > tolerance
                or abs(wall.radius - first.radius) > tolerance):
            raise ValueError('JOIN curvo requiere el mismo centro y radio')

    intervals = []
    for wall in walls:
        start = wall.start_angle % 360.0
        end = start + wall.sweep
        if end > 360.0:
            intervals.append((start, 360.0))
            intervals.append((0.0, end - 360.0))
        else:
            intervals.append((start, end))
    intervals.sort()
    merged = []
    for a, b in intervals:
        if merged and a <= merged[-1][1] + angular_tol:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))

    # Count uncovered sectors, including the circular seam, independently of
    # input order and of where the first wall starts.
    gaps = []
    for index, (_, end) in enumerate(merged):
        next_start = (merged[index + 1][0] if index + 1 < len(merged)
                      else merged[0][0] + 360.0)
        if next_start - end > angular_tol:
            gaps.append((end, next_start))
    if len(gaps) != 1:
        if not gaps:
            raise ValueError('JOIN no admite un circulo completo o casi completo')
        raise ValueError('Hay un hueco entre arcos; JOIN no lo cerrara')
    gap_end = gaps[0][1]
    gap_angle = gaps[0][1] - gaps[0][0]
    sweep = 360.0 - gap_angle
    if not (angular_tol < sweep < 360.0 - angular_tol):
        raise ValueError('JOIN generaria un arco degenerado o completo')
    return CurvedAxisWall(first.wall_id, first.center, first.radius,
                          gap_end % 360.0, sweep, first.thickness, first.layer,
                          first.color, first.linetype, first.lineweight, height_m=first.height_m, next_slab=first.next_slab)



def tangent_pair(walls, *, tolerance=1e-7):
    """Validate a tangent line/arc shared endpoint; never flatten the arc.

    Mixed JOIN is an associative connection between *two* authoritative
    axes, rather than a fictitious single line or circle.
    """
    walls=tuple(walls)
    if len(walls)!=2 or {type(w) for w in walls}!={AxisWall, CurvedAxisWall}:
        raise ValueError('JOIN mixto requiere un muro recto y uno curvo')
    compatible_heights(walls)
    line=next(w for w in walls if isinstance(w,AxisWall))
    arc=next(w for w in walls if isinstance(w,CurvedAxisWall))
    if line.layer!=arc.layer or abs(line.thickness-arc.thickness)>tolerance:
        raise ValueError('JOIN mixto requiere mismo espesor y capa')
    vx=line.end[0]-line.start[0]; vy=line.end[1]-line.start[1]
    length=math.hypot(vx,vy)
    for a in (arc.start,arc.end):
        for b in (line.start,line.end):
            if math.dist(a,b)>tolerance: continue
            rx=(a[0]-arc.center[0])/arc.radius
            ry=(a[1]-arc.center[1])/arc.radius
            # A line tangent to the circle is perpendicular to the radius.
            if abs(vx*rx+vy*ry)<=tolerance*max(1.0,length):
                return tuple(sorted((line.wall_id,arc.wall_id)))
    raise ValueError('JOIN mixto requiere extremos coincidentes y tangencia real')

def connected_pair(walls, *, tolerance=1e-7):
    """Validate a stored wall connection: tangent line/arc or endpoint line/line.

    CHAMFER joins two straight axes through a diagonal; it is a rigid
    architectural connection, not a claim of geometric tangency.
    """
    walls=tuple(walls)
    if len(walls)!=2 or walls[0].wall_id==walls[1].wall_id:
        raise ValueError('Conexion de muros invalida')
    compatible_heights(walls)
    if all(isinstance(w,AxisWall) for w in walls):
        a,b=walls
        if a.layer!=b.layer or abs(a.thickness-b.thickness)>tolerance:
            raise ValueError('Conexion recta requiere mismo espesor y capa')
        if not any(math.dist(x,y)<=tolerance for x in (a.start,a.end)
                   for y in (b.start,b.end)):
            raise ValueError('Conexion recta requiere extremos coincidentes')
        return tuple(sorted((a.wall_id,b.wall_id)))
    return tangent_pair(walls,tolerance=tolerance)


def joined_axis(walls, *, tolerance=1e-7):
    """Return one authoritative wall axis; never bridge a gap or a corner."""
    walls = tuple(walls)
    if len(walls) < 2:
        raise ValueError('JOIN necesita al menos dos muros')
    compatible_heights(walls)
    first = walls[0]
    if len({w.wall_id for w in walls}) != len(walls):
        raise ValueError('Seleccion repetida del mismo muro')
    if any(w.layer != first.layer or abs(w.thickness - first.thickness) > tolerance
           for w in walls[1:]):
        raise ValueError('JOIN requiere el mismo espesor y la misma capa')
    if all(isinstance(w, CurvedAxisWall) for w in walls):
        return _joined_curved(walls, tolerance)
    if not all(isinstance(w, AxisWall) for w in walls):
        raise ValueError('JOIN no mezcla ejes rectos y curvos')
    sx, sy = first.start
    dx, dy = (first.end[0] - sx, first.end[1] - sy)
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length

    def project(p):
        x, y = p[0] - sx, p[1] - sy
        if abs(x * uy - y * ux) > tolerance:
            raise ValueError('Los ejes de los muros no son colineales')
        return x * ux + y * uy

    intervals = []
    for w in walls:
        a, b = project(w.start), project(w.end)
        intervals.append((min(a, b), max(a, b)))
    intervals.sort()
    right = intervals[0][1]
    for a, b in intervals[1:]:
        if a > right + tolerance:
            raise ValueError('Hay un hueco entre muros; JOIN no lo cerrara')
        right = max(right, b)
    left = intervals[0][0]
    if right - left <= tolerance:
        raise ValueError('JOIN generaria un muro de longitud nula')
    start = (sx + left * ux, sy + left * uy)
    end = (sx + right * ux, sy + right * uy)
    return AxisWall(first.wall_id, start, end, first.thickness, first.layer,
                    first.color, first.linetype, first.lineweight, height_m=first.height_m, next_slab=first.next_slab)


def prepare_native_join(doc, entities):
    from .axis_scene_dxf import read_scene, selected_axis_ids
    scene = read_scene(doc)
    ids = selected_axis_ids(scene, entities)
    if len(ids) < 2:
        raise ValueError('Selecciona al menos dos muros inteligentes diferentes')
    walls=[scene.get(k) for k in ids]
    if len(ids)==2 and {type(w) for w in walls}=={AxisWall, CurvedAxisWall}:
        tangent_pair(walls,tolerance=scene.tolerance)
        return ids, None
    joined = joined_axis(walls, tolerance=scene.tolerance)
    return ids, joined
