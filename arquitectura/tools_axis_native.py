# SPDX-License-Identifier: GPL-3.0-or-later
"""Native MOVE/ERASE semantics for DXF projected axis walls.

The original tools remain in charge of the standard selection and displacement
UX. The only special case is the generated linework, which is mapped back to
its architectural axes and changed through the same host undo history.
"""
from .textos import _t
from core import actions
from core.commands import CompositeCommand
from tools.edit import MoveTool, EraseTool
from .axis_commands import AxisWallBatchChange, AxisWallCopyChange, AxisWallMirrorChange, AxisWallStretchChange, AxisOpeningSlideChange, AxisWallRotateChange, AxisWallScaleChange, AxisWallArrayChange
from .axis_scene_dxf import read_scene, is_axis_projection, selected_axis_ids, projection_opening_id, projection_wall_id
from .tools import _document


def _split_selection(document, entities):
    projected, ordinary = [], []
    for entity in entities:
        (projected if is_axis_projection(entity) else ordinary).append(entity)
    ids = selected_axis_ids(read_scene(document.doc), projected) if projected else ()
    return ids, ordinary


def _move_targets(document, entities):
    """Separate wall contours from opening symbols and their jambs."""
    projected = [e for e in entities if is_axis_projection(e)]
    ordinary = [e for e in entities if not is_axis_projection(e)]
    if not projected:
        return (), (), ordinary
    scene = read_scene(document.doc)
    openings = tuple(dict.fromkeys(k for e in projected if (k := projection_opening_id(e))))
    contour = [e for e in projected if projection_opening_id(e) is None]
    jambs = _selected_jambs(scene, contour)
    openings = tuple(dict.fromkeys((*openings, *jambs.values())))
    if not openings:
        return selected_axis_ids(scene, projected), (), ordinary
    ids = selected_axis_ids(scene, [e for e in contour if id(e) not in jambs])
    covered = set(scene.connected_component(ids))
    for k in openings:
        if k in scene.corner_openings:
            op = scene.corner_openings[k]
            if not {op.wall_a, op.wall_b} <= covered:
                raise ValueError('MOVE: carpinteria de esquina no admite desplazamiento independiente')
        elif k not in scene.openings:
            raise ValueError('MOVE: carpinteria sin hueco asociado')
    return ids, tuple(k for k in openings if k in scene.openings), ordinary


def _move_command(document, entities, dx, dy):
    ids, openings, ordinary = _move_targets(document, entities)
    if not openings:
        return _edit_command(document, entities, move=(dx, dy))
    scene = read_scene(document.doc)
    ids = scene.connected_component(ids) if ids else ()
    covered = set(ids)
    loose = tuple(k for k in openings if scene.openings[k].wall_id not in covered)
    if not loose:
        return _edit_command(document, entities, move=(dx, dy))
    operations = []
    if ids:
        regions = ((-1e18,-1e18,1e18,1e18),)
        scene.stretch_many(ids, regions, dx, dy, preserve_connections=True, opening_ids=loose)
        operations.append(AxisWallStretchChange(document, ids, regions, dx, dy,
                          preserve_connections=True, opening_ids=loose))
    else:
        scene.slide_openings(loose, dx, dy)
        operations.append(AxisOpeningSlideChange(document, loose, dx, dy))
    if ordinary:
        operations.append(actions.move_entities(ordinary, dx, dy))
    return operations[0] if len(operations)==1 else CompositeCommand('MOVE: arquitectura y CAD', operations)


