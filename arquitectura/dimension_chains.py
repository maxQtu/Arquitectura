# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand 2D dimension chains. No listeners, no live-DXF previews."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
import math

from . import actions, annotations
from .dimensions import APPID, LAYER, _check_layer, _point, add_arch_dimension
from .editing import AtomicCommand

MAX_POINTS = 501  # Bound native dimension creation per operation.


def _dot(a, b):
    return math.fsum((a[0]*b[0], a[1]*b[1]))


def _sub(a, b):
    return a[0]-b[0], a[1]-b[1]


@dataclass(frozen=True)
class Axis:
    origin: tuple
    u: tuple
    n: tuple
    length: float
    tol: float

    @classmethod
    def from_points(cls, first, second, factor):
        first, second = _point(first), _point(second)
        dx, dy = _sub(second, first)
        length = math.hypot(dx, dy)
        factor = float(factor)
        if not math.isfinite(factor) or factor <= 0:
            raise ValueError('Drawing units are invalid.')
        tol = max(1e-6/factor, 4*max(math.ulp(v) for v in (*first, *second)))
        if not math.isfinite(length) or length <= tol:
            raise ValueError('Select two different dimension points.')
        u = dx/length, dy/length
        return cls(first, u, (-u[1], u[0]), length, tol)

    def coordinates(self, point):
        delta = _sub(point, self.origin)
        return _dot(delta, self.u), _dot(delta, self.n)

    def point(self, s, t=0.):
        return (self.origin[0]+s*self.u[0]+t*self.n[0],
                self.origin[1]+s*self.u[1]+t*self.n[1])

    @property
    def angle(self):
        return math.degrees(math.atan2(self.u[1], self.u[0]))


def ordered_points(axis, points):
    """Sort by projected position; prefer the witness closest to the axis."""
    rows = sorted((axis.coordinates(p)[0], abs(axis.coordinates(p)[1]), p)
                  for p in map(_point, points))
    merged = []
    for s, distance, point in rows:
        if merged and s-merged[-1][0] <= axis.tol:
            if distance < merged[-1][1]:
                # Preserve the cluster's starting coordinate to avoid chaining
                # a series of tiny, distinct intervals into one large interval.
                merged[-1] = merged[-1][0], distance, point
        else:
            merged.append((s, distance, point))
    if len(merged) > MAX_POINTS:
        raise ValueError('Too many dimension points. Use a shorter sweep or chain.')
    return tuple(row[2] for row in merged)


def _intersections(axis, primitive):
    """Finite sweep, in local coordinates; coincident edges have no unique hit."""
    if primitive.dxftype() == 'LINE':
        x1, y1 = axis.coordinates(primitive.dxf.start)
        x2, y2 = axis.coordinates(primitive.dxf.end)
        if abs(y1) <= axis.tol and abs(y2) <= axis.tol:
            return ()
        if (y1 > axis.tol and y2 > axis.tol) or (y1 < -axis.tol and y2 < -axis.tol):
            return ()
        if abs(y1) <= axis.tol:
            return (x1,)
        if abs(y2) <= axis.tol:
            return (x2,)
        return (x1+(x2-x1)*(-y1/(y2-y1)),)
    cx, cy = axis.coordinates(primitive.dxf.center)
    radius = float(primitive.dxf.radius)
    if abs(cy) > radius + axis.tol:
        return ()
    delta = math.sqrt(max(0., (radius-abs(cy))*(radius+abs(cy))))
    hits = (cx-delta, cx+delta) if delta > axis.tol else (cx,)
    if primitive.dxftype() == 'CIRCLE':
        return hits
    start = float(primitive.dxf.start_angle) % 360
    span = (float(primitive.dxf.end_angle)-start) % 360
    angle_tol = math.degrees(axis.tol/radius)
    if span <= angle_tol:
        return ()
    def contains(s):
        dx, dy = (s-cx)*axis.u[0]-cy*axis.n[0], (s-cx)*axis.u[1]-cy*axis.n[1]
        relative = (math.degrees(math.atan2(dy, dx))-start) % 360
        return relative <= span+angle_tol or relative >= 360-angle_tol
    return tuple(s for s in hits if contains(s))


