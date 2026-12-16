# SPDX-License-Identifier: GPL-3.0-or-later
"""Developed elevations of linked straight axis walls, with DXF associations.

The connected wall axes and openings are authoritative.  A facade is a flat
*developed* view: turning a corner unfolds the next wall to the right rather
than pretending it is an orthographic projection from a single camera.

Associated output is ordinary model-space LINE geometry, with an XDATA facade
identifier on each line and one root-dictionary XRECORD containing the source
wall IDs, per-section heights and insertion.  No wall schema is modified.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import uuid

from core.commands import Command
from core import actions as cad_actions
from ezdxf.entities import Line

from .building_defaults import DEFAULT_SLAB_M
from .actions import _check_modelspace
from .annotations import unit_factor
from .special_walls import shunt_levels
from .axis_scene_dxf import read_scene
from .axis_walls import AxisWall
from .elevations import (
    ELEVATION_LAYER, ELEVATION_COLOR, STOREY_HEIGHT_M,
    _metres, _opening_levels, _is_full_height_window,
)

_RECORD = 'INGECAD_ARCH_FACADES_V1'
_APPID = 'INGECAD_ARCH_FACADE_VIEW'
_MARK = 'facade-developed-v1'
_MAX_WALLS = 100
_MAX_FACADES = 1000


def _p2(value):
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError('El punto de insercion del alzado no es valido.')
    try:
        point = float(value[0]), float(value[1])
    except (TypeError, ValueError) as exc:
        raise ValueError('El punto de insercion del alzado no es valido.') from exc
    if not all(math.isfinite(v) for v in point):
        raise ValueError('El punto de insercion del alzado no es valido.')
    return point


def _near(a, b, tolerance):
    return math.dist(a, b) <= tolerance


def facade_path(scene, wall_ids):
    """Resolve the clicked wall order into a uniquely oriented connected path.

    The first two walls fix the direction of the entire chain.  Every next
    wall must continue at the previous wall's far endpoint; a branch is never
    inferred automatically, so T/X junctions cannot pick the wrong facade.
    """
    ids = tuple(wall_ids)
    if not ids or len(ids) > _MAX_WALLS or len(set(ids)) != len(ids):
        raise ValueError('Selecciona entre 1 y 100 muros diferentes para el alzado.')
    walls = []
    for wall_id in ids:
        try:
            wall = scene.get(wall_id)
        except KeyError as exc:
            raise ValueError('Falta un muro del alzado en la planta.') from exc
        if not isinstance(wall, AxisWall):
            raise ValueError('El alzado desarrollado admite solo tramos rectos.')
        walls.append(wall)

    tolerance = max(float(scene.tolerance), 1e-7)
    if len(walls) == 1:
        return ((walls[0], walls[0].start, walls[0].end, False),)

    first, next_wall = walls[:2]
    at_start = _near(first.start, next_wall.start, tolerance) or _near(first.start, next_wall.end, tolerance)
    at_end = _near(first.end, next_wall.start, tolerance) or _near(first.end, next_wall.end, tolerance)
    if at_start == at_end:
        raise ValueError('Los dos primeros muros deben compartir un unico extremo.')
    start, end = (first.end, first.start) if at_start else (first.start, first.end)
    path = [(first, start, end, at_start)]
    for wall in walls[1:]:
        connected_start = _near(end, wall.start, tolerance)
        connected_end = _near(end, wall.end, tolerance)
        if connected_start == connected_end:
            raise ValueError('Los muros deben formar una cadena continua en el orden seleccionado.')
        here, there = (wall.start, wall.end) if connected_start else (wall.end, wall.start)
        path.append((wall, here, there, connected_end))
        end = there
    # A closed loop has no meaningful front and back and should be split into
    # selected facade runs instead of silently unfolding a whole building.
    if _near(path[0][1], path[-1][2], tolerance):
        raise ValueError('Selecciona una fachada abierta, no todo un recinto cerrado.')
    return tuple(path)


def _validate_definition(definition):
    if not isinstance(definition, dict) or definition.get('schema') != 1:
        raise ValueError('Definicion de alzado no valida.')
    identifier = definition.get('id')
    if not isinstance(identifier, str) or not identifier or len(identifier) > 80:
        raise ValueError('Identificador de alzado no valido.')
    ids = definition.get('wall_ids')
    heights = definition.get('heights_m')
    if (not isinstance(ids, list) or not 1 <= len(ids) <= _MAX_WALLS
            or len(ids) != len(set(ids))
            or any(not isinstance(key, str) or not key or len(key) > 120 for key in ids)):
        raise ValueError('Lista de muros del alzado no valida.')
    if not isinstance(heights, list) or len(heights) != len(ids):
        raise ValueError('Las alturas deben corresponderse con los muros.')
    for value in heights:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not .3 <= value <= 50:
            raise ValueError('La altura de cada tramo debe estar entre 0.30 y 50.00 m.')
    slab = definition.get('slab_m', 0.0)
    if isinstance(slab, bool) or not isinstance(slab, (int, float)) or not math.isfinite(slab) or not 0 <= slab <= 2:
        raise ValueError('Espesor de forjado entre 0 y 2 m.')
    if definition.get('slab_position', 'top') not in ('top', 'bottom'):
        raise ValueError('Posicion de forjado no valida.')
    if type(definition.get('reverse')) is not bool:
        raise ValueError('El sentido del alzado no es valido.')
    _p2(definition.get('insertion'))
    return definition


def facade_definition(wall_ids, heights_m, insertion, reverse=False, *, identifier=None, slab_m=DEFAULT_SLAB_M):
    data = {
        'schema': 1, 'id': identifier or uuid.uuid4().hex,
        'wall_ids': list(wall_ids), 'heights_m': [float(v) for v in heights_m],
        'insertion': list(_p2(insertion)), 'reverse': bool(reverse), 'slab_m': float(slab_m),
        'slab_position': 'bottom',
    }
    return _validate_definition(data)


def _wall_openings(scene, wall_id, *, identify=False):
    from .axis_carpentry_styles import _DOORS, _WINDOWS
    result = []
    for opening in scene.openings.values():
        if opening.wall_id != wall_id:
            continue
        info = {'kind': opening.kind, 'width': opening.width,
                'catalog_command': opening.catalog_command,
                'sill_m': opening.sill_m, 'height_m': opening.height_m,
                'side': opening.side}
        if identify:
            info['opening_id']=opening.opening_id
            if opening.shutter:
                info['shutter']=True
        if opening.type_name:
            info['type_name']=opening.type_name
        if opening.custom_model:
            info.update(custom_model=opening.custom_model,handing=opening.handing)
        if opening.kind == 'door':
            info['door_style'] = _DOORS.get(opening.catalog_command, 'interior')
            info.update(handing=opening.handing,frame_width=opening.frame_width,
                        leaf_thickness=opening.leaf_thickness)
        else:
            info['window_style'] = _WINDOWS.get(opening.catalog_command, 'casement_single')
            info['frame_depth'] = opening.frame_depth
            if opening.handing=='right': info['handing']='right'
            if opening.centered_reflected: info['centered_reflected']=True
        result.append((opening.station, info))
    return tuple(result)


def facade_segments(document, definition, *, scene=None):
    """Generate the full developed facade, including doors and window panels."""
    from .elevation_carpentry import Library, door_face_details, door_mirrored
    from .carpentry_models import COMMANDS, DOORS
    from .doorstyles import WICKET_COMMAND

    _validate_definition(definition)
    scene = read_scene(document.doc) if scene is None else scene
    path = facade_path(scene, definition['wall_ids'])
    heights = list(definition['heights_m'])
    reverse = definition['reverse']
    if reverse:
        path = tuple(reversed(path))
        heights.reverse()
    ox, oy = _p2(definition['insertion'])
    slab = _metres(document, definition.get('slab_m', 0.0))
    lower_slab = definition.get('slab_position', 'top') == 'bottom'
    # In new views the insertion point is the underside of the slab. The
    # clear storey and all openings start at the upper face of that slab.
    # Definitions written before dev103 retain their original datum/geometry.
    if lower_slab:
        oy += slab
    sections = []
    offset = 0.0
    for (wall, a, b, backward), height_m in zip(path, heights):
        length = math.dist(wall.start, wall.end)
        height_m=height_m if wall.height_m is None else wall.height_m
        sections.append((wall, offset, length, backward ^ reverse, _metres(document, height_m), a, b))
        offset += length
    if not math.isfinite(offset) or offset <= 1e-9:
        raise ValueError('La fachada no tiene una longitud util.')

    def p(x, y):
        return (ox + x, oy + y)

    segments = [(p(0, 0), p(offset, 0)),
                (p(0, 0), p(0, sections[0][4])),
                (p(offset, sections[-1][4]), p(offset, 0))]
    library=Library()
    for index, (wall, left, length, flipped, height, a, b) in enumerate(sections):
        right = left + length
        segments.append((p(left, height), p(right, height)))
        segments.extend((p(left,z),p(right,z)) for z in shunt_levels(wall,0.,height,unit_factor(document)))
        if index:
            previous = sections[index - 1]
            previous_height = previous[4]
            if abs(previous_height - height) > 1e-9:
                segments.append((p(left, previous_height), p(left, height)))
            # Make a real turn legible in a developed view (not a flat
            # projection): one thin vertical seam at the change of direction.
            v = (b[0] - a[0], b[1] - a[1])
            pv = (previous[6][0] - previous[5][0],
                  previous[6][1] - previous[5][1])
            dot = (v[0] * pv[0] + v[1] * pv[1]) / (length * previous[2])
            if dot < .99999 or (wall.height_m is None)!=(previous[0].height_m is None):
                segments.append((p(left, 0), p(left, min(height, previous_height))))
        for station, info in _wall_openings(scene, wall.wall_id):
            center = length * (1.0 - station if flipped else station)
            half = float(info['width']) / 2.0
            x0 = max(left, left + center - half)
            x1 = min(right, left + center + half)
            if x1 - x0 <= 1e-9:
                continue
            bottom, top = _opening_levels(document, info)
            top = min(height, top)
            if top - bottom <= 1e-9:
                continue
            command=info.get('catalog_command')
            override=library.association_key(command,info.get('type_name',''))
            if command == WICKET_COMMAND or command in COMMANDS or info.get("custom_model") or override in library.overrides:
                from .custom_carpentry import place_info
                placement=place_info(library,info,x0,bottom,x1-x0,top-bottom,_metres(document,1.),
                                        mirror=command in DOORS and door_mirrored(info,flipped),reversed_axis=flipped)
                if placement is not None:
                    segments.extend((p(*a),p(*b)) for a,b in placement.segments())
                    continue
            segments.extend(((p(x0, bottom), p(x1, bottom)),
                             (p(x1, bottom), p(x1, top)),
                             (p(x1, top), p(x0, top)),
                             (p(x0, top), p(x0, bottom))))
            style = str(info.get('window_style', info.get('door_style', ''))).lower()
            partitions = (1 / 3, 2 / 3) if 'triple' in style else ((.5,) if
                          ('double' in style or 'sliding' in style) else ())
            for fraction in partitions:
                x = x0 + (x1 - x0) * fraction
                segments.append((p(x, bottom), p(x, top)))
            segments.extend((p(*a),p(*b)) for a,b in door_face_details(info,x0,x1,bottom,top,flipped))
    if slab > 0 and lower_slab:
        segments.extend(((p(0, 0), p(0, -slab)),
                         (p(0, -slab), p(offset, -slab)),
                         (p(offset, -slab), p(offset, 0))))
    elif slab > 0:
        for index, (wall, left, length, _, height, _, _) in enumerate(sections):
            if wall.height_m is not None:
                continue
            right = left + length
            segments.append((p(left, height + slab), p(right, height + slab)))
            if index == 0 or sections[index-1][0].height_m is not None or abs(sections[index-1][4]-height)>1e-9:
                segments.append((p(left, height), p(left, height + slab)))
            if index == len(sections)-1 or sections[index+1][0].height_m is not None or abs(sections[index+1][4]-height)>1e-9:
                segments.append((p(right, height), p(right, height + slab)))
    return tuple(segments)


def read_facades(drawing):
    record = drawing.rootdict.get(_RECORD)
    if record is None:
        return []
    if record.dxftype() != 'XRECORD':
        raise ValueError('Metadatos de alzados invalidos (tipo incorrecto).')
    data = ''.join(str(tag.value) for tag in record.tags if tag.code == 1)
    try:
        payload = json.loads(data)
    except (TypeError, ValueError) as exc:
        raise ValueError('Metadatos de alzados invalidos.') from exc
    if (not isinstance(payload, dict) or payload.get('schema') != 1
            or not isinstance(payload.get('facades'), list)
            or len(payload['facades']) > _MAX_FACADES):
        raise ValueError('Metadatos de alzados invalidos.')
    identifiers = set()
    for definition in payload['facades']:
        _validate_definition(definition)
        if definition['id'] in identifiers:
            raise ValueError('Hay alzados duplicados.')
        identifiers.add(definition['id'])
    return payload['facades']


def write_facades(drawing, definitions):
    definitions = list(definitions)
    if len(definitions) > _MAX_FACADES:
        raise ValueError('Numero maximo de alzados superado.')
    for definition in definitions:
        _validate_definition(definition)
    payload = json.dumps({'schema': 1, 'facades': definitions},
                         ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    if len(payload) > 2000000:
        raise ValueError('Hay demasiados metadatos de alzados.')
    existing = drawing.rootdict.get(_RECORD)
    if existing is None:
        existing = drawing.rootdict.add_xrecord(_RECORD)
    if existing.dxftype() != 'XRECORD':
        raise ValueError('Metadatos de alzados invalidos (tipo incorrecto).')
    existing.reset([(1, payload[i:i + 250]) for i in range(0, len(payload), 250)])


def _line_id(entity):
    try:
        if entity.dxftype() != 'LINE' or not entity.has_xdata(_APPID):
            return None
        tags = entity.get_xdata(_APPID)
        if (len(tags) != 3 or tags[0].value != _MARK
                or not isinstance(tags[1].value, str)
                or tags[2].code != 1070):
            return None
        index = int(tags[2].value)
        if index < 0 or index > 10000:
            return None
        return tags[1].value, index
    except (AttributeError, ValueError, TypeError):
        return None


def _tag_line(entity, identifier, index):
    entity.set_xdata(_APPID, [(1000, _MARK), (1000, identifier), (1070, int(index))])


def _new_line(document, start, end):
    entity = Line.new(dxfattribs={'start': (*start, 0.0), 'end': (*end, 0.0)})
    cad_actions.dress_new_entity(document, entity, ELEVATION_LAYER)
    entity.dxf.layer = ELEVATION_LAYER
    entity.dxf.color = 256
    return entity


class AddFacadeElevation(Command):
    name = 'Crear alzado desarrollado vinculado'
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, wall_ids, heights_m, insertion, reverse=False, *, slab_m=DEFAULT_SLAB_M):
        _check_modelspace(document)
        if ELEVATION_LAYER in document.doc.layers and document.doc.layers.get(ELEVATION_LAYER).is_locked():
            raise ValueError('La capa ARQ-ALZADOS esta bloqueada.')
        self.drawing = document.doc
        self.space(document)
        self.definition = facade_definition(wall_ids, heights_m, insertion, reverse, slab_m=slab_m)
        scene = read_scene(document.doc)
        self.signature = scene.to_json()
        geometry = facade_segments(document, self.definition, scene=scene)
        self.entities = [_new_line(document, a, b) for a, b in geometry]
        self._applied = False

    def _check(self, document):
        if document.doc is not self.drawing:
            raise ValueError('El dibujo ha cambiado durante la creacion del alzado.')
        _check_modelspace(document)

    def do(self, document):
        self._check(document)
        if self._applied:
            raise ValueError('El alzado ya esta insertado.')
        if read_scene(document.doc).to_json() != self.signature:
            raise ValueError('La planta ha cambiado: vuelve a seleccionar los muros.')
        old = read_facades(document.doc)
        if any(d['id'] == self.definition['id'] for d in old):
            raise ValueError('El alzado ya esta asociado a esta planta.')
        if ELEVATION_LAYER in document.doc.layers and document.doc.layers.get(ELEVATION_LAYER).is_locked():
            raise ValueError('La capa ARQ-ALZADOS esta bloqueada.')
        if ELEVATION_LAYER not in document.doc.layers:
            document.doc.layers.add(ELEVATION_LAYER, color=ELEVATION_COLOR)
        if _APPID not in document.doc.appids:
            document.doc.appids.add(_APPID)
        # Derived geometry may have been regenerated (with extra lines or
        # removed lines) since the previous do(). Always build a clean set
        # when redoing this history command; never reuse destroyed entities.
        self.entities = [_new_line(document, a, b) for a, b in
                         facade_segments(document, self.definition)]
        added = []
        try:
            for index, entity in enumerate(self.entities):
                self._space.add_entity(entity)
                _tag_line(entity, self.definition['id'], index)
                added.append(entity)
            write_facades(document.doc, old + [self.definition])
        except Exception:
            for entity in reversed(added):
                if entity.is_alive and entity.dxf.get('owner') == self._space.block_record_handle:
                    self._space.unlink_entity(entity)
            raise
        self._applied = True
        document.dirty = True
        document.revision += 1

    def undo(self, document):
        if not self._applied:
            return
        self._check(document)
        old = read_facades(document.doc)
        write_facades(document.doc, [d for d in old if d['id'] != self.definition['id']])
        removed = []
        # The observer can add/remove generated lines after openings change.
        # Use the persistent facade ID rather than only constructor entities:
        # otherwise Undo would leave regenerated lines orphaned in the DXF.
        for entity in list(self._space.query('LINE')):
            marked = _line_id(entity)
            if marked is not None and marked[0] == self.definition['id']:
                self._space.unlink_entity(entity)
                removed.append(entity)
        self.removed_handles = [e.dxf.handle for e in removed if e.dxf.handle]
        self._applied = False
        document.dirty = True
        document.revision += 1


from .elevations import AddElevationCommand


class AddXrefFacadeElevation(AddElevationCommand):
    """A snapshot of a referenced facade, ordinary editable DXF lines."""
    name = 'Crear alzado desarrollado desde XREF'

    def __init__(self, document, definition, scene):
        _check_modelspace(document)
        self._drawing = document.doc
        self.space(document)
        if ELEVATION_LAYER in document.doc.layers and document.doc.layers.get(ELEVATION_LAYER).is_locked():
            raise ValueError('La capa ARQ-ALZADOS esta bloqueada.')
        self.entities = [_new_line(document, a, b) for a,b in
                         facade_segments(document, definition, scene=scene)]
        self._created_layer = False
        self._applied = False


@dataclass(frozen=True)
class FacadeChange:
    identifier: str
    expected: tuple
    current: tuple  # sorted (index, DXF LINE)
    remove_association: bool = False


@dataclass(frozen=True)
class FacadePlan:
    changes: tuple
    warnings: tuple = ()
    detached: tuple = ()


def facade_update_plan(document, copy_groups=()):
    """Read-only plan: compare live axis/opening geometry to linked facade LINEs.

    Native COPY duplicates XDATA.  Newly copied elevation lines become plain
    editable CAD lines; only the source facade should remain associative.
    """
    definitions = read_facades(document.doc)
    if not definitions:
        return FacadePlan(())
    scene = read_scene(document.doc)
    groups = {definition['id']: [] for definition in definitions}
    copied_handles = {e.dxf.get('handle') for group in copy_groups for e in group
                      if e is not None and getattr(e, 'is_alive', False)}
    detached = []
    for entity in document.doc.modelspace().query('LINE'):
        marked = _line_id(entity)
        if marked is None or marked[0] not in groups:
            continue
        if entity.dxf.get('handle') in copied_handles:
            detached.append(entity)
            continue
        groups[marked[0]].append((marked[1], entity))
    changes, warnings = [], []
    layer = document.doc.layers.get(ELEVATION_LAYER)
    if layer is not None and layer.is_locked():
        return FacadePlan((), ('Alzados: la capa ARQ-ALZADOS esta bloqueada.',), ())
    for definition in definitions:
        identifier = definition['id']
        current = tuple(sorted(groups[identifier], key=lambda row: row[0]))
        if not current:
            # Erasing all the generated LINEs deliberately unlinks the facade,
            # so the observer never resurrects a manually deleted elevation.
            changes.append(FacadeChange(identifier, (), (), True))
            continue
        if len({idx for idx, _ in current}) != len(current):
            warnings.append('Alzado duplicado: no se modifica hasta resolver la duplicidad.')
            continue
        try:
            expected = facade_segments(document, definition, scene=scene)
        except (ValueError, TypeError) as exc:
            warnings.append('Alzado sin actualizar: ' + str(exc))
            continue
        same = len(expected) == len(current)
        if same:
            for index, (start, end) in enumerate(expected):
                existing_idx, entity = current[index]
                if existing_idx != index or (math.dist(tuple(entity.dxf.start)[:2], start) > 1e-7
                                             or math.dist(tuple(entity.dxf.end)[:2], end) > 1e-7):
                    same = False
                    break
        if not same:
            changes.append(FacadeChange(identifier, tuple(expected), current))
    return FacadePlan(tuple(changes), tuple(dict.fromkeys(warnings)), tuple(detached))


def apply_facade_updates(document, plan):
    """Apply regenerated derived geometry after the RoomWatch save gate."""
    if not plan.changes and not plan.detached:
        return []
    drawing = document.doc
    model = drawing.modelspace()
    definitions = read_facades(drawing)
    deleted = {c.identifier for c in plan.changes if c.remove_association}
    if any(not c.remove_association for c in plan.changes) and _APPID not in drawing.appids:
        drawing.appids.add(_APPID)
    updated = []
    for copied in plan.detached:
        if copied.is_alive:
            copied.discard_xdata(_APPID)
            updated.append(copied)
    for change in plan.changes:
        if change.remove_association:
            continue
        # Keep handles when possible: native selection, dimensions and
        # visibility caches are less likely to retain obsolete references.
        current = [entity for _idx, entity in change.current]
        for index, (a, b) in enumerate(change.expected):
            if index < len(current):
                entity = current[index]
                entity.dxf.start = (*a, 0.0)
                entity.dxf.end = (*b, 0.0)
            else:
                entity = _new_line(document, a, b)
                model.add_entity(entity)
            _tag_line(entity, change.identifier, index)
            updated.append(entity)
        for obsolete in current[len(change.expected):]:
            if obsolete.is_alive and obsolete.dxf.get('owner') == model.block_record_handle:
                model.delete_entity(obsolete)
    if deleted:
        write_facades(drawing, [d for d in definitions if d['id'] not in deleted])
    document.dirty = True
    document.revision += 1
    return updated