def _edit_command(document, entities, *, move=None, delete=False):
    loose = ()
    if delete:
        projected = [e for e in entities if is_axis_projection(e)]
        ordinary = [e for e in entities if not is_axis_projection(e)]
        if projected:
            scene = read_scene(document.doc)
            opening_ids = tuple(dict.fromkeys(k for e in projected
                                               if (k := projection_opening_id(e))))
            contour = [e for e in projected if projection_opening_id(e) is None]
            jambs = _selected_jambs(scene, contour)
            opening_ids = tuple(dict.fromkeys((*opening_ids, *jambs.values())))
            ids = selected_axis_ids(scene, [e for e in contour if id(e) not in jambs])
            covered = set(scene.connected_component(ids))
            remaining = []
            for key in opening_ids:
                opening = scene.openings.get(key)
                corner = scene.corner_openings.get(key)
                if opening is not None:
                    if opening.wall_id not in covered:
                        remaining.append(key)
                elif corner is not None:
                    if not ({corner.wall_a, corner.wall_b} & covered):
                        remaining.append(key)
                else:
                    raise ValueError(_t('Carpinteria sin hueco asociado: ') + key)
            loose = tuple(remaining)
        else:
            ids = ()
    else:
        ids, ordinary = _split_selection(document, entities)
    operations = []
    if ordinary:
        if delete:
            operations.append(actions.EraseCommand(ordinary))
        else:
            operations.append(actions.move_entities(ordinary, *move))
    if ids or loose:
        operations.append(AxisWallBatchChange(document,ids,move=move,delete=delete,opening_ids=loose))
    if not operations:
        return None
    return operations[0] if len(operations)==1 else CompositeCommand('Editar selección con muros inteligentes',operations)


class AxisAwareEraseTool(EraseTool):
    """Preserve standard ERASE for ordinary DXF entities."""
    def on_selection(self, entities):
        if not entities:
            self.ctx.finish()
            return
        try:
            cmd = _edit_command(_document(self.ctx), entities, delete=True)
            if cmd is not None:
                self.ctx.execute(cmd)
        except (ValueError, KeyError) as exc:
            self.ctx.echo(_t('No se ha borrado la selección: {a0}', a0=exc))
        self.ctx.finish()


class AxisAwareMoveTool(MoveTool):
    """Keep native base point, direct displacement and cursor preview."""
    def _apply(self, dx, dy, last):
        try:
            cmd = _move_command(_document(self.ctx), self._entities, dx, dy)
            if cmd is not None:
                self.ctx.execute(cmd)
        except (ValueError, KeyError) as exc:
            self.ctx.echo(_t('No se ha movido la selección: {a0}', a0=exc))
        self.ctx.finish()


def _copy_command(document, entities, dx, dy, *, cached_selection=None):
    """COPY a mixed selection without duplicating generated wall LINEs.

    COPY regenerates the projection on its first placement. Retain the original
    logical IDs on successive placements rather than querying deleted LINEs.
    """
    ids, ordinary = (cached_selection if cached_selection is not None
                     else _split_selection(document, entities))
    operations = []
    if ordinary:
        operations.append(actions.copy_entities(ordinary, dx, dy))
    if ids:
        operations.append(AxisWallCopyChange(document, ids, dx, dy,
                                             preserve_connections=True))
    if not operations:
        return None
    return operations[0] if len(operations) == 1 else CompositeCommand(
        'COPY: muros inteligentes y entidades CAD', operations)


def _mirror_command(document, entities, p1, p2, *, keep_source=True):
    """Native MIRROR with a single host undo step for mixed selections."""
    ids, ordinary = _split_selection(document, entities)
    if ids:
        ids = read_scene(document.doc).connected_component(ids)
    operations = []
    if ordinary:
        operations.append(actions.mirror_entities(ordinary, p1, p2,
                                                  keep_source=keep_source))
    if ids:
        operations.append(AxisWallMirrorChange(document, ids, p1, p2,
                                               keep_source=keep_source))
    if not operations:
        return None
    return operations[0] if len(operations) == 1 else CompositeCommand(
        'MIRROR: muros inteligentes y entidades CAD', operations)


def _whole_selection(rects):
    # Native STRETCH uses this synthetic rectangle for blue windows and
    # individual picks when no crossing rectangle was recorded.
    return len(rects) == 1 and tuple(rects[0]) == (-1e18, -1e18, 1e18, 1e18)


