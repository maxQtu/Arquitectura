# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent block/level registry. Metric data, not a view-rendering stack.

One level can belong to several blocks. A placed XREF has at most one
whole-reference level; geometrically scoped zones can select other levels.
The legacy cumulative level setup and linked views remain independent.
"""
from .textos import _t
from dataclasses import dataclass
import json
import math
import uuid

from core.commands import Command
from core import xrefs
from .actions import _check_modelspace
from .annotations import _remove_created_entry
from .facade_setup import FloorSetup, floor_name, read_level_setup

RECORD = 'INGECAD_ARCH_PROJECT_LEVELS_V1'
KINDS = {'basement': 'Sótano', 'ground': 'Baja', 'floor': 'Planta',
         'roof': 'Cubierta', 'sublevel': 'Subnivel'}
MAX_BLOCKS = 100
MAX_LEVELS = 1000
MAX_DATUM = 1000000.


def new_id():
    return uuid.uuid4().hex


def _text(value, label, limit=120):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError(_t('{a0} no válido (máximo {a1} caracteres).', a0=label, a1=limit))
    return value.strip()


def _number(value, label, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(_t('{a0}: introduce un valor entre {a1:g} y {a2:g} m.', a0=label, a1=low, a2=high))
    return float(value)


@dataclass(frozen=True)
class Block:
    id: str
    name: str

    def __post_init__(self):
        object.__setattr__(self, 'id', _text(self.id, 'Identificador', 80))
        object.__setattr__(self, 'name', _text(self.name, 'Nombre de bloque'))


@dataclass(frozen=True)
class Reference:
    handle: str
    block: str
    name: str

    def __post_init__(self):
        for field in ('handle', 'block', 'name'):
            object.__setattr__(self, field, _text(getattr(self, field), 'Referencia DXF', 255))


@dataclass(frozen=True)
class Level:
    id: str
    name: str
    blocks: tuple
    kind: str = 'floor'
    elevation_m: float = 0.
    height_m: float = 2.7
    slab_m: float = .3
    reference: Reference | None = None

    def __post_init__(self):
        object.__setattr__(self, 'id', _text(self.id, 'Identificador', 80))
        object.__setattr__(self, 'name', _text(self.name, 'Nombre de nivel'))
        if not isinstance(self.blocks, (tuple, list)) or not self.blocks:
            raise ValueError('Asigna al menos un bloque al nivel.')
        blocks = tuple(_text(b, 'Identificador de bloque', 80) for b in self.blocks)
        if len(set(blocks)) != len(blocks):
            raise ValueError('Bloques repetidos en un nivel.')
        object.__setattr__(self, 'blocks', blocks)
        if self.kind not in KINDS:
            raise ValueError('Tipo de nivel no válido.')
        object.__setattr__(self, 'elevation_m', _number(self.elevation_m, 'Cota de suelo', -MAX_DATUM, MAX_DATUM))
        if self.kind == 'roof':
            if self.height_m != 0. or type(self.height_m) not in (float, int):
                raise ValueError('La cubierta terminal no tiene altura libre de planta.')
        else:
            _number(self.height_m, 'Altura libre', .3, 50.)
        object.__setattr__(self, 'height_m', float(self.height_m))
        object.__setattr__(self, 'slab_m', _number(self.slab_m, 'Espesor de forjado', 0., 2.))
        if self.reference is not None and not isinstance(self.reference, Reference):
            raise ValueError('Referencia DXF no válida.')


@dataclass(frozen=True)
class ProjectLevels:
    blocks: tuple = ()
    levels: tuple = ()
    datum_m: float = 0.

    def __post_init__(self):
        if not isinstance(self.blocks, (tuple, list)) or not isinstance(self.levels, (tuple, list)):
            raise ValueError('Registro de bloques y niveles no válido.')
        blocks, levels = tuple(self.blocks), tuple(self.levels)
        if len(blocks) > MAX_BLOCKS or len(levels) > MAX_LEVELS:
            raise ValueError(_t('Máximo {a0} bloques y {a1} niveles.', a0=MAX_BLOCKS, a1=MAX_LEVELS))
        if not all(isinstance(b, Block) for b in blocks) or not all(isinstance(l, Level) for l in levels):
            raise ValueError('Registro de bloques y niveles no válido.')
        block_ids = {b.id for b in blocks}
        if len(block_ids) != len(blocks) or len({b.name.casefold() for b in blocks}) != len(blocks):
            raise ValueError('Los nombres e identificadores de bloque deben ser únicos.')
        if len({l.id for l in levels}) != len(levels):
            raise ValueError('Identificador de nivel repetido.')
        names, handles = set(), set()
        for level in levels:
            if not set(level.blocks) <= block_ids:
                raise ValueError(_t('{a0}: el bloque asignado no existe.', a0=level.name))
            for block in level.blocks:
                key = block, level.name.casefold()
                if key in names:
                    raise ValueError(_t('{a0}: nombre de nivel repetido dentro de un bloque.', a0=level.name))
                names.add(key)
            if level.reference:
                handle = level.reference.handle.upper()
                if handle in handles:
                    raise ValueError('Una misma referencia emplazada solo puede asignarse a un nivel. '
                                     'Para plantas comunes, comparte un nivel entre varios bloques. '
                                     'Para distintas cotas dentro de una referencia, utiliza las zonas de nivel.')
                handles.add(handle)
        object.__setattr__(self, 'blocks', blocks)
        object.__setattr__(self, 'levels', levels)
        object.__setattr__(self, 'datum_m', _number(self.datum_m, 'Cota absoluta del origen', -MAX_DATUM, MAX_DATUM))

    def absolute(self, level):
        return self.datum_m + level.elevation_m

    def for_block(self, block_id):
        return tuple(sorted((l for l in self.levels if block_id in l.blocks),
                            key=lambda l: (l.elevation_m, l.name.casefold(), l.id)))

    def upper_candidates(self, level):
        """Advisory only: never substitute the next row for the spatial ceiling.

        Return block, nearest strictly higher levels, and their nominal clear
        heights using the UPPER slab depth. Equal elevations and differing
        block ceilings are retained, not silently resolved.
        """
        out = []
        for bid in level.blocks:
            higher = [l for l in self.for_block(bid) if l.elevation_m > level.elevation_m + 1e-8]
            candidates = tuple(l for l in higher if abs(l.elevation_m-higher[0].elevation_m) < 1e-8)
            out.append((bid, tuple((l, l.elevation_m-level.elevation_m-l.slab_m) for l in candidates)))
        return tuple(out)


def payload(project):
    if not isinstance(project, ProjectLevels):
        raise ValueError('Proyecto de niveles no válido.')
    from dataclasses import asdict
    data = asdict(project)
    data['schema'] = 1
    return json.dumps(data, ensure_ascii=True, separators=(',', ':'), allow_nan=False)


def from_payload(raw):
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or type(data.get('schema')) is not int or data.pop('schema') != 1:
            raise ValueError('Versión del registro de bloques no compatible.')
        if set(data) != {'blocks', 'levels', 'datum_m'} or not isinstance(data['blocks'], list) or not isinstance(data['levels'], list):
            raise ValueError('Registro de bloques incompleto.')
        blocks = tuple(Block(**b) for b in data['blocks'])
        levels = []
        for entry in data['levels']:
            item = dict(entry)
            ref = item.pop('reference')
            if ref is not None:
                ref = Reference(**ref)
            levels.append(Level(**item, reference=ref))
        return ProjectLevels(blocks, tuple(levels), data['datum_m'])
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError(_t('No se puede leer el registro de bloques y niveles: ') + _t(str(exc))) from exc


def record_tags(document):
    record = document.doc.rootdict.get(RECORD)
    if record is None:
        return None
    if record.dxftype() != 'XRECORD':
        raise ValueError('El registro de bloques y niveles no es un XRECORD.')
    return tuple(record.tags)


def read_project(document):
    tags = record_tags(document)
    if tags is None:
        # Plant reference and print services still take Level objects. Adapt
        # the user's single schedule without writing a block/level registry.
        from .facade_setup import read_managed_setup
        setup = read_managed_setup(document)
        if setup is None or not setup.reference_handles:
            return None
        return project_from_managed_setup(document,setup)
    if any(t.code != 1 or not isinstance(t.value, str) for t in tags):
        raise ValueError('Etiquetas del registro de bloques no válidas.')
    return from_payload(''.join(t.value for t in tags))


def project_from_managed_setup(document,setup,*,depths=None):
    from .facade_setup import floor_datums

    block=Block('managed','Proyecto')
    floors=setup.levels
    nominal=tuple(f.slab_m for f in floors)
    if setup.roof_slab_m is not None:nominal+=(setup.roof_slab_m,)
    if depths is None:depths=nominal
    # Real slabs may include pavement in addition to the configured depth.
    datums=floor_datums(floors,setup.ground_index,depths=depths)
    if setup.roof_slab_m is not None:
        datums+=(datums[-1]+floors[-1].height_m+depths[-1],)
    levels=[]
    for i,(handle,datum,depth) in enumerate(zip(setup.reference_handles,datums,nominal)):
        try:ref=reference_for(document,handle)
        except ValueError:ref=None
        n=i-setup.ground_index
        roof=i==len(floors)
        key='roof' if roof else f'level-{n}'
        kind='roof' if roof else 'basement' if n<0 else 'floor' if n else 'ground'
        levels.append(Level(key,setup.level_name(i),(block.id,),kind,datum,0. if roof else floors[i].height_m,depth,ref))
    return ProjectLevels((block,),tuple(levels))


def reference_for(document, handle):
    entity = document.doc.entitydb.get(handle)
    if (entity is None or not entity.is_alive or entity.dxf.get('owner') != document.doc.modelspace().block_record_handle
            or not xrefs.is_xref_insert(entity)):
        raise ValueError('La referencia no es un DXF emplazado en el espacio modelo.')
    block = document.doc.blocks.get(entity.dxf.name)
    return Reference(str(entity.dxf.handle), str(block.block_record_handle), entity.dxf.name)


def reference_status(document, ref):
    if ref is None:
        return 'Sin asignar'
    try:
        current = reference_for(document, ref.handle)
    except ValueError:
        return 'Ausente'
    if current.block != ref.block or current.name != ref.name:
        return 'Sustituida o renombrada'
    block = document.doc.blocks.get(current.name)
    if block.name in xrefs.unloaded(document):
        return 'Descargada'
    if xrefs.resolve_path(document.path, xrefs.xref_path_of(block)) is None:
        return 'Archivo no encontrado'
    return 'Disponible'


class ChangeProjectLevels(Command):
    name = 'Gestionar bloques y niveles independientes'

    def __init__(self, document, project, *, expected=None):
        _check_modelspace(document)
        self.drawing = document.doc
        self.old = record_tags(document)
        previous = read_project(document)  # Do not silently overwrite invalid/future schemas.
        if expected is not None and previous != expected:
            raise ValueError('La configuración de bloques ha cambiado. Vuelve a abrir el gestor.')
        from .level_zones import protect_levels
        protect_levels(document,project)
        from .level_connections import protect_levels as protect_connections
        protect_connections(document,project)
        from .project_files import protect_levels as protect_files
        protect_files(document, project)
        self.new = payload(project)
        self.applied = False
        self.after = None

    def do(self, document):
        if document.doc is not self.drawing or self.applied or record_tags(document) != self.old:
            raise ValueError('El registro de bloques ha cambiado.')
        root = self.drawing.rootdict
        record = root.get(RECORD)
        if record is None:
            record = root.add_xrecord(RECORD)
        record.reset([(1, self.new[i:i+240]) for i in range(0, len(self.new), 240)])
        self.after = record_tags(document)
        self.applied = True
        document.mark_dirty_no_revision()

    def undo(self, document):
        if document.doc is not self.drawing or not self.applied or record_tags(document) != self.after:
            raise ValueError('El registro de bloques ha cambiado.')
        root = self.drawing.rootdict
        if self.old is None:
            _remove_created_entry(self.drawing, root, RECORD)
        else:
            root[RECORD].reset(self.old)
        self.applied = False
        document.mark_dirty_no_revision()


def from_classic(document, setup=None, *, linked=None):
    """Explicit, non-destructive import of nominal cumulative heights.

    A selected linked record retains its basement count. Legacy setup alone
    has historically stored only floors above ground. Never merge differing
    groups automatically, nor claim these provisional cotas are actual slabs.
    """
    block = Block(new_id(), 'Bloque A')
    if linked is not None:
        if linked.get('project'):raise ValueError('Esta vista ya utiliza niveles independientes.')
        sources = linked['sources']
        ground = (linked.get('section') or {}).get('basements', 0)
        rows = [(s['height'], s['slab'], s['roof'], Reference(s['handle'], s['block'], s['name'])) for s in sources]
    else:
        setup = read_level_setup(document) if setup is None else setup
        if setup is None:
            raise ValueError('No hay configuración clásica para importar.')
        ground = setup.ground_index
        rows = [(f.height_m, f.slab_m, False, None) for f in setup.levels]
        if setup.roof_slab_m is not None:
            rows.append((0., setup.roof_slab_m, True, None))
        if setup.reference_handles:
            rows = [(*row[:3], reference_for(document, handle)) for row, handle in zip(rows, setup.reference_handles)]
    datums = [0.]
    for i in range(1, len(rows)):
        datums.append(datums[-1] + rows[i-1][0] + rows[i][1])
    levels = []
    for i, (height, slab, roof, ref) in enumerate(rows):
        number = i-ground
        kind = 'roof' if roof else 'basement' if number < 0 else 'ground' if number == 0 else 'floor'
        name = 'Cubierta' if roof else floor_name(number)
        levels.append(Level(new_id(), name, (block.id,), kind, round(datums[i]-datums[ground], 9),
                            0. if roof else height, slab, ref))
    return ProjectLevels((block,), tuple(levels))
