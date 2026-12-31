# SPDX-License-Identifier: GPL-3.0-or-later
"""Cuadro de superficies de falsos techos, por planta y tipo.

Lee los techos del dibujo y de las plantas emplazadas como referencia
(XREF), agrupa por planta/nivel y tipo, con subtotal por planta y, si
hay varias plantas, sumatorio total por tipo y total general.  Con una
sola planta el cuadro es simple, sin repetir totales.
"""
from dataclasses import dataclass
import hashlib
import json
import math
import uuid

from core.commands import Command

from . import actions, annotations
from .annotations import metres_per_unit, text_height
from .ceilings import (FILL_RGB, KINDS, LABELS, read_ceilings,
                       refresh_pillar_holes)
from .textos import _t

APPID = 'INGECAD_ARQ_CEILING_TABLE'
TITLE = 'CUADRO DE SUPERFICIES DE FALSOS TECHOS'
TITLE_LINES = ('CUADRO DE SUPERFICIES', 'DE FALSOS TECHOS')
TITLE_HEIGHT_FACTOR = 1.4
# Azul del pantallazo de Alfonso (título, textos y recuadro).
BLUE_RGB = (79, 129, 189)
BLUE = 153
PREFIX = 'ARQ_CUADRO_TECHOS_'
# Sube al cambiar la geometría del cuadro: los ya insertados se
# regeneran (y se redimensionan) en su sitio al actualizarse.
# La 3 regenera la pastilla de exterior con el marrón que ya no
# imprime en negro con CTB (ver ceilings.FILL_RGB).
LAYOUT_VERSION = 3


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



def table_rows(groups):
    """Filas del cuadro: (tipo o None, texto, estilo).

    Estilo 'row' lleva pastilla del color del tipo; 'total' y 'group'
    van sin pastilla, como en el pantallazo de Alfonso.
    """
    if not groups:
        raise ValueError(_t('No hay falsos techos en el dibujo ni en las '
                            'plantas emplazadas.'))
    rows = []
    multi = len(groups) > 1
    for name, areas in groups:
        if multi:
            rows.append((None, name.upper(), 'group'))
        for kind in KINDS:
            if areas[kind] > 0:
                rows.append((kind,
                             f'{LABELS[kind].upper()} = {_area(areas[kind])}',
                             'row'))
        if multi:
            rows.append((None, f'SUBTOTAL {name.upper()} = '
                               f'{_area(math.fsum(areas.values()))}',
                         'total'))
            rows.append((None, '', 'blank'))
    if multi:
        rows.append((None, _t('TOTALES').upper(), 'group'))
        for kind in KINDS:
            total = math.fsum(areas[kind] for _name, areas in groups)
            if total > 0:
                rows.append((kind,
                             f'TOTAL {LABELS[kind].upper()} = {_area(total)}',
                             'row'))
    rows.append((None, 'TOTAL FALSOS TECHOS = '
                       f'{_area(math.fsum(a for _n, areas in groups for a in areas.values()))}',
                 'total'))
    return rows


def _text_width(text, height):
    # Respaldo generoso si no se puede medir la fuente: mejor un
    # recuadro ancho que textos saliéndose por la derecha.
    return 0.95 * height * len(text)


def _font_measure(document):
    """Medidor (texto, alto) -> ancho con la fuente real del dibujo.

    Los textos del cuadro van en el estilo Standard, así que se mide
    con su fuente y su factor de ancho; el alto ya lleva la escala
    anotativa.  Un 5 % de holgura cubre la sustitución de fuente al
    dibujar.  Sin fuente medible se cae al respaldo por carácter.
    """
    try:
        from ezdxf.entities import Text
        from ezdxf.fonts import fonts
        entity = Text.new(dxfattribs={'style': 'Standard'})
        style = document.doc.styles.get('Standard')
        factor = float(style.dxf.width)
        if not math.isfinite(factor) or factor <= 0:
            factor = 1.0
        face = fonts.get_entity_font_face(entity, document.doc)
        font = fonts.make_font(fonts.find_font_file_name(face), 1.0, factor)
    except Exception:
        return _text_width

    def measure(text, height):
        try:
            width = font.text_width(text) * float(height) * 1.05
        except Exception:
            return _text_width(text, height)
        if not math.isfinite(width) or width <= 0:
            return _text_width(text, height)
        return width

    return measure


