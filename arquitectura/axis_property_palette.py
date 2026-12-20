# SPDX-License-Identifier: GPL-3.0-or-later
"""Plugin API v2 native Properties palette rows for axis-first walls.

Only the architecture-specific section writes logical axis metadata. Ordinary
CAD entities continue to use the host's built-in property editors.
"""
from __future__ import annotations
from .textos import _t

from core.plugins import Row
from .axis_scene_dxf import read_scene, is_axis_projection, projection_wall_id
from .axis_commands import AxisWallPropertyFieldChange
from .tools_axis_properties import LINEWEIGHTS


def wall_property_sections(ctx, entities):
    document = ctx.document
    if not document or not entities:
        return []
    # Mixed CAD/wall selections must keep the native palette unchanged.
    if not all(is_axis_projection(e) for e in entities):
        return []
    try:
        scene = read_scene(document.doc)
        ids = []
        valid_ids = {w.wall_id for w in scene.walls}
        for entity in entities:
            wall_id = projection_wall_id(entity)
            if wall_id is None or wall_id not in valid_ids:
                return []
            if wall_id not in ids:
                ids.append(wall_id)
        if not ids:
            return []
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        ctx.echo(_t('Arquitectura: propiedades no disponibles: {a0}', a0=exc))
        return []

    def get(prop):
        # Logical properties for each selected projection; IngeCAD's native
        # palette shows *varies* whenever the selected walls disagree.
        return lambda entity: getattr(scene.get(projection_wall_id(entity)), prop)

    def apply(prop, value):
        try:
            # One host command for the whole logical selection, regardless
            # of how many DXF faces were highlighted for each wall.
            ctx.execute(AxisWallPropertyFieldChange(document, ids, prop, value))
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            ctx.echo(_t('Arquitectura: propiedad no modificada: {a0}', a0=exc))

    layers = sorted((x.dxf.name for x in document.doc.layers), key=str.casefold)
    for wall_id in ids:
        if scene.get(wall_id).layer not in layers:
            layers.append(scene.get(wall_id).layer)
    types = sorted((x.dxf.name for x in document.doc.linetypes), key=str.casefold)
    for wall_id in ids:
        if scene.get(wall_id).linetype not in types:
            types.append(scene.get(wall_id).linetype)
    type_items = [(name, name) for name in ['BYLAYER', 'BYBLOCK'] +
                  [name for name in types if name.upper() not in ('BYLAYER', 'BYBLOCK')]]
    colors = [('Por capa (ByLayer)', 256), ('Por bloque (ByBlock)', 0)] + [
        (f'ACI {i}', i) for i in range(1, 256)]
    weights = [({'-1':'Por capa (ByLayer)', '-2':'Por bloque (ByBlock)',
                 '-3':'Predeterminado'}.get(str(i),f'{i/100:.2f} mm'), i)
               for i in LINEWEIGHTS]
    return [('Muro inteligente (Arquitectura)', [
        Row('Espesor del muro', 'num', get('thickness'), lambda v: apply('thickness', v)),
        Row('Capa del muro', 'combo', get('layer'), lambda v: apply('layer', v), [(v,v) for v in layers]),
        Row('Color del muro', 'combo', get('color'), lambda v: apply('color', v), colors),
        Row('Tipo de línea del muro', 'combo', get('linetype'), lambda v: apply('linetype', v), type_items),
        Row('Grosor de línea del muro', 'combo', get('lineweight'), lambda v: apply('lineweight', v), weights),
    ])]
