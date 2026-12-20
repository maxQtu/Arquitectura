# SPDX-License-Identifier: GPL-3.0-or-later
"""Fillet between authoritative straight wall axes; never edit projected faces."""
from __future__ import annotations
from .textos import _t
import math
from core.editmath import sided_fillet
from .axis_walls import AxisWall, CurvedAxisWall


def fillet_axes(first, pick1, second, pick2, radius, *, trim=True, tolerance=1e-7):
    """Return (updated straight axes, optional exact circular connecting axis).

    Native FILLET works on individual DXF LINEs.  A projected wall has dozens
    of those; using its face segments would corrupt the wall at the next regen.
    """
    if first.wall_id == second.wall_id:
        raise ValueError('Selecciona dos muros diferentes')
    if not isinstance(first, AxisWall) or not isinstance(second, AxisWall):
        raise ValueError('FILLET de ejes curvos existentes no disponible todavia')
    if first.layer != second.layer:
        raise ValueError('FILLET necesita muros de la misma capa')
    if radius > 0 and abs(first.thickness-second.thickness)>tolerance:
        raise ValueError('FILLET con radio positivo necesita muros de igual espesor')
    radius=float(radius)
    if not math.isfinite(radius) or radius < 0:
        raise ValueError('Radio de FILLET no valido')
    seg=lambda w:(*w.start,*w.end)
    result=sided_fillet(seg(first),pick1,seg(second),pick2,radius)
    if isinstance(result,str):
        raise ValueError(_t('Ejes paralelos o radio demasiado grande: ')+result)
    corner,t1,t2,center,far1,far2,_=result
    if any(not math.isfinite(v) for p in (corner,t1,t2,far1,far2) for v in p):
        raise ValueError('Geometria fuera de rango')
    def retained(old,far,tangent):
        a,b=(far,tangent) if math.dist(old.start,far)<math.dist(old.end,far) else (tangent,far)
        if math.dist(a,b)<=max(1e-8,tolerance):
            raise ValueError('FILLET deja un tramo de muro demasiado corto')
        return AxisWall(old.wall_id,a,b,old.thickness,old.layer,old.color,old.linetype,old.lineweight, height_m=old.height_m, next_slab=old.next_slab)
    rounded=None
    if center is not None:
        a0=math.degrees(math.atan2(t1[1]-center[1],t1[0]-center[0]))
        a1=math.degrees(math.atan2(t2[1]-center[1],t2[0]-center[0]))
        sweep=(a1-a0)%360
        if sweep>180:
            a0,a1=a1,a0
            sweep=360-sweep
        if sweep <= 1e-6:
            raise ValueError('Arco tangente degenerado')
        rounded=(center,radius,a0,sweep)
        CurvedAxisWall('validation',center,radius,a0,sweep,first.thickness,first.layer, height_m=first.height_m, next_slab=first.next_slab)
    if not trim:
        if rounded is None:
            raise ValueError('FILLET radio 0 con No trim no modifica los muros')
        return None,None,rounded
    return retained(first,far1,t1),retained(second,far2,t2),rounded
