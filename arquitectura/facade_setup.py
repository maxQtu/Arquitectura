# SPDX-License-Identifier: GPL-3.0-or-later
"""Preconfigure storeys before selecting XREFs for automatic elevations."""
from .textos import _t
from dataclasses import dataclass
import json
import math

from .building_defaults import DEFAULT_SLAB_M, STOREY_HEIGHT_M

DEFAULT_COUNT = 2
MAX_FLOORS = 100
MAX_BASEMENTS = 12
ORIENTATIONS = ('Norte', 'Sur', 'Este', 'Oeste')
MANUAL = 'manual'
DEFAULT_LINK_MODE = 'manual'
LEVEL_SETUP_RECORD = 'INGECAD_ARCH_LEVEL_SETUP_V1'


def add_terrain_fields(form, parent, terrain_m=None):
    from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox

    enabled = QCheckBox(_t('Dibujar línea de terreno'), parent)
    enabled.setChecked(terrain_m is not None)
    level = QDoubleSpinBox(parent)
    level.setDecimals(3)
    level.setRange(-1000000., 1000000.)
    level.setSingleStep(.05)
    level.setValue(terrain_m if terrain_m is not None else 0.)
    level.setEnabled(enabled.isChecked())
    level.setToolTip(_t('Cota respecto al suelo del Nivel 0 (±0,00).'))
    enabled.toggled.connect(level.setEnabled)
    form.addRow(enabled)
    form.addRow(_t('Cota de terreno (m)'), level)
    return enabled, level


def floor_name(index):
    return f'Nivel {index}'


@dataclass(frozen=True)
class FloorSetup:
    height_m: float = STOREY_HEIGHT_M
    slab_m: float = DEFAULT_SLAB_M

    def __post_init__(self):
        if not math.isfinite(self.height_m) or not .3 <= self.height_m <= 50:
            raise ValueError('Altura libre entre 0,30 y 50,00 m.')
        if not math.isfinite(self.slab_m) or not 0 <= self.slab_m <= 2:
            raise ValueError('Espesor de forjado entre 0 y 2,00 m.')


def floor_datums(floors,ground_index=0,*,depths=None):
    """Finished floor elevations relative to the finished ground floor."""
    y = 0.
    result = []
    for index, floor in enumerate(floors):
        if index:
            y += floors[index - 1].height_m + (floor.slab_m if depths is None else depths[index])
        result.append(y)
    return tuple(value-result[ground_index] for value in result)


@dataclass(frozen=True)
class ElevationSetup:
    floors: tuple
    roof_slab_m: float | None = DEFAULT_SLAB_M
    orientations: tuple = ORIENTATIONS
    north_angle: float = 0.
    link_mode: str = DEFAULT_LINK_MODE
    reference_handles: tuple = ()
    basements: tuple = ()
    terrain_m: float | None = None
    mass_color: bool = False  # section-specific, not common level configuration
    level_names: tuple = ()

    @property
    def ground_index(self):
        return len(self.basements)

    @property
    def levels(self):
        return self.basements+self.floors

    def level_name(self, index):
        if self.level_names:
            return self.level_names[index]
        return 'Cubierta' if index == len(self.levels) else floor_name(index-self.ground_index)

    def __post_init__(self):
        if self.level_names and (len(self.level_names) != len(self.levels)+(self.roof_slab_m is not None)
                or any(not isinstance(n,str) or not n.strip() or len(n)>80 for n in self.level_names)):
            raise ValueError('Cada nivel necesita un nombre de hasta 80 caracteres.')
        if self.level_names and len({n.casefold() for n in self.level_names}) != len(self.level_names):
            raise ValueError('Usa un nombre diferente para cada nivel.')
        if not 1 <= len(self.floors) <= MAX_FLOORS or not all(isinstance(f, FloorSetup) for f in self.floors):
            raise ValueError(_t('Indica entre 1 y {a0} niveles desde rasante.', a0=MAX_FLOORS))
        if len(self.basements)>MAX_BASEMENTS or not all(isinstance(f,FloorSetup) for f in self.basements):
            raise ValueError(_t('Indica hasta {a0} niveles bajo rasante.', a0=MAX_BASEMENTS))
        if self.roof_slab_m is not None and (not math.isfinite(self.roof_slab_m) or not 0 <= self.roof_slab_m <= 2):
            raise ValueError('Forjado de cubierta entre 0 y 2,00 m.')
        if not self.orientations or len(set(self.orientations)) != len(self.orientations) or any(v not in ORIENTATIONS for v in self.orientations):
            raise ValueError('Selecciona una orientacion valida.')
        if self.link_mode not in ("auto", "manual", "off"):
            raise ValueError("Modo de vinculacion invalido.")
        if not math.isfinite(self.north_angle):
            raise ValueError('Giro del norte no valido.')
        if type(self.mass_color) is not bool:
            raise ValueError('Configuración de masa de color no válida.')
        if self.terrain_m is not None and not math.isfinite(self.terrain_m):
            raise ValueError('Cota de terreno no válida.')

        if self.reference_handles:
            count=len(self.levels)+(self.roof_slab_m is not None)
            if (len(self.reference_handles)!=count
                    or any(not isinstance(h,str) or not h for h in self.reference_handles)):
                raise ValueError('Asigna una referencia a cada nivel y a la cubierta incluida.')
            if len(set(self.reference_handles))!=count:
                raise ValueError('Una referencia solo puede asignarse a un nivel.')


