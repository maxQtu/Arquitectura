# SPDX-License-Identifier: GPL-3.0-or-later
"""Falsos techos inteligentes: contorno discontinuo + relleno por tipo.

Cada techo es un INSERT nativo (como barandillas): el contorno va en
ARQ-TECHOS (color 9, discontinuo) y el relleno sólido en la capa de su
tipo, que se enciende al crear el techo para ver el sombreado; en
secciones, alzados y perspectivas el falso techo no se dibuja
(Alfonso lo dibuja a mano en sección).  La altura libre se guarda en metros;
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
# El marrón anterior (216, 190, 170) caía, al imprimir con CTB, en el
# ACI más cercano 9 —una de las plumillas que imprimen en negro—, así
# que la masa de exterior salía negra en el PDF aunque en pantalla se
# veía marrón. Este tono, casi el mismo, cae en el ACI 31 y sobrevive.
FILL_RGB = {'fijo': (196, 224, 178), 'desmontable': (250, 240, 190),
            'exterior': (220, 180, 140)}
# Tono antiguo de exterior, para reconocer los techos ya dibujados y
# regenerarlos con el nuevo al sincronizar.
_OLD_EXTERIOR_RGB = (216, 190, 170)
FILL_COLORS = {'fijo': 92, 'desmontable': 51, 'exterior': 42}
DEFAULT_HEIGHTS = {'fijo': None, 'desmontable': 2.30, 'exterior': 2.30}
AUTO_GAP_M = 0.05
LABEL_COLOR = 8
LABEL_HEIGHT_M = 0.12
DEFAULT_LEVEL_HEIGHT_M = 2.7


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


def _simplify(ring):
    pts = []
    for q in ring:
        if not pts or math.dist(q, pts[-1]) > 1e-9:
            pts.append(q)
    if len(pts) > 1 and math.dist(pts[0], pts[-1]) <= 1e-9:
        pts.pop()
    changed = True
    while changed and len(pts) > 3:
        changed = False
        for i in range(len(pts)):
            a, b, c = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
            cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
            if abs(cross) <= 1e-12:
                pts.pop(i); changed = True; break
    return tuple(pts)


def _inside(ring, point):
    inside = False
    for a, b in zip(ring, ring[1:] + ring[:1]):
        if (a[1] > point[1]) != (b[1] > point[1]):
            x = a[0] + (point[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if point[0] < x:
                inside = not inside
    return inside


def _clip_hole(ring, outline):
    """Hueco (pilar) recortado al contorno del techo."""
    stair, outline = _simplify(ring), _simplify(outline)
    if len(stair) < 3 or len(outline) < 3:
        return ()
    try:
        from ezdxf.math.clipping import greiner_hormann_intersection
        pieces = greiner_hormann_intersection(stair, outline)
        if not pieces:
            # Pilar pegado al borde: su cara coincide al milímetro con
            # el contorno del techo y Greiner-Hormann no encuentra
            # intersección.  Una perturbación invisible lo desbloquea
            # sin mover el hueco.
            xs = [q[0] for q in stair]
            ys = [q[1] for q in stair]
            eps = max(max(xs) - min(xs), max(ys) - min(ys), 1.0) * 1e-9
            pieces = greiner_hormann_intersection(
                [(x + eps, y + eps) for x, y in stair], outline)
    except Exception:
        pieces = []
    result = []
    for piece in pieces or ():
        ring = _simplify(tuple((float(q.x), float(q.y)) for q in piece))
        if len(ring) >= 3 and abs(polygon_area(ring)) > 1e-12:
            result.append(ring)
    if result:
        return tuple(result)
    # Sin intersecciones reales: o el pilar está dentro, o fuera.
    if all(_inside(outline, q) or _on_ring(outline, q) for q in stair):
        return (stair,)
    return ()


def _on_ring(ring, point):
    for a, b in zip(ring, ring[1:] + ring[:1]):
        length = math.dist(a, b)
        if length <= 1e-12:
            continue
        cross = abs((point[0] - a[0]) * (b[1] - a[1])
                    - (point[1] - a[1]) * (b[0] - a[0])) / length
        dot = ((point[0] - a[0]) * (b[0] - a[0])
               + (point[1] - a[1]) * (b[1] - a[1])) / length
        if cross <= 1e-9 and -1e-9 <= dot <= length + 1e-9:
            return True
    return False


def _pillar_ring(pillar):
    """Contorno en planta de un pilar; el circular, polígono de 64 lados."""
    if pillar.circular:
        cx, cy = pillar.center
        return tuple((cx + pillar.radius * math.cos(i * math.tau / 64),
                      cy + pillar.radius * math.sin(i * math.tau / 64))
                     for i in range(64))
    return tuple(pillar.points)


def pillar_holes(document, points, factor=None):
    """Huecos de pilar (rectangular o circular) dentro del techo.

    La escalera ya no se descuenta (decisión de Alfonso, dev.130):
    solo los pilares que caen dentro del contorno, recortados a él
    si van pegados al borde.
    """
    try:
        from .pillar_elevations import read_pillars
        model = document.doc.modelspace()
        inventory = list(read_pillars(model))
    except Exception:
        return ()
    holes = []
    for pillar in inventory:
        holes.extend(_clip_hole(_pillar_ring(pillar), tuple(points)))
    # Pilares duplicados/solapados idénticos no descuentan dos veces.
    return tuple(dict.fromkeys(holes))


def with_pillar_holes(document, ceiling):
    return replace(ceiling, holes=pillar_holes(document, ceiling.points))


def refresh_pillar_holes(document, ceilings):
    """Recalcula los huecos de pilar de techos ya dibujados.

    Al generar cuadro o IGZ se recalcula contra los pilares actuales
    en vez de fiarse de lo guardado: así un techo antiguo con hueco
    de escalera lo pierde y gana el de pilares sin rehacerlo.
    """
    return tuple(with_pillar_holes(document, ceiling)
                 for ceiling in ceilings)


@dataclass(frozen=True)
class Ceiling:
    points: tuple
    kind: str = 'fijo'
    height_m: float | None = None
    bulges: tuple = ()
    room_handle: str | None = None
    room_id: str | None = None
    level_name: str | None = None
    # Huecos descontados (pilares): tuplas de puntos.
    holes: tuple = ()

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
        holes = []
        for hole in self.holes or ():
            ring = tuple(_p(q) for q in hole)
            if ring and math.dist(ring[0], ring[-1]) <= 1e-9:
                ring = ring[:-1]
            ring = _simplify(ring)
            if len(ring) >= 3 and abs(polygon_area(ring)) * factor * factor > 1e-6:
                holes.append(ring)
        if sum(abs(polygon_area(h)) for h in holes) * factor * factor >= area:
            raise ValueError(_t('Los pilares cubren todo el techo.'))
        return replace(self, points=pts, bulges=bulges, holes=tuple(holes))

    def area_m2(self, factor):
        gross = abs(polygon_area(self.points, self.bulges))
        holes = sum(abs(polygon_area(h)) for h in self.holes or ())
        return max(0.0, gross - holes) * factor * factor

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


def ensure_layers(drawing, kind, *, turn_on=False):
    """Crea contorno y relleno.

    Al crear un techo (turn_on) la capa de sombreado se enciende para
    verlo; en ediciones y sincronizaciones se respeta su estado.
    """
    created = []
    if LAYER not in drawing.layers:
        drawing.layers.add(LAYER, color=COLOR)
        created.append(LAYER)
    fill = FILL_LAYERS[kind]
    if fill not in drawing.layers:
        layer = drawing.layers.add(fill, color=FILL_COLORS[kind])
        created.append(fill)
    else:
        layer = drawing.layers.get(fill)
    # La capa de exterior ya creada con el marrón antiguo pasa al
    # nuevo; un color puesto a mano por el usuario se respeta.
    try:
        old = (_OLD_EXTERIOR_RGB[0] << 16 | _OLD_EXTERIOR_RGB[1] << 8
               | _OLD_EXTERIOR_RGB[2])
        if kind == 'exterior' and layer.dxf.get('true_color') == old:
            layer.dxf.true_color = (FILL_RGB[kind][0] << 16
                                    | FILL_RGB[kind][1] << 8
                                    | FILL_RGB[kind][2])
        elif fill in created:
            layer.dxf.true_color = (FILL_RGB[kind][0] << 16
                                    | FILL_RGB[kind][1] << 8
                                    | FILL_RGB[kind][2])
    except Exception:
        pass
    if turn_on:
        drawing.layers.get(fill).on()
    if LINETYPE not in drawing.linetypes:
        drawing.linetypes.add(
            LINETYPE, description='Contorno discontinuo de falso techo',
            pattern=[0.35, 0.20, -0.15])
        created.append(LINETYPE)
    return created


def _tags(ceiling, local):
    origin = ceiling.points[0]
    holes = tuple(tuple((q[0] - origin[0], q[1] - origin[1]) for q in hole)
                  for hole in ceiling.holes or ())
    tags = [(1000, MARK), (1000, ceiling.kind),
            (1040, -1.0 if ceiling.height_m is None else ceiling.height_m),
            (1000, ceiling.room_id or ''), (1000, ceiling.level_name or '')]
    if holes:
        tags.append((1000, 'holes:' + ','.join(str(len(h)) for h in holes)))
    if ceiling.room_handle:
        tags.append((1005, str(ceiling.room_handle)))
    for point, bulge in zip(local, ceiling.bulges):
        tags.extend(((1040, point[0]), (1040, point[1]), (1040, bulge)))
    for hole in holes:
        for point in hole:
            tags.extend(((1040, point[0]), (1040, point[1]), (1040, 0.0)))
    return tags



def _dist_to_ring(ring, point):
    best = None
    for a, b in zip(ring, ring[1:] + ring[:1]):
        vx, vy = b[0] - a[0], b[1] - a[1]
        length2 = vx * vx + vy * vy
        t = 0.0 if not length2 else max(0.0, min(1.0,
            ((point[0] - a[0]) * vx + (point[1] - a[1]) * vy) / length2))
        d = math.dist(point, (a[0] + t * vx, a[1] + t * vy))
        best = d if best is None else min(best, d)
    return best or 0.0


def label_point(ceiling):
    """Centro del techo para el texto h=, fuera de los pilares."""
    pts = ceiling.points
    area = polygon_area(pts, ceiling.bulges)
    if abs(area) > 1e-12:
        cx = cy = 0.0
        for a, b in zip(pts, pts[1:] + pts[:1]):
            cross = a[0] * b[1] - b[0] * a[1]
            cx += (a[0] + b[0]) * cross
            cy += (a[1] + b[1]) * cross
        center = (cx / (6 * area), cy / (6 * area))
    else:
        center = ceiling.centroid
    holes = ceiling.holes or ()
    if _inside(pts, center) and not any(_inside(h, center) for h in holes):
        return center
    # Centroide fuera (forma en L) o sobre un pilar: punto interior
    # más alejado de los bordes, por muestreo de la caja envolvente.
    xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
    best, best_d = center, -1.0
    steps = 24
    for i in range(steps + 1):
        for j in range(steps + 1):
            q = (min(xs) + (max(xs) - min(xs)) * i / steps,
                 min(ys) + (max(ys) - min(ys)) * j / steps)
            if not _inside(pts, q) or any(_inside(h, q) for h in holes):
                continue
            d = min([_dist_to_ring(pts, q)]
                    + [_dist_to_ring(h, q) for h in holes])
            if d > best_d:
                best, best_d = q, d
    return best


def resolved_height_m(document, ceiling):
    """Altura libre sobre el suelo inferior, para el texto h=."""
    if ceiling.height_m is not None:
        return ceiling.height_m
    level_height = DEFAULT_LEVEL_HEIGHT_M
    try:
        from .project_levels import read_project
        project = read_project(document)
        if project is not None:
            levels = [l for l in project.levels if l.height_m > 0]
            named = [l for l in levels
                     if ceiling.level_name
                     and l.name.casefold() == ceiling.level_name.casefold()]
            if named:
                level_height = named[0].height_m
            elif len(levels) == 1:
                level_height = levels[0].height_m
    except Exception:
        pass
    return ceiling.clear_height_m(level_height)


def height_label(document, ceiling):
    return f'h={resolved_height_m(document, ceiling):.2f}'


def area_label(ceiling, factor):
    """Superficie neta (descontando pilares) para bajo el texto h=."""
    return f'{ceiling.area_m2(factor):.2f} m²'


class AddCeiling(Command):
    name = 'Crear falso techo'
    needs_regen = True
    touches_blocks = True

    def __init__(self, document, ceiling):
        _check_modelspace(document)
        self.document = document
        self.drawing = document.doc
        self.space(document)
        _layer_locked(self.drawing, LAYER)
        _layer_locked(self.drawing, FILL_LAYERS[ceiling.kind])
        factor = unit_factor(document)
        self.factor = factor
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
            origin = self.ceiling.points[0]
            local_holes = [tuple((q[0] - origin[0], q[1] - origin[1])
                                 for q in hole)
                           for hole in self.ceiling.holes or ()]
            for hole in local_holes:
                hatch.paths.add_polyline_path(
                    [(q[0], q[1], 0.0) for q in hole], is_closed=True)
            block.add_lwpolyline(
                [(p[0], p[1], b) for p, b in zip(self.local, self.ceiling.bulges)],
                format='xyb', close=True,
                dxfattribs={'layer': LAYER, 'color': COLOR,
                            'linetype': LINETYPE})
            for hole in local_holes:
                block.add_lwpolyline(
                    [(q[0], q[1], 0.0) for q in hole],
                    format='xyb', close=True,
                    dxfattribs={'layer': LAYER, 'color': COLOR,
                                'linetype': LINETYPE})
            center = label_point(self.ceiling)
            from ezdxf.enums import TextEntityAlignment
            # h= y, debajo, la superficie neta, mismo texto mini color 8.
            label_h = LABEL_HEIGHT_M / self.factor
            for dy, label in ((0.675, height_label(self.document,
                                                   self.ceiling)),
                              (-0.675, area_label(self.ceiling,
                                                  self.factor))):
                text = block.add_text(
                    label,
                    dxfattribs={'layer': LAYER, 'color': LABEL_COLOR,
                                'height': label_h})
                text.set_placement(
                    (center[0] - origin[0],
                     center[1] - origin[1] + dy * label_h),
                    align=TextEntityAlignment.MIDDLE_CENTER)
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
        created = ensure_layers(self.drawing, self.ceiling.kind, turn_on=True)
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
    hole_sizes = []
    if len(names) == 5 and names[4].startswith('holes:'):
        try:
            hole_sizes = [int(v) for v in names[4][6:].split(',') if v]
        except ValueError:
            raise ValueError(_t('Datos de falso techo no válidos.'))
        names = names[:4]
    if len(names) != 4 or names[0] != MARK or names[1] not in KINDS:
        raise ValueError(_t('Datos de falso techo no válidos.'))
    if len(values) < 10 or (len(values) - 1) % 3:
        raise ValueError(_t('Contorno de falso techo no válido.'))
    height = None if values[0] < 0 else values[0]
    rest = values[1:]
    total = len(rest) // 3
    outer = total - sum(hole_sizes)
    if outer < 3 or any(n < 3 for n in hole_sizes):
        raise ValueError(_t('Contorno de falso techo no válido.'))
    points = tuple(zip(rest[0:outer * 3:3], rest[1:outer * 3:3]))
    bulges = tuple(rest[2:outer * 3:3])
    holes, offset = [], outer
    for size in hole_sizes:
        chunk = rest[offset * 3:(offset + size) * 3]
        holes.append(tuple(zip(chunk[0::3], chunk[1::3])))
        offset += size
    return Ceiling(points, names[1], height, bulges,
                   room_handle=handles[0] if handles else None,
                   room_id=names[2] or None,
                   level_name=names[3] or None,
                   holes=tuple(holes)).checked(factor)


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
        holes = tuple(
            tuple((lambda v: (v.x, v.y))(matrix.transform((*q, 0.)))
                  for q in hole)
            for hole in original.holes or ())
        try:
            ceiling = replace(original, points=points, bulges=bulges,
                              holes=holes).checked(factor)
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


def _holes_equal(a, b):
    if len(a or ()) != len(b or ()):
        return False
    return all(len(x) == len(y) and all(
        math.dist(p, q) <= 1e-7 for p, q in zip(x, y))
        for x, y in zip(a or (), b or ()))


def _has_old_exterior_fill(document, entity, ceiling):
    """Techo de exterior dibujado con el marrón que imprimía negro."""
    if ceiling.kind != 'exterior':
        return False
    old = (_OLD_EXTERIOR_RGB[0] << 16 | _OLD_EXTERIOR_RGB[1] << 8
           | _OLD_EXTERIOR_RGB[2])
    try:
        block = document.doc.blocks.get(entity.dxf.name)
        return any(e.dxftype() == 'HATCH'
                   and e.dxf.get('true_color') == old for e in block)
    except Exception:
        return False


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
            # Sin estancia: solo seguir a los pilares, para que el
            # hueco y la superficie bajo el h= queden al día.
            try:
                updated = with_pillar_holes(document, ceiling).checked(factor)
            except Exception:
                continue
            if not _holes_equal(updated.holes, ceiling.holes) or \
                    _has_old_exterior_fill(document, entity, ceiling):
                changes.append((entity, updated))
            continue
        found = rooms.get(str(ceiling.room_handle)) or rooms.get(str(ceiling.room_id))
        if found is None:
            continue
        room_entity, _data = found
        try:
            geometry = boundary_geometry(room_entity)
            updated = replace(ceiling, points=tuple(geometry.points),
                              bulges=tuple(geometry.bulges),
                              room_handle=str(room_entity.dxf.handle),
                              holes=pillar_holes(document, geometry.points,
                                                factor)).checked(factor)
        except Exception:
            warnings.append(_t('Un falso techo ligado a estancia no se ha podido actualizar.'))
            continue
        if (len(updated.points) != len(ceiling.points)
                or any(math.dist(a, b) > 1e-9
                       for a, b in zip(updated.points, ceiling.points))
                or updated.bulges != ceiling.bulges
                or updated.holes != ceiling.holes
                or updated.room_handle != ceiling.room_handle
                or _has_old_exterior_fill(document, entity, ceiling)):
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
