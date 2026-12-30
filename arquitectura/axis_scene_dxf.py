# SPDX-License-Identifier: GPL-3.0-or-later
"""DXF persistence for experimental axis-first walls.

Authoritative axes are stored as JSON in the root dictionary's XRECORD.
The corresponding model-space LINE entities are a replaceable *projection*
marked by XDATA, and never used to reconstruct wall relationships.
"""
from __future__ import annotations
from .textos import _t

from collections import Counter
from functools import lru_cache
from .axis_scene import WallScene
from .axis_walls import CurvedAxisWall
from .carpentry_models import CARPENTRY_ACI, DOORS, SIDE_WINDOWS

_RECORD = 'INGECAD_ARCH_AXIS_WALLS_V1'
_APPID = 'INGECAD_ARCH_AXIS_VIEW'
_RENDER_LAYER = 'ARQ-MUROS'
_CARPENTRY_LAYER = 'ARQ-CARPINTERIAS'


def refresh_side_window_plans(doc, scene):
    """Regenerate the earlier B1/B2 projections from their saved opening data."""
    opening_ids = {opening.opening_id for opening in scene.openings.values()
                   if DOORS.get(opening.catalog_command) in SIDE_WINDOWS}
    if not opening_ids:
        return False

    def stroke_key(start, end, opening_id, color, linetype):
        points = tuple(sorted(tuple(round(v, 8) for v in point[:2]) for point in (start, end)))
        return opening_id, points, color, linetype

    expected = Counter()
    for opening_id in opening_ids:
        strokes = scene.opening_symbols(with_owner=True, with_style=True, candidate=scene.openings[opening_id])
        for a, b, _, _, style in strokes:
            expected[stroke_key(a, b, opening_id, style.get('color', 256), style.get('linetype', 'BYLAYER'))] += 1
    actual = Counter()
    for entity in doc.modelspace().query('LINE'):
        opening_id = projection_opening_id(entity)
        if opening_id in opening_ids:
            actual[stroke_key(tuple(entity.dxf.start), tuple(entity.dxf.end), opening_id,
                              entity.dxf.color, entity.dxf.linetype)] += 1
    if actual == expected:
        return False
    write_scene(doc, scene)
    return True


@lru_cache(maxsize=2)
def _validated_scene(payload):
    # Cache by exact DXF content, not document identity or a revision counter.
    return WallScene.from_json(payload)


def _independent_scene(payload):
    # Parsed records are frozen dataclasses; containers and history are not.
    # Never expose the cached scene itself to callers.
    source = _validated_scene(payload)
    scene = WallScene(tolerance=source.tolerance)
    scene._walls = source._walls.copy()
    scene.connections = source.connections.copy()
    scene.openings = source.openings.copy()
    scene.corner_openings = source.corner_openings.copy()
    scene._next_id = source._next_id
    return scene


def _drawing_metres_per_unit(doc):
    from core.units import MM_PER_INSUNIT, insunits
    code = insunits(doc)
    return MM_PER_INSUNIT[code] / 1000 if code and code in MM_PER_INSUNIT else 1.0


def read_scene(doc):
    """Return saved axis walls; a DXF without axis walls returns an empty scene."""
    record = doc.rootdict.get(_RECORD)
    if record is None:
        scene = WallScene()
        scene.metres_per_unit = _drawing_metres_per_unit(doc)
        return scene
    if record.dxftype() != 'XRECORD':
        raise ValueError('Axis wall metadata has an unexpected DXF type')
    chunks=[]
    for tag in record.tags:
        if tag.code == 1:
            chunks.append(str(tag.value))
    if not chunks:
        raise ValueError('Axis wall metadata is empty')
    scene = _independent_scene(''.join(chunks))
    scene.metres_per_unit = _drawing_metres_per_unit(doc)
    return scene