def _selected_jambs(scene, contour):
    """Recognize existing DXF jambs without changing persistent XDATA."""
    import math
    from collections import defaultdict
    from .axis_walls import CurvedAxisWall
    by_wall = defaultdict(list)
    for op in scene.openings.values():
        by_wall[op.wall_id].append(op)
    candidates = {}
    tol = scene.tolerance * 10
    result = {}
    for entity in contour:
        owner = projection_wall_id(entity)
        if owner not in by_wall:
            continue
        if owner not in candidates:
            wall = scene.get(owner)
            candidates[owner] = []
            if not isinstance(wall, CurvedAxisWall):
                length = math.dist(wall.start, wall.end)
                ux = (wall.end[0] - wall.start[0]) / length
                uy = (wall.end[1] - wall.start[1]) / length
                half = wall.thickness / 2
                for op in by_wall[owner]:
                    for t in (op.station*length-op.width/2,
                              op.station*length+op.width/2):
                        x, y = wall.start[0]+ux*t, wall.start[1]+uy*t
                        candidates[owner].append((op.opening_id,
                            (x+uy*half, y-ux*half), (x-uy*half, y+ux*half)))
        a, b = tuple(entity.dxf.start)[:2], tuple(entity.dxf.end)[:2]
        matches = {key for key, c, d in candidates[owner]
                   if ((math.dist(a,c)<=tol and math.dist(b,d)<=tol) or
                       (math.dist(a,d)<=tol and math.dist(b,c)<=tol))}
        if len(matches) == 1:
            result[id(entity)] = next(iter(matches))
    return result


def _stretch_targets(document, entities, rects):
    """Separate logical windows/doors from logical walls and plain CAD.

    Some small crossing windows touch adjacent wall face segments as well as
    the window strokes. Those face segments must not cause a wall STRETCH.
    In a selection containing carpentry, only walls whose *axis endpoints*
    are really captured can be considered actively selected; mixing their
    edit with opening movement is applied together on the final host axes.
    """
    from core.modify import _inside
    from .axis_walls import CurvedAxisWall

    projected = [entity for entity in entities if is_axis_projection(entity)]
    ordinary = [entity for entity in entities if not is_axis_projection(entity)]
    opening_ids = tuple(dict.fromkeys(
        opening_id for entity in projected
        if (opening_id := projection_opening_id(entity)) is not None))
    contour = [entity for entity in projected if projection_opening_id(entity) is None]
    scene = read_scene(document.doc) if projected else None
    whole = _whole_selection(rects)
    if whole and contour:
        jambs = _selected_jambs(scene, contour)
        opening_ids = tuple(dict.fromkeys((*opening_ids, *jambs.values())))
        contour = [entity for entity in contour if id(entity) not in jambs]
    if not opening_ids:
        # Keep previous STRETCH semantics for unmodified wall selection.
        ids = selected_axis_ids(scene, projected) if projected else ()
        return ids, (), ordinary

    for key in opening_ids:
        if key in scene.corner_openings:
            raise ValueError('ESTIRA no admite carpinterias de esquina antiguas; '
                             'use Eliminar carpinteria inteligente')
        if key not in scene.openings:
            raise ValueError(_t('Simbolo de carpinteria sin hueco asociado: ') + key)
    ids = selected_axis_ids(scene, contour) if contour else ()
    # A blue window is not an actual crossing region. Only independent
    # selected wall contours justify translating an entire host wall.
    if whole:
        return ids, opening_ids, ordinary
    ids = tuple(dict.fromkeys((*ids, *(scene.openings[k].wall_id for k in opening_ids))))
    affected = []
    for key in ids:
        wall = scene.get(key)
        if isinstance(wall, CurvedAxisWall):
            # A wall arc and opening selection is ambiguous; never turn its
            # generated chord into an editable standalone LINE.
            affected.append(key)
        elif any(_inside(point, rects) for point in (wall.start, wall.end)):
            affected.append(key)
    return tuple(affected), opening_ids, ordinary