def table_layout(groups, height, measure=None):
    """Geometría local del cuadro, origen en la esquina superior izqda.

    Devuelve (ancho, alto, elementos) con elementos ('text', x, y,
    alto, texto), ('pill', tipo, x, y, ancho, alto) e y hacia abajo
    en negativo, con la pinta del pantallazo de Alfonso.
    """
    h = float(height)
    title_h = TITLE_HEIGHT_FACTOR * h
    pad_x, pad_top, pad_bottom, pad_right = 1.1 * h, 1.0 * h, 0.9 * h, 1.2 * h
    title_x = 2.4 * h
    pill_w, pill_h, pill_gap = 2.4 * h, 0.8 * h, 0.55 * h
    text_x = pad_x + pill_w + pill_gap
    rows = table_rows(groups)
    measure = measure or _text_width
    width = title_x + max(measure(line, title_h)
                          for line in TITLE_LINES) + pad_right
    for _kind, text, style in rows:
        x = pad_x if style == 'group' else text_x
        width = max(width, x + measure(text, h) + pad_right)
    items = []
    y = -pad_top - title_h / 2
    for line in TITLE_LINES:
        items.append(('text', title_x, y, title_h, line))
        y -= 1.85 * h
    y -= 0.55 * h
    for kind, text, style in rows:
        if style == 'blank':
            y -= 0.6 * h
            continue
        cy = y - h / 2
        if style == 'row':
            items.append(('pill', kind, pad_x, cy - pill_h / 2,
                          pill_w, pill_h))
            items.append(('text', text_x, cy, h, text))
        elif style == 'group':
            items.append(('text', pad_x, cy, h, text))
        else:
            items.append(('text', text_x, cy, h, text))
        y -= 1.2 * h
    total_h = -y + 0.2 * h + pad_bottom
    return width, total_h, tuple(items)


def _signature(groups, height):
    raw = json.dumps([LAYOUT_VERSION, table_rows(groups),
                      round(float(height), 9)],
                     ensure_ascii=False)
    return hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]


def _define_block(document, groups, height):
    """Bloque nuevo con recuadro, pastillas y textos del cuadro."""
    drawing = document.doc
    layer, _color = actions.LAYERS['label']
    if layer not in drawing.layers:
        drawing.layers.add(layer, color=BLUE)
    name = PREFIX + uuid.uuid4().hex
    width, total_h, items = table_layout(groups, height,
                                         _font_measure(document))
    block = drawing.blocks.new(name)
    blue = (BLUE_RGB[0] << 16) | (BLUE_RGB[1] << 8) | BLUE_RGB[2]
    box = block.add_lwpolyline(
        [(0, 0), (width, 0), (width, -total_h), (0, -total_h)],
        close=True, dxfattribs={'layer': layer, 'color': BLUE})
    box.dxf.true_color = blue
    from ezdxf.enums import TextEntityAlignment
    for item in items:
        if item[0] == 'pill':
            _tag, kind, x, y, w, ph = item
            hatch = block.add_hatch(dxfattribs={'layer': layer,
                                                'color': 256})
            hatch.set_solid_fill(rgb=FILL_RGB[kind])
            hatch.paths.add_polyline_path(
                [(x, y), (x + w, y), (x + w, y + ph), (x, y + ph)],
                is_closed=True)
            outline = block.add_lwpolyline(
                [(x, y), (x + w, y), (x + w, y + ph), (x, y + ph)],
                close=True, dxfattribs={'layer': layer, 'color': BLUE})
            outline.dxf.true_color = blue
        else:
            _tag, x, y, th, text = item
            entity = block.add_text(
                text, dxfattribs={'layer': layer, 'color': BLUE,
                                  'height': th})
            entity.dxf.true_color = blue
            entity.set_placement((x, y),
                                 align=TextEntityAlignment.MIDDLE_LEFT)
    return name


def _recipe_tags(self_handle=None, signature=None):
    recipe = {'schema': 2, 'type': 'ceiling-area-table',
              'self': self_handle, 'sig': signature}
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
                and recipe.get('schema') in (1, 2)):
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
    groups: tuple
    height: float
    signature: str
    fingerprint: tuple


@dataclass
class CeilingTablePlan:
    changes: tuple
    statuses: dict
    warnings: tuple
    _drawing: object = None