def read_opening_preview_scene(tool, doc):
    """Private per-tool snapshot for mouse-move previews, not for editing.

    XRECORD code 1 tags are immutable ezdxf strings. Compare their complete
    content, not a document dirty flag (which misses undo and other edits).
    Keep at most one snapshot on the tool; no references to closed drawings
    in a global cache. Legacy corner openings keep their original path.
    """
    from ezdxf.lldxf.types import DXFTag
    from .axis_scene import _OpeningPreviewData
    record = doc.rootdict.get(_RECORD)
    if record is None or record.dxftype() != 'XRECORD':
        tool._arch_opening_preview_snapshot = None
        return read_scene(doc)
    tags = tuple(record.tags)
    scale = _drawing_metres_per_unit(doc)
    cached = getattr(tool, '_arch_opening_preview_snapshot', None)
    if (cached is not None and cached[0] is doc and cached[1] == scale
            and cached[2] == tags):
        return cached[3]
    # Drop the old snapshot before parsing: an invalid/empty record must
    # never let the previous geometry leak into a later preview.
    tool._arch_opening_preview_snapshot = None
    scene = read_scene(doc)
    if (not scene.corner_openings and tags and
            all(type(t) is DXFTag and t.code == 1 and isinstance(t.value, str)
                for t in tags)):
        scene._opening_preview_data = _OpeningPreviewData(scene)
        tool._arch_opening_preview_snapshot = (doc, scale, tags, scene)
    return scene


def _wall_layer_lines(scene):
    """Inner lines between wall leaves, parallel to the faces.

    Returns (first, second, owner, boundary_index, color).  Straight walls
    are clipped where a hosted opening crosses; curved walls get arc
    segments at the boundary radius.  Layers run from the right-hand face
    (straight, looking start -> end) or the outer face (curved).
    """
    import math
    from .axis_walls import AxisWall
    lines = []
    openings = {}
    for opening in scene.openings.values():
        openings.setdefault(opening.wall_id, []).append(opening)
    for wall in scene.walls:
        if len(wall.layers) < 2:
            continue
        boundaries = []
        cumulative = 0.0
        for index, layer in enumerate(wall.layers[:-1]):
            cumulative += layer.thickness
            offset = wall.thickness / 2 - cumulative
            following = wall.layers[index + 1]
            color = following.color if following.color != 256 else (
                layer.color if layer.color != 256 else wall.color)
            boundaries.append((index, offset, color))
        if isinstance(wall, AxisWall):
            length = math.dist(wall.start, wall.end)
            ux = (wall.end[0] - wall.start[0]) / length
            uy = (wall.end[1] - wall.start[1]) / length
            nx, ny = uy, -ux  # right-hand face normal, as in AxisWall.quad
            cuts = sorted(
                (opening.station * length - opening.width / 2,
                 opening.station * length + opening.width / 2)
                for opening in openings.get(wall.wall_id, ()))
            for index, offset, color in boundaries:
                fraction = offset / (wall.thickness / 2)
                spans = [(wall.start_skew * fraction,
                          length + wall.end_skew * fraction)]
                for lo, hi in cuts:
                    spans = [piece for span in spans for piece in
                             ((span[0], min(span[1], lo)),
                              (max(span[0], hi), span[1]))
                             if piece[1] - piece[0] > 1e-9]
                for lo, hi in spans:
                    first = (wall.start[0] + ux * lo + nx * offset,
                             wall.start[1] + uy * lo + ny * offset)
                    second = (wall.start[0] + ux * hi + nx * offset,
                              wall.start[1] + uy * hi + ny * offset)
                    lines.append((first, second, wall.wall_id, index, color))
        else:
            count = max(4, math.ceil(wall.sweep / 3.0))
            for index, offset, color in boundaries:
                radius = wall.radius + offset
                points = []
                for step in range(count + 1):
                    angle = math.radians(
                        wall.start_angle + wall.sweep * step / count)
                    points.append((wall.center[0] + radius * math.cos(angle),
                                   wall.center[1] + radius * math.sin(angle)))
                for first, second in zip(points, points[1:]):
                    lines.append((first, second, wall.wall_id, index, color))
    return lines


