# SPDX-License-Identifier: GPL-3.0-or-later
"""Cuadro de superficies de falsos techos, por planta y tipo.

Lee los techos del dibujo y de las plantas emplazadas como referencia
(XREF), agrupa por planta/nivel y tipo, con subtotal por planta y, si
hay varias plantas, sumatorio total por tipo y total general.  Con una
sola planta el cuadro es simple, sin repetir totales.
"""
from dataclasses import dataclass
import json
import math

from core.commands import Command

from . import actions, annotations
from .annotations import metres_per_unit, text_height
from .ceilings import KINDS, LABELS, read_ceilings, refresh_pillar_holes
from .textos import _t

APPID = 'INGECAD_ARQ_CEILING_TABLE'
TITLE = 'CUADRO DE SUPERFICIES DE FALSOS TECHOS'
TITLE_HEIGHT_FACTOR = 5.0 / 3.0


def _group_name(document, ceiling):
    if ceiling.level_name:
        return ceiling.level_name
    try:
        from .tools_ceilings import level_name_at
        name = level_name_at(document, ceiling.centroid)
    except Exception:
        name = None
    return name or _t('Planta')


def collect(document):
    """[(planta, {tipo: m²}), ...] en orden de nivel si hay proyecto."""
    factor = metres_per_unit(document)
    groups = {}
    order = []

    def add(name, ceiling, area_factor):
        if name not in groups:
            groups[name] = {kind: 0.0 for kind in KINDS}
            order.append(name)
        groups[name][ceiling.kind] += ceiling.area_m2(area_factor)

    own = [ceiling for _entity, ceiling
           in read_ceilings(document.doc.modelspace())]
    for ceiling in refresh_pillar_holes(document, own):
        add(_group_name(document, ceiling), ceiling, factor)
    # Plantas emplazadas como referencia: sus techos cuentan en su planta.
    try:
        from core import xrefs
    except Exception:
        xrefs = None
    if xrefs is not None:
        for entity in document.doc.modelspace().query('INSERT'):
            try:
                if not xrefs.is_xref_insert(entity):
                    continue
                child = xrefs.referenced_for_insert(document, entity)
            except Exception:
                continue
            if child is None:
                continue
            child_factor = metres_per_unit(child)
            scale = abs(float(entity.dxf.xscale)) or 1.0
            placed = [ceiling for _e, ceiling
                      in read_ceilings(child.doc.modelspace())]
            for ceiling in refresh_pillar_holes(child, placed):
                name = ceiling.level_name or str(entity.dxf.name)
                add(name, ceiling, child_factor * scale)
    try:
        from .project_levels import read_project
        project = read_project(document)
    except Exception:
        project = None
    if project is not None:
        names = [level.name for level in project.levels]
        order.sort(key=lambda name: names.index(name) if name in names
                   else len(names))
    return tuple((name, groups[name]) for name in order
                 if any(groups[name].values()))


def _area(value):
    return f'{value:.2f} m²'


def table_lines(groups):
    if not groups:
        raise ValueError(_t('No hay falsos techos en el dibujo ni en las '
                            'plantas emplazadas.'))
    lines = [TITLE, '']
    multi = len(groups) > 1
    for name, areas in groups:
        if multi:
            lines.append(name.upper())
        for kind in KINDS:
            if areas[kind] > 0:
                lines.append(f'{LABELS[kind].upper()} = {_area(areas[kind])}')
        if multi:
            lines.append(f'SUBTOTAL {name.upper()} = '
                         f'{_area(math.fsum(areas.values()))}')
            lines.append('')
    if multi:
        lines.append(_t('TOTALES'))
        for kind in KINDS:
            total = math.fsum(areas[kind] for _name, areas in groups)
            if total > 0:
                lines.append(f'TOTAL {LABELS[kind].upper()} = {_area(total)}')
        lines.append(f'TOTAL FALSOS TECHOS = '
                     f'{_area(math.fsum(a for _n, areas in groups for a in areas.values()))}')
    else:
        areas = groups[0][1]
        lines.append(f'TOTAL FALSOS TECHOS = {_area(math.fsum(areas.values()))}')
    return lines


def table_text(groups):
    lines = table_lines(groups)
    lines[0] = f'{{\\H{TITLE_HEIGHT_FACTOR:.4f}x;{TITLE}}}'
    return '\\P'.join(lines)


def _recipe_tags(self_handle=None):
    recipe = {'schema': 1, 'type': 'ceiling-area-table', 'self': self_handle}
    raw = json.dumps(recipe, ensure_ascii=False, separators=(',', ':'))
    return [(1000, raw[i:i + 240]) for i in range(0, len(raw), 240)]


def read_recipe(entity):
    try:
        if entity is None or not entity.has_xdata(APPID):
            return None
        raw = ''.join(tag.value for tag in entity.get_xdata(APPID)
                      if tag.code == 1000)
        recipe = json.loads(raw)
        if (isinstance(recipe, dict)
                and recipe.get('type') == 'ceiling-area-table'
                and recipe.get('schema') == 1):
            return recipe
    except Exception:
        pass
    return None


