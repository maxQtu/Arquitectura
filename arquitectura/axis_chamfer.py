# SPDX-License-Identifier: GPL-3.0-or-later
"""Chamfer two authoritative straight wall axes without editing projection geometry."""
from __future__ import annotations
from .textos import _t
import math
from core.editmath import sided_chamfer, chamfer_angle_distance
from .axis_walls import AxisWall


def chamfer_axes(first,pick1,second,pick2,d1,d2,*,trim=True,tolerance=1e-7):
    if first.wall_id==second.wall_id:
        raise ValueError('Selecciona dos muros distintos')
    if not isinstance(first,AxisWall) or not isinstance(second,AxisWall):
        raise ValueError('CHAMFER de muros curvos no disponible todavia')
    if first.layer!=second.layer or abs(first.thickness-second.thickness)>tolerance:
        raise ValueError('CHAMFER necesita muros del mismo espesor y capa')
    d1,d2=float(d1),float(d2)
    if not all(math.isfinite(d) and d>=0 for d in (d1,d2)):
        raise ValueError('Distancia de chaflan no valida')
    if not trim and d1==d2==0:
        raise ValueError('CHAMFER radio 0 sin recorte no modifica los muros')
    seg=lambda w:(*w.start,*w.end)
    result=sided_chamfer(seg(first),pick1,seg(second),pick2,d1,d2)
    if isinstance(result,str):
        raise ValueError(_t('Chaflan no valido: ')+result)
    corner,c1,c2,far1,far2=result
    if any(not math.isfinite(v) for p in (corner,c1,c2,far1,far2) for v in p):
        raise ValueError('Geometria fuera de rango')
    bevel=None
    if math.dist(c1,c2)>max(tolerance,1e-8):
        bevel=(c1,c2)
        AxisWall('validation',c1,c2,first.thickness,first.layer, height_m=first.height_m, next_slab=first.next_slab)
    if not trim:
        return None,None,bevel
    def retained(old,far,tangent):
        a,b=(far,tangent) if math.dist(old.start,far)<math.dist(old.end,far) else (tangent,far)
        if math.dist(a,b)<=max(tolerance,1e-8):
            raise ValueError('CHAMFER deja un tramo de muro demasiado corto')
        return AxisWall(old.wall_id,a,b,old.thickness,old.layer,
                        old.color,old.linetype,old.lineweight, height_m=old.height_m, next_slab=old.next_slab)
    return retained(first,far1,c1),retained(second,far2,c2),bevel


def chamfer_distances(first,pick1,second,pick2,length,angle):
    length=float(length); angle=float(angle)
    if not all(math.isfinite(v) for v in (length,angle)) or length<0 or not 0<angle<180:
        raise ValueError('Longitud o angulo de chaflan no valido')
    seg=lambda w:(*w.start,*w.end)
    d2=chamfer_angle_distance(seg(first),pick1,seg(second),pick2,length,angle)
    if d2 is None or not math.isfinite(d2) or d2<0:
        raise ValueError('Angulo de chaflan no valido para estos muros')
    return length,d2