def source_for_level(document, setup, index, entity):
    from .automatic_elevations import source_from_insert

    if index<len(setup.levels):
        name=setup.level_name(index)
        floor=setup.levels[index]
        try:
            source=source_from_insert(document,entity,floor.height_m,floor.slab_m,as_floor=True)
        except ValueError as exc:
            raise ValueError(f'{name} · {exc}') from exc
        if source.roof is not None:
            raise ValueError(_t('{a0} · Selecciona una referencia de planta.', a0=name))
        return source
    if setup.roof_slab_m is not None and index==len(setup.levels):
        try:
            return source_from_insert(document,entity,slab_m=setup.roof_slab_m,roof_only=True)
        except ValueError as exc:
            raise ValueError(_t('Cubierta · {a0}', a0=exc)) from exc
    raise ValueError('Ya se han seleccionado todas las referencias.')


def assigned_sources(document, setup):
    return [source_for_level(document,setup,index,document.doc.entitydb.get(handle))
            for index,handle in enumerate(setup.reference_handles)]


def reference_choices(document):
    """List visible, available XREF placements in the host modelspace."""
    from collections import Counter
    from core import xrefs
    from .roomdetect import _visible

    inserts=[]
    for entity in document.doc.modelspace().query('INSERT'):
        if not xrefs.is_xref_insert(entity) or not _visible(document.doc,entity):
            continue
        block=document.doc.blocks.get(entity.dxf.name)
        if block.name in xrefs.unloaded(document):
            continue
        if xrefs.resolve_path(document.path,xrefs.xref_path_of(block)) is not None:
            inserts.append(entity)
    names=Counter(entity.dxf.name.casefold() for entity in inserts)
    choices=[]
    for entity in inserts:
        name=entity.dxf.name
        handle=entity.dxf.handle
        if names[name.casefold()]>1:
            x,y,_=entity.dxf.insert
            name=f'{name} ({x:g}, {y:g}) [{handle}]'
        choices.append((name,handle))
    return tuple(sorted(choices,key=lambda choice:choice[0].casefold()))


def _stored_levels(document):
    record = document.doc.rootdict.get(LEVEL_SETUP_RECORD)
    if record is None:
        return None
    if record.dxftype() != 'XRECORD':
        raise ValueError('La configuración guardada de niveles no es válida.')
    try:
        data=json.loads(''.join(tag.value for tag in record.tags if tag.code == 1))
        if isinstance(data,dict):
            return data
        raise ValueError()
    except (ValueError,TypeError) as exc:
        raise ValueError('La configuración guardada de niveles no es válida.') from exc


def _decode_levels(data):
    return ElevationSetup(
        tuple(FloorSetup(*floor) for floor in data['floors']),
        roof_slab_m=data['roof'], reference_handles=tuple(data['handles']),
        basements=tuple(FloorSetup(*floor) for floor in data.get('basements', ())),
        terrain_m=data.get('terrain'), level_names=tuple(data.get('names', ())),
        north_angle=data.get('north', 0.),
    )


def read_managed_setup(document):
    data = _stored_levels(document)
    if data is not None and data.get('managed') is True:
        try:
            setup=_decode_levels(data)
            if setup.reference_handles:
                return setup
            raise ValueError()
        except (ValueError,TypeError,KeyError) as exc:
            raise ValueError('La configuración guardada de niveles no es válida.') from exc
    return None


def setup_from_view(link):
    sources = link['sources']
    base = (link.get('section') or {}).get('basements', link.get('ground_index', 0))
    floors = tuple(FloorSetup(s['height'],s['slab']) for s in sources if not s['roof'])
    return ElevationSetup(
        floors[base:], basements=floors[:base],
        roof_slab_m=sources[-1]['slab'] if sources[-1]['roof'] else None,
        reference_handles=tuple(s['handle'] for s in sources),
        terrain_m=link.get('terrain_m'), north_angle=link.get('angle', 0.),
    )


def read_level_setup(document):
    """Read the common level settings or a legacy stack on first use."""
    try:
        data = _stored_levels(document)
        if data is not None:
            return _decode_levels(data)
        from .linked_elevations import members, read_links
        for link in reversed(tuple(read_links(document.doc).values())):
            if not link.get('project') and members(document, link, strict=False):
                return setup_from_view(link)
    except (ValueError, TypeError, KeyError, AttributeError):
        pass
    return None


def save_level_setup(document, setup, *, managed=False):
    data = {
        'floors': [(floor.height_m, floor.slab_m) for floor in setup.floors],
        'roof': setup.roof_slab_m,
        'handles': setup.reference_handles if managed else setup.reference_handles[setup.ground_index:],
    }
    if managed:
        data.update(managed=True, names=setup.level_names, north=setup.north_angle, terrain=setup.terrain_m,
                    basements=[(floor.height_m, floor.slab_m) for floor in setup.basements])
    payload = json.dumps(data, separators=(',', ':'))
    tags = [(1, payload[i:i + 240]) for i in range(0, len(payload), 240)]
    root = document.doc.rootdict
    record = root.get(LEVEL_SETUP_RECORD)
    if record is None:
        record = root.add_xrecord(LEVEL_SETUP_RECORD)
    elif record.dxftype() != 'XRECORD':
        raise ValueError('La configuración guardada de niveles no es válida.')
    elif list(record.tags) == tags:
        return
    record.reset(tags)
    if managed:
        document.dirty = True
    else:
        document.mark_dirty_no_revision()


def show_setup(ctx, *, document, section=False, isometric=False):
    setup = read_managed_setup(document)
    if setup is None or not setup.reference_handles:
        message = 'Asigna los dibujos en el Gestor de niveles (ARCHLEVELMANAGER).'
        from PySide6.QtWidgets import QMessageBox, QWidget
        host = getattr(ctx.services, 'window', None)
        if isinstance(host, QWidget):
            QMessageBox.warning(host, _t('Niveles sin asignar'),
                                _t('Este dibujo todavía no tiene plantas asignadas.\n\n') + _t(message))
        raise ValueError(message)
    return setup