def _stretch_command(document, entities, rects, dx, dy):
    """STRETCH keeps ordinary CAD and slides hosted openings along axes."""
    from core import modify
    ids, openings, ordinary = _stretch_targets(document, entities, rects)
    operations = []
    if ordinary:
        operations.append(modify.stretch_entities(ordinary, rects, dx, dy))
    if ids:
        # Validate every axis *before* editing any ordinary CAD entity.
        scene = read_scene(document.doc)
        selected = set(ids)
        protected = any(selected.intersection(pair) for pair in scene.connections)
        scene.stretch_many(ids, rects, dx, dy,
                           preserve_connections=protected, opening_ids=openings)
        operations.append(AxisWallStretchChange(document, ids, rects, dx, dy,
                                                preserve_connections=protected, opening_ids=openings))
    if openings and not ids:
        # Prevalidate the whole selection. Partial failures must not mutate
        # the drawing or apply the preceding ordinary CAD STRETCH.
        read_scene(document.doc).slide_openings(openings, dx, dy)
        operations.append(AxisOpeningSlideChange(document, openings, dx, dy))
    if not operations:
        return None
    return operations[0] if len(operations) == 1 else CompositeCommand(
        'STRETCH: muros, carpinterias inteligentes y entidades CAD', operations)


def _opening_stretch_preview(document, entities, rects, dx, dy, tolerance):
    """Temporary slide preview for the native mouse-drag STRETCH tool.

    Mixed selections also show a native contour approximation. Opening
    strokes are generated from their final logical position, never stretched
    individually. The source drawing remains untouched until click.
    """
    from core import modify
    if len(entities) > modify.STRETCH_PREVIEW_LIMIT:
        return []  # same rubber-band fallback as native STRETCH
    ids, openings, ordinary = _stretch_targets(document, entities, rects)
    if not openings:
        return modify.stretch_preview(entities, rects, dx, dy, tolerance)
    # Preview wall contour strokes using native STRETCH, without moving
    # the opening strokes independently a second time.
    if _whole_selection(rects):
        preview_entities = ordinary + [e for e in entities
            if is_axis_projection(e) and projection_opening_id(e) is None
            and projection_wall_id(e) in ids]
    else:
        preview_entities = [e for e in entities if projection_opening_id(e) is None]
    segments = modify.stretch_preview(preview_entities, rects, dx, dy, tolerance)
    scene = read_scene(document.doc)
    try:
        if ids:
            selected = set(ids)
            scene.stretch_many(ids, rects, dx, dy, opening_ids=openings,
                               preserve_connections=any(selected.intersection(pair) for pair in scene.connections))
        else:
            scene.slide_openings(openings, dx, dy)
    except (ValueError, KeyError, OverflowError):
        return segments
    for key in openings:
        segments.extend((a, b) for a, b, _owner, _opening_id
                        in scene.opening_symbols(with_owner=True, candidate=scene.openings[key]))
    import math
    for key in openings:
        op = scene.openings[key]
        wall = scene.get(op.wall_id)
        length = math.dist(wall.start, wall.end)
        ux, uy = (wall.end[0]-wall.start[0])/length, (wall.end[1]-wall.start[1])/length
        nx, ny = -uy, ux
        for position in (op.station * length - op.width/2,
                         op.station * length + op.width/2):
            x = wall.start[0]+position*ux
            y = wall.start[1]+position*uy
            half = wall.thickness/2
            segments.append(((x-nx*half, y-ny*half),
                             (x+nx*half, y+ny*half)))
    return segments