def _fingerprint(entity):
    try:
        tags = tuple((tag.code, tag.value)
                     for tag in entity.get_xdata(APPID))
    except Exception:
        tags = ()
    name = entity.dxf.get('name') if entity.dxftype() == 'INSERT' else None
    return (entity.dxftype(), str(entity.dxf.handle), name, tags)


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
    groups = height = signature = None
    for entity in candidates:
        if entity.dxftype() not in ('INSERT', 'MTEXT') \
                or not _on_model(document, entity):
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
                height = text_height(document, metres_per_unit=factor)
                signature = _signature(groups, height)
        except Exception:
            statuses[entity.dxf.handle] = 'invalid'
            warnings.append(_t('Un cuadro de superficies de falsos techos no '
                               'se ha podido actualizar.'))
            continue
        layer = entity.dxf.get('layer', '0')
        if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
            if entity.dxftype() == 'MTEXT' or recipe.get('sig') != signature:
                statuses[entity.dxf.handle] = 'locked'
                warnings.append(_t('Un cuadro de superficies de falsos techos '
                                   'está en una capa bloqueada.'))
            continue
        statuses[entity.dxf.handle] = 'valid'
        # El cuadro antiguo era un MTEXT: se convierte en bloque con
        # recuadro y pastillas en el mismo sitio.
        if entity.dxftype() == 'MTEXT' or recipe.get('sig') != signature:
            changes.append(CeilingTableChange(
                entity, groups, height, signature, _fingerprint(entity)))
    return CeilingTablePlan(tuple(changes), statuses,
                            tuple(dict.fromkeys(warnings)), document.doc)


def apply_ceiling_table(document, plan):
    if document.doc is not plan._drawing or any(
            not change.entity.is_alive
            or _fingerprint(change.entity) != change.fingerprint
            for change in plan.changes):
        raise ValueError(_t('El cuadro de techos cambió antes de actualizarlo.'))
    if plan.changes and APPID not in document.doc.appids:
        document.doc.appids.add(APPID)
    changed = []
    for change in plan.changes:
        entity = change.entity
        name = _define_block(document, change.groups, change.height)
        if entity.dxftype() == 'MTEXT':
            point = entity.dxf.insert
            insert = document.doc.modelspace().add_blockref(
                name, (point.x, point.y),
                dxfattribs={'layer': entity.dxf.get('layer', '0')})
            insert.set_xdata(APPID, _recipe_tags(insert.dxf.handle,
                                                 change.signature))
            document.doc.modelspace().delete_entity(entity)
            changed.append(insert)
        else:
            old_name = entity.dxf.name
            entity.dxf.name = name
            entity.set_xdata(APPID, _recipe_tags(entity.dxf.handle,
                                                 change.signature))
            try:
                document.doc.blocks.delete_block(old_name, safe=True)
            except Exception:
                pass
            changed.append(entity)
    if plan.changes:
        document.dirty = True
    return tuple(changed)


def refresh_ceiling_tables(document):
    plan = ceiling_table_plan(document)
    apply_ceiling_table(document, plan)
    return plan


class AddCeilingTableCommand(Command):
    name = 'Cuadro superficies de falsos techos'
    needs_regen = True
    touches_blocks = True

    def __init__(self, document, point):
        actions._check_modelspace(document)
        actions._check_layers(document, ('label',))
        self.factor = metres_per_unit(document)
        self.groups = collect(document)
        table_rows(self.groups)
        self.height = text_height(document, metres_per_unit=self.factor)
        self.signature = _signature(self.groups, self.height)
        self.point = (float(point[0]), float(point[1]))
        self.entity = None
        self.block_name = None

    def do(self, document):
        actions._check_layers(document, ('label',))
        if APPID not in document.doc.appids:
            document.doc.appids.add(APPID)
        layer, _color = actions.LAYERS['label']
        if self.block_name is None or self.block_name not in document.doc.blocks:
            self.block_name = _define_block(document, self.groups,
                                            self.height)
        if self.entity is not None and self.entity.is_alive:
            document.doc.modelspace().add_entity(self.entity)
        else:
            self.entity = document.doc.modelspace().add_blockref(
                self.block_name, self.point, dxfattribs={'layer': layer})
            self.entity.set_xdata(APPID, _recipe_tags(
                self.entity.dxf.handle, self.signature))
        document.dirty = True

    def undo(self, document):
        if self.entity is not None and self.entity.is_alive:
            document.doc.modelspace().delete_entity(self.entity)
        try:
            document.doc.blocks.delete_block(self.block_name, safe=True)
        except Exception:
            pass
        document.dirty = True