def write_scene(doc, scene: WallScene, *, fill_style=None):
    """Update only changed generated geometry and scene metadata.

    Caller must wrap this operation in the host's undo transaction; the
    engine's own undo history is not persisted in DXF.
    """
    if not isinstance(scene, WallScene):
        raise TypeError('Expected WallScene')
    # Validate/compute *before* modifying any DXF entities.
    record = doc.rootdict.get(_RECORD)
    if record is not None and record.dxftype() != 'XRECORD':
        raise ValueError('Axis wall metadata has an unexpected DXF type')
    scene.metres_per_unit = _drawing_metres_per_unit(doc)
    from .custom_carpentry import check_dimensions
    for opening in scene.openings.values():
        if opening.custom_model:
            check_dimensions(opening,scene.get(opening.wall_id).thickness,scene.metres_per_unit)
    boundary = scene.projection(with_owner=True, _reuse=True)
    symbols = scene.opening_symbols(with_owner=True, with_style=True, _reuse=True)
    payload = scene.to_json()
    from .wall_fill import FillPlan
    fill_plan = FillPlan(doc, scene, fill_style)
    # Ensure custom linetypes exist rather than silently generating invalid DXF.
    for wall in scene.walls:
        if wall.linetype.upper() not in ('BYLAYER', 'BYBLOCK') and wall.linetype not in doc.linetypes:
            raise ValueError(_t('Tipo de linea no definido en DXF: ') + wall.linetype)
    # Journal of resources created by this call, so a failure anywhere
    # below can leave the document exactly as it was found.
    created_linetypes = []
    created_appids = []
    created_layers = []
    old_record_tags = ([(tag.code, tag.value) for tag in record.tags]
                       if record is not None else None)

    def rollback_resources():
        for name in created_layers:
            try:
                doc.layers.remove(name)
            except Exception:
                pass
        for name in created_appids:
            try:
                doc.appids.remove(name)
            except Exception:
                pass
        for name in created_linetypes:
            try:
                doc.linetypes.remove(name)
            except Exception:
                pass

    # Full-height window thresholds were already dashed in legacy drawings;
    # their attributes were previously lost while projecting on smart axes.
    from .windowstyles import LINETYPE_NAME
    try:
        if any(style and style.get('linetype') == LINETYPE_NAME
               for _,_,_,_,style in symbols) and LINETYPE_NAME not in doc.linetypes:
            doc.linetypes.add(LINETYPE_NAME,
                              pattern=[0.04,0.025,-0.015],
                              description='IngeCAD Arquitectura: apertura discontinua')
            created_linetypes.append(LINETYPE_NAME)
        if _APPID not in doc.appids:
            doc.appids.new(_APPID)
            created_appids.append(_APPID)
        if _RENDER_LAYER not in doc.layers:
            doc.layers.new(_RENDER_LAYER)
            created_layers.append(_RENDER_LAYER)
        for wall in scene.walls:
            if wall.layer not in doc.layers:
                if wall.layer.upper() in ('ARQ-TABIQUES','ARQ-SHUNT'):
                    from .layercolors import LAYER_COLORS
                    doc.layers.add(wall.layer, color=LAYER_COLORS[wall.layer.upper()])
                else:
                    doc.layers.new(wall.layer)
                created_layers.append(wall.layer)
        if symbols and _CARPENTRY_LAYER not in doc.layers:
            doc.layers.new(_CARPENTRY_LAYER, dxfattribs={
                'color': CARPENTRY_ACI, 'lineweight': 25})
            created_layers.append(_CARPENTRY_LAYER)
    except Exception:
        rollback_resources()
        raise
    msp = doc.modelspace()
    # Reconcile the complete, authoritative projection with existing lines.
    # Exact signatures include geometry, graphics and ownership; no spatial
    # approximation or assumptions about which neighbouring walls changed.
    from collections import defaultdict
    # Every desired line has exactly these attributes (plus handle/owner
    # allocated by ezdxf). An actual line with any other attribute cannot
    # match the previous generic signature either: that signature includes
    # all non-default attributes. Classify it as a replacement, never keep
    # a modified stroke by comparing geometry alone.
    standard_keys = frozenset(('start', 'end', 'handle', 'owner', 'layer',
                               'color', 'linetype', 'lineweight', 'ltscale'))
    def xyz(p):
        return (float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0)

    def actual_xyz(p):
        # ezdxf LINE namespaces store Vec3. The generic fallback retains
        # the historical conversion for foreign/malformed values.
        try:
            return p.xyz
        except AttributeError:
            return xyz(p)

    def graphics(attribs):
        return (attribs['layer'], attribs.get('color', 256),
                attribs.get('linetype', 'BYLAYER'), attribs.get('lineweight', -1),
                attribs.get('ltscale', 1.0))

    existing = defaultdict(list)
    obsolete = []
    for entity in msp:
        if entity.dxftype() != 'LINE':
            continue
        xdata = entity.xdata
        if xdata is None or _APPID not in xdata:
            continue
        # Only our own known projection marker is ours to reconcile.
        # Unknown or future markers (axis-view-v2, foreign payloads) are
        # preserved untouched instead of being deleted as obsolete.
        try:
            tags = xdata.get(_APPID)
        except (AttributeError, TypeError, ValueError, KeyError):
            continue
        if (len(tags) < 2 or tags[1].code != 1000
                or tags[1].value != 'axis-view-v1'):
            continue
        try:
            attrs = entity.dxfattribs()
            if not attrs.keys() <= standard_keys or 'layer' not in attrs:
                obsolete.append(entity)
                continue
            size = len(tags)
            if size == 3 and tags[1].code == tags[2].code == 1000:
                owner_key = (tags[1].value, tags[2].value)
            elif (size == 5 and tags[1].code == tags[2].code ==
                  tags[3].code == tags[4].code == 1000):
                owner_key = (tags[1].value, tags[2].value, tags[3].value, tags[4].value)
            else:
                obsolete.append(entity)
                continue
            # LINE coordinates in the actual DXF namespace are Vec3 values.
            # Keep all three components, including nonzero elevation.
            key = (actual_xyz(attrs['start']), actual_xyz(attrs['end']), graphics(attrs),
                   owner_key)
            existing[key].append(entity)
        except (AttributeError, TypeError, ValueError, KeyError):
            obsolete.append(entity)

    # Compute the common attributes and XDATA once per wall/opening style,
    # not per stroke. Exact geometry, order, duplicate handling, default
    # attribute normalization and full ownership checks remain unchanged.
    pending = []
    def prepared(attribs, tags):
        return (attribs, graphics(attribs), tuple(t[1] for t in tags), tags)

    def reconcile(first, second, data):
        attribs, graphic_key, owner_key, tags = data
        key = (xyz(first), xyz(second), graphic_key, owner_key)
        matches = existing.get(key)
        if matches:
            matches.pop()
        else:
            pending.append((first, second, attribs, tags))

    wall_styles = {}
    for first, second, owner in boundary:
        data = wall_styles.get(owner)
        if data is None:
            wall = scene.get(owner)
            data = prepared({'layer': wall.layer, 'color': wall.color,
                'linetype': wall.linetype, 'lineweight': wall.lineweight},
                ((1000, 'axis-view-v1'), (1000, owner)))
            wall_styles[owner] = data
        reconcile(first, second, data)
    layer_lines = _wall_layer_lines(scene)
    for first, second, owner, index, color in layer_lines:
        wall = scene.get(owner)
        data = prepared({'layer': wall.layer, 'color': color,
            'linetype': 'BYLAYER', 'lineweight': -1},
            ((1000, 'axis-view-v1'), (1000, owner),
             (1000, 'wall-layer'), (1000, str(index))))
        reconcile(first, second, data)
    opening_styles = {}
    for first, second, owner, opening_id, style in symbols:
        # Distinguish an explicit override (even a default value) from an
        # absent attribute, so newly created lines have identical attributes.
        overrides = (tuple((key, style[key]) for key in ('linetype', 'ltscale', 'color')
                           if key in style) if style else ())
        style_key = (owner, opening_id, overrides)
        data = opening_styles.get(style_key)
        if data is None:
            attribs = {'layer': _CARPENTRY_LAYER, 'color': 256,
                       'linetype': 'BYLAYER', 'lineweight': -1}
            attribs.update(overrides)
            data = prepared(attribs, ((1000, 'axis-view-v1'), (1000, owner),
                            (1000, 'opening-symbol'), (1000, opening_id)))
            opening_styles[style_key] = data
        reconcile(first, second, data)
    # One transaction: create replacements, fill and roof fragments first,
    # publish the scene record, and only then delete the old projection.
    # Any failure rolls back created entities, fill, roof sync, the record
    # and created resources, and restores anything already deleted from
    # snapshots, so projection and XRECORD never diverge.
    created = []
    deleted_snapshots = []
    record_created = False
    record_written = False
    roof_before = None
    try:
        for first, second, attribs, tags in pending:
            entity = msp.add_line(first, second, dxfattribs=dict(attribs))
            created.append(entity)
            entity.set_xdata(_APPID, tags)
        fill_plan.create()
        from .roof_plan import snapshot_roof_plan, sync_roof_plan
        roof_before = snapshot_roof_plan(doc)
        sync_roof_plan(doc, scene)
        if record is None:
            record = doc.rootdict.add_xrecord(_RECORD)
            record_created = True
        # DXF code 1 string fields are limited to 255 characters.
        record.reset([(1, payload[i:i+250]) for i in range(0, len(payload), 250)])
        record_written = True
        doomed = list(obsolete)
        for matches in existing.values():
            doomed.extend(matches)
        for entity in doomed:
            deleted_snapshots.append(entity.copy())
            msp.delete_entity(entity)
        fill_plan.finish()
    except Exception:
        # Best-effort rollback in reverse order; the original error wins.
        for snapshot in deleted_snapshots:
            try:
                msp.add_entity(snapshot)
            except Exception:
                pass
        try:
            fill_plan.rollback()
        except Exception:
            pass
        if roof_before is not None:
            try:
                from .roof_plan import restore_roof_plan
                restore_roof_plan(doc, roof_before)
            except Exception:
                pass
        for entity in created:
            try:
                if entity.is_alive:
                    msp.delete_entity(entity)
            except Exception:
                pass
        if record_created:
            try:
                doc.rootdict.remove(_RECORD)
            except Exception:
                pass
        elif record_written and record is not None:
            try:
                record.reset(old_record_tags)
            except Exception:
                pass
        rollback_resources()
        raise
    return len(boundary)+len(layer_lines)+len(symbols)


