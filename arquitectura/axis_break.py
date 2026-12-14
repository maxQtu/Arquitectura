# SPDX-License-Identifier: GPL-3.0-or-later
"""BREAK of authoritative straight and circular axes, never disposable faces."""
from __future__ import annotations
import math
from .axis_walls import AxisWall, CurvedAxisWall
from .axis_scene_dxf import read_scene, selected_axis_ids


def break_axis(wall, first, second, *, tolerance=1e-7):
    """Return surviving centreline spans, rejecting out-of-range picks.

    The host picks points on the *visible face*, not the centreline; orthogonal
    projection is deliberate.  Same point splits into two adjacent logical
    walls; two distinct points remove the enclosed interval.
    """
    if isinstance(wall, CurvedAxisWall):
        # A click is generally on one of the displayed concentric faces, so
        # derive the angle from the centre instead of checking the radius.
        def parameter(point):
            x, y = float(point[0]), float(point[1])
            if not math.isfinite(x) or not math.isfinite(y):
                raise ValueError('Punto de corte no valido')
            dx, dy = x - wall.center[0], y - wall.center[1]
            if math.hypot(dx, dy) <= tolerance:
                raise ValueError('El centro del arco no es un punto de corte')
            angle = math.degrees(math.atan2(dy, dx))
            delta = (angle - wall.start_angle) % 360.0
            angular_tol = min(1e-5, math.degrees(tolerance / wall.radius))
            if delta > wall.sweep + angular_tol:
                # Snap microscopic rounding at the initial endpoint, but do
                # not silently wrap a click in the missing circle sector.
                if delta >= 360.0 - angular_tol:
                    delta = 0.0
                else:
                    raise ValueError('Corte fuera del arco del muro')
            return max(0.0, min(wall.sweep, delta))

        a1, a2 = sorted((parameter(first), parameter(second)))
        angle_tol = min(1e-5, math.degrees(tolerance / wall.radius))
        if abs(a2 - a1) <= angle_tol and (a1 <= angle_tol or
                                            a1 >= wall.sweep - angle_tol):
            raise ValueError('El punto de ruptura debe ser interior al muro')
        remaining = []
        if a1 > angle_tol:
            remaining.append((wall.start_angle, a1))
        if wall.sweep - a2 > angle_tol:
            remaining.append((wall.start_angle + a2, wall.sweep - a2))
        if not remaining:
            raise ValueError('BREAK eliminaria el muro completo: use ERASE')
        return tuple(remaining)
    if not isinstance(wall, AxisWall):
        raise ValueError('Tipo de eje no compatible con BREAK')
    a,b=wall.start,wall.end
    vx,vy=b[0]-a[0],b[1]-a[1]
    denom=vx*vx+vy*vy
    def parameter(point):
        x,y=float(point[0]),float(point[1])
        if not math.isfinite(x) or not math.isfinite(y):
            raise ValueError('Punto de corte no valido')
        t=((x-a[0])*vx+(y-a[1])*vy)/denom
        if t < -tolerance or t > 1+tolerance:
            raise ValueError('Corte fuera del eje del muro')
        return max(0.,min(1.,t))
    t1,t2=sorted((parameter(first),parameter(second)))
    if t1 <= tolerance or t2 >= 1-tolerance:
        # Endpoints are allowed as trimming limits, but at least one
        # nondegenerate fragment must survive.
        pass
    def p(t):return (a[0]+vx*t,a[1]+vy*t)
    remaining=[]
    if t1 > tolerance:remaining.append((a,p(t1)))
    if t2 < 1-tolerance:remaining.append((p(t2),b))
    if not remaining:
        raise ValueError('BREAK eliminaria el muro completo: use ERASE')
    if abs(t2-t1)<=tolerance and (t1<=tolerance or t1>=1-tolerance):
        raise ValueError('El punto de ruptura debe ser interior al muro')
    return tuple(remaining)


def prepare_native_break(doc, entity, first, second):
    scene=read_scene(doc)
    ids=selected_axis_ids(scene,[entity])
    if len(ids)!=1:raise ValueError('No se identifica un unico muro')
    wall=scene.get(ids[0])
    return wall.wall_id,break_axis(wall,first,second)
