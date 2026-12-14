# SPDX-License-Identifier: GPL-3.0-or-later
"""Native LENGTHEN for authoritative straight and circular wall axes.

The pick selects which endpoint moves. Returns new line endpoints or the
(new start_angle, new sweep) of a circular arc, never projected DXF pieces.
"""
from __future__ import annotations
import math
from .axis_walls import AxisWall, CurvedAxisWall

_EPS = 1e-8

def lengthen_axis(wall, pick, mode, value, *, new_end=None):
    if not isinstance(wall, (AxisWall, CurvedAxisWall)):
        raise ValueError('Muro no soportado')
    if not all(math.isfinite(float(x)) for x in pick[:2]):
        raise ValueError('Punto de seleccion no valido')
    if mode not in ('DE', 'DEA', 'P', 'T', 'TA', 'DY'):
        raise ValueError('Modo LENGTHEN no soportado')
    curved = isinstance(wall, CurvedAxisWall)
    old_length = math.radians(wall.sweep)*wall.radius if curved else math.dist(wall.start, wall.end)
    p0, p1 = wall.start, wall.end
    at_start = math.dist(pick[:2], p0) < math.dist(pick[:2], p1)
    if mode == 'DY':
        if new_end is None or not all(math.isfinite(float(x)) for x in new_end[:2]):
            raise ValueError('Punto final no valido')
        if not curved:
            start, end = (tuple(new_end[:2]), wall.end) if at_start else (wall.start, tuple(new_end[:2]))
            if math.dist(start,end) <= _EPS:
                raise ValueError('La longitud debe ser positiva')
            return start,end,False
        dx = new_end[0]-wall.center[0]
        dy = new_end[1]-wall.center[1]
        if math.hypot(dx,dy) <= _EPS:
            raise ValueError('El punto no puede coincidir con el centro')
        angle = math.degrees(math.atan2(dy,dx))
        if at_start:
            sweep = (wall.start_angle + wall.sweep - angle) % 360.0
            new_start = (wall.start_angle+wall.sweep-sweep)
        else:
            sweep = (angle-wall.start_angle) % 360.0
            new_start = wall.start_angle
        if not _EPS < sweep < 360-_EPS:
            raise ValueError('Barrido del arco fuera de rango')
        return new_start,sweep,True
    if not math.isfinite(float(value)):
        raise ValueError('Longitud no valida')
    if mode in ('DEA','TA') and not curved:
        raise ValueError('La opcion Angulo solo corresponde a arcos')
    if mode == 'DE':
        desired = old_length + value
    elif mode == 'DEA':
        desired = old_length + math.radians(value)*wall.radius
    elif mode == 'P':
        desired = old_length*value/100.0
    elif mode == 'T':
        desired = value
    else: # TA
        desired = math.radians(value)*wall.radius
    if desired <= _EPS:
        raise ValueError('La longitud resultante debe ser positiva')
    if curved:
        sweep = math.degrees(desired/wall.radius)
        if sweep >= 360-_EPS:
            raise ValueError('El barrido no puede llegar a 360 grados')
        start = wall.start_angle + (wall.sweep-sweep if at_start else 0)
        return start,sweep,True
    dx = (wall.end[0]-wall.start[0])/old_length
    dy = (wall.end[1]-wall.start[1])/old_length
    if at_start:
        start = (wall.end[0]-desired*dx,wall.end[1]-desired*dy)
        return start,wall.end,False
    return wall.start,(wall.start[0]+desired*dx,wall.start[1]+desired*dy),False
