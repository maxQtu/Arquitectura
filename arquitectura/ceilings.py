# SPDX-License-Identifier: GPL-3.0-or-later
"""Falsos techos inteligentes: contorno discontinuo + relleno por tipo.

Cada techo es un INSERT nativo (como barandillas): el contorno va en
ARQ-TECHOS (color 9, discontinuo) y el relleno sólido en la capa de su
tipo, que nace desconectada para no estorbar en la planta de trabajo y
se activa en el plano emplazado.  La altura libre se guarda en metros;
``height_m=None`` significa «a 5 cm del techo del nivel» (fijo).
"""
from dataclasses import dataclass, replace
import math
import uuid

from core.commands import Command
from ezdxf.entities import Insert

from .actions import _check_modelspace
from .annotations import unit_factor
from .textos import _t

APPID = 'INGECAD_ARCH_CEILING'
MARK = 'ceiling-v1'
PREFIX = 'ARQ_TECHO_'
LAYER = 'ARQ-TECHOS'
COLOR = 9
LINETYPE = 'ARQ-TECHO-DISCONTINUO'
KINDS = ('fijo', 'desmontable', 'exterior')
LABELS = {'fijo': 'Falso techo fijo', 'desmontable': 'Falso techo desmontable',
          'exterior': 'Falso techo de exterior'}
FILL_LAYERS = {'fijo': 'ARQ-TECHOS-FIJO',
               'desmontable': 'ARQ-TECHOS-DESMONTABLE',
               'exterior': 'ARQ-TECHOS-EXTERIOR'}
# Colores de la leyenda de Alfonso: verde, amarillo claro y marrón.
FILL_RGB = {'fijo': (196, 224, 178), 'desmontable': (250, 240, 190),
            'exterior': (216, 190, 170)}
FILL_COLORS = {'fijo': 92, 'desmontable': 51, 'exterior': 42}
DEFAULT_HEIGHTS = {'fijo': None, 'desmontable': 2.30, 'exterior': 2.30}
AUTO_GAP_M = 0.05


def _p(point):
    p = (float(point[0]), float(point[1]))
    if not all(math.isfinite(v) for v in p):
        raise ValueError(_t('Punto de techo no válido.'))
    return p


def polygon_area(points, bulges=()):
    """Área con signo (unidades de dibujo²), con arcos por bulge."""
    total = 0.0
    n = len(points)
    for i in range(n):
        a, b = points[i], points[(i + 1) % n]
        total += a[0] * b[1] - b[0] * a[1]
        bulge = bulges[i] if i < len(bulges) else 0.0
        if bulge:
            chord = math.dist(a, b)
            theta = 4 * math.atan(bulge)
            radius = chord * (abs(bulge) + 1 / abs(bulge)) / 4
            total += math.copysign(radius * radius * (theta - math.sin(theta)), bulge)
    return total / 2


@dataclass(frozen=True)
class Ceiling:
    points: tuple
    kind: str = 'fijo'
    height_m: float | None = None
    bulges: tuple = ()
    room_handle: str | None = None
    room_id: str | None = None
    level_name: str | None = None

    def checked(self, factor):
        if self.kind not in KINDS:
            raise ValueError(_t('Tipo de falso techo no válido.'))
        if self.height_m is not None and not (
                math.isfinite(self.height_m) and 0.5 <= self.height_m <= 20):
            raise ValueError(_t('Altura libre del techo entre 0,50 y 20 m.'))
        pts = tuple(_p(p) for p in self.points)
        if pts and math.dist(pts[0], pts[-1]) <= 1e-9:
            pts = pts[:-1]
        if not 3 <= len(pts) <= 300:
            raise ValueError(_t('El techo necesita entre 3 y 300 vértices.'))
        bulges = tuple(float(b) for b in self.bulges) or (0.0,) * len(pts)
        if len(bulges) != len(pts) or not all(map(math.isfinite, bulges)):
            raise ValueError(_t('Arcos del techo no válidos.'))
        if any(math.dist(a, b) * factor <= 1e-6
               for a, b in zip(pts, pts[1:] + pts[:1])):
            raise ValueError(_t('El techo tiene lados nulos.'))
        area = abs(polygon_area(pts, bulges)) * factor * factor
        if not math.isfinite(area) or area <= 1e-6 or area > 1e6:
            raise ValueError(_t('Superficie de techo no válida.'))
        return replace(self, points=pts, bulges=bulges)

    def area_m2(self, factor):
        return abs(polygon_area(self.points, self.bulges)) * factor * factor

    def clear_height_m(self, level_height_m):
        """Altura libre resuelta; el fijo automático va a 5 cm del techo."""
        if self.height_m is not None:
            return self.height_m
        return max(0.5, float(level_height_m) - AUTO_GAP_M)

    @property
    def centroid(self):
        n = len(self.points)
        return (sum(p[0] for p in self.points) / n,
                sum(p[1] for p in self.points) / n)


