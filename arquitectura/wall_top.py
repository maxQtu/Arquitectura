# SPDX-License-Identifier: GPL-3.0-or-later
"""Slab destination stored on a wall and resolved against its level stack."""
from .textos import _t
from dataclasses import replace

SLAB_TARGETS = ('Forjado inmediato', 'Forjado siguiente (doble altura)')


def slab_option(text):
    return text.strip().lstrip('_').casefold() in ('f', 'forjado')


def _resolved(source, height):
    if height is None:
        raise ValueError(_t('{a0}: hay un muro de doble altura sin forjado de destino. Revisa los dos niveles superiores en el Gestor de niveles.', a0=source.name))
    if not .1 <= height <= 50.:
        raise ValueError(_t('{a0}: la altura hasta el forjado de destino debe estar entre 0,10 y 50 m.', a0=source.name))
    return replace(source, walls=tuple(replace(wall, height_m=height) if wall.next_slab else wall
                                       for wall in source.walls))


def resolve_stacked(sources):
    """Use the same actual slab depths and clear heights as the view stack."""
    out = list(sources)
    for index, source in enumerate(out):
        if not any(wall.next_slab for wall in source.walls):
            continue
        height = None
        if index+2 < len(sources) and source.roof is None and sources[index+1].roof is None:
            middle = sources[index+1]
            height = source.height_m + middle.slab_depth_m + middle.height_m
        out[index] = _resolved(source, height)
    return out


def resolve_placed(sources, project, *, parents=None):
    """Resolve by elevation and block in the independent-level view model."""
    depths = {}
    for source in sources:
        depth = source.slab_depth_m
        depths[source.level.id] = max(depth, depths.get(source.level.id, depth))
    out = []
    for source in sources:
        if any(wall.next_slab for wall in source.walls):
            origin=source.level
            if parents and origin.id in parents:
                origin=next(level for level in project.levels if level.id==parents[origin.id])
            destinations = []
            for block in origin.blocks:
                higher = [level for level in project.for_block(block)
                          if level.elevation_m > origin.elevation_m + 1e-8]
                targets = [level for level in higher if level.elevation_m > higher[0].elevation_m + 1e-8]
                if not targets or (len(targets)>1 and targets[1].elevation_m-targets[0].elevation_m < 1e-8):
                    destinations.clear()
                    break
                target = targets[0]
                destinations.append(target.elevation_m-depths.get(target.id,target.slab_m)-source.base_m)
            height = destinations[0] if destinations and max(destinations)-min(destinations) < 1e-8 else None
            source = _resolved(source,height)
        out.append(source)
    return out
