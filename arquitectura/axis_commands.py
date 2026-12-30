# SPDX-License-Identifier: GPL-3.0-or-later
"""Host-undoable edits of authoritative axis walls (development integration)."""
from __future__ import annotations

import math
from core.commands import Command
from .axis_scene import WallScene
from .axis_walls import AxisWall, CurvedAxisWall
from .axis_scene_dxf import read_scene, write_scene
from .actions import _check_modelspace


def insertion_axis(start, end, thickness, mode):
    """Convert a picked face or centre reference into a centreline segment.

    mode 0 = first face, 1 = centre, 2 = opposite face.
    """
    a = (float(start[0]), float(start[1]))
    b = (float(end[0]), float(end[1]))
    distance = math.dist(a, b)
    if not math.isfinite(distance) or distance <= 1e-9:
        raise ValueError('Wall axis segment is degenerate')
    if not math.isfinite(thickness) or thickness <= 0:
        raise ValueError('Wall thickness must be positive')
    # AxisWall.quad() first face is the right-hand face of a->b.
    factor = (0.5 if mode == 0 else -0.5 if mode == 2 else 0.0) * thickness / distance
    offset = (-(b[1]-a[1])*factor, (b[0]-a[0])*factor)
    return ((a[0]+offset[0],a[1]+offset[1]),
            (b[0]+offset[0],b[1]+offset[1]))