def default_height(kind):
    return DEFAULT_HEIGHTS[kind]


def _layer_locked(drawing, layer):
    if layer in drawing.layers and drawing.layers.get(layer).is_locked():
        raise ValueError(_t('La capa {a0} está bloqueada.', a0=layer))


def ensure_layers(drawing, kind):
    """Crea contorno y relleno; el relleno nace desconectado."""
    created = []
    if LAYER not in drawing.layers:
        drawing.layers.add(LAYER, color=COLOR)
        created.append(LAYER)
    fill = FILL_LAYERS[kind]
    if fill not in drawing.layers:
        layer = drawing.layers.add(fill, color=FILL_COLORS[kind])
        try:
            layer.dxf.true_color = (FILL_RGB[kind][0] << 16
                                    | FILL_RGB[kind][1] << 8
                                    | FILL_RGB[kind][2])
        except Exception:
            pass
        layer.off()
        created.append(fill)
    if LINETYPE not in drawing.linetypes:
        drawing.linetypes.add(
            LINETYPE, description='Contorno discontinuo de falso techo',
            pattern=[0.35, 0.20, -0.15])
        created.append(LINETYPE)
    return created


def _tags(ceiling, local):
    tags = [(1000, MARK), (1000, ceiling.kind),
            (1040, -1.0 if ceiling.height_m is None else ceiling.height_m),
            (1000, ceiling.room_id or ''), (1000, ceiling.level_name or '')]
    if ceiling.room_handle:
        tags.append((1005, str(ceiling.room_handle)))
    for point, bulge in zip(local, ceiling.bulges):
        tags.extend(((1040, point[0]), (1040, point[1]), (1040, bulge)))
    return tags


class AddCeiling(Command):
    name = 'Crear falso techo'
    needs_regen = True
    touches_blocks = True

    def __init__(self, document, ceiling):
        _check_modelspace(document)
        self.drawing = document.doc
        self.space(document)
        _layer_locked(self.drawing, LAYER)
        _layer_locked(self.drawing, FILL_LAYERS[ceiling.kind])
        factor = unit_factor(document)
        self.ceiling = ceiling.checked(factor)
        origin = self.ceiling.points[0]
        self.origin = origin
        local = tuple((p[0] - origin[0], p[1] - origin[1])
                      for p in self.ceiling.points)
        self.local = local
        self.tags = _tags(self.ceiling, local)
        self.block_name = PREFIX + uuid.uuid4().hex
        self.entity = Insert.new(dxfattribs={
            'name': self.block_name, 'insert': (*origin, 0),
            'layer': LAYER, 'color': 256})
        self.entity.set_xdata(APPID, self.tags)
        self.entities = [self.entity]
        self._applied = False
        self._created = []
        self._block = None

    def _check(self, document):
        if document.doc is not self.drawing:
            raise ValueError(_t('Usa el dibujo original del techo.'))

    def define(self, base_point=(0, 0, 0)):
        block = self.drawing.blocks.new(self.block_name, base_point=base_point)
        try:
            block.block_record.set_xdata(APPID, self.tags)
            hatch = block.add_hatch(dxfattribs={
                'layer': FILL_LAYERS[self.ceiling.kind], 'color': 256})
            hatch.set_solid_fill(rgb=FILL_RGB[self.ceiling.kind])
            hatch.paths.add_polyline_path(
                [(p[0], p[1], b) for p, b in zip(self.local, self.ceiling.bulges)],
                is_closed=True)
            block.add_lwpolyline(
                [(p[0], p[1], b) for p, b in zip(self.local, self.ceiling.bulges)],
                format='xyb', close=True,
                dxfattribs={'layer': LAYER, 'color': COLOR,
                            'linetype': LINETYPE})
        except Exception:
            self.drawing.blocks.delete_block(self.block_name, safe=False)
            raise
        self._block = block.block_record

    def do(self, document):
        self._check(document)
        if self._applied:
            raise ValueError(_t('El techo ya está insertado.'))
        _layer_locked(self.drawing, LAYER)
        _layer_locked(self.drawing, FILL_LAYERS[self.ceiling.kind])
        created = ensure_layers(self.drawing, self.ceiling.kind)
        self._created.extend(created)
        created_block = False
        try:
            if APPID not in self.drawing.appids:
                self.drawing.appids.new(APPID)
            if self.block_name not in self.drawing.blocks:
                self.define()
                created_block = True
            elif self.drawing.blocks.get(self.block_name).block_record is not self._block:
                raise ValueError(_t('El nombre del bloque de techo ya está ocupado.'))
            self._space.add_entity(self.entity)
        except Exception:
            if self.entity.dxf.get('owner') == self._space.block_record_handle:
                self._space.unlink_entity(self.entity)
            if created_block:
                self.drawing.blocks.delete_block(self.block_name, safe=False)
                self._block = None
            raise
        self._applied = True
        self.removed_handles = []
        document.dirty = True

    def undo(self, document):
        self._check(document)
        if not self._applied:
            return
        self._space.unlink_entity(self.entity)
        self.removed_handles = [self.entity.dxf.handle]
        try:
            self.drawing.blocks.delete_block(self.block_name, safe=True)
            self._block = None
        except Exception:
            pass
        self._applied = False
        document.dirty = True