def _on_model(document, entity):
    return bool(entity is not None and getattr(entity, 'is_alive', False)
                and entity.doc is document.doc
                and entity.dxf.get('owner')
                == document.doc.modelspace().block_record_handle)


@dataclass(frozen=True)
class CeilingTableChange:
    entity: object
    text: str
    tags: tuple
    height: float
    fingerprint: tuple


@dataclass
class CeilingTablePlan:
    changes: tuple
    statuses: dict
    warnings: tuple
    _drawing: object = None


def _fingerprint(entity):
    try:
        tags = tuple((tag.code, tag.value) for tag in entity.get_xdata(APPID))
    except Exception:
        tags = ()
    return (entity.text, entity.dxf.get('char_height'), tags)


def ceiling_table_plan(document, *, _candidates=None):
    changes, statuses, warnings = [], {}, []
    if _candidates is not None:
        try:
            candidates = _candidates.tagged(APPID)
        except Exception:
            candidates = document.doc.modelspace()
    else:
        candidates = document.doc.modelspace()
    factor = metres_per_unit(document)
    groups = None
    for entity in candidates:
        if entity.dxftype() != 'MTEXT' or not _on_model(document, entity):
            continue
        recipe = read_recipe(entity)
        if recipe is None:
            continue
        if recipe.get('self') and str(recipe['self']) != str(entity.dxf.handle):
            statuses[entity.dxf.handle] = 'copy'
            continue
        try:
            if groups is None:
                groups = collect(document)
            text = table_text(groups)
            height = text_height(document, metres_per_unit=factor)
            tags = tuple(_recipe_tags(entity.dxf.handle))
        except Exception:
            statuses[entity.dxf.handle] = 'invalid'
            warnings.append(_t('Un cuadro de superficies de falsos techos no '
                               'se ha podido actualizar.'))
            continue
        layer = entity.dxf.get('layer', '0')
        if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
            if text != entity.text:
                statuses[entity.dxf.handle] = 'locked'
                warnings.append(_t('Un cuadro de superficies de falsos techos '
                                   'está en una capa bloqueada.'))
            continue
        statuses[entity.dxf.handle] = 'valid'
        if (text != entity.text or tags != _fingerprint(entity)[2]
                or not math.isclose(float(entity.dxf.get('char_height', 0)),
                                    height, rel_tol=1e-12)
                or not entity.has_xdata(annotations.APPID)):
            changes.append(CeilingTableChange(entity, text, tags, height,
                                              _fingerprint(entity)))
    return CeilingTablePlan(tuple(changes), statuses,
                            tuple(dict.fromkeys(warnings)), document.doc)


def apply_ceiling_table(document, plan):
    if document.doc is not plan._drawing or any(
            not change.entity.is_alive
            or _fingerprint(change.entity) != change.fingerprint
            for change in plan.changes):
        raise ValueError(_t('El cuadro de techos cambió antes de actualizarlo.'))
    for appid in (APPID, annotations.APPID):
        if plan.changes and appid not in document.doc.appids:
            document.doc.appids.add(appid)
    for change in plan.changes:
        change.entity.text = change.text
        change.entity.dxf.char_height = change.height
        change.entity.set_xdata(APPID, change.tags)
        annotations.annotate_text(change.entity,
                                  metres_per_unit=metres_per_unit(document))
    if plan.changes:
        document.dirty = True
    return tuple(change.entity for change in plan.changes)


def refresh_ceiling_tables(document):
    plan = ceiling_table_plan(document)
    apply_ceiling_table(document, plan)
    return plan


class AddCeilingTableCommand(Command):
    name = 'Cuadro superficies de falsos techos'
    needs_regen = True

    def __init__(self, document, point):
        actions._check_modelspace(document)
        actions._check_layers(document, ('label',))
        self.factor = metres_per_unit(document)
        self.groups = collect(document)
        self.text = table_text(self.groups)
        self.point = (float(point[0]), float(point[1]))
        self.entity = None

    def do(self, document):
        actions._check_layers(document, ('label',))
        for appid in (APPID, annotations.APPID):
            if appid not in document.doc.appids:
                document.doc.appids.add(appid)
        layer, color = actions.LAYERS['label']
        if layer not in document.doc.layers:
            document.doc.layers.add(layer, color=color)
        if self.entity is not None and self.entity.is_alive:
            document.doc.modelspace().add_entity(self.entity)
        else:
            try:
                height = text_height(document, metres_per_unit=self.factor)
            except Exception:
                height = 0.30 / self.factor
            self.entity = document.doc.modelspace().add_mtext(
                self.text,
                dxfattribs={'insert': self.point, 'char_height': height,
                            'attachment_point': 1, 'layer': layer})
            self.entity.set_xdata(APPID, _recipe_tags(self.entity.dxf.handle))
            annotations.annotate_text(self.entity, metres_per_unit=self.factor)
        document.dirty = True

    def undo(self, document):
        if self.entity is not None and self.entity.is_alive:
            document.doc.modelspace().delete_entity(self.entity)
        document.dirty = True