def _rotate_command(document, entities, base, angle, *, copy=False):
    """Preserve native ROTATE semantics for a mixed selection."""
    import math
    if not all(map(math.isfinite, (*base[:2], angle))):
        raise ValueError('ROTATE requires finite coordinates')
    ids, ordinary = _split_selection(document, entities)
    if ids:
        from .axis_scene_dxf import read_scene
        ids = read_scene(document.doc).connected_component(ids)
    operations = []
    if ordinary:
        operations.append(actions.rotate_entities(ordinary, base, angle, copy=copy))
    if ids:
        operations.append(AxisWallRotateChange(document, ids, base, angle, copy=copy))
    if not operations:
        return None
    return operations[0] if len(operations) == 1 else CompositeCommand(
        'ROTATE: muros inteligentes y entidades CAD', operations)


def _scale_command(document, entities, base, factor, *, copy=False):
    """Native SCALE for axis-first walls and ordinary CAD selection."""
    import math
    if not all(map(math.isfinite, (*base[:2], factor))) or factor <= 0:
        raise ValueError('SCALE requires finite base coordinates and positive factor')
    ids, ordinary = _split_selection(document, entities)
    if ids:
        ids = read_scene(document.doc).connected_component(ids)
    operations = []
    if ordinary:
        operations.append(actions.scale_entities(ordinary, base, factor, copy=copy))
    if ids:
        operations.append(AxisWallScaleChange(document, ids, base, factor, copy=copy))
    if not operations:
        return None
    return operations[0] if len(operations) == 1 else CompositeCommand(
        'SCALE: muros inteligentes y entidades CAD', operations)


def _array_command(document, entities, *, rows=None, cols=None,
                   row_spacing=0.0, col_spacing=0.0, ucs_angle=0.0,
                   center=None, count=None, fill=360.0, rotate=True):
    """Native ARRAY with original CAD semantics, but persistent wall copies."""
    import math
    from core import modify
    ids, ordinary = _split_selection(document, entities)
    if ids:
        ids = read_scene(document.doc).connected_component(ids)
    transforms = []
    if center is None:
        if not (isinstance(rows, int) and isinstance(cols, int)
                and rows >= 1 and cols >= 1 and rows*cols > 1
                and rows*cols <= 10000):
            raise ValueError('ARRAY: invalid grid size')
        if not all(map(math.isfinite, (row_spacing, col_spacing, ucs_angle))):
            raise ValueError('ARRAY: invalid grid spacing')
        co, si = math.cos(ucs_angle), math.sin(ucs_angle)
        for r in range(rows):
            for c in range(cols):
                if r == c == 0:
                    continue
                x, y = c*col_spacing, r*row_spacing
                transforms.append((x*co-y*si, x*si+y*co, 0.0, 0.0, 0.0))
        cad_command = lambda: modify.array_rect(ordinary,rows,cols,row_spacing,col_spacing,ucs_angle)
    else:
        center = tuple(float(v) for v in center[:2])
        if (not isinstance(count, int) or count < 2 or count > 10000
                or not all(map(math.isfinite, (*center, fill)))):
            raise ValueError('ARRAY: invalid polar parameters')
        divisor = count if abs(abs(fill)-360) < 1e-9 else count-1
        for i in range(1,count):
            degree = fill*i/divisor
            if rotate:
                transforms.append((0.0,0.0,degree,*center))
            else:
                a = math.radians(degree)
                cx,cy=center
                transforms.append((cx*(1-math.cos(a))+cy*math.sin(a),
                                   cy*(1-math.cos(a))-cx*math.sin(a),0.0,0.0,0.0))
        cad_command = lambda: modify.array_polar(ordinary,center,count,fill,rotate)
    operations=[]
    if ordinary:
        operations.append(cad_command())
    if ids:
        operations.append(AxisWallArrayChange(document,ids,transforms))
    if not operations:
        return None
    return operations[0] if len(operations)==1 else CompositeCommand(
        'ARRAY: muros inteligentes y entidades CAD',operations)
