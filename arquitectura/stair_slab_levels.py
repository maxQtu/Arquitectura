# SPDX-License-Identifier: GPL-3.0-or-later
"""Resolve the stair's local rise from the same slab surfaces as wall bases."""
from .textos import _t
from dataclasses import replace

from .intelligent_stairs import add, mul, unit
from .wall_slab_support import Support


def start_landing(stair,factor):
    start,forward=map(stair.point,stair.route[0])
    return start,add(start,mul(unit(forward,start),.001/factor))


def resolve(source,stair,factor,base,holes=None,*,floor_rise=0.):
    """Return a view-only stair and its base, preserving nominal metadata."""
    if not stair.uses_slab_levels:
        return stair,base
    nominal_rise=floor_rise or stair.rise_m
    if stair.slab_start and not stair.local_rise and nominal_rise<=0.:
        return stair,base
    if holes is None:
        holes=getattr(source,'holes',getattr(source,'slab_openings',()))
    support=Support(source.slabs,holes,factor,base)

    def at_landing(point,outside):
        point,outside=mul(point,factor),mul(outside,factor)
        surfaces=support.surfaces_at(outside) or support.surfaces_at(point)
        return max((surface.z(point) for surface in surfaces),default=base)

    low=at_landing(*start_landing(stair,factor))
    if stair.local_rise:
        backward,end=map(stair.point,stair.route[-1])
        high=at_landing(end,add(end,mul(unit(backward,end),.001/factor)))
    else:
        high=base+nominal_rise
    rise=high-low
    if not .001<=rise<=30.:
        mode='entre desniveles' if stair.local_rise else 'hasta la planta superior'
        raise ValueError(_t('{a0}: escalera {a1} sin ascenso {a2}. Revisa las cotas del arranque y del desembarco.', a0=source.name, a1=stair.handle, a2=mode))
    return replace(stair,rise_m=rise),low