def ceiling_data(entity, block, factor):
    owner = entity
    if not owner.has_xdata(APPID):
        if block is None or not str(entity.dxf.name).startswith(PREFIX):
            return None
        owner = block.block_record
    if not owner.has_xdata(APPID):
        return None
    tags = owner.get_xdata(APPID)
    names = [str(t.value) for t in tags if t.code == 1000]
    values = [float(t.value) for t in tags if t.code == 1040]
    handles = [str(t.value) for t in tags if t.code == 1005]
    if len(names) != 4 or names[0] != MARK or names[1] not in KINDS:
        raise ValueError(_t('Datos de falso techo no válidos.'))
    if len(values) < 10 or (len(values) - 1) % 3:
        raise ValueError(_t('Contorno de falso techo no válido.'))
    height = None if values[0] < 0 else values[0]
    rest = values[1:]
    points = tuple(zip(rest[0::3], rest[1::3]))
    bulges = tuple(rest[2::3])
    return Ceiling(points, names[1], height, bulges,
                   room_handle=handles[0] if handles else None,
                   room_id=names[2] or None,
                   level_name=names[3] or None).checked(factor)


def read_ceilings(model, *, entity=None, include_hidden_layers=True):
    """Techos visibles en planta; el relleno off no los oculta.

    El INSERT vive en ARQ-TECHOS: si esa capa está apagada/congelada el
    techo no participa en vistas, como las barandillas.  La capa de
    relleno desconectada no cuenta: es el estado normal de trabajo.
    """
    factor = unit_factor(model.doc)
    found = []
    for e in (model.query('INSERT') if entity is None else (entity,)):
        if e.dxftype() != 'INSERT':
            continue
        layer = model.doc.layers.get(e.dxf.layer) if e.dxf.layer in model.doc.layers else None
        if layer is not None and (layer.is_off() or layer.is_frozen()):
            continue
        try:
            if not e.has_xdata(APPID) and not str(e.dxf.name).startswith(PREFIX):
                continue
            original = ceiling_data(e, model.doc.blocks.get(e.dxf.name), factor)
        except Exception:
            continue
        if original is None:
            continue
        matrix = e.matrix44()
        transformed = tuple(matrix.transform((*p, 0.)) for p in original.points)
        if any(abs(p.z) > 1e-6 / factor for p in transformed):
            continue
        points = tuple((p.x, p.y) for p in transformed)
        sx, sy = abs(float(e.dxf.xscale)), abs(float(e.dxf.yscale))
        # Bulges solo sobreviven a escala uniforme sin espejo.
        bulges = original.bulges if abs(sx - sy) <= 1e-9 * max(sx, sy, 1) \
            and float(e.dxf.xscale) * float(e.dxf.yscale) > 0 else (0.0,) * len(points)
        try:
            ceiling = replace(original, points=points, bulges=bulges).checked(factor)
        except ValueError:
            continue
        found.append((e, ceiling))
    return found


def ceilings_of(model):
    return tuple(ceiling for _e, ceiling in read_ceilings(model))


