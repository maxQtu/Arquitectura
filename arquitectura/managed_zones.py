# SPDX-License-Identifier: GPL-3.0-or-later
"""Relative floor zones for the single level schedule."""
from .textos import _t
from dataclasses import asdict, replace
import hashlib
import json

from .facade_setup import read_managed_setup
from .level_zones import APPID, level_for, read_zones
from .project_levels import project_from_managed_setup


def managed_zones(document):
    if APPID not in document.doc.appids:return ()
    return tuple(zone for zone in read_zones(document) if zone.offset_m is not None)


def validate_managed_zone(document, zone, setup=None):
    if len(zone.name)>36:raise ValueError('El nombre de la zona admite hasta 36 caracteres.')
    setup=read_managed_setup(document) if setup is None else setup
    project=project_from_managed_setup(document,setup) if setup else None
    base=level_for(project,zone.level_id)
    if base is None or base.kind=='roof' or base.reference!=zone.scope.reference or base.reference is None:
        raise ValueError(_t('La zona «{a0}» depende de su planta y del DXF original. Elimina o reasigna la zona antes de cambiar esa planta.', a0=zone.name))
    _zone_level(base,zone)


def _zone_level(base,zone):
    return replace(base,id=f'zone-{zone.handle}',name=f'{base.name} · {zone.name}',kind='floor',reference=None,
                   elevation_m=base.elevation_m+zone.offset_m,height_m=base.height_m-zone.offset_m)


def zone_signature(document,handles):
    zones=managed_zones(document)
    setup=read_managed_setup(document) if zones else None
    if setup is None or tuple(handles)!=setup.reference_handles:return None
    from .level_zones import scope_status
    for zone in zones:
        if scope_status(document,zone.scope)!='Disponible':
            raise ValueError(_t('«{a0}»: cambió el emplazamiento. Revisa la zona en el Gestor de niveles.', a0=zone.name))
    data=json.dumps([asdict(zone) for zone in zones],sort_keys=True,allow_nan=False)
    return ['managed-zones-v1',hashlib.sha256(data.encode('ascii')).hexdigest()]


def load_zoned_building(document,sources,*,include_unzoned=False):
    """Use actual slab depths, retaining the shared source-DXF plan axes."""
    zones=managed_zones(document)
    setup=read_managed_setup(document) if zones or include_unzoned else None
    if setup is None or tuple(s.key for s in sources)!=setup.reference_handles:return None
    from .annotations import unit_factor
    from .independent_views import Building, _read_slices
    from .level_connections import Settings
    from .level_zones import Resolver, scope_for
    from .wall_top import resolve_placed

    depths=[source.slab_depth_m for source in sources]
    if not setup.ground_index and not sources[0].slabs:depths[0]=0.
    base_project=project_from_managed_setup(document,setup,depths=depths)
    levels=[]; mapped=[]; parents={}
    for zone in zones:
        validate_managed_zone(document,zone,setup)
        level=_zone_level(level_for(base_project,zone.level_id),zone)
        levels.append(level)
        mapped.append(replace(zone,level_id=level.id))
        parents[level.id]=zone.level_id
    project=replace(base_project,levels=base_project.levels+tuple(levels))
    scopes=tuple(scope_for(document,handle) for handle in setup.reference_handles)
    result=[];notes=[]
    for scope in scopes:
        resolver=Resolver(document,scope,project=project,zones=mapped,overrides=())
        data,warnings=_read_slices(document,scope,project,settings=Settings(enabled=True,adjust_common=False),
                                  resolver=resolver,managed_parents=parents)
        result.extend(data);notes.extend(warnings)
    if not result:raise ValueError('No hay elementos arquitectónicos asignados a niveles.')
    occupied={source.level.id for source in result}
    notes.extend(f'«{level.name}»: no hay elementos arquitectónicos dentro del perímetro.'
                 for level in levels if level.id not in occupied)
    result.sort(key=lambda source:(source.base_m,source.level.id,source.scope.key))
    result=resolve_placed(result,base_project,parents=parents)
    return Building(project,tuple(result),scopes,[unit_factor(document),zone_signature(document,setup.reference_handles)],tuple(dict.fromkeys(notes)))