class AxisWallEdit(Command):
    """One host undo step; no private scene history is relied upon.

    This command deliberately owns the DXF projection and root dictionary
    metadata. It does not change generic CAD lines or unrelated entities.
    """
    name = 'Arquitectura: muro por eje'
    needs_regen = True

    def __init__(self, document, segments, thickness, *, layer='ARQ-MUROS', height_m=None, next_slab=False):
        _check_modelspace(document)
        self.space(document)
        self.segments = tuple((tuple(a),tuple(b)) for a,b in segments)
        if not self.segments:
            raise ValueError('No segments to insert')
        self.thickness = float(thickness)
        self.layer = layer
        self.height_m = height_m
        self.next_slab = next_slab
        # Validate all new geometry before touching DXF.
        for a,b in self.segments:
            insertion_axis(a,b,self.thickness,1)
        self.before = None
        self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('Axis wall operation already applied')
        if self.after is None:
            original = read_scene(document.doc)
            self.before = original.to_json()
            for a,b in self.segments:
                original.add(a,b,self.thickness,layer=self.layer,height_m=self.height_m,next_slab=self.next_slab)
            self.after = original.to_json()
        else:
            if read_scene(document.doc).to_json() != self.before:
                raise ValueError('Wall document changed before redo')
        write_scene(document.doc,WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            raise ValueError('Axis wall operation was not applied')
        if read_scene(document.doc).to_json() != self.after:
            raise ValueError('Wall document changed before undo')
        write_scene(document.doc,WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


def _join_offset_chain_axes(segments, thickness, modes, *, closed=False):
    """Meet successive offset centerlines at the same geometric corner.

    A face-referenced chain offsets each edge separately. At a turn the
    independent offsets do not share an endpoint: the resulting polygons
    leave a notch whose orientation depends on path winding. Intersecting
    their *support lines* gives a common authoritative axis vertex without
    modifying the user's insertion points or individual wall thickness.

    Keep the historical rectangle insertion endpoints unchanged, since that
    tool is separately validated and may intentionally use a face reference.
    """
    result = [[tuple(a), tuple(b)] for a, b in segments]
    if closed or len(result) < 2 or not any(mode != 1 for mode in modes):
        return segments
    for index in range(len(result) - 1):
        a, b = result[index]
        c, d = result[index + 1]
        ux, uy = b[0] - a[0], b[1] - a[1]
        vx, vy = d[0] - c[0], d[1] - c[1]
        cross = ux * vy - uy * vx
        lengths = math.hypot(ux, uy) * math.hypot(vx, vy)
        if lengths <= 1e-18 or abs(cross) <= 1e-8 * lengths:
            continue
        wx, wy = c[0] - a[0], c[1] - a[1]
        t = (wx * vy - wy * vx) / cross
        intersection = (a[0] + t * ux, a[1] + t * uy)
        if not all(math.isfinite(n) for n in intersection):
            continue
        # Do not turn near-parallel or very short spans into long inverted
        # axes. Unsupported acute geometry keeps its existing safe outline.
        max_shift = min(4 * thickness, 0.45 * math.hypot(ux, uy),
                        0.45 * math.hypot(vx, vy))
        if (math.dist(intersection, b) > max_shift or
                math.dist(intersection, c) > max_shift):
            continue
        result[index][1] = intersection
        result[index + 1][0] = intersection
    return [tuple(pair) for pair in result]


def make_axis_wall_command(document, points, thickness, modes=(), *, closed=False, height_m=None, layer=None, next_slab=False):
    points = tuple(points)
    if len(points) < (3 if closed else 2):
        raise ValueError('Not enough wall points')
    spans = list(zip(points,points[1:]))
    if closed:
        spans.append((points[-1],points[0]))
    modes = tuple(modes)
    if modes and len(modes) != len(spans):
        raise ValueError('Insertion modes do not match wall segments')
    actual_modes = modes if modes else (1,) * len(spans)
    segments = [insertion_axis(a,b,thickness,actual_modes[i])
                for i,(a,b) in enumerate(spans)]
    segments = _join_offset_chain_axes(segments, thickness, actual_modes,
                                       closed=closed)
    return AxisWallEdit(document,segments,thickness,
                        layer=layer or ("ARQ-TABIQUES" if height_m is not None else "ARQ-MUROS"),
                        height_m=height_m,next_slab=next_slab)


class AxisCurvedWallEdit(Command):
    """Create one persistent circular centerline; repaint the whole wall union."""
    name = 'Arquitectura: muro curvo inteligente'
    needs_regen = True

    def __init__(self, document, start, end, middle, thickness, side=1, *, centered=False, next_slab=False):
        from .curvedwalls import curved_wall_geometry, arc_geometry
        _check_modelspace(document)
        self.space(document)
        if centered:
            reference=arc_geometry(start,end,middle)
            self.center=reference['center']
            self.radius=reference['radius']
        else:
            reference, companion = curved_wall_geometry(start, end, middle, thickness, side)
            self.center = reference['center']
            self.radius = (reference['radius'] + companion['radius']) / 2
        self.start_angle = reference['start_angle']
        self.sweep = reference['sweep']
        self.thickness = float(thickness)
        self.next_slab = next_slab
        # Check the inner radius *before* applying anything.
        CurvedAxisWall('validation', self.center, self.radius, self.start_angle,
                       self.sweep, self.thickness)
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('Already applied')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            scene.add_arc(self.center, self.radius, self.start_angle, self.sweep,
                          self.thickness,next_slab=self.next_slab)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('Wall document changed before redo')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('Wall document changed before undo')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisCurvedWallOffsetEdit(AxisCurvedWallEdit):
    """Add an intelligent circular wall at a radial offset from a DXF ARC."""
    name = 'Arquitectura: muro paralelo curvo inteligente'

    def __init__(self, document, reference, thickness, distance, side):
        from .parallelwalls import parallel_wall_geometry, reference_info
        _check_modelspace(document)
        self.space(document)
        reference_info(document, reference)
        geometry = parallel_wall_geometry(reference, thickness, distance, side)
        if geometry['kind'] != 'arc':
            raise ValueError('Expected a circular ARC reference')
        a,b = geometry['faces']
        self.center = a['center']
        self.radius = (a['radius'] + b['radius']) / 2
        self.start_angle = a['start_angle']
        self.sweep = a['sweep']
        self.thickness = float(thickness)
        self.next_slab = False
        CurvedAxisWall('validation', self.center, self.radius, self.start_angle,
                       self.sweep, self.thickness)
        self.before = self.after = None
        self._applied = False


class AxisWallChange(Command):
    """Undoable move/delete of an existing wall ID, restoring entire junctions."""
    name = 'Arquitectura: editar muro por eje'
    needs_regen = True

    def __init__(self, document, wall_id, *, move=None, delete=False):
        _check_modelspace(document)
        self.space(document)
        if (move is None) == (not delete):
            raise ValueError('Choose exactly one wall edit operation')
        self.wall_id = str(wall_id)
        self.move_delta = tuple(map(float, move)) if move is not None else None
        self.delete_wall = bool(delete)
        if self.move_delta is not None and (len(self.move_delta) != 2 or
                not all(math.isfinite(c) for c in self.move_delta)):
            raise ValueError('Move requires two finite coordinates')
        self.before = None
        self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('Wall edit already applied')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            if self.delete_wall:
                scene.delete(self.wall_id)
            else:
                scene.move(self.wall_id, *self.move_delta)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('Wall document changed before redo')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            raise ValueError('Wall edit was not applied')
        if read_scene(document.doc).to_json() != self.after:
            raise ValueError('Wall document changed before undo')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


def pick_axis_wall(scene, point, *, tolerance=None):
    """Pick the nearest axis whose physical wall contains the click."""
    px,py = float(point[0]),float(point[1])
    best = None
    for wall in scene.walls:
        if isinstance(wall, CurvedAxisWall):
            angle = math.degrees(math.atan2(py-wall.center[1],px-wall.center[0]))
            if (angle-wall.start_angle) % 360 > wall.sweep + 1e-6:
                continue
            distance = abs(math.hypot(px-wall.center[0],py-wall.center[1])-wall.radius)
            if distance <= max(wall.thickness/2, tolerance or 0) and (best is None or distance < best[0]):
                best = (distance,wall.wall_id)
            continue
        ax,ay = wall.start
        dx,dy = wall.end[0]-ax,wall.end[1]-ay
        t = max(0.,min(1.,((px-ax)*dx+(py-ay)*dy)/(dx*dx+dy*dy)))
        distance = math.hypot(px-ax-t*dx,py-ay-t*dy)
        allowed = max(wall.thickness/2, tolerance or 0)
        if distance <= allowed and (best is None or distance < best[0]):
            best = (distance,wall.wall_id)
    return None if best is None else best[1]


def pick_straight_wall_for_opening(scene, point, *, entity=None):
    """Pick a real straight wall from its plotted face or nearby physical contour.

    The host frequently reports the face as a projected DXF LINE. A picked
    face must win over unrelated DXF entities or symbols. Fall back to a
    geometric tolerance only immediately outside the physical wall, without
    accepting clicks in the room or associating a curved wall accidentally.
    """
    from .axis_scene_dxf import projection_wall_id
    from .axis_walls import AxisWall
    try:
        px, py = float(point[0]), float(point[1])
    except (IndexError, TypeError, ValueError):
        return None
    owner = projection_wall_id(entity) if entity is not None else None
    if owner is not None:
        try:
            wall=scene.get(owner)
            if isinstance(wall,AxisWall):
                return wall.wall_id
        except KeyError:
            pass
    best = None
    for wall in scene.walls:
        if not isinstance(wall,AxisWall):
            continue
        ax,ay=wall.start
        dx,dy=wall.end[0]-ax,wall.end[1]-ay
        length2=dx*dx+dy*dy
        if length2<=1e-16:continue
        t=max(0.,min(1.,((px-ax)*dx+(py-ay)*dy)/length2))
        distance=math.hypot(px-ax-t*dx,py-ay-t*dy)
        # A modest face selection allowance is needed for cursor snapping,
        # especially when adjacent generated wall contours overlap.
        allowed=wall.thickness/2 + min(wall.thickness*.20,.06)
        if distance<=allowed and (best is None or distance<best[0]):
            best=(distance,wall.wall_id)
    return None if best is None else best[1]


class AxisWallBatchChange(Command):
    """One host history step for moving or deleting a group of axis walls."""
    name = 'Arquitectura: editar muros inteligentes'
    needs_regen = True

    def __init__(self, document, wall_ids, *, move=None, delete=False, opening_ids=()):
        _check_modelspace(document)
        self.space(document)
        self.wall_ids = tuple(dict.fromkeys(str(k) for k in wall_ids))
        self.opening_ids = tuple(dict.fromkeys(str(k) for k in opening_ids))
        if (not self.wall_ids and not self.opening_ids) or (move is None) == (not delete) or (self.opening_ids and not delete):
            raise ValueError('Select walls and choose move or delete')
        self.move_delta = tuple(map(float,move)) if move is not None else None
        if self.move_delta is not None and (len(self.move_delta)!=2 or not all(map(math.isfinite,self.move_delta))):
            raise ValueError('Invalid displacement')
        self.delete_walls = delete
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('Already applied')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            if self.delete_walls:
                for key in self.opening_ids:
                    if key in scene.corner_openings:
                        scene.delete_corner_opening(key)
                    else:
                        scene.delete_opening(key)
                if self.wall_ids:
                    scene.delete_many(scene.connected_component(self.wall_ids))
            else:
                scene.move_many(scene.connected_component(self.wall_ids),*self.move_delta)
            self.after = scene.to_json()
        elif scene.to_json()!=self.before:
            raise ValueError('Wall document changed before redo')
        write_scene(document.doc,WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json()!=self.after:
            raise ValueError('Wall document changed before undo')
        write_scene(document.doc,WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisWallStretchChange(Command):
    """One native undo step for stretching selected logical walls."""
    name = 'Arquitectura: estirar muros inteligentes'
    needs_regen = True

    def __init__(self, document, wall_ids, regions, dx, dy, *, preserve_connections=False, opening_ids=()):
        _check_modelspace(document)
        self.space(document)
        self.wall_ids = tuple(dict.fromkeys(str(k) for k in wall_ids))
        self.preserve_connections = bool(preserve_connections)
        self.opening_ids = tuple(dict.fromkeys(opening_ids))
        self.regions = tuple(tuple(r) for r in regions)
        self.delta = (float(dx), float(dy))
        if not self.wall_ids or not self.regions or not all(map(math.isfinite, self.delta)):
            raise ValueError('STRETCH requiere selección, ventana y desplazamiento válidos')
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('STRETCH already applied')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            scene.stretch_many(self.wall_ids, self.regions, *self.delta,
                               preserve_connections=self.preserve_connections,
                               opening_ids=self.opening_ids)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('Wall document changed before STRETCH redo')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('Wall document changed before STRETCH undo')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisOpeningSlideChange(Command):
    """Single IngeCAD undo step for a native STRETCH of hosted openings."""
    name = 'Arquitectura: estirar carpinterias por su muro'
    needs_regen = True

    def __init__(self, document, opening_ids, dx, dy):
        _check_modelspace(document)
        self.space(document)
        self.opening_ids = tuple(dict.fromkeys(str(k) for k in opening_ids))
        self.delta = (float(dx), float(dy))
        if not self.opening_ids or not all(map(math.isfinite, self.delta)):
            raise ValueError('ESTIRA requiere carpinterias y desplazamiento validos')
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('La carpinteria ya se ha desplazado')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            scene.slide_openings(self.opening_ids, *self.delta)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('El documento ha cambiado antes de rehacer ESTIRA')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('El documento ha cambiado antes de deshacer ESTIRA')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisWallCopyChange(Command):
    """COPY of logical walls (rectilinear or curved), one host undo step.

    Only authoritative axes are cloned; generated projected LINEs are rebuilt.
    Each duplicate gets an independent persistent ID, including after redo.
    """
    name = 'Arquitectura: copiar muros inteligentes'
    needs_regen = True

    def __init__(self, document, wall_ids, dx, dy, *, preserve_connections=False):
        _check_modelspace(document)
        self.space(document)
        self.wall_ids = tuple(dict.fromkeys(str(w) for w in wall_ids))
        self.preserve_connections = bool(preserve_connections)
        self.delta = (float(dx), float(dy))
        if not self.wall_ids or not all(map(math.isfinite, self.delta)):
            raise ValueError('COPY requires walls and a finite displacement')
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('COPY already applied')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            scene.copy_many(self.wall_ids, *self.delta,
                            preserve_connections=self.preserve_connections)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('Wall document changed before COPY redo')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('Wall document changed before COPY undo')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisWallMirrorChange(Command):
    """Undoable MIRROR of authoritative axes, with optional source removal."""
    name = 'Arquitectura: simetria de muros inteligentes'
    needs_regen = True

    def __init__(self, document, wall_ids, p1, p2, *, keep_source=True):
        _check_modelspace(document)
        self.space(document)
        self.wall_ids = tuple(dict.fromkeys(str(key) for key in wall_ids))
        self.p1, self.p2 = tuple(map(float, p1[:2])), tuple(map(float, p2[:2]))
        self.keep_source = bool(keep_source)
        if not self.wall_ids or not all(map(math.isfinite, (*self.p1, *self.p2))):
            raise ValueError('MIRROR requires selected walls and finite points')
        if math.dist(self.p1, self.p2) <= 1e-9:
            raise ValueError('Mirror line needs two distinct points')
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('MIRROR already applied')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            scene.mirror_many(self.wall_ids, self.p1, self.p2,
                              keep_source=self.keep_source)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('Wall document changed before MIRROR redo')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('Wall document changed before MIRROR undo')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisWallRotateChange(Command):
    """One host undo step for native ROTATE of logical walls."""
    name = 'Arquitectura: girar muros inteligentes'
    needs_regen = True

    def __init__(self, document, wall_ids, base, angle, *, copy=False):
        _check_modelspace(document)
        self.space(document)
        self.wall_ids = tuple(dict.fromkeys(str(k) for k in wall_ids))
        self.base = tuple(map(float, base[:2]))
        self.angle = float(angle)
        self.copy = bool(copy)
        if not self.wall_ids or not all(map(math.isfinite, (*self.base, self.angle))):
            raise ValueError('ROTATE requires selected walls and finite coordinates')
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('ROTATE already applied')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            scene.rotate_many(self.wall_ids, self.base, self.angle, copy=self.copy)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('Wall document changed before ROTATE redo')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('Wall document changed before ROTATE undo')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisWallArrayChange(Command):
    """One reversible ARRAY for any combination of straight and curved axes."""
    name = 'Arquitectura: matriz de muros inteligentes'
    needs_regen = True

    def __init__(self, document, wall_ids, transforms):
        _check_modelspace(document)
        self.space(document)
        self.wall_ids = tuple(dict.fromkeys(str(k) for k in wall_ids))
        self.transforms = tuple(tuple(t) for t in transforms)
        if not self.wall_ids or not self.transforms:
            raise ValueError('ARRAY requires selected walls and new cells')
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('ARRAY already applied')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            scene.array_many(self.wall_ids, self.transforms)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('Document changed before ARRAY redo')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('Document changed before ARRAY undo')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisWallScaleChange(Command):
    """One reversible host SCALE step for authoritative axes and thickness."""
    name = 'Arquitectura: escalar muros inteligentes'
    needs_regen = True

    def __init__(self, document, wall_ids, base, factor, *, copy=False):
        _check_modelspace(document)
        self.space(document)
        self.wall_ids = tuple(dict.fromkeys(str(k) for k in wall_ids))
        self.base = tuple(map(float, base[:2]))
        self.factor = float(factor)
        self.copy = bool(copy)
        if not self.wall_ids or not all(map(math.isfinite, (*self.base, self.factor))) or self.factor <= 0:
            raise ValueError('SCALE requires selected walls and a positive finite factor')
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('SCALE already applied')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            scene.scale_many(self.wall_ids, self.base, self.factor, copy=self.copy)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('Wall document changed before SCALE redo')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('Wall document changed before SCALE undo')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisWallTrimChange(Command):
    """Native TRIM transaction: replace the centerline and regenerate view."""
    name = 'Arquitectura: recortar muro inteligente'
    needs_regen = True

    def __init__(self, document, wall_id, surviving_segments, *, cap_skews=None):
        _check_modelspace(document)
        self.space(document)
        self.wall_id = str(wall_id)
        # Straight spans are point pairs; curved spans are (start_angle, sweep).
        self.segments = tuple((tuple(a),tuple(b)) if not isinstance(a,(int,float))
                              else (float(a),float(b)) for a,b in surviving_segments)
        self.cap_skews = (None if cap_skews is None else
                          tuple((float(a),float(b)) for a,b in cap_skews))
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('TRIM already applied')
        scene=read_scene(document.doc)
        if self.after is None:
            self.before=scene.to_json()
            scene.trim_wall(self.wall_id,self.segments,cap_skews=self.cap_skews)
            self.after=scene.to_json()
        elif scene.to_json()!=self.before:
            raise ValueError('Wall document changed before TRIM redo')
        write_scene(document.doc,WallScene.from_json(self.after))
        self._applied=True
        document.dirty=True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json()!=self.after:
            raise ValueError('Wall document changed before TRIM undo')
        write_scene(document.doc,WallScene.from_json(self.before))
        self._applied=False
        document.dirty=True


class AxisWallBreakChange(AxisWallTrimChange):
    """BREAK transaction retaining a tangential JOIN on its surviving span.

    Uses the same atomic DXF/undo machinery as TRIM while giving BREAK a
    distinct history entry and a user-facing explanation on unsafe cuts.
    """
    name = 'Arquitectura: partir muro inteligente'

    def do(self, document):
        try:
            return super().do(document)
        except ValueError as exc:
            if 'TRIM romperia la conexion tangencial' in str(exc):
                raise ValueError(
                    'BREAK romperia la conexion tangencial; parta el tramo libre'
                ) from exc
            raise


class AxisWallExtendChange(Command):
    """One undo step for EXTEND, including all generated faces and caps."""
    name = 'Arquitectura: alargar muro inteligente'
    needs_regen = True

    def __init__(self, document, wall_id, start, end, *, curved=False):
        _check_modelspace(document)
        self.space(document)
        self.wall_id=str(wall_id)
        self.curved=bool(curved)
        self.start=float(start) if curved else tuple(start)
        self.end=float(end) if curved else tuple(end)
        self.before=self.after=None
        self._applied=False

    def do(self, document):
        if self._applied:raise ValueError('EXTEND already applied')
        scene=read_scene(document.doc)
        if self.after is None:
            self.before=scene.to_json()
            # EXTEND must never silently discard an existing tangent JOIN.
            # Check the prospective axis against every attached neighbor
            # before changing the scene or regenerating any DXF projection.
            previous = scene.get(self.wall_id)
            if self.curved:
                candidate = CurvedAxisWall(previous.wall_id, previous.center,
                                           previous.radius, self.start, self.end,
                                           previous.thickness, previous.layer, height_m=previous.height_m, next_slab=previous.next_slab)
            else:
                candidate = AxisWall(previous.wall_id, self.start, self.end,
                                     previous.thickness, previous.layer, height_m=previous.height_m, next_slab=previous.next_slab)
            from .axis_join import connected_pair
            for pair in scene.connections:
                if self.wall_id not in pair:
                    continue
                neighbor = scene.get(next(key for key in pair if key != self.wall_id))
                try:
                    connected_pair((candidate, neighbor), tolerance=scene.tolerance)
                except ValueError as exc:
                    raise ValueError(
                        'EXTEND romperia la conexion tangencial; alargue el extremo libre'
                    ) from exc
            if self.curved:
                scene.update_arc_angles(self.wall_id,self.start,self.end)
            else:
                scene.update(self.wall_id,start=self.start,end=self.end)
            self.after=scene.to_json()
        elif scene.to_json()!=self.before:
            raise ValueError('Wall document changed before EXTEND redo')
        write_scene(document.doc,WallScene.from_json(self.after))
        self._applied=True
        document.dirty=True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json()!=self.after:
            raise ValueError('Wall document changed before EXTEND undo')
        write_scene(document.doc,WallScene.from_json(self.before))
        self._applied=False
        document.dirty=True


class AxisWallLengthenChange(AxisWallExtendChange):
    """Atomic LENGTHEN edit that preserves existing tangent JOIN links.

    Reuses the validated EXTEND geometry transaction while identifying
    refusals as LENGTHEN to make the feedback meaningful to the drafter.
    """
    name = 'Arquitectura: longitud de muro inteligente'

    def do(self, document):
        try:
            return super().do(document)
        except ValueError as exc:
            if 'EXTEND romperia la conexion tangencial' in str(exc):
                raise ValueError(
                    'LENGTHEN romperia la conexion tangencial; modifique el extremo libre'
                ) from exc
            raise


class AxisWallGripChange(Command):
    """Undoable axis endpoint/midpoint grip, regenerating connected boundaries.

    The grip command snapshots the authoritative axis scene before the edit.
    Unlike an ordinary LINE grip this never mutates a rendered wall face.
    """
    name = 'Arquitectura: grip de muro inteligente'
    needs_regen = True

    def __init__(self, document, wall_id, role, point):
        from .axis_grips import START, CENTER, END
        _check_modelspace(document)
        self.space(document)
        if role not in (START, CENTER, END):
            raise ValueError('Unsupported axis wall grip')
        self.wall_id = str(wall_id)
        self.role = role
        self.point = (float(point[0]), float(point[1]))
        if not all(map(math.isfinite, self.point)):
            raise ValueError('Grip destination must be finite')
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        from .axis_grips import START, CENTER, END
        if self._applied:
            raise ValueError('Grip already applied')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            wall = scene.get(self.wall_id)
            if isinstance(wall, CurvedAxisWall):
                raise ValueError('Curved wall endpoint grip is not yet supported')
            if self.role == START:
                scene.update(self.wall_id, start=self.point)
            elif self.role == END:
                scene.update(self.wall_id, end=self.point)
            elif self.role == CENTER:
                midpoint = ((wall.start[0]+wall.end[0])/2,
                            (wall.start[1]+wall.end[1])/2)
                scene.move(self.wall_id, self.point[0]-midpoint[0],
                           self.point[1]-midpoint[1])
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('Wall document changed before grip redo')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('Wall document changed before grip undo')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisWallJoinChange(Command):
    """JOIN logical axes and regenerate all faces in one host undo step."""
    name='Arquitectura: unir muros inteligentes'
    needs_regen=True

    def __init__(self,document,wall_ids):
        _check_modelspace(document)
        self.space(document)
        self.wall_ids=tuple(dict.fromkeys(str(k) for k in wall_ids))
        if len(self.wall_ids)<2:
            raise ValueError('JOIN requiere dos muros inteligentes diferentes')
        # Validate before the DXF is mutated.
        from .axis_join import joined_axis, tangent_pair
        scene=read_scene(document.doc)
        walls=[scene.get(k) for k in self.wall_ids]
        if len(walls)==2 and {type(w) for w in walls}=={AxisWall, CurvedAxisWall}:
            tangent_pair(walls,tolerance=scene.tolerance)
            if tuple(sorted(self.wall_ids)) in scene.connections:
                raise ValueError('Estos muros ya tienen una conexion tangencial')
        else:
            joined_axis(walls,tolerance=scene.tolerance)
        self.before=self.after=None
        self._applied=False

    def do(self,document):
        if self._applied:
            raise ValueError('JOIN ya aplicado')
        scene=read_scene(document.doc)
        if self.after is None:
            self.before=scene.to_json()
            scene.join_many(self.wall_ids)
            self.after=scene.to_json()
        elif scene.to_json()!=self.before:
            raise ValueError('El documento ha cambiado antes de Rehacer JOIN')
        write_scene(document.doc,WallScene.from_json(self.after))
        self._applied=True
        document.dirty=True

    def undo(self,document):
        if not self._applied or read_scene(document.doc).to_json()!=self.after:
            raise ValueError('El documento ha cambiado antes de Deshacer JOIN')
        write_scene(document.doc,WallScene.from_json(self.before))
        self._applied=False
        document.dirty=True


class AxisWallPropertiesChange(Command):
    """Edit architectural properties with native host undo/redo."""
    name = 'Arquitectura: editar propiedades de muros'
    needs_regen = True

    def __init__(self, document, wall_ids, *, thickness, layer, color, linetype, lineweight, height_m=None, next_slab=None, layers=None, align='center'):
        _check_modelspace(document)
        self.space(document)
        self.wall_ids = tuple(dict.fromkeys(wall_ids))
        self.values = dict(thickness=thickness, layer=layer, color=color,
                           linetype=linetype, lineweight=lineweight, height_m=height_m,next_slab=next_slab,layers=layers,align=align)
        scene = read_scene(document.doc)
        candidate = WallScene.from_json(scene.to_json())
        candidate.metres_per_unit = scene.metres_per_unit
        candidate.edit_wall_properties(self.wall_ids, **self.values)
        if candidate.connections != scene.connections:
            raise ValueError('No se pueden perder conexiones JOIN')
        if self.values['linetype'].upper() not in ('BYLAYER', 'BYBLOCK') and self.values['linetype'] not in document.doc.linetypes:
            raise ValueError('Tipo de linea no definido en el dibujo')
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('Cambio ya aplicado')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            scene.edit_wall_properties(self.wall_ids, **self.values)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('El dibujo ha cambiado antes de rehacer propiedades')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('El dibujo ha cambiado antes de deshacer propiedades')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisWallPropertyFieldChange(Command):
    """Edit exactly one property on selected walls and their JOIN components.

    Other properties on *unrelated* selected walls remain untouched. Each edit
    is a single host undo/redo transaction, with preflight before DXF writes.
    """
    name = 'Arquitectura: propiedad de muro desde panel'
    needs_regen = True
    FIELDS = frozenset(('thickness', 'layer', 'color', 'linetype', 'lineweight'))

    def __init__(self, document, wall_ids, field, value):
        _check_modelspace(document)
        self.space(document)
        if field not in self.FIELDS and field != 'height_m':
            raise ValueError('Propiedad de muro no permitida')
        self.field, self.value = field, value
        self.ids = tuple(dict.fromkeys(wall_ids))
        if not self.ids:
            raise ValueError('No hay muros seleccionados')
        original = read_scene(document.doc)
        self.before = original.to_json()
        candidate = WallScene.from_json(self.before)
        candidate.metres_per_unit = original.metres_per_unit
        # Validate the edited value against DXF conventions before the first
        # write. In particular, reject unknown layers instead of allowing a
        # regen to silently create or lose them.
        if field == 'layer' and value not in document.doc.layers:
            raise ValueError('La capa no existe en el dibujo')
        if field == 'linetype' and (str(value).upper() not in ('BYLAYER', 'BYBLOCK')
                                    and value not in document.doc.linetypes):
            raise ValueError('Tipo de linea no definido en el dibujo')
        if field == 'height_m':
            candidate.edit_murete_height(self.ids, value)
        else:
            processed = set()
            for key in self.ids:
                if key in processed:
                    continue
                group = candidate.connected_component((key,))
                processed.update(group)
                wall = candidate.get(key)
                values = {name: getattr(wall, name) for name in self.FIELDS}
                values[field] = value
                candidate.edit_wall_properties((key,), **values)
        if candidate.connections != original.connections:
            raise ValueError('El cambio de propiedad rompe una conexión JOIN')
        for wall in candidate.walls:
            if wall.linetype.upper() not in ('BYLAYER', 'BYBLOCK') and wall.linetype not in document.doc.linetypes:
                raise ValueError('Tipo de linea no definido en el dibujo')
        self.after = candidate.to_json()
        self._applied = False

    def do(self, document):
        if self._applied or read_scene(document.doc).to_json() != self.before:
            raise ValueError('El dibujo ha cambiado antes de editar la propiedad')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('El dibujo ha cambiado antes de deshacer la propiedad')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisWallMatchPropChange(Command):
    """Undoable MATCHPROP; copy logical wall properties, never projected LINEs."""
    name = 'Arquitectura: igualar propiedades de muros'
    needs_regen = True

    def __init__(self, document, source_thickness, source_layer, target_ids, *, source_id=None,
                 color=256, linetype='BYLAYER', lineweight=-1):
        _check_modelspace(document)
        self.space(document)
        self.thickness = float(source_thickness)
        self.layer = str(source_layer)
        self.color, self.linetype, self.lineweight = color, linetype, lineweight
        selected = tuple(dict.fromkeys(str(key) for key in target_ids))
        if not selected or not math.isfinite(self.thickness) or self.thickness <= 0:
            raise ValueError('MATCHPROP requiere destinos y espesor valido')
        scene = read_scene(document.doc)
        # Connected components must share thickness/layer. Repaint every member
        # atomically so MATCHPROP never silently discards an existing JOIN.
        source_component = set(scene.connected_component((str(source_id),))) if source_id is not None else set()
        if any(key in source_component for key in selected):
            raise ValueError('MATCHPROP: el destino pertenece al conjunto de origen')
        self.target_ids = scene.connected_component(selected)
        for key in self.target_ids:
            wall = scene.get(key)
            if isinstance(wall, CurvedAxisWall) and self.thickness >= 2*wall.radius:
                raise ValueError('Espesor incompatible con el radio del muro curvo')
        # Preflight the complete result, including every JOIN link, before
        # enqueueing a host history operation or changing any DXF entity.
        from .axis_walls import AxisWall
        candidate = WallScene.from_json(scene.to_json())
        candidate.metres_per_unit = scene.metres_per_unit
        template = AxisWall('_matchprop_source', (0, 0), (1, 0),
                            self.thickness, self.layer, self.color, self.linetype, self.lineweight)
        candidate.match_properties_many(template, self.target_ids)
        if candidate.connections != scene.connections:
            raise ValueError('MATCHPROP no puede conservar todas las conexiones JOIN')
        self.before = self.after = None
        self._applied = False

    def do(self, document):
        if self._applied:
            raise ValueError('MATCHPROP ya aplicado')
        scene = read_scene(document.doc)
        if self.after is None:
            self.before = scene.to_json()
            from .axis_walls import AxisWall
            template = AxisWall('_matchprop_source', (0,0), (1,0),
                                self.thickness, self.layer, self.color, self.linetype, self.lineweight)
            scene.match_properties_many(template, self.target_ids)
            self.after = scene.to_json()
        elif scene.to_json() != self.before:
            raise ValueError('El documento cambio antes de Rehacer MATCHPROP')
        write_scene(document.doc, WallScene.from_json(self.after))
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied or read_scene(document.doc).to_json() != self.after:
            raise ValueError('El documento cambio antes de Deshacer MATCHPROP')
        write_scene(document.doc, WallScene.from_json(self.before))
        self._applied = False
        document.dirty = True


class AxisWallFilletChange(Command):
    """One host undo operation for an intelligent sharp/round wall fillet."""
    name='Arquitectura: empalme inteligente de muros'
    needs_regen=True

    def __init__(self,document,first_id,first_pick,second_id,second_pick,radius,*,trim=True):
        _check_modelspace(document)
        self.space(document)
        self.first_id,self.second_id=str(first_id),str(second_id)
        self.first_pick=tuple(map(float,first_pick[:2]))
        self.second_pick=tuple(map(float,second_pick[:2]))
        self.radius=float(radius)
        self.trim=bool(trim)
        # Reject impossible geometry BEFORE touching live DXF.
        scene=read_scene(document.doc)
        # Run the complete scene preflight, including existing and newly
        # created tangent links, before the host history command is queued.
        scene.fillet_pair(self.first_id,self.first_pick,self.second_id,
                          self.second_pick,self.radius,trim=self.trim)
        self.before=self.after=None
        self._applied=False

    def do(self,document):
        if self._applied:
            raise ValueError('FILLET ya aplicado')
        scene=read_scene(document.doc)
        if self.after is None:
            self.before=scene.to_json()
            scene.fillet_pair(self.first_id,self.first_pick,self.second_id,
                              self.second_pick,self.radius,trim=self.trim)
            self.after=scene.to_json()
        elif scene.to_json()!=self.before:
            raise ValueError('El dibujo cambio antes de rehacer FILLET')
        write_scene(document.doc,WallScene.from_json(self.after))
        self._applied=True
        document.dirty=True

    def undo(self,document):
        if not self._applied or read_scene(document.doc).to_json()!=self.after:
            raise ValueError('El dibujo cambio antes de deshacer FILLET')
        write_scene(document.doc,WallScene.from_json(self.before))
        self._applied=False
        document.dirty=True


class AxisWallChamferChange(Command):
    """One native host Undo step for intelligent straight-wall chamfer."""
    name='Arquitectura: chaflan inteligente de muros'
    needs_regen=True

    def __init__(self,document,first_id,first_pick,second_id,second_pick,d1,d2,*,trim=True):
        _check_modelspace(document)
        self.space(document)
        self.first_id,self.second_id=str(first_id),str(second_id)
        self.first_pick=tuple(map(float,first_pick[:2]))
        self.second_pick=tuple(map(float,second_pick[:2]))
        self.d1,self.d2=float(d1),float(d2)
        self.trim=bool(trim)
        scene=read_scene(document.doc)
        # Validate all original/new connections before queuing host history.
        scene.chamfer_pair(self.first_id,self.first_pick,
                           self.second_id,self.second_pick,self.d1,self.d2,
                           trim=self.trim)
        self.before=self.after=None
        self._applied=False

    def do(self,document):
        if self._applied:
            raise ValueError('CHAMFER ya aplicado')
        scene=read_scene(document.doc)
        if self.after is None:
            self.before=scene.to_json()
            scene.chamfer_pair(self.first_id,self.first_pick,self.second_id,
                               self.second_pick,self.d1,self.d2,trim=self.trim)
            self.after=scene.to_json()
        elif scene.to_json()!=self.before:
            raise ValueError('El dibujo cambio antes de rehacer CHAMFER')
        write_scene(document.doc,WallScene.from_json(self.after))
        self._applied=True
        document.dirty=True

    def undo(self,document):
        if not self._applied or read_scene(document.doc).to_json()!=self.after:
            raise ValueError('El dibujo cambio antes de deshacer CHAMFER')
        write_scene(document.doc,WallScene.from_json(self.before))
        self._applied=False
        document.dirty=True
