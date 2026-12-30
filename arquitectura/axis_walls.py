# SPDX-License-Identifier: GPL-3.0-or-later
"""Geometry foundation for axis-driven architectural walls (v0.39.35).

A wall is represented once by a centre axis, thickness and persistent ID.
Faces are generated, never used as the source of truth. This module deliberately
has no Qt / host / DXF dependencies, so geometry can be tested in isolation.

This is an experimental geometry foundation; it is NOT yet wired into the
legacy commands or converted DXF persistence. That requires migrating opening
association, grips, undo, and curved walls atomically before switching the UI.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
from collections import OrderedDict
from threading import RLock

Point = tuple[float, float]


def _xy(p) -> Point:
    x, y = float(p[0]), float(p[1])
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError('Coordinates must be finite')
    return x, y


def _validate_graphics(color, linetype, lineweight):
    if not isinstance(color, int) or isinstance(color, bool) or color not in (0, 256) and not 1 <= color <= 255:
        raise ValueError('Color DXF debe ser ByLayer (256), ByBlock (0) o ACI 1..255')
    if not isinstance(linetype, str) or not linetype.strip() or len(linetype) > 255:
        raise ValueError('Tipo de linea DXF invalido')
    if not isinstance(lineweight, int) or isinstance(lineweight, bool) or lineweight not in (-1, -2, -3, 0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211):
        raise ValueError('Grosor de linea DXF invalido')


def validate_partition_height(value):
    if value is not None and (isinstance(value,bool) or not math.isfinite(value) or not .10<=value<=50.):
        raise ValueError('La altura del tabique debe estar entre 0,10 y 50 m.')
    return value


def compatible_heights(walls):
    from .special_walls import is_shunt

    if len({is_shunt(wall) for wall in walls})>1:
        raise ValueError('Los muros especiales se unen solo con muros del mismo tipo.')
    if len({wall.height_m for wall in walls})>1:
        raise ValueError('No se pueden unir muros con tabiques ni tabiques de distinta altura.')
    if len({wall.next_slab for wall in walls})>1:
        raise ValueError('Los muros que se unen deben llegar al mismo forjado.')


@dataclass(frozen=True)
class WallLayer:
    """One leaf (hoja) of a smart wall, for later construction details.

    ``thickness`` is in drawing units, like the wall thickness, and the
    layers of a wall must add up to that thickness.  Layers are listed from
    one face to the other: for a straight wall from the right-hand face
    looking along start -> end, for a curved wall from the outer face.
    ``color`` is an ACI colour (256 = ByLayer) used for the inner line
    drawn between leaves in plan.
    """
    name: str
    thickness: float
    material: str = ''
    color: int = 256

    def __post_init__(self):
        name = str(self.name).strip()
        material = str(self.material).strip()
        if not name or len(name) > 80 or len(material) > 80:
            raise ValueError('Cada capa del muro necesita un nombre corto.')
        thickness = float(self.thickness)
        if not math.isfinite(thickness) or thickness <= 0:
            raise ValueError('El espesor de cada capa del muro debe ser positivo.')
        _validate_graphics(self.color, 'BYLAYER', -1)
        object.__setattr__(self, 'name', name)
        object.__setattr__(self, 'material', material)
        object.__setattr__(self, 'thickness', thickness)

    def to_dict(self):
        return {'name': self.name, 'thickness': self.thickness,
                'material': self.material, 'color': self.color}


def _validate_layers(layers, thickness):
    """Normalise layers to a tuple of WallLayer summing to ``thickness``."""
    if not layers:
        return ()
    normalised = []
    for item in layers:
        if isinstance(item, WallLayer):
            normalised.append(item)
        elif isinstance(item, dict):
            normalised.append(WallLayer(item.get('name', ''), item.get('thickness', 0),
                                        item.get('material', ''), int(item.get('color', 256))))
        else:
            raise ValueError('Capas del muro no válidas.')
    total = sum(layer.thickness for layer in normalised)
    if abs(total - thickness) > max(1e-9, abs(thickness) * 1e-6):
        raise ValueError(
            f'Las capas suman {total:g} y el ancho total del muro es '
            f'{thickness:g}: no cuadran, no se aplica el cambio.')
    return tuple(normalised)


def scaled_layers(layers, factor):
    return tuple(WallLayer(layer.name, layer.thickness * factor,
                           layer.material, layer.color) for layer in layers)


@dataclass(frozen=True)
class AxisWall:
    wall_id: str
    start: Point
    end: Point
    thickness: float
    layer: str = 'ARQ-MUROS'
    color: int = 256  # DXF BYLAYER
    linetype: str = 'BYLAYER'
    lineweight: int = -1  # DXF BYLAYER
    # Signed offset along the axis at the right-hand (+normal in quad) face.
    # The opposite face uses the negative offset.  This preserves the exact
    # oblique end plane generated by TRIM against a crossing CAD LINE while
    # keeping the original centreline authoritative.
    start_skew: float = 0.0
    end_skew: float = 0.0
    height_m: float | None = None
    next_slab: bool = False
    layers: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, 'start', _xy(self.start))
        object.__setattr__(self, 'end', _xy(self.end))
        _validate_graphics(self.color, self.linetype, self.lineweight)
        validate_partition_height(self.height_m)
        object.__setattr__(self, 'layers', _validate_layers(self.layers, self.thickness))
        if type(self.next_slab) is not bool:
            raise ValueError('Destino de forjado no válido.')
        if not self.wall_id:
            raise ValueError('Wall needs an identifier')
        if not math.isfinite(self.thickness) or self.thickness <= 0:
            raise ValueError('Wall thickness must be positive')
        if math.dist(self.start, self.end) <= 1e-9:
            raise ValueError('Wall axis length must be nonzero')
        length = math.dist(self.start, self.end)
        if not all(math.isfinite(value) for value in (self.start_skew, self.end_skew)):
            raise ValueError('Wall oblique end must be finite')
        if (max(abs(self.start_skew),abs(self.end_skew)) >= length * .45
                or abs(self.end_skew-self.start_skew) >= length-1e-9):
            raise ValueError('Wall oblique end would invert or exceed its axis')

    def quad(self) -> tuple[Point, Point, Point, Point]:
        """Physical wall quad, including optional exact oblique end planes."""
        a, b = self.start, self.end
        length = math.dist(a, b)
        ux,uy=(b[0]-a[0])/length,(b[1]-a[1])/length
        dx = (b[1]-a[1]) * self.thickness/(2*length)
        dy = (a[0]-b[0]) * self.thickness/(2*length)
        return ((a[0]+dx+ux*self.start_skew,a[1]+dy+uy*self.start_skew),
                (b[0]+dx+ux*self.end_skew,b[1]+dy+uy*self.end_skew),
                (b[0]-dx-ux*self.end_skew,b[1]-dy-uy*self.end_skew),
                (a[0]-dx-ux*self.start_skew,a[1]-dy-uy*self.start_skew))

    def faces(self) -> tuple[tuple[Point,Point], tuple[Point,Point]]:
        q = self.quad()
        return ((q[0],q[1]), (q[3],q[2]))



@dataclass(frozen=True)
class CurvedAxisWall:
    """Authoritative circular centerline. Visible edges are disposable projections.

    Angles follow DXF's CCW convention.  The shape is approximated only when
    producing the view; its saved axis remains an exact circle arc.
    """
    wall_id: str
    center: Point
    radius: float
    start_angle: float
    sweep: float
    thickness: float
    layer: str = 'ARQ-MUROS'
    color: int = 256  # DXF BYLAYER
    linetype: str = 'BYLAYER'
    lineweight: int = -1  # DXF BYLAYER
    height_m: float | None = None
    next_slab: bool = False
    layers: tuple = ()

    def __post_init__(self):
        object.__setattr__(self, 'center', _xy(self.center))
        _validate_graphics(self.color, self.linetype, self.lineweight)
        validate_partition_height(self.height_m)
        object.__setattr__(self, 'layers', _validate_layers(self.layers, self.thickness))
        if type(self.next_slab) is not bool:
            raise ValueError('Destino de forjado no válido.')
        if not self.wall_id:
            raise ValueError('Wall needs an identifier')
        if not all(map(math.isfinite, (self.radius, self.start_angle, self.sweep, self.thickness))):
            raise ValueError('Arc geometry must be finite')
        if self.radius <= self.thickness / 2 or self.thickness <= 0:
            raise ValueError('Curved wall inner radius must be positive')
        if not 0 < self.sweep < 360:
            raise ValueError('Arc must sweep between zero and 360 degrees')

    def point(self, angle):
        a = math.radians(angle)
        return (self.center[0] + self.radius * math.cos(a),
                self.center[1] + self.radius * math.sin(a))

    @property
    def start(self):
        return self.point(self.start_angle)

    @property
    def end(self):
        return self.point(self.start_angle + self.sweep)

    def polygon(self):
        """Closed annular sector sampled for DXF LINE view and wall union.

        Precision: at most 3 degrees per chord and sagitta about 0.5 mm in
        metre drawings, bounded to avoid accidental enormous DXF projections.
        """
        outer = self.radius + self.thickness / 2
        inner = self.radius - self.thickness / 2
        error = min(self.thickness / 100, 0.0005)
        step = math.degrees(2 * math.acos(max(-1., 1 - error / outer)))
        count = min(360, max(4, math.ceil(self.sweep / min(3., max(step, 1e-4)))))
        angles = [math.radians(self.start_angle + self.sweep * i / count)
                  for i in range(count + 1)]
        cx,cy = self.center
        return tuple([(cx + outer * math.cos(a), cy + outer * math.sin(a)) for a in angles]
                     + [(cx + inner * math.cos(a), cy + inner * math.sin(a)) for a in reversed(angles)])

    def quad(self):
        raise ValueError('A curved wall has no rectangular quad')

def _cross(a,b): return a[0]*b[1]-a[1]*b[0]
def _sub(a,b): return a[0]-b[0],a[1]-b[1]
def _dot(a,b): return a[0]*b[0]+a[1]*b[1]
def _add(a,b,t=1): return a[0]+t*b[0],a[1]+t*b[1]


def _on_segment(p,a,b,tol):
    u = _sub(b,a); v = _sub(p,a)
    n = math.hypot(*u)
    return n>tol and abs(_cross(u,v)) <= tol*n and -tol*n <= _dot(v,u) <= n*n + tol*n


def _cut_params(a,b,c,d,tol):
    r = _sub(b,a); s = _sub(d,c)
    denominator = _cross(r,s)
    if abs(denominator) <= tol*max(1.,math.hypot(*r)*math.hypot(*s)):
        if abs(_cross(_sub(c,a),r)) > tol*max(1.,math.hypot(*r)):
            return ()
        length2 = _dot(r,r)
        if length2 <= tol*tol:
            return ()
        return tuple(max(0.,min(1.,_dot(_sub(p,a),r)/length2))
                     for p in (c,d) if _on_segment(p,a,b,tol))
    delta = _sub(c,a)
    t = _cross(delta,s)/denominator
    u = _cross(delta,r)/denominator
    return (max(0.,min(1.,t)),) if -tol <= t <= 1+tol and -tol <= u <= 1+tol else ()


def _inside(p, poly, tol):
    for a,b in zip(poly,poly[1:]+poly[:1]):
        if _on_segment(p,a,b,tol): return 0
    x,y = p
    state = False
    for a,b in zip(poly,poly[1:]+poly[:1]):
        if (a[1] > y) != (b[1] > y):
            hit_x = a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1])
            if hit_x > x: state = not state
    return 1 if state else -1


class _BoxIndex:
    """Immutable bounding-volume tree; query results retain input order."""
    def __init__(self, boxes):
        self.boxes = boxes
        def build(ids):
            box = tuple(f(self.boxes[i][k] for i in ids)
                        for k, f in enumerate((min, min, max, max)))
            if len(ids) <= 8:
                return box, ids, None, None
            axis = int(box[3]-box[1] > box[2]-box[0])
            ids.sort(key=lambda i: self.boxes[i][axis]/2 + self.boxes[i][axis+2]/2)
            mid = len(ids)//2
            return box, None, build(ids[:mid]), build(ids[mid:])
        self.safe = all(math.isfinite(v) for box in boxes for v in box)
        self.root = build(list(range(len(boxes)))) if boxes and self.safe else None

    def query(self, box, margin):
        if not self.safe or margin < 0 or not math.isfinite(margin) or not all(map(math.isfinite, box)):
            return range(len(self.boxes))
        def overlaps(b):
            return not (box[2] < b[0]-margin or box[0] > b[2]+margin or
                        box[3] < b[1]-margin or box[1] > b[3]+margin)
        result = []
        def visit(node):
            if node is None or not overlaps(node[0]):
                return
            _, ids, left, right = node
            if ids is not None:
                result.extend(i for i in ids if overlaps(self.boxes[i]))
            else:
                visit(left)
                visit(right)
        visit(self.root)
        return sorted(result)

    def point(self, p, margin):
        return self.query((*p, *p), margin)


def _corner_miter_polygons(walls, tolerance):
    """Physical mitred caps for isolated straight L junctions.

    The old projection moved BOTH offset faces backwards by the outer miter
    distance. In acute corners it produced a spur on the *inner* face. The
    physical exterior faces alone must meet at their support-line intersection;
    the inner face starts stay at their original endpoints and are joined by
    the polygon union. Authoritative axes are never changed.
    """
    polygons = [list(w.polygon() if isinstance(w, CurvedAxisWall) else w.quad())
                for w in walls]
    ends=[]
    for index,w in enumerate(walls):
        if not isinstance(w,AxisWall):continue
        for at_start,p,far in ((True,w.start,w.end),(False,w.end,w.start)):
            L=math.dist(p,far)
            ends.append((index,at_start,p,((far[0]-p[0])/L,(far[1]-p[1])/L),L))
    endpoint_index = _BoxIndex([(*e[2], *e[2]) for e in ends])
    for i,(ia,sa,vertex,ua,la) in enumerate(ends):
        group=[(j,ends[j]) for j in endpoint_index.point(vertex, tolerance * 2)
               if math.dist(vertex,ends[j][2]) <= tolerance
               and (walls[ends[j][0]].height_m is None)==(walls[ia].height_m is None)]
        if len(group)!=2 or group[0][0]!=i:
            continue
        _,(ib,sb,_,ub,lb)=group[1]
        if ia==ib:continue
        a,b=walls[ia],walls[ib]
        if a.layer!=b.layer:continue
        cross=_cross(ua,ub)
        if abs(cross)<math.sin(math.radians(5)):
            continue
        handed=1 if cross>0 else -1
        # The two exterior normals point AWAY from the angular interior.
        na=(handed*ua[1],-handed*ua[0])
        nb=(-handed*ub[1],handed*ub[0])
        pa=_add(vertex,na,a.thickness/2)
        pb=_add(vertex,nb,b.thickness/2)
        # Intersection of infinite exterior OFFSET lines, not of the axes.
        delta=_sub(pb,pa)
        t=_cross(delta,ub)/cross
        mitre=_add(pa,ua,t)
        # Guard near-parallel and tiny segments. A valid exterior miter must
        # remain behind both wall endpoints, not replace a far wall jamb.
        ea=-_dot(_sub(mitre,pa),ua)
        eb=-_dot(_sub(mitre,pb),ub)
        # Mixed wall thicknesses at an obtuse angle can put the exterior
        # face intersection slightly *ahead* of one arm's endpoint. This is a
        # legitimate trim, not an invalid inverse miter. Bound both shifts.
        if (max(abs(ea)/la,abs(eb)/lb)>=.45
                or not all(math.isfinite(x) for x in mitre)):
            continue
        # Unequal widths can leave an exposed fragment of the inner cap.
        # Meet BOTH supporting face lines at a shared mitre in this case.
        # Preserve explicitly trimmed caps and the established equal-width path.
        inner = None
        if (abs(a.thickness-b.thickness)>tolerance
                and abs(a.start_skew if sa else a.end_skew)<=tolerance
                and abs(b.start_skew if sb else b.end_skew)<=tolerance):
            qa=_add(vertex,na,-a.thickness/2)
            qb=_add(vertex,nb,-b.thickness/2)
            candidate=_add(qa,ua,_cross(_sub(qb,qa),ub)/cross)
            if (all(math.isfinite(x) for x in candidate)
                    and max(abs(_dot(_sub(candidate,qa),ua))/la,
                            abs(_dot(_sub(candidate,qb),ub))/lb)<.45):
                inner=candidate
        for wi,at_start,p,normal in ((ia,sa,vertex,na),(ib,sb,vertex,nb)):
            poly=polygons[wi]
            # In the AxisWall quad, 0/3 belong to the start cap, 1/2 to end.
            cap=(0,3) if at_start else (1,2)
            target=_add(p,normal,walls[wi].thickness/2)
            outer=min(cap,key=lambda index:math.dist(poly[index],target))
            poly[outer]=mitre
            if inner is not None:
                poly[cap[1] if outer==cap[0] else cap[0]]=inner
    return [tuple(p) for p in polygons]


# Bounded, content-addressed cache of individual wall contours. No document,
# scene, entity or mutable geometry references are retained.
_BOUNDARY_CACHE = OrderedDict()
_BOUNDARY_CACHE_LOCK = RLock()
_BOUNDARY_CACHE_LIMIT = 4096


def _partition_edges_at_walls(segments, polygons, tolerance):
    """Keep the wall face at a contact and terminate the partition against it."""
    boxes=[(min(x for x,y in poly),min(y for x,y in poly),
            max(x for x,y in poly),max(y for x,y in poly)) for poly in polygons]
    spatial=_BoxIndex(boxes)
    for a,b,owner in segments:
        x,y=a;X,Y=b
        nearby=[polygons[i] for i in spatial.query((min(x,X),min(y,Y),max(x,X),max(y,Y)),tolerance)]
        if not nearby:
            yield a,b,owner
            continue
        direction=_sub(b,a)
        length=math.dist(a,b)
        ts=sorted({0.,1.,*(t for poly in nearby for c,d in zip(poly,poly[1:]+poly[:1])
                           for t in _cut_params(a,b,c,d,tolerance))})
        for lo,hi in zip(ts,ts[1:]):
            if (hi-lo)*length<=tolerance:
                continue
            mid=_add(a,direction,(lo+hi)/2)
            if not any(_inside(mid,poly,tolerance)>=0 for poly in nearby):
                yield _add(a,direction,lo),_add(a,direction,hi),owner


def exposed_boundary(walls: list[AxisWall | CurvedAxisWall], tolerance=1e-7, *, with_owner=False):
    """Physical outline segments of the union of straight wall rectangles.

    Internal caps and overlapping faces disappear automatically. Each output
    is (p0,p1); junctions in L/T/X require no manual trim operation. Very
    nearly coincident lines and self-overlapping axes should be validated by
    the caller before making this geometry authoritative.
    """
    if not walls: return []
    if len({w.wall_id for w in walls}) != len(walls):
        raise ValueError('Duplicate wall identifier')
    from .special_walls import is_shunt
    special=[w for w in walls if is_shunt(w)]
    if special and len(special)!=len(walls):
        ordinary=[w for w in walls if not is_shunt(w)]
        segments=(exposed_boundary(ordinary,tolerance,with_owner=True)+
                  exposed_boundary(special,tolerance,with_owner=True))
        return segments if with_owner else [(a,b) for a,b,_ in segments]
    groups=([w for w in walls if w.height_m is None],[w for w in walls if w.height_m is not None])
    if all(groups):
        solid_walls,partitions=groups
        edges=exposed_boundary(solid_walls,tolerance,with_owner=True)
        partition_edges=exposed_boundary(partitions,tolerance,with_owner=True)
        edges.extend(_partition_edges_at_walls(partition_edges,_corner_miter_polygons(solid_walls,tolerance),tolerance))
        return edges if with_owner else [(a,b) for a,b,_ in edges]
    # Local coordinates improve numerical stability at survey coordinates.
    polygons = _corner_miter_polygons(walls, tolerance)
    return _boundary_from_polygons(walls, polygons, tolerance, with_owner=with_owner)


def _boundary_from_polygons(walls, polygons, tolerance, *, with_owner=False,
                            origin=None, probe=None):
    """The same union kernel; a preview may supply its full-scene origin/probe.

    Callers supplying those parameters must establish that excluded polygons
    cannot affect any cuts, probes, or precedence in the included polygons.
    Authoritative projection always calculates them from the complete group.
    """
    if not walls:
        return []
    if origin is None:
        ox = min(p[0] for poly in polygons for p in poly)
        oy = min(p[1] for poly in polygons for p in poly)
        origin = (ox,oy)
    quads = [[_sub(p,origin) for p in poly] for poly in polygons]
    boxes = [(min(p[0] for p in poly), min(p[1] for p in poly),
              max(p[0] for p in poly), max(p[1] for p in poly)) for poly in quads]
    spatial = _BoxIndex(boxes)
    # A conservative box margin also covers endpoint tolerance in _on_segment.
    margin = tolerance * 2
    if probe is None:
        probe = min(tolerance * 32, min(w.thickness for w in walls) / 1000)

    def near_box(p, box):
        return (box[0]-margin <= p[0] <= box[2]+margin and
                box[1]-margin <= p[1] <= box[3]+margin)

    edges=[]
    # Cache only when a conservative finite neighbourhood can be proved.
    # The global origin and probe are part of the key because changing either
    # can affect even a remote wall through floating-point arithmetic.
    cache_safe = spatial.safe and math.isfinite(tolerance) and tolerance > 0 and math.isfinite(probe)
    frozen = [tuple(poly) for poly in quads] if cache_safe else []
    for i,poly in enumerate(quads):
        key = None
        if cache_safe:
            scale = max(abs(v) for v in boxes[i])
            padding = 64 * tolerance + 16 * math.ulp(scale)
            if math.isfinite(padding):
                nearby = spatial.query(boxes[i], padding)
                if len(nearby) <= 32 and sum(len(frozen[j]) for j in nearby) <= 256:
                    key = (origin, tolerance, probe, frozen[i],
                           tuple((j < i, frozen[j]) for j in nearby if j != i))
                    with _BOUNDARY_CACHE_LOCK:
                        cached = _BOUNDARY_CACHE.get(key)
                        if cached is not None:
                            _BOUNDARY_CACHE.move_to_end(key)
                    if cached is not None:
                        edges.extend((*seg, walls[i].wall_id) if with_owner else seg for seg in cached)
                        continue
        wall_edges = []
        for a,b in zip(poly,poly[1:]+poly[:1]):
            direction=_sub(b,a)
            length=math.hypot(*direction)
            cuts=[0.,1.]
            edgebox = (min(a[0],b[0]), min(a[1],b[1]), max(a[0],b[0]), max(a[1],b[1]))
            for j in spatial.query(edgebox, tolerance):
                if i==j: continue
                other = quads[j]
                box=boxes[j]
                if edgebox[2] < box[0]-tolerance or edgebox[0] > box[2]+tolerance or edgebox[3] < box[1]-tolerance or edgebox[1] > box[3]+tolerance:
                    continue
                for c,d in zip(other,other[1:]+other[:1]):
                    cuts.extend(_cut_params(a,b,c,d,tolerance))
            cuts.sort()
            unique=[]
            for t in cuts:
                if not unique or (t-unique[-1])*length>tolerance:
                    unique.append(t)
            for lo,hi in zip(unique,unique[1:]):
                if (hi-lo)*length <= tolerance:continue
                middle=_add(a,direction,(lo+hi)/2)
                # An edge is visible only when the wall *union* occupies
                # exactly one of its sides.  Testing the midpoint alone is
                # insufficient: adjacent collinear walls share a cap edge,
                # and both caps must vanish after a split or a chain join.
                normal=(-direction[1]/length,direction[0]/length)
                # Treat the probe as outside only when every quad excludes it.
                plus=_add(middle,normal,probe)
                minus=_add(middle,normal,-probe)
                filled_plus=any(near_box(plus, box) and _inside(plus,q,tolerance)>=0
                                for j in spatial.point(plus, margin)
                                for q,box in [(quads[j],boxes[j])])
                filled_minus=any(near_box(minus, box) and _inside(minus,q,tolerance)>=0
                                 for j in spatial.point(minus, margin)
                                 for q,box in [(quads[j],boxes[j])])
                if filled_plus == filled_minus:
                    continue
                # A coincident exposed edge is emitted only once.
                if any(j<i and near_box(middle,boxes[j]) and
                       any(_on_segment(middle,c,d,tolerance)
                           for c,d in zip(q,q[1:]+q[:1]))
                       for j in spatial.point(middle, margin)
                       for q in [quads[j]]):
                    continue
                segment = (_add(origin,_add(a,direction,lo)),
                           _add(origin,_add(a,direction,hi)))
                wall_edges.append(segment)
        if key is not None:
            with _BOUNDARY_CACHE_LOCK:
                _BOUNDARY_CACHE[key] = tuple(wall_edges)
                _BOUNDARY_CACHE.move_to_end(key)
                while len(_BOUNDARY_CACHE) > _BOUNDARY_CACHE_LIMIT:
                    _BOUNDARY_CACHE.popitem(last=False)
        edges.extend((*seg, walls[i].wall_id) if with_owner else seg for seg in wall_edges)
    return edges


def centerline_from_faces(wall_id, first, second, tolerance=1e-6):
    """Recover axis of two complete parallel LINE faces; reject ambiguity.

    Fragmented legacy faces require a separate topology reconstruction stage;
    they must never be silently paired by wall ID alone.
    """
    a,b = _xy(first[0]),_xy(first[1])
    c,d = _xy(second[0]),_xy(second[1])
    u = _sub(b,a)
    v = _sub(d,c)
    len_u=math.hypot(*u)
    if len_u<=tolerance or math.hypot(*v)<=tolerance:
        raise ValueError('Degenerate face')
    if abs(_cross(u,v))>tolerance*len_u*math.hypot(*v):
        raise ValueError('Faces are not parallel')
    axis=(u[0]/len_u,u[1]/len_u)
    normal=(-axis[1],axis[0])
    signed_distance=_dot(_sub(c,a),normal)
    if abs(signed_distance)<=tolerance:
        raise ValueError('Faces coincide')
    c0=_dot(_sub(c,a),axis)
    d0=_dot(_sub(d,a),axis)
    lower=max(0.,min(c0,d0))
    upper=min(len_u,max(c0,d0))
    if upper-lower<=tolerance:
        raise ValueError('Faces have no common span')
    offset=(normal[0]*signed_distance/2,normal[1]*signed_distance/2)
    p=_add(_add(a,axis,lower),offset)
    q=_add(_add(a,axis,upper),offset)
    return AxisWall(wall_id,p,q,abs(signed_distance))