def _sweep_hits(document, axis, overrides=(), references=None):
    """Exact finite intersections in the drawing's own coordinate system."""
    from .roomdetect import _local_curve, _primitives, _visible, is_carpentry_symbol
    from .dimension_xrefs import layer_visible
    from .helplines import HELP_LAYERS
    hidden = getattr(document, "_isolated_hidden", ()) or ()
    ignored = {'ARQ-COTAS', 'ARQ-LINEAS DE AYUDA', 'NO IMPRIME', 'ARQ-ESTANCIAS',
               'ARQ-ROTULOS', 'ARQ-PROYECCIONES-1', 'ARQ-PROYECCIONES-2', 'ARQ-PROY-ESCALERAS', 'ARQ-PROY-RAMPAS', 'ARQ-ZONAS-NIVEL',
               'ARQ-PUERTAS', 'ARQ-VENTANAS', 'ARQ-CARPINTERIAS', 'ARQ-SIMBOLOS-SECCION-2D', 'ARQ-ROTURA-DETALLE-2D'}
    ignored.update(name.upper() for name in HELP_LAYERS)
    drawing = document.doc
    end = axis.point(axis.length)
    xmin,xmax = sorted((axis.origin[0],end[0]))
    ymin,ymax = sorted((axis.origin[1],end[1]))
    xmin-=axis.tol; xmax+=axis.tol; ymin-=axis.tol; ymax+=axis.tol
    for entity in drawing.modelspace():
        kind = entity.dxftype()
        if hidden and entity.dxf.get('handle') in hidden:
            continue
        if kind == 'INSERT' and references is not None:
            references.append(entity)
        if kind not in ('LINE','ARC','CIRCLE','LWPOLYLINE','POLYLINE'):
            continue
        name = entity.dxf.get('layer','0')
        layer = name.upper()
        if layer in ignored or layer.startswith('ARQ-REF-PLANTA-'):
            continue
        try:
            if kind == 'LINE':
                # Fast path: no detached ezdxf entity allocation for every line.
                a,b = entity.dxf.start, entity.dxf.end
                if (max(a.x,b.x)<xmin or min(a.x,b.x)>xmax or
                        max(a.y,b.y)<ymin or min(a.y,b.y)>ymax):
                    continue
                if abs(a.z)>1e-9 or abs(b.z)>1e-9 or abs(entity.dxf.get('thickness',0))>1e-9:
                    continue
                if not all(math.isfinite(v) for v in (*a,*b)):
                    continue
                primitives = (entity,)
            else:
                primitives = None
            if not _visible(drawing,entity) or is_carpentry_symbol(entity):
                continue
            if overrides and not all(layer_visible(owner,prefix+name) for owner,prefix in overrides):
                continue
            if primitives is None:
                primitives = _primitives([_local_curve(entity, (0.,0.))])
            for primitive in primitives:
                for s in _intersections(axis, primitive):
                    if -axis.tol <= s <= axis.length+axis.tol:
                        yield min(axis.length,max(0.,s))
        except (ValueError, TypeError, ArithmeticError, AttributeError, IndexError):
            # Non-planar/unsupported or damaged source is not dimensionable.
            continue


def _source_axis(axis, matrix):
    """Pull back the finite sweep rather than copying all source geometry.

    The affine parameter on a segment is invariant, including mirrors and
    nonuniform scaling. Thus source arcs stay exact (no tessellated chords).
    """
    inverse = matrix.copy()
    inverse.inverse()
    first,second = (_point(inverse.transform(p)) for p in
                    (axis.origin,axis.point(axis.length)))
    dx,dy = _sub(second,first)
    length = math.hypot(dx,dy)
    tol = max(axis.tol*length/axis.length,4*max(math.ulp(v) for v in (*first,*second)))
    if not math.isfinite(length) or length<=tol:
        raise ValueError('Placed drawing scale is invalid.')
    u = dx/length,dy/length
    return Axis(first,u,(-u[1],u[0]),length,tol)