def is_axis_projection(entity):
    """True only for generated contour LINE entities, never user CAD lines."""
    try:
        return entity.dxftype() == 'LINE' and entity.has_xdata(_APPID)
    except (AttributeError, TypeError):
        return False


def projection_wall_id(entity):
    """Return the authoritative source wall ID embedded in a projected LINE.

    Older axis-view-v1 lines have no owner tag; callers may use the geometric
    fallback for those documents.  Never infer an owner from arbitrary DXF.
    """
    if not is_axis_projection(entity):
        return None
    tags = entity.get_xdata(_APPID)
    if len(tags) >= 2 and tags[0].value == 'axis-view-v1':
        owner = tags[1].value
        return str(owner) if isinstance(owner, str) and owner else None
    return None


def projection_opening_id(entity):
    """ID for a generated carpentry stroke (not a wall contour).

    Window/door drawings are replaceable LINE projections: moving them as
    ordinary CAD segments would destroy their link to the authoritative void.
    Older drawings lacking an opening-id tag are *not* guessed geometrically.
    """
    if not is_axis_projection(entity):
        return None
    try:
        tags = entity.get_xdata(_APPID)
        if (len(tags) >= 4 and tags[0].value == 'axis-view-v1'
                and tags[2].value == 'opening-symbol'
                and isinstance(tags[3].value, str) and tags[3].value):
            return str(tags[3].value)
    except (AttributeError, TypeError, ValueError):
        pass
    return None


