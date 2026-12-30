# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable, reversible topology for axis-driven walls.

Axes are authoritative; visible boundary is a disposable projection.  Each
public edit is one atomic undo step.  No DXF or GUI dependency is required.
"""
from __future__ import annotations
from .textos import _t

from dataclasses import dataclass, replace
import json
from functools import lru_cache
import math
from typing import Iterable

from .axis_walls import compatible_heights, validate_partition_height, AxisWall, CurvedAxisWall, exposed_boundary, _corner_miter_polygons, _BoxIndex
from .special_walls import is_shunt, SHUNT_LAYER


@lru_cache(maxsize=4)
def _opening_wall_geometry(walls, tolerance):
    polygons = _corner_miter_polygons(walls, tolerance)
    # Bound the deviation of each sampled circular arc from its chords.
    # The same polygon is used for the visible wall and solid wall fill.
    errors = tuple(2 * (w.radius + w.thickness/2) *
                   math.sin(math.radians(w.sweep) / (4 * (len(q)//2-1)))**2
                   if isinstance(w, CurvedAxisWall) else 0.0
                   for w,q in zip(walls, polygons))
    boxes = [(min(x for x,y in q)-e, min(y for x,y in q)-e,
              max(x for x,y in q)+e, max(y for x,y in q)+e)
             for q,e in zip(polygons, errors)]
    return polygons, _BoxIndex(boxes), {w.wall_id:i for i,w in enumerate(walls)}, errors


def _clip_to_opening(poly, low, high, half, tolerance):
    # Clip the actual masonry footprint against the jamb rectangle in local
    # coordinates. A tolerance-sized contact remains a rejected junction.
    for axis, bound, sign in ((0, low-tolerance, 1), (0, high+tolerance, -1),
                              (1, -half-tolerance, 1), (1, half+tolerance, -1)):
        if not poly:
            return False
        out = []
        a = poly[-1]
        da = sign*(a[axis]-bound)
        for b in poly:
            db = sign*(b[axis]-bound)
            if (da >= 0) != (db >= 0):
                t = da/(da-db)
                out.append((a[0]+t*(b[0]-a[0]), a[1]+t*(b[1]-a[1])))
            if db >= 0:
                out.append(b)
            a, da = b, db
        poly = out
    return bool(poly)


def _opening_end_limits(wall, tolerance):
    return (max(abs(wall.start_skew), tolerance*10),
            max(abs(wall.end_skew), tolerance*10))


@dataclass(frozen=True)
class AxisOpening:
    """A door/window void bound to a straight authoritative wall axis.

    station is a fraction of the axis length, so rigid transformations and
    SCALE preserve the relative location. STRETCH is different: it recomputes
    that fraction from the unchanged end, keeping the actual offset in place.
    """
    opening_id: str
    wall_id: str
    station: float
    width: float
    kind: str
    # A door hinges at the beginning or end of its opening; side selects
    # the half-plane for the swing. For windows handing mirrors the longitudinal profile and side selects the face.
    handing: str = "left"
    side: int = 1
    catalog_command: str = ""
    # None means the original catalogue generator decides the detail.
    frame_width: float | None = None
    frame_depth: float | None = None
    leaf_thickness: float | None = None
    centered_reflected: bool = False
    sill_m: float | None = None
    height_m: float | None = None
    custom_model: str = ""
    shutter: bool = False
    type_name: str = ""

    def __post_init__(self):
        from .opening_levels import validate_levels
        from .window_shutters import validate_shutter
        from .carpentry_type import type_name
        validate_shutter(self.shutter, self.kind)
        object.__setattr__(self, 'type_name', type_name(self.type_name))
        sill, height = validate_levels(self.sill_m, self.height_m)
        object.__setattr__(self, 'sill_m', sill)
        object.__setattr__(self, 'height_m', height)
        for name in ('frame_width', 'frame_depth', 'leaf_thickness'):
            value = getattr(self, name)
            if value is not None and (not math.isfinite(value) or value <= 0):
                raise ValueError(_t('Invalid carpentry dimension: {a0}', a0=name))
        if self.custom_model:
            from .custom_carpentry import validated_payload, check_model
            payload = validated_payload(self.custom_model)
            object.__setattr__(self, "custom_model", payload)
            check_model(payload,self.kind,self.catalog_command)
            if self.side==0:
                raise ValueError('Selecciona una de las dos caras para el modelo personalizado.')
            if sill is None:
                raise ValueError("El modelo personalizado necesita sus cotas de suelo y altura.")
        if self.catalog_command:
            from .axis_carpentry_styles import validate_catalog_style
            validate_catalog_style(self.kind, self.catalog_command)
        if self.kind not in ('door', 'window'):
            raise ValueError('Opening must be a door or window')
        allowed_sides=(-1,0,1) if self.kind=='window' or self.catalog_command=='ARCHDOORSWINGGLASS' else (-1,1)
        if self.handing not in ('left','right') or self.side not in allowed_sides:
            raise ValueError('Invalid opening orientation')
        if not (math.isfinite(self.station) and 0 < self.station < 1
                and math.isfinite(self.width) and self.width > 0):
            raise ValueError('Invalid opening station/width')


def _straight_opening_symbols(wall, opening, tolerance, metres_per_unit):
    """Original exact symbol generator, with no mutable scene dependency."""
    generated = []
    if isinstance(wall, CurvedAxisWall):
        raise ValueError('Curved opening symbols are not supported')
    length = math.dist(wall.start, wall.end)
    ux = (wall.end[0]-wall.start[0])/length
    uy = (wall.end[1]-wall.start[1])/length
    nx, ny = -uy, ux
    center = opening.station*length
    low, high = center-opening.width/2, center+opening.width/2
    def pos(t, n=0.0):
        return (wall.start[0]+t*ux+n*nx, wall.start[1]+t*uy+n*ny)
    def line(a,b,style=None):
        if math.dist(a,b)>tolerance:
            item=(a,b,opening.wall_id,opening.opening_id)
            generated.append((*item,style))
    if opening.catalog_command:
        from .axis_carpentry_styles import catalog_strokes
        for start, end, style in catalog_strokes(opening, wall.thickness, metres_per_unit=metres_per_unit):
            line(pos(center+start[0], start[1]), pos(center+end[0], end[1]),style)
        return generated
    if opening.kind == 'door':
        left = opening.handing == 'left'
        hinge_station = low if left else high
        signed = 1 if left else -1
        hinge = pos(hinge_station)
        # Leaf in its open position, reaching one full clear width
        # into the chosen side of the wall.
        tip = pos(hinge_station, opening.side*opening.width)
        line(hinge,tip)
        # Swing along 90 degrees, as 16 short printable CAD lines.
        arc=[]
        for step in range(17):
            angle = (math.pi/2)*(step/16)
            arc.append(pos(hinge_station+signed*opening.width*math.cos(angle),
                           opening.side*opening.width*math.sin(angle)))
        for a,b in zip(arc,arc[1:]):
            line(a,b)
        # Short jamb/frame marks distinguish the architectural void.
        for t in (low,high):
            line(pos(t,-wall.thickness*.35),pos(t,wall.thickness*.35))
    else:
        inset=min(wall.thickness*.25,opening.width*.1)
        for n in (-inset,inset):
            line(pos(low,n),pos(high,n))
        line(pos(low,-inset),pos(low,inset))
        line(pos(high,-inset),pos(high,inset))
    return generated


@lru_cache(maxsize=4096)
def _cached_straight_opening_symbols(wall, opening, tolerance, metres_per_unit):
    # Only immutable geometry and style tuples are retained. The caller never
    # receives a cached dictionary, a scene, or a reference to a DXF document.
    return tuple((a,b,owner,oid,None if style is None else tuple(style.items()))
                 for a,b,owner,oid,style in
                 _straight_opening_symbols(wall, opening, tolerance, metres_per_unit))


@lru_cache(maxsize=2)
def _cached_projection_boundary(walls, tolerance):
    # Exact ordered, frozen wall records; preserve global origin, numerical
    # probe, joins, special walls and precedence. Never expose mutable output.
    return tuple(exposed_boundary(list(walls), tolerance, with_owner=True))


def _clip_wall_openings(wall, segments, cuts, tolerance):
    """Clip one exact group of exposed wall faces, retaining global slots.

    Cuts carry the original jamb slot, so interleaved openings on other
    walls do not change output order. The caller still validates every cut
    against the current scene, including close-to-end footprints.
    """
    length = math.dist(wall.start, wall.end)
    ux = (wall.end[0]-wall.start[0])/length
    uy = (wall.end[1]-wall.start[1])/length
    nx, ny = -uy, ux
    for lo, hi, slots in cuts:
        result=[]
        for index,a,b,owner in segments:
            av = (a[0]-wall.start[0])*ux+(a[1]-wall.start[1])*uy
            bv = (b[0]-wall.start[0])*ux+(b[1]-wall.start[1])*uy
            an = (a[0]-wall.start[0])*nx+(a[1]-wall.start[1])*ny
            bn = (b[0]-wall.start[0])*nx+(b[1]-wall.start[1])*ny
            if (abs(an-bn)>tolerance * 20 or
                abs(abs(an)-wall.thickness/2)>tolerance*20 or
                abs(abs(bn)-wall.thickness/2)>tolerance*20 or
                abs(av-bv)<tolerance):
                result.append((index,a,b,owner));continue
            tlo,thi = min(av,bv),max(av,bv)
            if thi <= lo or tlo >= hi:
                result.append((index,a,b,owner));continue
            for left,right in ((tlo,min(thi,lo)),(max(tlo,hi),thi)):
                if right-left > tolerance:
                    def pos(t):
                        return (wall.start[0]+ux*t+nx*an,wall.start[1]+uy*t+ny*an)
                    c,d=pos(left),pos(right)
                    result.append((index,c,d,owner) if av < bv else (index,d,c,owner))
        def pos(t, offset):
            return (wall.start[0]+ux*t+nx*offset, wall.start[1]+uy*t+ny*offset)
        for t in (lo,hi):
            result.append((slots,pos(t,-wall.thickness/2),pos(t,wall.thickness/2),wall.wall_id))
            slots += 1
        segments = result
    return tuple(segments)


@lru_cache(maxsize=4096)
def _cached_wall_opening_cuts(wall, segments, cuts, tolerance):
    # Full immutable inputs, including the actual exposed faces and their
    # order. A remote geometry edit can change the global union origin; if
    # that changes these faces, this key necessarily changes too.
    return _clip_wall_openings(wall, segments, cuts, tolerance)


@dataclass(frozen=True)
class SceneChange:
    operation: str
    affected: tuple[str, ...]


class _OpeningPreviewData:
    """Prepared read-only data for one exact DXF snapshot, never an edit scene.

    Keep the very same validation predicates and record order. The expensive
    whole-scene work is shared across consecutive cursor positions only.
    """

    def __init__(self, scene):
        self.walls = scene.walls
        self.by_wall = {}
        for opening in scene.openings.values():
            self.by_wall.setdefault(opening.wall_id, []).append(opening)
        self.next_id = scene._next_opening_id()
        self.geometry = None

    def footprints(self, tolerance):
        if self.geometry is None:
            self.geometry = _opening_wall_geometry(self.walls, tolerance)
        return self.geometry


class WallScene:
    """Wall document with deterministic geometry, transactions and history.

    This class intentionally does *not* alter IngeCAD's legacy walls.  Callers
    must store the scene and its DXF projection as one host undo transaction
    when integrating it with the editor.
    """

    SCHEMA_VERSION = 1

    def __init__(self, walls: Iterable[AxisWall | CurvedAxisWall] = (), *, tolerance: float = 1e-7):
        if not (math.isfinite(tolerance) and tolerance > 0):
            raise ValueError('Tolerance must be finite and positive')
        self.tolerance = tolerance
        self.metres_per_unit = 1.0  # Runtime drawing units; not persisted in scene JSON.
        self._walls: dict[str, AxisWall | CurvedAxisWall] = {}
        for wall in walls:
            if wall.wall_id in self._walls:
                raise ValueError(_t('Duplicate wall ID: {a0}', a0=wall.wall_id))
            self._walls[wall.wall_id] = wall
        self._undo: list[tuple[str, dict[str, AxisWall | CurvedAxisWall]]] = []
        self._redo: list[tuple[str, dict[str, AxisWall | CurvedAxisWall]]] = []
        self.connections: set[tuple[str, str]] = set()
        self.openings: dict[str, AxisOpening] = {}
        self.corner_openings = {}  # one record, two wall owners
        self._next_id = self._infer_next_id()

    @property
    def walls(self) -> tuple[AxisWall, ...]:
        return tuple(self._walls.values())

    def get(self, wall_id: str) -> AxisWall:
        return self._walls[wall_id]

    def _infer_next_id(self):
        return max((int(key[2:]) for key in self._walls if key.startswith('w_')
                    and key[2:].isdigit()), default=0) + 1

    def _new_id(self):
        while f'w_{self._next_id}' in self._walls:
            self._next_id += 1
        key = f'w_{self._next_id}'
        self._next_id += 1
        return key

    def _collinear_with(self, old, new):
        """Whether an edited straight axis still follows its original line.

        A wall-end TRIM/FILLET/CHAMFER must not distribute existing openings
        over the new length.  This deliberately excludes rotations and
        translations, which have different carpentry anchoring semantics.
        """
        if not isinstance(old, AxisWall) or not isinstance(new, AxisWall):
            return False
        dx = old.end[0] - old.start[0]
        dy = old.end[1] - old.start[1]
        length = math.hypot(dx, dy)
        limit = max(self.tolerance * 10, 1e-8)
        return all(abs((p[0] - old.start[0]) * dy -
                       (p[1] - old.start[1]) * dx) / length <= limit
                   for p in (new.start, new.end))

    def _reanchor_openings(self, replacements):
        """Plan changes to hosted openings, preserving their world centers.

        ``replacements`` maps original wall IDs to one or more surviving axes.
        It is called *before* a scene transaction so a cut through a window,
        lost opening, ambiguous host or newly overlapping pair fails without
        mutating the saved walls or carpentry.  Both halves of a TRIM and all
        contributors to a JOIN can therefore retain their own openings.
        """
        relocated = {}
        hosted_by_wall = {}
        for op in self.openings.values():
            hosted_by_wall.setdefault(op.wall_id, []).append(op)
        for old_id, survivors in replacements.items():
            old = self.get(old_id)
            hosted = hosted_by_wall.get(old_id, ())
            if not hosted:
                continue
            if not isinstance(old, AxisWall):
                raise ValueError('No se pueden reubicar carpinterias de un muro curvo')
            original_dx = old.end[0] - old.start[0]
            original_dy = old.end[1] - old.start[1]
            for opening in hosted:
                center = (old.start[0] + original_dx * opening.station,
                          old.start[1] + original_dy * opening.station)
                candidates = []
                for new in survivors:
                    if not self._collinear_with(old, new):
                        continue
                    vx = new.end[0] - new.start[0]
                    vy = new.end[1] - new.start[1]
                    length2 = vx * vx + vy * vy
                    length = math.sqrt(length2)
                    station = ((center[0] - new.start[0]) * vx +
                               (center[1] - new.start[1]) * vy) / length2
                    physical = station * length
                    # An oblique wall end may project farther along one face
                    # than the authoritative centreline intersection.
                    start_margin, end_margin = _opening_end_limits(new, self.tolerance)
                    if (physical - opening.width / 2 <= start_margin or
                            physical + opening.width / 2 >= length - end_margin):
                        continue
                    # Reversing an axis reverses both the swing handing and
                    # the side normal; keep the same door/window in the plan.
                    reverse = original_dx * vx + original_dy * vy < 0
                    candidates.append(replace(
                        opening, wall_id=new.wall_id, station=station,
                        handing=('right' if opening.handing == 'left' else 'left')
                                if reverse else opening.handing,
                        side=-opening.side if reverse else opening.side))
                if len(candidates) != 1:
                    raise ValueError(
                        'El recorte o empalme dejaria una carpinteria fuera del '
                        'tramo util del muro; mueva primero la carpinteria')
                relocated[opening.opening_id] = candidates[0]

        # Joining two already populated walls must not silently merge two
        # overlapping windows/doors on the resulting single wall.
        final = dict(self.openings)
        final.update(relocated)
        by_wall = {}
        for opening in final.values():
            by_wall.setdefault(opening.wall_id, []).append(opening)
        for group in by_wall.values():
            if len(group) < 2:
                continue
            # Only check groups affected by this operation; existing drawings
            # have already passed their normal carpentry collision checks.
            if not any(op.opening_id in relocated for op in group):
                continue
            for i, first in enumerate(group):
                for second in group[i + 1:]:
                    wall = next((w for axes in replacements.values()
                                 for w in axes if w.wall_id == first.wall_id), None)
                    if wall is None:
                        continue
                    length = math.dist(wall.start, wall.end)
                    if abs(first.station - second.station) * length < (
                            (first.width + second.width) / 2 + self.tolerance):
                        raise ValueError('El empalme solaparia dos carpinterias')
        return relocated

    def _edit(self, description, update):
        before = dict(self._walls)
        before_links = set(self.connections)
        before_openings = dict(self.openings)
        before_corners = dict(self.corner_openings)
        try:
            result = update()
            from .custom_carpentry import check_dimensions
            for opening in self.openings.values():
                if opening.custom_model and opening.wall_id in self._walls:
                    check_dimensions(opening,self.get(opening.wall_id).thickness,self.metres_per_unit)
            # A connection follows the actual geometry. Editing either member
            # without preserving tangency must not leave stale DXF metadata.
            from .axis_join import connected_pair
            for pair in tuple(self.connections):
                if not all(key in self._walls for key in pair):
                    self.connections.discard(pair)
                    continue
                try:
                    connected_pair([self._walls[key] for key in pair],tolerance=self.tolerance)
                except ValueError:
                    self.connections.discard(pair)
        except Exception:
            self._walls = before
            self.connections = before_links
            self.openings = before_openings
            self.corner_openings = before_corners
            raise
        # Removing a wall also removes its dependent openings.
        self.openings = {k: v for k, v in self.openings.items() if v.wall_id in self._walls}
        self.corner_openings = {k:v for k,v in self.corner_openings.items()
                                if v.wall_a in self._walls and v.wall_b in self._walls}
        if self.corner_openings:
            from .axis_corner_openings import geometry
            try:
                for corner in self.corner_openings.values():
                    geometry(self,corner)  # reject edits that silently detach a corner
                # Opposite-end corner openings may coexist on one middle
                # wall, but stretching must not let their arm cuts overlap.
                corners=list(self.corner_openings.values())
                for idx, a in enumerate(corners):
                    for b in corners[idx+1:]:
                        for shared in {a.wall_a,a.wall_b} & {b.wall_a,b.wall_b}:
                            sa=a.a_start if shared==a.wall_a else a.b_start
                            sb=b.a_start if shared==b.wall_a else b.b_start
                            wa=a.width_a if shared==a.wall_a else a.width_b
                            wb=b.width_a if shared==b.wall_a else b.width_b
                            wall=self.get(shared)
                            if (sa==sb or
                                wa+wb+max(wall.thickness,self.tolerance*10)>=math.dist(wall.start,wall.end)):
                                raise ValueError('Carpinterias de esquina solapadas tras editar muro')
            except Exception:
                self._walls=before
                self.connections=before_links
                self.openings=before_openings
                self.corner_openings=before_corners
                raise
        if (self._walls != before or self.connections != before_links or
                self.openings != before_openings or self.corner_openings != before_corners):
            self._undo.append((description, before, before_links, before_openings,before_corners))
            self._redo.clear()
        return result

    def add(self, start, end, thickness, *, layer='ARQ-MUROS', wall_id=None, height_m=None, next_slab=False):
        key = wall_id if wall_id is not None else self._new_id()
        if key in self._walls:
            raise ValueError(_t('Duplicate wall ID: {a0}', a0=key))
        wall = AxisWall(key, start, end, thickness, layer, height_m=height_m, next_slab=next_slab)
        return self._edit('add', lambda: self._walls.setdefault(key, wall))

    def add_arc(self, center, radius, start_angle, sweep, thickness, *, layer='ARQ-MUROS', wall_id=None, height_m=None, next_slab=False):
        key = wall_id if wall_id is not None else self._new_id()
        if key in self._walls:
            raise ValueError(_t('Duplicate wall ID: {a0}', a0=key))
        wall = CurvedAxisWall(key, center, radius, start_angle, sweep, thickness, layer, height_m=height_m, next_slab=next_slab)
        return self._edit('add_arc', lambda: self._walls.setdefault(key, wall))

    def add_chain(self, points, thickness, *, closed=False, layer='ARQ-MUROS', height_m=None):
        """Insert a complete chain as one reversible operation."""
        vertices = tuple(points)
        if len(vertices) < (3 if closed else 2):
            raise ValueError('Not enough vertices')
        spans = list(zip(vertices, vertices[1:]))
        if closed:
            spans.append((vertices[-1], vertices[0]))
        # Validate every segment before mutating the document.
        walls = [AxisWall(self._new_id(), a, b, thickness, layer, height_m=height_m) for a, b in spans]
        def insert():
            for wall in walls:
                self._walls[wall.wall_id] = wall
            return tuple(walls)
        return self._edit('add_chain', insert)

    def update(self, wall_id, *, start=None, end=None, thickness=None, layer=None):
        old = self.get(wall_id)
        if isinstance(old, CurvedAxisWall):
            raise ValueError('Editing a curved arc by line endpoints is not supported')
        new_start = old.start if start is None else tuple(start)
        new_end = old.end if end is None else tuple(end)
        new_thickness = old.thickness if thickness is None else thickness
        start_skew, end_skew = self._skews_after_edit(old,new_start,new_end,new_thickness)
        from .axis_walls import scaled_layers
        edited = AxisWall(wall_id,
                          new_start, new_end, new_thickness,
                          old.layer if layer is None else layer,
                          old.color, old.linetype, old.lineweight,
                          start_skew,end_skew, height_m=old.height_m, next_slab=old.next_slab,
                          layers=scaled_layers(old.layers, new_thickness/old.thickness))
        start_delta = tuple(a - b for a, b in zip(edited.start, old.start))
        end_delta = tuple(a - b for a, b in zip(edited.end, old.end))
        translated = all(abs(a-b) <= self.tolerance for a,b in zip(start_delta,end_delta))
        relocations = (self._reanchor_openings({wall_id: (edited,)})
                       if not translated and self._collinear_with(old, edited) else {})
        def commit():
            self._walls[wall_id] = edited
            self.openings.update(relocations)
            return edited
        return self._edit('update', commit)

    def _skews_after_edit(self, old, start, end, thickness):
        """Preserve a cut only when its end plane still has a valid meaning.

        A translation preserves both caps. Changing one endpoint along the
        existing axis preserves the *other* cap. A rotation of just one
        endpoint must reset the old plane instead of leaving a distorted cut.
        """
        dx,dy=old.end[0]-old.start[0],old.end[1]-old.start[1]
        nx,ny=end[0]-start[0],end[1]-start[1]
        length=math.hypot(dx,dy)*math.hypot(nx,ny)
        if length <= 1e-14:
            return 0.,0.
        factor=thickness/old.thickness
        translated=(math.dist(old.start,start) <= self.tolerance and
                    math.dist(old.end,end) <= self.tolerance)
        delta_a=(start[0]-old.start[0],start[1]-old.start[1])
        delta_b=(end[0]-old.end[0],end[1]-old.end[1])
        translated=translated or math.hypot(delta_a[0]-delta_b[0],delta_a[1]-delta_b[1]) <= self.tolerance
        if translated:
            return old.start_skew*factor,old.end_skew*factor
        parallel=abs(dx*ny-dy*nx) <= self.tolerance*length and dx*nx+dy*ny > 0
        if not parallel:
            return 0.,0.
        return (old.start_skew*factor if math.dist(old.start,start)<=self.tolerance else 0.,
                old.end_skew*factor if math.dist(old.end,end)<=self.tolerance else 0.)

    def update_arc_angles(self, wall_id, start_angle, sweep):
        """Edit an exact circular axis while retaining radius and thickness."""
        old=self.get(wall_id)
        if not isinstance(old,CurvedAxisWall):
            raise ValueError('Expected circular wall axis')
        edited=CurvedAxisWall(old.wall_id,old.center,old.radius,
                             float(start_angle),float(sweep),old.thickness,old.layer, old.color, old.linetype, old.lineweight, height_m=old.height_m, next_slab=old.next_slab)
        return self._edit('update_arc_angles',
                          lambda: self._walls.__setitem__(wall_id,edited) or edited)

    def move(self, wall_id, dx, dy):
        if any(wall_id in (co.wall_a,co.wall_b) for co in self.corner_openings.values()):
            return self.move_many((wall_id,),dx,dy)
        if not (math.isfinite(dx) and math.isfinite(dy)):
            raise ValueError('Move must be finite')
        old = self.get(wall_id)
        if isinstance(old, CurvedAxisWall):
            return self._edit('move', lambda: self._walls.__setitem__(wall_id,
                CurvedAxisWall(wall_id,(old.center[0]+dx,old.center[1]+dy),
                              old.radius,old.start_angle,old.sweep,old.thickness,old.layer, old.color, old.linetype, old.lineweight, height_m=old.height_m, next_slab=old.next_slab)) or self.get(wall_id))
        return self.update(wall_id, start=(old.start[0]+dx,old.start[1]+dy),
                           end=(old.end[0]+dx,old.end[1]+dy))

    def connected_component(self, ids, *, include_corners=True):
        """Return the transitive JOIN-tangent component of selected axes.

        MOVE, ERASE/Supr and other compound-aware edits use this closure.
        Individual wall edits retain their own independent semantics.
        """
        selected = set(ids)
        for key in selected:
            self.get(key)  # Reject stale references before mutating anything.
        # Build adjacency once instead of scanning every JOIN for every wall.
        # Keep corner-carpentry expansion below unchanged (including order).
        if selected and self.connections:
            adjacent = {}
            for left, right in self.connections:
                adjacent.setdefault(left, []).append(right)
                adjacent.setdefault(right, []).append(left)
            pending = list(selected)
            while pending:
                current = pending.pop()
                for other in adjacent.get(current, ()):
                    if other not in selected:
                        selected.add(other)
                        pending.append(other)
        # A corner carpentry is indivisible when moving a connected group.
        for corner in self.corner_openings.values() if include_corners else ():
            if corner.wall_a in selected or corner.wall_b in selected:
                selected.update((corner.wall_a,corner.wall_b))
        # Deterministic model order, no duplicates.
        return tuple(key for key in self._walls if key in selected)

    def move_many(self, ids, dx, dy):
        """Translate a selection in one undo step."""
        if not (math.isfinite(dx) and math.isfinite(dy)):
            raise ValueError('Move must be finite')
        keys = self.connected_component(ids) if self.corner_openings else tuple(dict.fromkeys(ids))
        changes = []
        for key in keys:
            old = self.get(key)
            if isinstance(old, CurvedAxisWall):
                changes.append(CurvedAxisWall(key, (old.center[0]+dx,old.center[1]+dy),
                    old.radius,old.start_angle,old.sweep,old.thickness,old.layer, old.color, old.linetype, old.lineweight, height_m=old.height_m, next_slab=old.next_slab))
            else:
                changes.append(AxisWall(key,(old.start[0]+dx,old.start[1]+dy),
                                        (old.end[0]+dx,old.end[1]+dy),old.thickness,old.layer, old.color, old.linetype, old.lineweight,
                                        old.start_skew,old.end_skew, height_m=old.height_m, next_slab=old.next_slab))
        def apply():
            for wall in changes:
                self._walls[wall.wall_id] = wall
            return tuple(changes)
        return self._edit('move_many', apply)

    def stretch_many(self, ids, regions, dx, dy, *, preserve_connections=False, opening_ids=()):
        """Apply native STRETCH crossing regions to authoritative wall axes.

        Straight axes stretch captured endpoints; a fully captured curved arc
        translates. Partially captured arcs are refused, rather than distorted.
        A one-end stretch holds each hosted carpentry at a fixed distance from
        the *uncaptured* endpoint: opening stations are recalculated instead
        of being spread proportionally along the new wall length. Capturing
        both ends translates the wall and its openings together. All edits
        are validated before committing the scene. Selected opening_ids in a
        mixed selection follow the displacement once on the final host axis.
        """
        from core.modify import _inside
        if not all(map(math.isfinite, (dx, dy))):
            raise ValueError('STRETCH displacement must be finite')
        regions = tuple(regions)
        if not regions:
            raise ValueError('STRETCH needs a crossing selection')
        # Preserve JOIN metadata for composite STRETCH. A geometrically invalid
        # stretch is rejected atomically rather than silently detaching walls.
        initial_links = set(self.connections) if preserve_connections else set()
        updated = []
        for key in dict.fromkeys(ids):
            old = self.get(key)
            if isinstance(old, CurvedAxisWall):
                # Check arc points along the whole sweep, not just its ends:
                # a large curved wall may exit and reenter a crossing window.
                steps = max(12, int(math.ceil(old.sweep / 5)))
                hits = [_inside(old.point(old.start_angle + old.sweep * i / steps), regions)
                        for i in range(steps + 1)]
                if all(hits):
                    updated.append(CurvedAxisWall(key,
                        (old.center[0] + dx, old.center[1] + dy), old.radius,
                        old.start_angle, old.sweep, old.thickness, old.layer, old.color, old.linetype, old.lineweight, height_m=old.height_m, next_slab=old.next_slab))
                elif any(hits):
                    raise ValueError('STRETCH parcial de arco no admitido: seleccione el muro completo')
            else:
                start_hit = _inside(old.start, regions)
                end_hit = _inside(old.end, regions)
                if start_hit or end_hit:
                    start = (old.start[0]+dx, old.start[1]+dy) if start_hit else old.start
                    end = (old.end[0]+dx, old.end[1]+dy) if end_hit else old.end
                    start_skew,end_skew=self._skews_after_edit(old,start,end,old.thickness)
                    updated.append(AxisWall(key, start, end, old.thickness, old.layer, old.color, old.linetype, old.lineweight,
                                            start_skew,end_skew, height_m=old.height_m, next_slab=old.next_slab))

        # An opening's persistent station is *normalized*. Leaving it unchanged
        # under a one-end STRETCH used to distribute all doors/windows across
        # the longer (or shorter) wall. Keep its physical setback from the end
        # that did NOT move. Never change the width, leaf or frame dimensions.
        selected_openings = set(opening_ids)
        if not selected_openings.issubset(self.openings):
            raise ValueError('ESTIRA: carpinteria no disponible')
        adjusted_openings = {}
        hosted_by_wall = {}
        for opening in self.openings.values():
            hosted_by_wall.setdefault(opening.wall_id, []).append(opening)
        for new_wall in updated:
            if isinstance(new_wall, CurvedAxisWall):
                continue  # A full-arc STRETCH is an ordinary translation.
            old_wall = self.get(new_wall.wall_id)
            start_moved = new_wall.start != old_wall.start
            end_moved = new_wall.end != old_wall.end
            if start_moved == end_moved:
                continue  # Both ends translated, or neither changed.
            original_length = math.dist(old_wall.start, old_wall.end)
            new_length = math.dist(new_wall.start, new_wall.end)
            start_margin, end_margin = _opening_end_limits(new_wall, self.tolerance)
            for opening in hosted_by_wall.get(new_wall.wall_id, ()):
                if opening.opening_id in selected_openings:
                    continue  # compute its position from the original centre below
                if end_moved:
                    # The start is fixed: station in real drawing units.
                    center = opening.station * original_length
                else:
                    # The end is fixed: preserve the distance from that end.
                    center = new_length - (1 - opening.station) * original_length
                if center - opening.width / 2 <= start_margin or center + opening.width / 2 >= new_length - end_margin:
                    raise ValueError(
                        'STRETCH dejaría una carpintería fuera del tramo útil del muro; '
                        'reduzca el estiramiento o mueva primero la carpintería')
                adjusted_openings[opening.opening_id] = replace(
                    opening, station=center / new_length)
        # Selected openings follow the CAD displacement once, projected onto
        # the final host axis. A fully translated host carries its openings.
        final_walls = {wall.wall_id: wall for wall in updated}
        relative_edits = set()
        for key in selected_openings:
            op = self.openings[key]
            old = self.get(op.wall_id)
            new = final_walls.get(op.wall_id, old)
            if isinstance(old, CurvedAxisWall):
                raise ValueError('ESTIRA: hueco sobre muro curvo no admitido')
            if new.start != old.start and new.end != old.end:
                continue  # both endpoints received the same displacement
            vx, vy = new.end[0]-new.start[0], new.end[1]-new.start[1]
            cx = old.start[0] + op.station*(old.end[0]-old.start[0]) + dx
            cy = old.start[1] + op.station*(old.end[1]-old.start[1]) + dy
            station = ((cx-new.start[0])*vx + (cy-new.start[1])*vy)/(vx*vx+vy*vy)
            adjusted_openings[key] = replace(op, station=station)
            relative_edits.add(key)
        def commit():
            for wall in updated:
                self._walls[wall.wall_id] = wall
            self.openings.update(adjusted_openings)
            if relative_edits:
                # Validate the final combined state, not intermediate wall
                # and opening edits. slide_openings reuses insertion checks.
                probe = WallScene(self.walls, tolerance=self.tolerance)
                probe.metres_per_unit = self.metres_per_unit
                probe.openings = dict(self.openings)
                probe.corner_openings = dict(self.corner_openings)
                probe.slide_openings(tuple(k for k in self.openings if k in relative_edits), 0, 0)
            if initial_links:
                from .axis_join import connected_pair
                for pair in initial_links:
                    if not all(key in self._walls for key in pair):
                        continue
                    try:
                        connected_pair((self._walls[k] for k in pair),
                                     tolerance=self.tolerance)
                    except ValueError as exc:
                        raise ValueError(
                            'STRETCH rompería la unión tangencial: estire el extremo libre '
                            'o utilice MOVE para trasladar el conjunto') from exc
            return tuple(updated)
        return self._edit('stretch_many', commit)

    def copy_many(self, ids, dx, dy, *, preserve_connections=False):
        """Duplicate complete authoritative axes with fresh identities.

        IDs and validation are resolved before committing; one scene undo step
        contains the entire copy, even when the selection includes an arc.
        """
        if not (math.isfinite(dx) and math.isfinite(dy)):
            raise ValueError('Copy displacement must be finite')
        keys = tuple(dict.fromkeys(ids))
        if preserve_connections:
            keys = self.connected_component(keys)
        originals = tuple(self.get(key) for key in keys)
        if not originals:
            raise ValueError('No walls to copy')
        copies = []
        identity_map = {}
        for old in originals:
            key = self._new_id()
            identity_map[old.wall_id] = key
            if isinstance(old, CurvedAxisWall):
                copies.append(CurvedAxisWall(key, (old.center[0]+dx, old.center[1]+dy),
                    old.radius, old.start_angle, old.sweep, old.thickness, old.layer, old.color, old.linetype, old.lineweight, height_m=old.height_m, next_slab=old.next_slab))
            else:
                copies.append(AxisWall(key, (old.start[0]+dx, old.start[1]+dy),
                    (old.end[0]+dx, old.end[1]+dy), old.thickness, old.layer, old.color, old.linetype, old.lineweight,
                    old.start_skew,old.end_skew, height_m=old.height_m, next_slab=old.next_slab))
        # Only clone edges entirely contained in this selection; the original
        # connection graph is never modified by COPY.
        cloned_links = {(identity_map[a], identity_map[b])
                        for a, b in self.connections
                        if a in identity_map and b in identity_map}
        # A copied opening belongs to the copied axes, never to the source.
        # Clone a corner only when both of its hosts are present. Native COPY
        # uses preserve_connections and expands a picked corner into both hosts.
        # Low-level partial COPY still keeps the single copied wall independent.
        from .axis_corner_openings import CornerOpening
        used_ids = set(self.openings) | set(self.corner_openings)
        next_opening = self._next_opening_id()
        def fresh_opening_id():
            nonlocal next_opening
            while f'o_{next_opening}' in used_ids:
                next_opening += 1
            result = f'o_{next_opening}'
            used_ids.add(result)
            next_opening += 1
            return result
        cloned_openings = []
        for opening in self.openings.values():
            if opening.wall_id in identity_map:
                cloned_openings.append(replace(opening,
                    opening_id=fresh_opening_id(),wall_id=identity_map[opening.wall_id]))
        cloned_corners = []
        for corner in self.corner_openings.values():
            if corner.wall_a in identity_map and corner.wall_b in identity_map:
                cloned_corners.append(replace(corner,
                    opening_id=fresh_opening_id(),
                    wall_a=identity_map[corner.wall_a], wall_b=identity_map[corner.wall_b]))
        def insert():
            for wall in copies:
                self._walls[wall.wall_id] = wall
            for a, b in cloned_links:
                self.connections.add(tuple(sorted((a, b))))
            for opening in cloned_openings:
                self.openings[opening.opening_id] = opening
            for corner in cloned_corners:
                self.corner_openings[corner.opening_id] = corner
            return tuple(copies)
        return self._edit('copy_many', insert)

    def rotate_many(self, ids, base, angle, *, copy=False):
        """Rotate authoritative axes around a CAD base point atomically."""
        center = tuple(float(v) for v in base[:2])
        angle = float(angle)
        if not all(map(math.isfinite, (*center, angle))):
            raise ValueError('ROTATE requires finite base and angle')
        selected=self.connected_component(ids) if self.corner_openings and not copy else tuple(dict.fromkeys(ids))
        originals=tuple(self.get(k) for k in selected)
        if not originals:
            raise ValueError('No walls to rotate')
        radians = math.radians(angle)
        cosine, sine = math.cos(radians), math.sin(radians)
        def rotate(pt):
            x, y = pt[0]-center[0], pt[1]-center[1]
            return (center[0]+x*cosine-y*sine, center[1]+x*sine+y*cosine)
        rotated = []
        id_map = {}
        for old in originals:
            wall_id = self._new_id() if copy else old.wall_id
            id_map[old.wall_id] = wall_id
            if isinstance(old, CurvedAxisWall):
                rotated.append(CurvedAxisWall(wall_id, rotate(old.center), old.radius,
                    (old.start_angle+angle)%360, old.sweep, old.thickness, old.layer, old.color, old.linetype, old.lineweight, height_m=old.height_m, next_slab=old.next_slab))
            else:
                rotated.append(AxisWall(wall_id, rotate(old.start), rotate(old.end),
                    old.thickness, old.layer, old.color, old.linetype, old.lineweight,
                    old.start_skew,old.end_skew, height_m=old.height_m, next_slab=old.next_slab))
        cloned_links = {(id_map[a], id_map[b]) for a, b in self.connections
                        if a in id_map and b in id_map} if copy else set()
        def apply():
            for wall in rotated:
                self._walls[wall.wall_id] = wall
            for a, b in cloned_links:
                self.connections.add(tuple(sorted((a, b))))
            return tuple(rotated)
        return self._edit('rotate_many', apply)

    def scale_many(self, ids, base, factor, *, copy=False):
        """Uniformly scale complete wall axes *and thickness* atomically.

        Unlike scaling DXF projections, this preserves topology: caps and
        intersections regenerate from the scaled authoritative geometry.
        """
        base = tuple(float(v) for v in base[:2])
        factor = float(factor)
        if not all(map(math.isfinite, (*base, factor))) or factor <= 0:
            raise ValueError('SCALE requires a finite positive factor and base point')
        originals = tuple(self.get(key) for key in dict.fromkeys(ids))
        if not originals:
            raise ValueError('No walls to scale')
        def scaled(pt):
            return (base[0] + (pt[0]-base[0])*factor,
                    base[1] + (pt[1]-base[1])*factor)
        result=[]
        id_map = {}
        for old in originals:
            wall_id = self._new_id() if copy else old.wall_id
            id_map[old.wall_id] = wall_id
            if isinstance(old, CurvedAxisWall):
                result.append(CurvedAxisWall(wall_id, scaled(old.center),
                    old.radius*factor, old.start_angle, old.sweep,
                    old.thickness*factor, old.layer, old.color, old.linetype, old.lineweight, height_m=old.height_m, next_slab=old.next_slab))
            else:
                result.append(AxisWall(wall_id, scaled(old.start), scaled(old.end),
                    old.thickness*factor, old.layer, old.color, old.linetype, old.lineweight,
                    old.start_skew*factor,old.end_skew*factor, height_m=old.height_m, next_slab=old.next_slab))
        # A scaled copy has its own JOIN-tangent graph. When editing in place
        # the original connections remain valid under a positive uniform scale.
        cloned_links = {(id_map[a], id_map[b]) for a, b in self.connections
                        if a in id_map and b in id_map} if copy else set()
        def apply():
            for wall in result:
                self._walls[wall.wall_id] = wall
            for a, b in cloned_links:
                self.connections.add(tuple(sorted((a, b))))
            return tuple(result)
        return self._edit('scale_many', apply)

    def array_many(self, ids, transforms):
        """Create an array of independent axes in one atomic scene change.

        Each transform is (dx, dy, rotation_degrees, center_x, center_y).
        Rectangular cells use angle=0; polar cells use center/rotation or
        translation only when the native command says 'do not rotate'.
        """
        originals = tuple(self.get(key) for key in dict.fromkeys(ids))
        cells = tuple(tuple(map(float, t)) for t in transforms)
        if not originals or not cells or len(cells) > 9999:
            raise ValueError('ARRAY needs walls and 1..9999 new cells')
        if any(len(t) != 5 or not all(map(math.isfinite, t)) for t in cells):
            raise ValueError('ARRAY transformations must be finite')
        # Build and validate every wall before modifying the drawing.
        # A cell has its own wall IDs and its own tangent connection graph.
        # Never connect copies from different cells or to the originals.
        copies = []
        cloned_links = set()
        for dx, dy, degrees, cx, cy in cells:
            cell_ids = {}
            radians = math.radians(degrees)
            cosine, sine = math.cos(radians), math.sin(radians)
            def transform(p):
                x, y = p[0] - cx, p[1] - cy
                return (cx + x*cosine - y*sine + dx,
                        cy + x*sine + y*cosine + dy)
            for old in originals:
                key = self._new_id()
                cell_ids[old.wall_id] = key
                if isinstance(old, CurvedAxisWall):
                    wall = CurvedAxisWall(key, transform(old.center), old.radius,
                        (old.start_angle + degrees) % 360, old.sweep,
                        old.thickness, old.layer, old.color, old.linetype, old.lineweight, height_m=old.height_m, next_slab=old.next_slab)
                else:
                    wall = AxisWall(key, transform(old.start), transform(old.end),
                        old.thickness, old.layer, old.color, old.linetype, old.lineweight,
                        old.start_skew,old.end_skew, height_m=old.height_m, next_slab=old.next_slab)
                copies.append(wall)
            cloned_links.update(tuple(sorted((cell_ids[a], cell_ids[b])))
                                for a, b in self.connections
                                if a in cell_ids and b in cell_ids)
        def insert():
            for wall in copies:
                self._walls[wall.wall_id] = wall
            self.connections.update(cloned_links)
            return tuple(copies)
        return self._edit('array_many', insert)

    def mirror_many(self, ids, p1, p2, *, keep_source=True):
        """Mirror logical wall axes in one reversible transaction.

        The reflection reverses arc orientation. Keep a positive CCW sweep by
        reflecting the *old end* as the new start of a curved axis.
        """
        a, b = (tuple(map(float, p)) for p in (p1, p2))
        ux, uy = b[0] - a[0], b[1] - a[1]
        length2 = ux * ux + uy * uy
        if not all(map(math.isfinite, (*a, *b))) or length2 <= 1e-18:
            raise ValueError('Mirror line requires two different finite points')
        originals = tuple(self.get(key) for key in dict.fromkeys(ids))
        if not originals:
            raise ValueError('No walls to mirror')
        def reflect(point):
            x, y = point[0] - a[0], point[1] - a[1]
            dot = (x * ux + y * uy) / length2
            return (a[0] + 2 * dot * ux - x, a[1] + 2 * dot * uy - y)
        # Mirror angle phi: theta' = 2 phi - theta, reversed orientation.
        phi = math.degrees(math.atan2(uy, ux))
        transformed = []
        for old in originals:
            new_id = self._new_id() if keep_source else old.wall_id
            if isinstance(old, CurvedAxisWall):
                transformed.append(CurvedAxisWall(new_id, reflect(old.center), old.radius,
                    (2 * phi - old.start_angle - old.sweep) % 360,
                    old.sweep, old.thickness, old.layer, old.color, old.linetype, old.lineweight, height_m=old.height_m, next_slab=old.next_slab))
            else:
                transformed.append(AxisWall(new_id, reflect(old.start), reflect(old.end),
                                            old.thickness, old.layer, old.color, old.linetype, old.lineweight,
                                            -old.start_skew,-old.end_skew, height_m=old.height_m, next_slab=old.next_slab))
        # A copied tangent component must retain its own new connections.
        # When replacing the originals their IDs remain stable, therefore the
        # existing graph is preserved by the scene transaction.
        id_map = {old.wall_id: new.wall_id
                  for old, new in zip(originals, transformed)}
        cloned_links = {(id_map[a], id_map[b]) for a, b in self.connections
                        if a in id_map and b in id_map} if keep_source else set()
        # Straight axes preserve start/end order under reflection, so the
        # longitudinal station and hinge end stay unchanged. The local normal
        # changes sign: reflect the swing/frame side, including centred windows.
        used_ids = set(self.openings) | set(self.corner_openings)
        next_opening = self._next_opening_id()
        def fresh_id():
            nonlocal next_opening
            while f'o_{next_opening}' in used_ids:
                next_opening += 1
            key = f'o_{next_opening}'
            used_ids.add(key)
            next_opening += 1
            return key
        mirrored_openings = [replace(o,
            opening_id=fresh_id() if keep_source else o.opening_id,
            wall_id=id_map[o.wall_id], side=-o.side,
            centered_reflected=not o.centered_reflected if o.kind == "window" and o.side == 0 else o.centered_reflected)
            for o in self.openings.values() if o.wall_id in id_map]
        # Legacy corner frames use interior/exterior, invariant under reflection.
        mirrored_corners = [replace(c,
            opening_id=fresh_id() if keep_source else c.opening_id,
            wall_a=id_map[c.wall_a], wall_b=id_map[c.wall_b])
            for c in self.corner_openings.values()
            if c.wall_a in id_map and c.wall_b in id_map]
        def insert():
            for wall in transformed:
                self._walls[wall.wall_id] = wall
            for a, b in cloned_links:
                self.connections.add(tuple(sorted((a, b))))
            self.openings.update((o.opening_id, o) for o in mirrored_openings)
            self.corner_openings.update((c.opening_id, c) for c in mirrored_corners)
            return tuple(transformed)
        return self._edit('mirror_many', insert)

    def trim_wall(self, wall_id, pieces, *, cap_skews=None):
        """Trim the authoritative axis; protect tangential JOIN associations.

        When a trim produces two surviving spans, the span retaining the
        connected endpoint must retain the original wall ID.  Otherwise JOIN
        metadata could be silently detached even though the endpoint survives.
        """
        old=self.get(wall_id)
        if isinstance(old,CurvedAxisWall):
            if cap_skews is not None:
                raise ValueError('Oblique end caps are for straight walls only')
            parts=tuple((float(angle),float(sweep)) for angle,sweep in pieces)
            candidates=[CurvedAxisWall(wall_id,old.center,old.radius,angle,sweep,
                                       old.thickness,old.layer, old.color, old.linetype, old.lineweight, height_m=old.height_m, next_slab=old.next_slab)
                        for angle,sweep in parts]
        else:
            parts=tuple((tuple(a),tuple(b)) for a,b in pieces)
            if cap_skews is not None and len(cap_skews)!=len(parts):
                raise ValueError('Oblique trim cap count does not match segments')
            def old_skew(point):
                if math.dist(point,old.start)<=self.tolerance*10:
                    return old.start_skew
                if math.dist(point,old.end)<=self.tolerance*10:
                    return old.end_skew
                return 0.
            candidates=[AxisWall(wall_id,a,b,old.thickness,old.layer, old.color, old.linetype, old.lineweight,
                                 *(cap_skews[i] if cap_skews is not None else (old_skew(a),old_skew(b))), height_m=old.height_m, next_slab=old.next_slab)
                        for i,(a,b) in enumerate(parts)]

        attached=[self.get(other) for pair in self.connections if wall_id in pair
                  for other in pair if other!=wall_id]
        retained_index=0
        if attached:
            from .axis_join import connected_pair
            matching=[]
            for index,candidate in enumerate(candidates):
                try:
                    for neighbor in attached:
                        connected_pair((candidate,neighbor),tolerance=self.tolerance)
                except ValueError:
                    continue
                matching.append(index)
            if not matching:
                raise ValueError('TRIM romperia la conexion tangencial; recorte el extremo libre')
            retained_index=matching[0]

        new=[]
        for i,candidate in enumerate(candidates):
            ident=wall_id if i==retained_index else self._new_id()
            if isinstance(candidate,CurvedAxisWall):
                new.append(CurvedAxisWall(ident,candidate.center,candidate.radius,
                                          candidate.start_angle,candidate.sweep,
                                          candidate.thickness,candidate.layer,
                                          candidate.color,candidate.linetype,candidate.lineweight, height_m=candidate.height_m, next_slab=candidate.next_slab))
            else:
                new.append(AxisWall(ident,candidate.start,candidate.end,
                                    candidate.thickness,candidate.layer,
                                    candidate.color,candidate.linetype,candidate.lineweight,
                                    candidate.start_skew,candidate.end_skew, height_m=candidate.height_m, next_slab=candidate.next_slab))
        relocations = self._reanchor_openings({wall_id: tuple(new)})
        def commit():
            del self._walls[wall_id]
            for wall in new:
                self._walls[wall.wall_id]=wall
            self.openings.update(relocations)
            return tuple(new)
        return self._edit('trim_wall',commit)

    def fillet_pair(self, first_id, first_pick, second_id, second_pick, radius, *, trim=True):
        """Atomic sharp or rounded joint; project all three axes as one union."""
        from .axis_fillet import fillet_axes
        first=self.get(first_id)
        second=self.get(second_id)
        compatible_heights((first,second))
        a,b,arc=fillet_axes(first,first_pick,second,second_pick,radius,
                            trim=trim,tolerance=self.tolerance)
        if a is not None:
            a_skews=self._skews_after_edit(first,a.start,a.end,a.thickness)
            b_skews=self._skews_after_edit(second,b.start,b.end,b.thickness)
            a=replace(a,start_skew=a_skews[0],end_skew=a_skews[1])
            b=replace(b,start_skew=b_skews[0],end_skew=b_skews[1])
        arc_id=self._new_id() if arc is not None else None
        new_arc=CurvedAxisWall(arc_id,*arc,first.thickness,first.layer,
                                   first.color,first.linetype,first.lineweight, height_m=first.height_m, next_slab=first.next_slab) if arc else None
        from .axis_join import tangent_pair, connected_pair
        # Preflight every existing tangent connection before editing. The generic
        # _edit() helper prunes invalid links: FILLET must never do that silently.
        altered={}
        if a is not None:
            altered[first_id]=a
            altered[second_id]=b
        for pair in self.connections:
            candidate=[altered.get(key,self.get(key)) for key in pair]
            try:
                connected_pair(candidate,tolerance=self.tolerance)
            except ValueError as exc:
                raise ValueError('FILLET romperia una conexion tangencial existente') from exc
        new_links=()
        if new_arc is not None and trim:
            # Rounded two-line fillets become a real three-wall compound.
            # Validate exact endpoint tangency before creating any DXF entity.
            new_links=(tangent_pair((a,new_arc),tolerance=self.tolerance),
                       tangent_pair((b,new_arc),tolerance=self.tolerance))
        relocations = self._reanchor_openings({first_id: (a,), second_id: (b,)}) if a is not None else {}
        def commit():
            if a is not None:
                self._walls[first_id]=a
                self._walls[second_id]=b
            if new_arc is not None:
                self._walls[arc_id]=new_arc
            self.connections.update(new_links)
            self.openings.update(relocations)
            return a,b,new_arc
        return self._edit('fillet_pair',commit)

    def chamfer_pair(self,first_id,first_pick,second_id,second_pick,d1,d2,*,trim=True):
        """Atomic native-style chamfer; create a separate straight diagonal axis."""
        from .axis_chamfer import chamfer_axes
        first=self.get(first_id)
        second=self.get(second_id)
        compatible_heights((first,second))
        a,b,bevel=chamfer_axes(first,first_pick,second,second_pick,d1,d2,
                               trim=trim,tolerance=self.tolerance)
        if a is not None:
            a_skews=self._skews_after_edit(first,a.start,a.end,a.thickness)
            b_skews=self._skews_after_edit(second,b.start,b.end,b.thickness)
            a=replace(a,start_skew=a_skews[0],end_skew=a_skews[1])
            b=replace(b,start_skew=b_skews[0],end_skew=b_skews[1])
        bevel_id=self._new_id() if bevel is not None else None
        new_bevel=AxisWall(bevel_id,*bevel,first.thickness,first.layer,
                           first.color,first.linetype,first.lineweight, height_m=first.height_m, next_slab=first.next_slab) if bevel else None
        from .axis_join import connected_pair
        altered={first_id:a,second_id:b} if a is not None else {}
        # Existing connections are never silently pruned by CHAMFER.
        for pair in self.connections:
            candidate=tuple(altered.get(key,self.get(key)) for key in pair)
            try:
                connected_pair(candidate,tolerance=self.tolerance)
            except ValueError as exc:
                raise ValueError('CHAMFER romperia una conexion existente') from exc
        new_links=()
        if trim and new_bevel is not None:
            new_links=(connected_pair((a,new_bevel),tolerance=self.tolerance),
                       connected_pair((b,new_bevel),tolerance=self.tolerance))
        relocations = self._reanchor_openings({first_id: (a,), second_id: (b,)}) if a is not None else {}
        def commit():
            if a is not None:
                self._walls[first_id]=a
                self._walls[second_id]=b
            if new_bevel is not None:
                self._walls[bevel_id]=new_bevel
            self.connections.update(new_links)
            self.openings.update(relocations)
            return a,b,new_bevel
        return self._edit('chamfer_pair',commit)

    def join_many(self, ids):
        """Merge touching collinear axes as one atomic edit, preserving first ID."""
        from .axis_join import joined_axis
        keys=tuple(dict.fromkeys(ids))
        walls=[self.get(key) for key in keys]
        if len(keys)==2 and {type(w) for w in walls}=={AxisWall, CurvedAxisWall}:
            from .axis_join import tangent_pair
            pair=tangent_pair(walls,tolerance=self.tolerance)
            def commit():
                self.connections.add(pair)
                return pair
            return self._edit('join_tangent_pair',commit)
        joined=joined_axis(walls, tolerance=self.tolerance)
        if isinstance(joined,AxisWall):
            # Preserve an end cut only if the merged wall's *outer* endpoint
            # still coincides with the original cut. Internal caps disappear.
            def external_skew(point):
                matches=(value for wall in walls if isinstance(wall,AxisWall)
                         for end,value in ((wall.start,wall.start_skew),(wall.end,wall.end_skew))
                         if math.dist(point,end)<=self.tolerance)
                return next(matches,0.)
            joined=replace(joined,start_skew=external_skew(joined.start),
                           end_skew=external_skew(joined.end))
        relocations = self._reanchor_openings({key: (joined,) for key in keys})
        def commit():
            for key in keys:
                del self._walls[key]
            self._walls[joined.wall_id]=joined
            self.openings.update(relocations)
            return joined
        return self._edit('join_many',commit)

    def match_properties_many(self, source, ids):
        """Copy architectural thickness and layer, retaining destination axes and IDs.

        Curved walls are validated before *any* mutation, including inner radius.
        """
        keys = tuple(dict.fromkeys(str(k) for k in ids if str(k) != source.wall_id))
        replacements = {}
        for key in keys:
            old = self.get(key)
            if is_shunt(old)!=is_shunt(source):
                raise ValueError('El Shunt conserva su tipo y su capa ARQ-SHUNT.')
            if isinstance(old, CurvedAxisWall):
                replacements[key] = CurvedAxisWall(key, old.center, old.radius,
                    old.start_angle, old.sweep, source.thickness, source.layer,
                    source.color, source.linetype, source.lineweight, height_m=old.height_m, next_slab=old.next_slab)
            else:
                replacements[key] = AxisWall(key, old.start, old.end,
                    source.thickness, source.layer,
                    source.color, source.linetype, source.lineweight,
                    old.start_skew*source.thickness/old.thickness,
                    old.end_skew*source.thickness/old.thickness, height_m=old.height_m, next_slab=old.next_slab)
        def apply():
            self._walls.update(replacements)
            return tuple(replacements.values())
        return self._edit('match_properties_many', apply)

    def edit_murete_height(self, ids, height_m):
        height = validate_partition_height(float(height_m))
        keys = self.connected_component(ids, include_corners=False)
        if any(self.get(key).height_m is None for key in keys):
            raise ValueError('Selecciona un murete para editar su altura.')
        updated = {key: replace(self.get(key), height_m=height) for key in keys}
        return self._edit('edit_murete_height', lambda: self._walls.update(updated))

    def edit_wall_properties(self, ids, *, thickness, layer, color, linetype, lineweight, height_m=None, next_slab=None, layers=None, align='center'):
        """Edit logical properties in one atomic transaction, including JOIN members."""
        from dataclasses import replace
        keys = self.connected_component(tuple(dict.fromkeys(ids)))
        if not keys:
            raise ValueError('Selecciona al menos un muro inteligente')
        replacements = {}
        for key in keys:
            wall=self.get(key)
            if is_shunt(wall)!=(str(layer).upper()==SHUNT_LAYER):
                raise ValueError('El Shunt conserva su tipo y su capa ARQ-SHUNT.')
            properties=dict(thickness=float(thickness),layer=str(layer),color=int(color),
                            linetype=str(linetype),lineweight=int(lineweight))
            if wall.height_m is not None and height_m is not None:
                properties['height_m']=height_m
            if wall.height_m is None and next_slab is not None:
                properties['next_slab']=next_slab
            if layers is not None:
                # Explicit leaves from the properties dialog; the wall
                # constructor checks they add up to the total thickness.
                properties['layers']=layers
            elif wall.layers:
                # Thickness changed elsewhere (panel, batch): keep the
                # leaves in proportion instead of losing them.
                from .axis_walls import scaled_layers
                properties['layers']=scaled_layers(
                    wall.layers, float(thickness)/wall.thickness)
            if align not in ('left','center','right'):
                raise ValueError('Elige Izquierda, Centro o Derecha.')
            delta=float(thickness)-wall.thickness
            if isinstance(wall,AxisWall):
                factor=float(thickness)/wall.thickness
                properties.update(start_skew=wall.start_skew*factor,
                                  end_skew=wall.end_skew*factor)
                if align!='center' and delta:
                    # Left face is +left-normal from the axis (quad face 1);
                    # keeping it fixed moves the axis half the change to
                    # the right, and vice versa.
                    length=math.dist(wall.start,wall.end)
                    ux=(wall.end[0]-wall.start[0])/length
                    uy=(wall.end[1]-wall.start[1])/length
                    shift=-delta/2 if align=='left' else delta/2
                    dx,dy=-uy*shift,ux*shift
                    properties.update(
                        start=(wall.start[0]+dx,wall.start[1]+dy),
                        end=(wall.end[0]+dx,wall.end[1]+dy))
            elif align!='center' and delta:
                # Curved wall travels CCW: left is the inner face, right
                # the outer.  Fixing the inner face grows the radius by
                # half the change; fixing the outer shrinks it.
                properties['radius']=wall.radius+(
                    delta/2 if align=='left' else -delta/2)
            replacements[key]=replace(wall,**properties)
        # Reject changes that would break an existing compound connection.
        from .axis_join import connected_pair
        for pair in self.connections:
            if any(key in replacements for key in pair):
                walls = [replacements.get(key, self.get(key)) for key in pair]
                connected_pair(walls, tolerance=self.tolerance)
        return self._edit('edit_wall_properties',
            lambda: self._walls.update(replacements) or tuple(replacements.values()))

    def delete(self, wall_id):
        self.get(wall_id)
        return self._edit('delete', lambda: self._walls.pop(wall_id))

    def delete_many(self, ids):
        keys = tuple(dict.fromkeys(ids))
        for key in keys:
            self.get(key)
        def apply():
            return tuple(self._walls.pop(key) for key in keys)
        return self._edit('delete_many', apply)

    def split(self, wall_id, point):
        """Split one axis at a point on its interior; keep old ID on first half."""
        if (any(o.wall_id == wall_id for o in self.openings.values()) or
            any(wall_id in (o.wall_a,o.wall_b) for o in self.corner_openings.values())):
            raise ValueError('Partir un muro con huecos aun no esta disponible')
        old = self.get(wall_id)
        if isinstance(old, CurvedAxisWall):
            raise ValueError('Arc splitting is not yet supported')
        p = (float(point[0]), float(point[1]))
        dx = old.end[0]-old.start[0]
        dy = old.end[1]-old.start[1]
        length2 = dx*dx+dy*dy
        t = ((p[0]-old.start[0])*dx+(p[1]-old.start[1])*dy)/length2
        projected = (old.start[0]+t*dx, old.start[1]+t*dy)
        if math.dist(p,projected) > self.tolerance or not (self.tolerance < t < 1-self.tolerance):
            raise ValueError('Split point must lie inside wall axis')
        new_id = self._new_id()
        a = AxisWall(wall_id,old.start,projected,old.thickness,old.layer, old.color, old.linetype, old.lineweight,
                     old.start_skew,0., height_m=old.height_m, next_slab=old.next_slab)
        b = AxisWall(new_id,projected,old.end,old.thickness,old.layer, old.color, old.linetype, old.lineweight,
                     0.,old.end_skew, height_m=old.height_m, next_slab=old.next_slab)
        def apply():
            self._walls[wall_id] = a
            self._walls[new_id] = b
            return a,b
        return self._edit('split', apply)

    def add_opening(self, wall_id, station, width, kind='door', *, opening_id=None, handing='left', side=1, catalog_command='',
                    frame_width=None, frame_depth=None, leaf_thickness=None, sill_m=None, height_m=None,
                    custom_model="", shutter=False, type_name=""):
        """Create a void in a straight wall, reject overlap/end/crossing cases.

        This is deliberately restricted to clean straight spans; curved walls,
        openings at junctions and imported legacy face-cut symbols still need
        their own future integration.
        """
        item = self._opening_candidate(wall_id, station, width, kind,
                                       opening_id=opening_id, handing=handing, side=side,
                                       catalog_command=catalog_command, frame_width=frame_width,
                                       frame_depth=frame_depth, leaf_thickness=leaf_thickness,
                                       sill_m=sill_m, height_m=height_m, custom_model=custom_model, shutter=shutter,
                                       type_name=type_name)
        return self._edit('add_opening', lambda: self.openings.__setitem__(item.opening_id, item) or item)

    def _opening_candidate(self, wall_id, station, width, kind='door', *, opening_id=None,
                           handing='left', side=1, catalog_command='', frame_width=None,
                           frame_depth=None, leaf_thickness=None, sill_m=None, height_m=None,
                           custom_model="", shutter=False, type_name="", _preview_data=None):
        """Validate a candidate without changing the scene or history.

        Only the exact-content, read-only preview snapshot may supply prepared
        data. All ordinary edits keep the original live-scene path.
        """
        wall = self.get(wall_id)
        if isinstance(wall, CurvedAxisWall):
            raise ValueError('Los huecos inteligentes curvos aun no estan disponibles')
        station, width = float(station), float(width)
        length = math.dist(wall.start, wall.end)
        next_id = _preview_data.next_id if _preview_data is not None else None
        item = AxisOpening(opening_id or f'o_{next_id if next_id is not None else self._next_opening_id()}',
                           wall_id, station, width, kind, handing, side, catalog_command,
                           frame_width, frame_depth, leaf_thickness,
                           sill_m=sill_m, height_m=height_m, custom_model=custom_model, shutter=shutter,
                           type_name=type_name)
        if item.custom_model:
            from .custom_carpentry import check_dimensions
            check_dimensions(item,wall.thickness,self.metres_per_unit)
        start_margin, end_margin = _opening_end_limits(wall, self.tolerance)
        low, high = item.station * length - width / 2, item.station * length + width / 2
        if low <= start_margin or high >= length - end_margin:
            raise ValueError('El hueco debe quedar separado de los extremos del muro')
        others = (self.openings.values() if _preview_data is None else
                  _preview_data.by_wall.get(wall_id, ()))
        for other in others:
            if other.wall_id == wall_id and abs(other.station * length - station * length) < (other.width + width)/2 + self.tolerance:
                raise ValueError('Los huecos de un mismo muro no pueden solaparse')
        if item.opening_id in self.openings:
            raise ValueError('Identificador de hueco duplicado')
        # Use the same physical mitred footprints as the contour engine.
        # Do not reserve a full neighbour thickness along the host axis.
        if _preview_data is None:
            self._check_opening_footprint(wall, low, high, self.walls)
        else:
            self._check_opening_footprint(wall, low, high, _preview_data.walls,
                                          geometry=_preview_data.footprints(self.tolerance))
        for corner in self.corner_openings.values():
            if wall_id not in (corner.wall_a, corner.wall_b):
                continue
            first = wall_id == corner.wall_a
            at_start = corner.a_start if first else corner.b_start
            arm = corner.width_a if first else corner.width_b
            if (at_start and low <= arm+self.tolerance) or (not at_start and high >= length-arm-self.tolerance):
                raise ValueError('Carpinteria solapada con un hueco de esquina')
        return item

    def _check_opening_footprint(self, wall, low, high, walls, *, geometry=None):
        length = math.dist(wall.start, wall.end)
        wall_id = wall.wall_id
        polygons, index, owners, errors = (_opening_wall_geometry(walls, self.tolerance)
                                           if geometry is None else geometry)
        ux = (wall.end[0]-wall.start[0])/length
        uy = (wall.end[1]-wall.start[1])/length
        def local(p):
            x,y = p[0]-wall.start[0], p[1]-wall.start[1]
            return x*ux+y*uy, -x*uy+y*ux
        host = owners[wall_id]
        cap = [local(p)[0] for p in polygons[host]]
        tol = self.tolerance*10
        if low <= max(cap[0],cap[3])+tol or high >= min(cap[1],cap[2])-tol:
            raise ValueError('El hueco debe quedar separado del remate del muro')
        half = wall.thickness/2
        corners = [(wall.start[0]+u*ux-v*uy, wall.start[1]+u*uy+v*ux)
                   for u in (low,high) for v in (-half,half)]
        box = (min(x for x,y in corners), min(y for x,y in corners),
               max(x for x,y in corners), max(y for x,y in corners))
        for i in index.query(box, tol*2):
            if i != host and _clip_to_opening([local(p) for p in polygons[i]],
                                               low, high, half, tol + errors[i]):
                raise ValueError('No se puede abrir un hueco sobre un encuentro')

    def edit_opening(self, opening_id, *, station=None, width=None, handing=None, side=None,
                     catalog_command=None, frame_width=None, frame_depth=None, leaf_thickness=None,
                     sill_m=None, height_m=None, shutter=None, type_name=None):
        """Atomically edit a hosted opening using the same collision checks as insertion."""
        old = self.openings[opening_id]
        candidate = replace(old,
                            station=old.station if station is None else float(station),
                            width=old.width if width is None else float(width),
                            handing=old.handing if handing is None else handing,
                            side=old.side if side is None else int(side),
                            catalog_command=old.catalog_command if catalog_command is None else catalog_command,
                            frame_width=old.frame_width if frame_width is None else (float(frame_width) or None),
                            frame_depth=old.frame_depth if frame_depth is None else (float(frame_depth) or None),
                            leaf_thickness=old.leaf_thickness if leaf_thickness is None else (float(leaf_thickness) or None),
                            sill_m=old.sill_m if sill_m is None else float(sill_m),
                            height_m=old.height_m if height_m is None else float(height_m),
                            shutter=old.shutter if shutter is None else shutter,
                            type_name=old.type_name if type_name is None else type_name)
        if old.custom_model and candidate.catalog_command != old.catalog_command:
            raise ValueError("No se puede sustituir la familia de un modelo personalizado.")
        # Reuse *all* add_opening clearance and intersection rules, without
        # adding an extra scene undo step or modifying the live scene.
        probe = WallScene(self.walls, tolerance=self.tolerance)
        probe.metres_per_unit = self.metres_per_unit
        probe.openings = {key: opening for key, opening in self.openings.items()
                          if key != opening_id}
        probe.corner_openings = dict(self.corner_openings)
        probe.add_opening(candidate.wall_id, candidate.station, candidate.width,
                          candidate.kind, opening_id=opening_id,
                          handing=candidate.handing, side=candidate.side, catalog_command=candidate.catalog_command,
                          frame_width=candidate.frame_width, frame_depth=candidate.frame_depth,
                          leaf_thickness=candidate.leaf_thickness,
                          sill_m=candidate.sill_m, height_m=candidate.height_m, custom_model=candidate.custom_model,
                          shutter=candidate.shutter, type_name=candidate.type_name)
        return self._edit('edit_opening',
                          lambda: self.openings.__setitem__(opening_id, candidate) or candidate)


    def slide_openings(self, opening_ids, dx, dy):
        """Slide selected carpentries along their own wall axes, atomically.

        STRETCH supplies a CAD displacement from any base point chosen by the
        operator. Only the component parallel to each hosting axis is applied:
        the jamb, frame, swing direction and wall centerline cannot drift.
        Evaluate *all* selected openings on a temporary scene first so moving
        several together cannot fail on an intermediate overlap.
        """
        keys = tuple(dict.fromkeys(str(key) for key in opening_ids))
        dx, dy = float(dx), float(dy)
        if not keys or not all(map(math.isfinite, (dx, dy))):
            raise ValueError('ESTIRA requiere carpinterias y desplazamiento validos')
        updates = {}
        for key in keys:
            if key not in self.openings:
                raise ValueError(_t('Carpinteria inteligente no disponible: ') + key)
            opening = self.openings[key]
            wall = self.get(opening.wall_id)
            if isinstance(wall, CurvedAxisWall):
                raise ValueError('No se puede deslizar una carpinteria en un muro curvo')
            vx, vy = wall.end[0] - wall.start[0], wall.end[1] - wall.start[1]
            length2 = vx*vx + vy*vy
            # The normalized station is recomputed, not the wall geometry.
            station = opening.station + (dx*vx + dy*vy) / length2
            if not math.isfinite(station) or not 0 < station < 1:
                raise ValueError('ESTIRA: el hueco debe quedar separado de los extremos del muro')
            updates[key] = replace(opening, station=station)

        preview = WallScene(self.walls, tolerance=self.tolerance)
        preview.metres_per_unit = self.metres_per_unit
        preview.openings = {key: op for key, op in self.openings.items()
                            if key not in updates}
        preview.corner_openings = dict(self.corner_openings)
        for key in keys:
            opening = updates[key]
            # Reuse insertion's margin, collision and crossing-wall checks.
            validate = preview.add_opening if preview.corner_openings else preview._opening_candidate
            candidate = validate(opening.wall_id, opening.station, opening.width,
                                opening.kind, opening_id=key,
                                handing=opening.handing, side=opening.side,
                                catalog_command=opening.catalog_command,
                                frame_width=opening.frame_width,
                                frame_depth=opening.frame_depth,
                                leaf_thickness=opening.leaf_thickness,
                                sill_m=opening.sill_m, height_m=opening.height_m, custom_model=opening.custom_model,
                                shutter=opening.shutter, type_name=opening.type_name)
            if not preview.corner_openings:
                preview.openings[key] = candidate
            # Old corner carpentries remain readable; don't slide a straight
            # opening through an existing corner void on the same host wall.
            for corner in self.corner_openings.values():
                if opening.wall_id not in (corner.wall_a, corner.wall_b):
                    continue
                first = opening.wall_id == corner.wall_a
                at_start = corner.a_start if first else corner.b_start
                width = corner.width_a if first else corner.width_b
                length = math.dist(self.get(opening.wall_id).start,
                                   self.get(opening.wall_id).end)
                from_corner = (opening.station if at_start else 1-opening.station) * length
                if from_corner - opening.width/2 < width + self.tolerance:
                    raise ValueError('ESTIRA solaparia una carpinteria antigua de esquina')
        return self._edit('slide_openings',
                          lambda: self.openings.update(updates) or tuple(updates.values()))

    def add_corner_opening(self, wall_a, wall_b, width_a, width_b, catalog_command,
                           *, a_start=True, b_start=True, opening_id=None, frame_side=1):
        from .axis_corner_openings import CornerOpening,geometry
        key=opening_id or f'o_{self._next_opening_id()}'
        if key in self.openings or key in self.corner_openings:
            raise ValueError('Identificador de carpinteria duplicado')
        item=CornerOpening(key,wall_a,wall_b,float(width_a),float(width_b),
                           catalog_command,bool(a_start),bool(b_start),frame_side)
        vertex,va,vb,wa,wb=geometry(self,item)
        # A two-axis opening cannot overlap a normal opening on either arm.
        for op in self.openings.values():
            if op.wall_id in (wall_a,wall_b):
                host=self.get(op.wall_id)
                dist=math.dist(host.start,host.end)
                from_corner=(op.station*dist if
                             (item.a_start if op.wall_id==wall_a else item.b_start)
                             else (1-op.station)*dist)
                arm=item.width_a if op.wall_id==wall_a else item.width_b
                if from_corner-op.width/2 < arm+self.tolerance:
                    raise ValueError('Carpinteria de esquina solapada con otro hueco')
        for other in self.corner_openings.values():
            common={wall_a,wall_b} & {other.wall_a,other.wall_b}
            for shared in common:
                new_start=item.a_start if shared==wall_a else item.b_start
                old_start=other.a_start if shared==other.wall_a else other.b_start
                if new_start==old_start:
                    raise ValueError('Dos carpinterias de esquina comparten el mismo extremo de eje')
                length=math.dist(self.get(shared).start,self.get(shared).end)
                new_width=item.width_a if shared==wall_a else item.width_b
                old_width=other.width_a if shared==other.wall_a else other.width_b
                clearance=max(self.get(shared).thickness,self.tolerance*10)
                if new_width+old_width+clearance>=length:
                    raise ValueError('Las dos carpinterias de esquina se solapan en el eje compartido')
        for wall in self.walls:
            if wall.wall_id in (wall_a,wall_b):continue
            if any(math.dist(vertex,p)<=max(wa.thickness,wb.thickness)
                   for p in (getattr(wall,'start', (1e99,1e99)),getattr(wall,'end',(1e99,1e99)))):
                raise ValueError('Esquina con mas de dos muros no admitida')
        return self._edit('add_corner_opening',
                          lambda: self.corner_openings.__setitem__(key,item) or item)

    def edit_corner_opening(self, opening_id, *, width_a=None, width_b=None, catalog_command=None,
                            frame_side=None):
        from dataclasses import replace
        from .axis_corner_openings import geometry
        old=self.corner_openings[opening_id]
        edited=replace(old,
            width_a=old.width_a if width_a is None else float(width_a),
            width_b=old.width_b if width_b is None else float(width_b),
            catalog_command=old.catalog_command if catalog_command is None else catalog_command,
            frame_side=old.frame_side if frame_side is None else frame_side)
        geometry(self,edited)
        for other in self.corner_openings.values():
            if other.opening_id==opening_id:continue
            for shared in {edited.wall_a,edited.wall_b} & {other.wall_a,other.wall_b}:
                e_start=edited.a_start if shared==edited.wall_a else edited.b_start
                o_start=other.a_start if shared==other.wall_a else other.b_start
                e_width=edited.width_a if shared==edited.wall_a else edited.width_b
                o_width=other.width_a if shared==other.wall_a else other.width_b
                wall=self.get(shared)
                if (e_start==o_start or
                        e_width+o_width+max(wall.thickness,self.tolerance*10)>=math.dist(wall.start,wall.end)):
                    raise ValueError('Las carpinterias de esquina se solapan en un eje compartido')
        for opening in self.openings.values():
            if opening.wall_id not in (old.wall_a,old.wall_b):continue
            wall=self.get(opening.wall_id)
            length=math.dist(wall.start,wall.end)
            dist=opening.station*length if (old.a_start if opening.wall_id==old.wall_a else old.b_start) else (1-opening.station)*length
            extent=edited.width_a if opening.wall_id==old.wall_a else edited.width_b
            if dist-opening.width/2 < extent+self.tolerance:
                raise ValueError('Carpinteria de esquina solapada con otro hueco')
        return self._edit('edit_corner_opening',
                          lambda: self.corner_openings.__setitem__(opening_id,edited) or edited)

    def delete_corner_opening(self, opening_id):
        if opening_id not in self.corner_openings:raise KeyError(opening_id)
        return self._edit('delete_corner_opening',lambda:self.corner_openings.pop(opening_id))

    def opening_symbols(self, *, with_owner=False, with_style=False, candidate=None, _reuse=False):
        """Disposable architectural glyphs; never authoritative wall geometry.

        Door: leaf and quarter-circle swing. Window: frame and two panes.
        Symbols remain attached to normalized wall stations under wall edits.
        """
        generated = []
        # Full DXF writes benefit from reusing unchanged opening glyphs.
        # Bypass the cache for large batches that would cycle the entire LRU,
        # and for candidate previews which contain transient cursor positions.
        reuse = _reuse and candidate is None and len(self.openings) <= 3500
        for opening in (self.openings.values() if candidate is None else (candidate,)):
            wall = self.get(opening.wall_id)
            if reuse:
                for a,b,owner,oid,style in _cached_straight_opening_symbols(
                        wall, opening, self.tolerance, self.metres_per_unit):
                    item = (a,b,owner,oid)
                    generated.append((*item, None if style is None else dict(style))
                                     if with_style else item)
            else:
                for part in _straight_opening_symbols(wall, opening, self.tolerance, self.metres_per_unit):
                    generated.append(part if with_style else part[:4])
        from .axis_corner_openings import symbol_strokes
        for co in (self.corner_openings.values() if candidate is None else ()):
            for part in symbol_strokes(self,co):
                generated.append(part if with_style else part[:4])
        return generated if with_owner else [(part[0],part[1]) for part in generated]

    def _next_opening_id(self):
        i = 1
        while f'o_{i}' in self.openings or f'o_{i}' in self.corner_openings:
            i += 1
        return i

    def delete_opening(self, opening_id):
        if opening_id not in self.openings:
            raise KeyError(opening_id)
        return self._edit('delete_opening', lambda: self.openings.pop(opening_id))

    def projection(self, *, with_owner=False, _reuse=False):
        """Union outline with gaps in straight wall faces plus jambs."""
        walls = self.walls
        segments = (_cached_projection_boundary(walls, self.tolerance)
                    if _reuse and len(walls) <= 5000 else
                    exposed_boundary(list(walls), self.tolerance, with_owner=True))
        # Each straight opening only clips segments of its own wall. Preserve
        # the exact global order: split pieces inherit their original slot,
        # and jambs are appended in opening order, just as in the full scan.
        by_owner = {}
        slots = len(segments)
        for index, (a, b, owner) in enumerate(segments):
            by_owner.setdefault(owner, []).append((index, a, b, owner))
        cuts = {}
        for opening in self.openings.values():
            wall = self.get(opening.wall_id)
            if isinstance(wall, CurvedAxisWall):
                raise ValueError('Unsupported curved-wall opening')
            length = math.dist(wall.start, wall.end)
            center = opening.station*length
            lo, hi = center-opening.width/2, center+opening.width/2
            numerical = self.tolerance*10
            if lo <= numerical or hi >= length-numerical:
                raise ValueError('Hueco fuera del tramo util del muro')
            old_margin = max(wall.thickness/2, numerical)
            if lo <= old_margin or hi >= length-old_margin:
                # Always check the current complete footprint, even on a
                # cache hit. A neighbouring wall can invalidate this cut.
                self._check_opening_footprint(wall, lo, hi, walls)
            cuts.setdefault(wall.wall_id, []).append((lo,hi,slots))
            slots += 2
        reuse_cuts = _reuse and len(cuts) <= 3500
        for owner, group in cuts.items():
            wall = self.get(owner)
            faces = by_owner.get(owner, ())
            # Bound memory and avoid retaining large, unusual clipped groups.
            clip = (_cached_wall_opening_cuts if reuse_cuts and len(faces) <= 64
                    and len(group) <= 16 else _clip_wall_openings)
            by_owner[owner] = clip(wall, tuple(faces), tuple(group), self.tolerance)
        ordered = [[] for _ in range(slots)]
        for group in by_owner.values():
            for index, a, b, owner in group:
                ordered[index].append((a,b,owner))
        segments = [segment for group in ordered for segment in group]
        from .axis_corner_openings import cut_projection
        for co in self.corner_openings.values():
            segments=cut_projection(segments,self,co)
        return segments if with_owner else [(a,b) for a,b,_ in segments]

    def boundary(self):
        """Regenerate full union, including changed L/T/X intersections."""
        return exposed_boundary(list(self._walls.values()), self.tolerance)

    def preview(self, replacements=None, additions=(), removals=()):
        """Non-mutating live-preview outline for drag operations."""
        view = dict(self._walls)
        for key in removals:
            view.pop(key)
        for wall in additions:
            if wall.wall_id in view:
                raise ValueError(_t('Duplicate wall ID: {a0}', a0=wall.wall_id))
            view[wall.wall_id] = wall
        for wall in (replacements or {}).values():
            if wall.wall_id not in view:
                raise KeyError(wall.wall_id)
            view[wall.wall_id] = wall
        return exposed_boundary(list(view.values()), self.tolerance)

    def undo(self):
        if not self._undo:
            return False
        description, snapshot, links, openings, corners = self._undo.pop()
        self._redo.append((description, dict(self._walls), set(self.connections), dict(self.openings),dict(self.corner_openings)))
        self._walls = snapshot
        self.connections = links
        self.openings = openings
        self.corner_openings = corners
        return True

    def redo(self):
        if not self._redo:
            return False
        description, snapshot, links, openings, corners = self._redo.pop()
        self._undo.append((description, dict(self._walls), set(self.connections), dict(self.openings),dict(self.corner_openings)))
        self._walls = snapshot
        self.connections = links
        self.openings = openings
        self.corner_openings = corners
        return True

    def to_dict(self):
        return {'schema': self.SCHEMA_VERSION, 'tolerance': self.tolerance,
                'connections': [list(pair) for pair in sorted(self.connections)],
                'corner_openings': [dict(id=c.opening_id,wall_a=c.wall_a,wall_b=c.wall_b,
                    width_a=c.width_a,width_b=c.width_b,catalog_command=c.catalog_command,
                    a_start=c.a_start,b_start=c.b_start,frame_side=c.frame_side)
                    for c in self.corner_openings.values()],
                'openings': [dict(id=o.opening_id, wall_id=o.wall_id, station=o.station,
                                  width=o.width, kind=o.kind, handing=o.handing, side=o.side,
                                  catalog_command=o.catalog_command, frame_width=o.frame_width,
                                  frame_depth=o.frame_depth, leaf_thickness=o.leaf_thickness,
                                  **({"centered_reflected": True} if o.centered_reflected else {}),
                                  **({"custom_model": o.custom_model} if o.custom_model else {}),
                                  **({"shutter": True} if o.shutter else {}),
                                  **({"type_name": o.type_name} if o.type_name else {}),
                                  **({"sill_m": o.sill_m, "height_m": o.height_m} if o.sill_m is not None else {})) for o in self.openings.values()],
                'walls': [({'id': w.wall_id, 'kind': 'arc', 'center': list(w.center),
                            'radius': w.radius, 'start_angle': w.start_angle,
                            'sweep': w.sweep, 'thickness': w.thickness, 'layer': w.layer,
                            'color': w.color, 'linetype': w.linetype, 'lineweight': w.lineweight, **({'height_m': w.height_m} if w.height_m is not None else {}), **({'next_slab': True} if w.next_slab else {}),
                            **({'layers': [layer.to_dict() for layer in w.layers]} if w.layers else {})}
                           if isinstance(w, CurvedAxisWall) else
                           {'id': w.wall_id, 'start': list(w.start), 'end': list(w.end),
                            'thickness': w.thickness, 'layer': w.layer,
                            'color': w.color, 'linetype': w.linetype, 'lineweight': w.lineweight,
                            **({'height_m': w.height_m} if w.height_m is not None else {}),
                            **({'next_slab': True} if w.next_slab else {}),
                            **({'start_skew': w.start_skew} if w.start_skew else {}),
                            **({'end_skew': w.end_skew} if w.end_skew else {}),
                            **({'layers': [layer.to_dict() for layer in w.layers]} if w.layers else {})}) for w in self.walls]}

    def to_json(self):
        # ASCII only: DWG r2000 stores the record's strings in the drawing's
        # code page, and a name outside it (Ω, ≥, π, 中) came back with its
        # chunks shuffled, so the walls no longer opened.
        return json.dumps(self.to_dict(), ensure_ascii=True, sort_keys=True)

    @classmethod
    def from_dict(cls, data):
        if data.get('schema') != cls.SCHEMA_VERSION:
            raise ValueError('Unsupported wall scene schema')
        walls = [(CurvedAxisWall(w['id'],w['center'],w['radius'],w['start_angle'],
                                w['sweep'],w['thickness'],w.get('layer','ARQ-MUROS'),
                                w.get('color',256),w.get('linetype','BYLAYER'),w.get('lineweight',-1),height_m=w.get('height_m'),next_slab=w.get('next_slab',False),layers=w.get('layers',()))
                  if w.get('kind') == 'arc' else
                  AxisWall(w['id'],w['start'],w['end'],w['thickness'],w.get('layer','ARQ-MUROS'),
                           w.get('color',256),w.get('linetype','BYLAYER'),w.get('lineweight',-1),
                           float(w.get('start_skew',0.)),float(w.get('end_skew',0.)),height_m=w.get('height_m'),next_slab=w.get('next_slab',False),layers=w.get('layers',())))
                 for w in data['walls']]
        scene=cls(walls,tolerance=float(data['tolerance']))
        from .axis_join import connected_pair
        for raw in data.get('connections',[]):
            pair=tuple(raw)
            if len(pair)!=2 or len(set(pair))!=2 or any(k not in scene._walls for k in pair):
                raise ValueError('Invalid JOIN connection in DXF')
            if connected_pair([scene.get(k) for k in pair],tolerance=scene.tolerance)!=tuple(sorted(pair)):
                raise ValueError('Invalid JOIN connection order in DXF')
            scene.connections.add(tuple(sorted(pair)))
        for raw in data.get('openings', []):
            op = AxisOpening(raw['id'], raw['wall_id'], float(raw['station']), float(raw['width']), raw['kind'],
                             raw.get('handing', 'left'), int(raw.get('side', 1)),
                             raw.get('catalog_command', ''), raw.get('frame_width'),
                             raw.get('frame_depth'), raw.get('leaf_thickness'),
                             bool(raw.get('centered_reflected', False)),
                             raw.get('sill_m'), raw.get('height_m'), raw.get('custom_model',''),
                             shutter=raw.get('shutter',False), type_name=raw.get('type_name',''))
            if op.wall_id not in scene._walls or isinstance(scene.get(op.wall_id), CurvedAxisWall):
                raise ValueError('Invalid opening wall reference in DXF')
            if op.opening_id in scene.openings:
                raise ValueError('Duplicated opening ID in DXF')
            scene.openings[op.opening_id] = op
        from .axis_corner_openings import CornerOpening,geometry
        for raw in data.get('corner_openings',[]):
            co=CornerOpening(raw['id'],raw['wall_a'],raw['wall_b'],float(raw['width_a']),
                float(raw['width_b']),raw['catalog_command'],bool(raw['a_start']),bool(raw['b_start']),
                int(raw.get('frame_side',1)))
            if co.opening_id in scene.openings or co.opening_id in scene.corner_openings:
                raise ValueError('Identificador de carpinteria duplicado en DXF')
            geometry(scene,co)
            scene.corner_openings[co.opening_id]=co
        return scene

    @classmethod
    def from_json(cls, source):
        return cls.from_dict(json.loads(source))