def sweep_points(document, axis):
    """Read visible native and placed drawing curves once, on second click."""
    from .dimension_xrefs import placed_drawings
    refs=[]
    points=[axis.point(s) for s in _sweep_hits(document,axis,references=refs)]
    for insert in refs:
        for source,matrix,overrides in placed_drawings(document,insert):
            try:
                local = _source_axis(axis,matrix)
            except (ValueError, TypeError, ArithmeticError, AttributeError):
                continue
            points.extend(axis.point(s/local.length*axis.length)
                          for s in _sweep_hits(source,local,overrides))
    return ordered_points(axis, points)


def total_gap(document, factor):
    """5 mm on paper, independent of drawing units and working scale."""
    return .005*annotations.working_scale(document)/factor


def chain_pairs(axis, points, location, gap, total=False):
    if len(points)<2:
        raise ValueError('At least two distinct projected dimension points are required.')
    location = _point(location)
    pairs = [(a,b,location) for a,b in zip(points,points[1:])]
    if total and len(points)>2:
        _, t = axis.coordinates(location)
        witnesses = [axis.coordinates(p)[1] for p in points]
        # Put the total on the side the user chose, beyond the partial chain.
        side = 1 if t >= (min(witnesses)+max(witnesses))/2 else -1
        pairs.append((points[0],points[-1], axis.point(0., t+side*gap)))
    return pairs


def _existing(document, axis):
    """Index native linear/aligned dimensions by projected first witness."""
    rows=[]
    for dim in document.doc.modelspace().query('DIMENSION'):
        if not dim.is_alive or not dim.has_xdata(APPID) or dim.dxf.get('layer','').upper()!=LAYER:
            continue
        try:
            kind = dim.dxf.dimtype & 7
            if kind not in (0,1):
                continue
            a,b = _point(dim.dxf.defpoint2), _point(dim.dxf.defpoint3)
            if kind == 1:
                delta = _sub(b,a)
                angle = math.degrees(math.atan2(delta[1],delta[0]))
            else:
                angle = dim.dxf.get('angle',0.)
            if abs(math.sin(math.radians(angle-axis.angle)))>1e-8:
                continue
            sa,ta = axis.coordinates(a)
            sb,tb = axis.coordinates(b)
            if sb<sa:
                sa,ta,sb,tb=sb,tb,sa,ta
            _, offset = axis.coordinates(_point(dim.dxf.defpoint))
            rows.append((sa,ta,sb,tb,offset))
        except (ValueError, TypeError, ArithmeticError, AttributeError):
            continue
    return sorted(rows)


def dimension_chain(document, axis, points, location, metres_per_unit, *, total=False):
    """Skip identical managed cotas; a single native undo transaction."""
    actions._check_modelspace(document)
    _check_layer(document)
    factor = annotations.metres_per_unit(document, metres_per_unit)
    points = ordered_points(axis, points)
    pairs = chain_pairs(axis,points,location,total_gap(document,factor),total)
    existing = _existing(document,axis)
    positions = [row[0] for row in existing]
    commands=[]
    skipped=0
    for a,b,loc in pairs:
        sa,ta = axis.coordinates(a)
        sb,tb = axis.coordinates(b)
        _,t = axis.coordinates(loc)
        row=(sa,ta,sb,tb,t)
        lo=bisect_left(positions,sa-axis.tol)
        hi=bisect_right(positions,sa+axis.tol)
        if any(all(abs(x-y)<=axis.tol for x,y in zip(row,old)) for old in existing[lo:hi]):
            skipped+=1
            continue
        commands.append(add_arch_dimension(document,a,b,loc,mode='auto',angle=axis.angle,
                                           metres_per_unit=factor))
    return AtomicCommand('Architecture dimension chain',commands),skipped