def selected_axis_ids(scene, entities, *, ambiguity_tolerance=1e-6):
    """Map selected contour segments to their contributing axes.

    A contour shared by several nearly equally close axes is ambiguous: fail
    closed rather than silently moving/deleting the wrong architectural wall.
    """
    import math
    result = []
    known_ids = {wall.wall_id for wall in scene.walls}
    for entity in entities:
        if not is_axis_projection(entity):
            continue
        # Already checked the projection above; avoid repeating that DXF lookup.
        tags = entity.get_xdata(_APPID)
        owner = None
        if len(tags) >= 2 and tags[0].value == 'axis-view-v1':
            value = tags[1].value
            if isinstance(value, str) and value:
                owner = str(value)
        if owner is not None:
            if owner not in known_ids:
                raise ValueError(_t('Contorno de muro sin eje correspondiente: ') + owner)
            result.append(owner)
            continue
        start = entity.dxf.start
        end = entity.dxf.end
        midpoint = ((start.x + end.x)/2, (start.y + end.y)/2)
        direction = (end.x-start.x, end.y-start.y)
        length = math.hypot(*direction)
        if length <= 1e-9:
            raise ValueError('Contorno de muro degenerado')
        candidates = []
        for wall in scene.walls:
            if isinstance(wall, CurvedAxisWall):
                angle = math.degrees(math.atan2(midpoint[1]-wall.center[1],
                                                midpoint[0]-wall.center[0]))
                rel = (angle-wall.start_angle) % 360
                if rel <= wall.sweep + 0.01:
                    radial = math.hypot(midpoint[0]-wall.center[0],
                                        midpoint[1]-wall.center[1])
                    distance = abs(radial-wall.radius)
                    if distance <= wall.thickness/2 + 1e-4:
                        candidates.append((abs(distance-wall.thickness/2),wall.wall_id))
                continue
            dx = wall.end[0]-wall.start[0]
            dy = wall.end[1]-wall.start[1]
            wall_length = math.hypot(dx, dy)
            # An edge coming from a wall must be either a parallel face
            # or a perpendicular end cap. Prefer parallel faces.
            cross = abs(dx*direction[1]-dy*direction[0])/(wall_length*length)
            dot = abs(dx*direction[0]+dy*direction[1])/(wall_length*length)
            if cross > 1e-5 and dot > 1e-5:
                continue
            ux,uy=dx/wall_length,dy/wall_length
            along=(midpoint[0]-wall.start[0])*ux+(midpoint[1]-wall.start[1])*uy
            sideways=abs((midpoint[0]-wall.start[0])*uy-(midpoint[1]-wall.start[1])*ux)
            if -wall.thickness/2-1e-5 <= along <= wall_length+wall.thickness/2+1e-5 and sideways <= wall.thickness/2+1e-5:
                # Distance to physical face for parallel segments; caps
                # are judged by their distance to a projected endpoint.
                quality=abs(sideways-wall.thickness/2) if dot>cross else min(abs(along),abs(along-wall_length))
                candidates.append((quality,wall.wall_id))
        candidates.sort()
        if not candidates:
            raise ValueError('No se puede asociar el contorno seleccionado a un muro inteligente')
        if len(candidates)>1 and abs(candidates[1][0]-candidates[0][0]) <= ambiguity_tolerance:
            raise ValueError('Contorno ambiguo: selecciona otra cara del muro')
        result.append(candidates[0][1])
    return tuple(dict.fromkeys(result))
