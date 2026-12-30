# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit 2D batch editing of authoritative axes and hosted carpentry.

Planning is detached from the DXF. A confirmed edit writes the scene once,
using the existing differential projection and one host history entry.
"""
from __future__ import annotations
from .textos import _t

from dataclasses import replace
import math
from core.commands import Command
from .actions import _check_modelspace
from .axis_scene import WallScene, _opening_wall_geometry, _opening_end_limits
from .axis_scene_dxf import read_scene, write_scene
from .axis_walls import AxisWall, CurvedAxisWall, _BoxIndex, _inside, _cut_params
from .special_walls import is_shunt

WALL_FIELDS = ('layer', 'color', 'linetype', 'lineweight', 'layers')
OPENING_FIELDS = ('width', 'catalog_command', 'frame_width', 'frame_depth',
                  'leaf_thickness', 'sill_m', 'height_m', 'type_name')


def _unique(ids):
    keys = tuple(dict.fromkeys(ids))
    if not keys:
        raise ValueError('Selecciona al menos un elemento inteligente.')
    return keys


def _positive(value):
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError('Introduce una distancia positiva y finita.')
    return value


def normal(wall):
    length = math.dist(wall.start, wall.end)
    return (-(wall.end[1]-wall.start[1])/length,
            (wall.end[0]-wall.start[0])/length)


def face_side(wall, point):
    if not isinstance(wall, AxisWall):
        raise ValueError('La alineación de caras requiere muros rectos.')
    nx, ny = normal(wall)
    return 1 if (point[0]-wall.start[0])*nx+(point[1]-wall.start[1])*ny >= 0 else -1


def _translate(wall, dx, dy, **kw):
    return replace(wall, start=(wall.start[0]+dx, wall.start[1]+dy),
                   end=(wall.end[0]+dx, wall.end[1]+dy), **kw)


def _corner_hosts(scene):
    return {key for c in scene.corner_openings.values() for key in (c.wall_a, c.wall_b)}


def wall_changes(scene, ids, thickness=None, *, fixed=0, source_id=None):
    """fixed: 0 axis, +1 left face, -1 right face (axis start -> end)."""
    if fixed not in (0, 1, -1):
        raise ValueError('Referencia de espesor no válida.')
    ids = _unique(ids)
    source = scene.get(source_id) if source_id is not None else None
    thickness = _positive(source.thickness if source is not None else thickness)
    expanded = scene.connected_component(ids)
    if source is not None and set(expanded) & set(scene.connected_component((source_id,))):
        raise ValueError('El destino pertenece al conjunto de origen.')
    if set(expanded) & _corner_hosts(scene):
        raise ValueError('Edita individualmente los muros con carpinterías antiguas de esquina.')
    joined = {key for pair in scene.connections for key in pair}
    result = {}
    for key in expanded:
        old = scene.get(key)
        if source is not None and is_shunt(old) != is_shunt(source):
            raise ValueError('El shunt conserva su tipo y su capa.')
        props = {k: getattr(source, k) for k in WALL_FIELDS} if source is not None else {}
        props['thickness'] = thickness
        if source is None and old.layers:
            from .axis_walls import scaled_layers
            props['layers'] = scaled_layers(old.layers, thickness/old.thickness)
        if fixed and key in joined and thickness != old.thickness:
            raise ValueError('Para una unión tangencial JOIN, utiliza Eje fijo.')
        if isinstance(old, CurvedAxisWall):
            if fixed and thickness != old.thickness:
                raise ValueError('En muros curvos utiliza Eje fijo.')
            result[key] = replace(old, **props)
        else:
            ratio = thickness/old.thickness
            props.update(start_skew=old.start_skew*ratio, end_skew=old.end_skew*ratio)
            nx, ny = normal(old)
            shift = fixed*(old.thickness-thickness)/2
            result[key] = _translate(old, nx*shift, ny*shift, **props)
    return result


def aligned_walls(scene, source_id, source_side, targets):
    """Align picked faces of parallel straight walls, keeping thickness/length."""
    source = scene.get(source_id)
    if not isinstance(source, AxisWall) or source_side not in (-1, 1):
        raise ValueError('Selecciona una cara recta de referencia.')
    sn = normal(source)
    sp = (source.start[0]+sn[0]*source_side*source.thickness/2,
          source.start[1]+sn[1]*source_side*source.thickness/2)
    joined = {key for pair in scene.connections for key in pair} | _corner_hosts(scene)
    changes = {}
    for key in _unique(targets):
        side = targets[key]
        wall = scene.get(key)
        if key == source_id or not isinstance(wall, AxisWall) or side not in (-1,1):
            raise ValueError('Selecciona otra cara de un muro recto.')
        if key in joined:
            raise ValueError('No se puede desplazar independientemente una unión JOIN o de esquina.')
        n = normal(wall)
        if abs(sn[0]*n[1]-sn[1]*n[0]) > 1e-8:
            raise ValueError('Las caras de los muros deben ser paralelas.')
        # Subtract local coordinates before dotting to retain precision on surveys.
        shift = ((sp[0]-wall.start[0])*n[0]+(sp[1]-wall.start[1])*n[1]
                 - side*wall.thickness/2)
        changes[key] = _translate(wall, n[0]*shift, n[1]*shift)
    return changes


def opening_changes(scene, ids, operation, *, source_id=None, distance=None, mode=0):
    """Build a final set of openings; validate simultaneously on confirmation."""
    ids = _unique(ids)
    source = scene.openings.get(source_id) if source_id is not None else None
    if operation == 'match' and (source is None or source.custom_model):
        raise ValueError('Selecciona una carpintería de catálogo no personalizada.')
    if operation == 'distance':
        distance = _positive(distance)
        if mode not in (0,1):
            raise ValueError('Referencia de distancia no válida.')
    result = {}
    for key in ids:
        if key not in scene.openings:
            raise ValueError('Esta herramienta no edita carpinterías antiguas de esquina.')
        old = scene.openings[key]
        wall = scene.get(old.wall_id)
        length = math.dist(wall.start, wall.end)
        if operation == 'match':
            if key == source_id or old.kind != source.kind or old.custom_model:
                raise ValueError('Iguala solo otras carpinterías de la misma familia (puerta/ventana), no personalizadas.')
            # Keep destination orientation and station; copy dimensions/type and levels.
            result[key] = replace(old, **{k: getattr(source, k) for k in OPENING_FIELDS})
        elif operation == 'center':
            result[key] = replace(old, station=.5)
        elif operation == 'distance':
            station = (distance+old.width/2)/length
            result[key] = replace(old, station=station if mode == 0 else 1-station)
        elif operation == 'flip':
            if old.kind != 'door' or mode not in (0,1,2):
                raise ValueError('El cambio de apertura múltiple requiere puertas.')
            result[key] = replace(old, handing=('right' if old.handing=='left' else 'left')
                                  if mode in (0,2) else old.handing,
                                  side=-old.side if mode in (1,2) else old.side)
        else:
            raise ValueError('Operación de carpintería no válida.')
    return result


def _opening_box(wall, op):
    length = math.dist(wall.start, wall.end)
    nx, ny = normal(wall)
    ux, uy = ny, -nx
    points = [(wall.start[0]+t*ux+s*nx, wall.start[1]+t*uy+s*ny)
              for t in (op.station*length-op.width/2, op.station*length+op.width/2)
              for s in (-wall.thickness/2, wall.thickness/2)]
    return (min(p[0] for p in points), min(p[1] for p in points),
            max(p[0] for p in points), max(p[1] for p in points))


def _polygons_touch(first, second, tol):
    if _inside(first[0], second, tol) >= 0 or _inside(second[0], first, tol) >= 0:
        return True
    for a,b in zip(first,first[1:]+first[:1]):
        for c,d in zip(second,second[1:]+second[:1]):
            if _cut_params(a,b,c,d,tol) or _cut_params(c,d,a,b,tol):
                return True
    return False


def _validate_contacts(before, after, wall_ids):
    # The existing union engine will resolve surviving L/T/X junctions. Do
    # not let a thickness reduction or alignment silently open an old joint;
    # adjusting adjoining axes automatically would modify unselected walls.
    if not wall_ids:
        return
    old, index, owners, _ = _opening_wall_geometry(before.walls, before.tolerance)
    new, _, new_owners, _ = _opening_wall_geometry(after.walls, after.tolerance)
    ids = {i:k for k,i in owners.items()}
    tol = after.tolerance*10
    checked = set()
    for key in wall_ids:
        i = owners[key]
        if old[i] == new[new_owners[key]]:
            continue
        for j in index.query(index.boxes[i], tol):
            if i==j:
                continue
            pair = tuple(sorted((i,j)))
            if pair in checked:
                continue
            checked.add(pair)
            other = ids[j]
            if (_polygons_touch(old[i],old[j],tol) and
                    not _polygons_touch(new[new_owners[key]],new[new_owners[other]],tol)):
                raise ValueError('El cambio abriría un encuentro existente entre muros; ajusta primero los extremos o usa Eje fijo.')


def _validate_openings(before, after, wall_ids, opening_ids):
    """Check only changed openings and geometry close to altered footprints.

    One spatial index for the final candidate, not one rebuilt per opening.
    Existing unrelated historic geometry is not revalidated unnecessarily.
    """
    if not after.openings or not (wall_ids or opening_ids):
        return
    geometry = _opening_wall_geometry(after.walls, after.tolerance)
    polygons, _, owners, errors = geometry
    changed_index = None
    if wall_ids:
        old_polys, _, old_owners, old_errors = _opening_wall_geometry(before.walls, before.tolerance)
        boxes = []
        for key, i in owners.items():
            j = old_owners.get(key)
            if j is not None and polygons[i] == old_polys[j] and errors[i] == old_errors[j]:
                continue
            q, e = polygons[i], errors[i]
            boxes.append((min(x for x,y in q)-e, min(y for x,y in q)-e,
                          max(x for x,y in q)+e, max(y for x,y in q)+e))
        changed_index = _BoxIndex(boxes)
    by_wall = {}
    affected = set(opening_ids)
    tol = after.tolerance
    for op in after.openings.values():
        wall = after.get(op.wall_id)
        by_wall.setdefault(op.wall_id, []).append(op)
        if op.wall_id in wall_ids or (changed_index and changed_index.query(_opening_box(wall, op), tol*10)):
            affected.add(op.opening_id)
        if op.opening_id not in affected:
            continue
        length = math.dist(wall.start, wall.end)
        low, high = op.station*length-op.width/2, op.station*length+op.width/2
        start_margin, end_margin = _opening_end_limits(wall, tol)
        if low <= start_margin or high >= length-end_margin:
            raise ValueError(_t('{a0}: el hueco debe quedar separado de los extremos del muro.', a0=op.opening_id))
        after._check_opening_footprint(wall, low, high, after.walls, geometry=geometry)
        if op.custom_model:
            from .custom_carpentry import check_dimensions
            check_dimensions(op, wall.thickness, after.metres_per_unit)
        for corner in after.corner_openings.values():
            if op.wall_id not in (corner.wall_a,corner.wall_b):
                continue
            first = op.wall_id == corner.wall_a
            at_start = corner.a_start if first else corner.b_start
            arm = corner.width_a if first else corner.width_b
            if (at_start and low <= arm+tol) or (not at_start and high >= length-arm-tol):
                raise ValueError('Carpintería solapada con un hueco de esquina.')
    # Validate the final state, not the intermediate result of sequential edits.
    for key, group in by_wall.items():
        if not any(o.opening_id in affected for o in group):
            continue
        length = math.dist(after.get(key).start, after.get(key).end)
        for i, first in enumerate(group):
            for second in group[i+1:]:
                if (first.opening_id in affected or second.opening_id in affected) and abs(first.station-second.station)*length < (first.width+second.width)/2+tol:
                    raise ValueError('Los huecos de un mismo muro no pueden solaparse.')


def unlocked(document, layers):
    for name in set(layers):
        if name in document.doc.layers and document.doc.layers.get(name).is_locked():
            raise ValueError(_t('La capa {a0} está bloqueada.', a0=name))


class BatchAxisChange(Command):
    """One host undo/redo entry. No DXF write until the whole batch is valid."""
    needs_regen = True

    def __init__(self, document, original, *, walls=None, openings=None, name='Arquitectura: edición múltiple'):
        _check_modelspace(document)
        self.space(document)
        self.document = document
        self.name = name
        self.before = original.to_json()
        if read_scene(document.doc).to_json() != self.before:
            raise ValueError('El dibujo ha cambiado; repite la selección.')
        walls = {k:v for k,v in (walls or {}).items() if v != original.get(k)}
        openings = {k:v for k,v in (openings or {}).items() if v != original.openings[k]}
        self.changed = bool(walls or openings)
        self.layers = {original.get(k).layer for k in walls} | {w.layer for w in walls.values()}
        affected_openings = [op for op in original.openings.values() if op.wall_id in walls or op.opening_id in openings]
        if affected_openings:
            self.layers.add('ARQ-CARPINTERIAS')
            self.layers.update(original.get(op.wall_id).layer for op in affected_openings)
        unlocked(document, self.layers)
        candidate = WallScene.from_json(self.before)
        candidate.metres_per_unit = original.metres_per_unit
        for key, wall in walls.items():
            if key != wall.wall_id:
                raise ValueError('Identificador de muro no válido.')
            if wall.layer not in document.doc.layers:
                raise ValueError('La capa de destino no existe.')
            if wall.linetype.upper() not in ('BYLAYER','BYBLOCK') and wall.linetype not in document.doc.linetypes:
                raise ValueError('Tipo de línea no definido en el dibujo.')
        for key, op in openings.items():
            if key != op.opening_id or op.wall_id != original.openings[key].wall_id:
                raise ValueError('No se puede cambiar la asociación de un hueco.')
        candidate._walls.update(walls)
        candidate.openings.update(openings)
        self.after = candidate.to_json()
        # Round-trip validates tangential connections and legacy corner geometry.
        WallScene.from_json(self.after)
        changed_geometry = {k for k,w in walls.items()
                            if (w.thickness != original.get(k).thickness or
                                w.start != original.get(k).start or w.end != original.get(k).end or
                                w.layer != original.get(k).layer)}
        _validate_contacts(original,candidate,changed_geometry)
        changed_openings = {k for k,o in openings.items()
                            if (o.station != original.openings[k].station or
                                o.width != original.openings[k].width or
                                o.custom_model != original.openings[k].custom_model)}
        _validate_openings(original, candidate, changed_geometry, changed_openings)
        self._applied = False

    def do(self, document):
        if document is not self.document or self._applied or read_scene(document.doc).to_json() != self.before:
            raise ValueError('El dibujo ha cambiado antes de confirmar la edición.')
        unlocked(document, self.layers)
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if document is not self.document or not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('El dibujo ha cambiado antes de deshacer la edición.')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


def preview_changes(scene, walls, openings):
    """Lightweight local outlines/symbols. Never rebuild full projection here."""
    out = []
    for wall in walls.values():
        q = wall.polygon() if isinstance(wall, CurvedAxisWall) else wall.quad()
        out.extend(zip(q, q[1:]+q[:1]))
    from .axis_scene import _straight_opening_symbols
    candidates = {op.opening_id: op for op in scene.openings.values() if op.wall_id in walls}
    candidates.update(openings)
    for op in candidates.values():
        wall = walls.get(op.wall_id, scene.get(op.wall_id))
        out.extend((a,b) for a,b,*_ in _straight_opening_symbols(wall,op,scene.tolerance,scene.metres_per_unit))
        length = math.dist(wall.start,wall.end)
        nx,ny = normal(wall)
        for t in (op.station*length-op.width/2,op.station*length+op.width/2):
            x,y = wall.start[0]+ny*t, wall.start[1]-nx*t
            h=wall.thickness/2
            out.append(((x+nx*h,y+ny*h),(x-nx*h,y-ny*h)))
    return out