class EditCeiling(Command):
    name = 'Modificar falso techo'
    needs_regen = True
    touches_blocks = True

    def __init__(self, document, entity, ceiling):
        self.plan = AddCeiling(document, ceiling)
        self.entity = entity
        self.entities = [entity]
        self.original = entity.dxf.name
        self.original_layer = entity.dxf.layer
        self.old_tags = tuple(entity.get_xdata(APPID)) if entity.has_xdata(APPID) else ()
        base = document.doc.blocks[self.original].block.dxf.base_point
        self.base = base - self.plan.entity.dxf.insert

    def _rewrite(self, name, tags, layer=None):
        self.entity.dxf.name = name
        if layer is not None:
            self.entity.dxf.layer = layer
        if tags:
            self.entity.set_xdata(APPID, tags)
        elif self.entity.has_xdata(APPID):
            self.entity.discard_xdata(APPID)

    def do(self, document):
        plan, entity = self.plan, self.entity
        if (document.doc is not plan.drawing or not entity.is_alive
                or entity.dxf.name != self.original
                or entity.dxf.owner != plan._space.block_record_handle):
            raise ValueError(_t('El falso techo ha cambiado.'))
        if document.doc.layers.get(entity.dxf.layer).is_locked():
            raise ValueError(_t('La capa del falso techo está bloqueada.'))
        ensure_layers(plan.drawing, plan.ceiling.kind)
        created = plan.block_name not in plan.drawing.blocks
        if created:
            plan.define(self.base)
        elif plan.drawing.blocks[plan.block_name].block_record is not plan._block:
            raise ValueError(_t('El nombre del bloque de techo ya está ocupado.'))
        try:
            self._rewrite(plan.block_name, plan.tags, LAYER)
        except Exception:
            self._rewrite(self.original, self.old_tags, self.original_layer)
            if created:
                plan.drawing.blocks.delete_block(plan.block_name, safe=True)
            raise
        document.dirty = True

    def undo(self, document):
        self._rewrite(self.original, self.old_tags, self.original_layer)
        document.dirty = True


def room_at_point(document, point):
    """Estancia existente bajo el punto: (entidad, contorno, datos)."""
    from . import actions
    from .roomassoc import boundary_geometry
    best = None
    for entity in document.doc.modelspace():
        if entity.dxftype() not in ('LWPOLYLINE', 'POLYLINE'):
            continue
        try:
            data = actions._data(entity)
        except Exception:
            continue
        if not data or data.get('type') != 'room':
            continue
        try:
            geometry = boundary_geometry(entity)
        except Exception:
            continue
        if geometry.contains(point):
            if best is None or geometry.area < best[1].area:
                best = (entity, geometry, data)
    return best


def sync_plan(document, *, _candidates=None):
    """Plan derivado: techos ligados a estancia siguen su contorno."""
    from . import actions
    from .roomassoc import boundary_geometry
    factor = unit_factor(document)
    changes, warnings = [], []
    rooms = {}
    for entity in document.doc.modelspace():
        if entity.dxftype() not in ('LWPOLYLINE', 'POLYLINE'):
            continue
        try:
            data = actions._data(entity)
        except Exception:
            continue
        if data and data.get('type') == 'room':
            rooms[str(entity.dxf.handle)] = (entity, data)
            if data.get('room_id'):
                rooms.setdefault(str(data['room_id']), (entity, data))
    for entity, ceiling in read_ceilings(document.doc.modelspace()):
        if not ceiling.room_handle and not ceiling.room_id:
            continue
        found = rooms.get(str(ceiling.room_handle)) or rooms.get(str(ceiling.room_id))
        if found is None:
            continue
        room_entity, _data = found
        try:
            geometry = boundary_geometry(room_entity)
            updated = replace(ceiling, points=tuple(geometry.points),
                              bulges=tuple(geometry.bulges),
                              room_handle=str(room_entity.dxf.handle)).checked(factor)
        except Exception:
            warnings.append(_t('Un falso techo ligado a estancia no se ha podido actualizar.'))
            continue
        if (len(updated.points) != len(ceiling.points)
                or any(math.dist(a, b) > 1e-9
                       for a, b in zip(updated.points, ceiling.points))
                or updated.bulges != ceiling.bulges
                or updated.room_handle != ceiling.room_handle):
            changes.append((entity, updated))
    return _SyncPlan(tuple(changes), tuple(dict.fromkeys(warnings)), document.doc)


@dataclass
class _SyncPlan:
    changes: tuple
    warnings: tuple = ()
    _drawing: object = None
    statuses: dict = None

    def __post_init__(self):
        if self.statuses is None:
            self.statuses = {}


def apply_sync(document, plan):
    if document.doc is not plan._drawing:
        raise ValueError(_t('El dibujo cambió antes de actualizar los techos.'))
    changed = []
    for entity, ceiling in plan.changes:
        if not entity.is_alive:
            continue
        EditCeiling(document, entity, ceiling).do(document)
        changed.append(entity)
    return tuple(changed)
