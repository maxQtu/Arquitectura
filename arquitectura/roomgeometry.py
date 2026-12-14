# SPDX-License-Identifier: GPL-3.0-or-later
"""Exact area and validation of a simple closed line/circular-arc room.

Bulges are tan(signed sweep / 4), one per outgoing edge.  Topology is checked
with analytic intersections, not sampled chords.  All calculations take place
in a translated, scaled frame so survey coordinates do not swamp room sizes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

from .geometry import point2, room_metrics, room_polygon

_EPS = 1e-10


def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def _delta(theta):
    """theta - sin(theta), without subtracting nearly equal small values."""
    if abs(theta) < .05:
        t2 = theta * theta
        return theta * t2 * (1/6 + t2 * (-1/120 + t2 * (1/5040
                              + t2 * (-1/362880 + t2/39916800))))
    return theta - math.sin(theta)


@dataclass(frozen=True)
class _Edge:
    a: tuple
    b: tuple
    bulge: float

    @property
    def d(self):
        return _sub(self.b, self.a)

    @property
    def length(self):
        return math.dist(self.a, self.b)

    @property
    def theta(self):
        return 4 * math.atan(self.bulge)

    @property
    def radius(self):
        b = abs(self.bulge)
        return self.length * (b + 1/b) / 4

    @property
    def center(self):
        dx, dy = self.d
        offset = (1/self.bulge - self.bulge) / 4
        return ((self.a[0] + self.b[0])/2 - dy * offset,
                (self.a[1] + self.b[1])/2 + dx * offset)

    @property
    def midpoint(self):
        dx, dy = self.d
        return ((self.a[0] + self.b[0])/2 + dy * self.bulge/2,
                (self.a[1] + self.b[1])/2 - dx * self.bulge/2)

    @property
    def coefficients(self):
        # Implicit circle: k*|q|² + lx*qx + ly*qy + c = 0.
        # Bounded coefficients avoid a huge center for a shallow arc.
        b = self.bulge
        if abs(b) <= 1:
            k, h = 2*b/(1+b*b), (1-b*b)/(1+b*b)
        else:
            inv = 1/b
            k, h = 2*inv/(1+inv*inv), (inv*inv-1)/(1+inv*inv)
        dx, dy = self.d
        ax, ay = self.a
        lx = k*(-2*ax-dx) + h*dy
        ly = k*(-2*ay-dy) - h*dx
        c = k*(ax*ax+ay*ay+ax*dx+ay*dy) + h*(dx*ay-dy*ax)
        return k, lx, ly, c

    def on_support(self, p):
        """The selected side of the chord identifies either minor or major arc."""
        side = _cross(self.d, _sub(p, self.a))
        return side * (1 if self.bulge > 0 else -1) <= _EPS * self.length

    def on(self, p):
        if not self.bulge:
            v, d = _sub(p, self.a), self.d
            return (abs(_cross(d, v)) <= _EPS*self.length
                    and -_EPS*self.length <= _dot(v, d)
                    <= self.length**2 + _EPS*self.length)
        k, lx, ly, c = self.coefficients
        value = math.fsum((k*_dot(p, p), lx*p[0], ly*p[1], c))
        return abs(value) <= _EPS*self.length*2 and self.on_support(p)


def _roots(a, b, c):
    scale = max(abs(a), abs(b), abs(c))
    if not scale:
        return ()
    a, b, c = a/scale, b/scale, c/scale
    if a == 0:
        return () if b == 0 else (-c/b,)
    disc = b*b - 4*a*c
    if disc < -1e-13 * max(b*b, abs(4*a*c), 1e-30):
        return ()
    root = math.sqrt(max(0.0, disc))
    q = -.5 * (b + math.copysign(root, b))
    if q == 0:
        return (-b/(2*a),)
    return q/a, c/q


def _circle_line(arc, p, direction):
    k, lx, ly, c = arc.coefficients
    a = k * _dot(direction, direction)
    b = 2*k*_dot(p, direction) + lx*direction[0] + ly*direction[1]
    cc = math.fsum((k*_dot(p, p), lx*p[0], ly*p[1], c))
    return [(p[0]+t*direction[0], p[1]+t*direction[1])
            for t in _roots(a, b, cc) if math.isfinite(t)]


def _intersections(first, second):
    """(intersection points, overlapping nonzero interval)."""
    if not first.bulge and not second.bulge:
        d, e = first.d, second.d
        den = _cross(d, e)
        if abs(den) > 1e-13 * first.length * second.length:
            v = _sub(second.a, first.a)
            t, u = _cross(v, e)/den, _cross(v, d)/den
            if -_EPS/first.length <= t <= 1+_EPS/first.length and \
                    -_EPS/second.length <= u <= 1+_EPS/second.length:
                return [(first.a[0]+t*d[0], first.a[1]+t*d[1])], False
            return [], False
        if abs(_cross(d, _sub(second.a, first.a))) > _EPS*first.length:
            return [], False
        ts = [_dot(_sub(p, first.a), d)/first.length**2
              for p in (second.a, second.b)]
        lo, hi = max(0., min(ts)), min(1., max(ts))
        if hi < lo - _EPS/first.length:
            return [], False
        p = first.a[0]+lo*d[0], first.a[1]+lo*d[1]
        return [p], (hi-lo)*first.length > _EPS
    if not first.bulge or not second.bulge:
        line, arc = (first, second) if not first.bulge else (second, first)
        return [p for p in _circle_line(arc, line.a, line.d)
                if line.on(p) and arc.on_support(p)], False
    k1, x1, y1, c1 = first.coefficients
    k2, x2, y2, c2 = second.coefficients
    # The radical axis eliminates q² without division by tiny bulges.
    nx, ny, cc = k2*x1-k1*x2, k2*y1-k1*y2, k2*c1-k1*c2
    mag = math.hypot(nx, ny)
    coeff_scale = max(abs(k1), abs(k2), 1e-300)
    if max(mag, abs(cc)) <= 2e-13 * coeff_scale:
        candidates = [first.a, first.b, second.a, second.b]
        points = [p for p in candidates if first.on(p) and second.on(p)]
        overlap = any(second.on(p) and min(math.dist(p, second.a), math.dist(p, second.b)) > _EPS
                      for p in (first.a, first.midpoint, first.b)) or \
                  any(first.on(p) and min(math.dist(p, first.a), math.dist(p, first.b)) > _EPS
                      for p in (second.a, second.midpoint, second.b))
        return points, overlap
    if mag <= 1e-15 * coeff_scale:
        return [], False
    nx, ny, cc = nx/mag, ny/mag, cc/mag
    origin = -cc*nx, -cc*ny
    return [p for p in _circle_line(first, origin, (-ny, nx))
            if first.on_support(p) and second.on_support(p)], False


def _validate(edges):
    n = len(edges)
    for i, first in enumerate(edges):
        if first.length <= _EPS:
            raise ValueError("Room edges cannot have zero length.")
        for j in range(i+1, n):
            second = edges[j]
            allowed = []
            if j == i+1:
                allowed.append(first.b)
            if i == 0 and j == n-1:
                allowed.append(first.a)
            hits, overlap = _intersections(first, second)
            if overlap or any(not any(math.dist(hit, p) <= _EPS*4 for p in allowed)
                              for hit in hits):
                raise ValueError("Room boundaries cannot cross or touch themselves.")


@dataclass(frozen=True)
class RoomBoundaryGeometry:
    points: tuple
    bulges: tuple
    area: float
    perimeter: float
    center: tuple
    _origin: tuple = field(repr=False)
    _scale: float = field(repr=False)
    _edges: tuple = field(repr=False)

    def _local(self, p):
        p = point2(p)
        local = ((p[0]-self._origin[0])/self._scale,
                 (p[1]-self._origin[1])/self._scale)
        if not all(math.isfinite(value) for value in local):
            raise ValueError("Room coordinates exceed the supported numeric range.")
        return local

    def contains(self, point, strict=True):
        p = self._local(point)
        if any(edge.on(p) for edge in self._edges):
            return not strict
        winding = 0
        for edge in self._edges:
            if not edge.bulge:
                a, b = edge.a, edge.b
                if (a[1] <= p[1] < b[1]) or (b[1] <= p[1] < a[1]):
                    x = a[0] + (p[1]-a[1])*(b[0]-a[0])/(b[1]-a[1])
                    if x > p[0]:
                        winding += 1 if b[1] > a[1] else -1
                continue
            k, lx, _ly, _c = edge.coefficients
            hits = _circle_line(edge, (0., p[1]), (1., 0.))
            unique = []
            for hit in hits:
                if any(math.dist(hit, old) <= _EPS for old in unique):
                    continue
                unique.append(hit)
                if hit[0] <= p[0] or not edge.on_support(hit):
                    continue
                derivative = 2*k*hit[0]+lx  # sign of dy along the directed arc
                if abs(derivative) <= _EPS*edge.length:
                    continue  # horizontal tangency does not cross the ray
                start = math.dist(hit, edge.a) <= _EPS*4
                end = math.dist(hit, edge.b) <= _EPS*4
                if start and derivative < 0 or end and derivative > 0:
                    continue
                winding += 1 if derivative > 0 else -1
        return winding != 0

    def contains_outline(self, points, bulges):
        """A closed outline strictly inside this boundary, with no intersections."""
        if not all(self.contains(point) for point in points):
            return False
        local = [self._local(point) for point in points]
        for a, b, bulge in zip(local, local[1:] + local[:1], bulges):
            edge = _Edge(a, b, bulge)
            if a == b or any(any(_intersections(edge, wall)) for wall in self._edges):
                return False
        return True

    def interior_point(self):
        if self.contains(self.center):
            return self.center
        critical = [p[1] for edge in self._edges for p in (edge.a, edge.b)]
        for edge in self._edges:
            if edge.bulge:
                cx, cy = edge.center
                for y in (cy-edge.radius, cy+edge.radius):
                    if edge.on_support((cx, y)):
                        critical.append(y)
        critical = sorted(set(critical))
        rows = [(a+b)/2 for a, b in zip(critical, critical[1:]) if b-a > _EPS]
        best = None
        for y in rows:
            xs = []
            for edge in self._edges:
                if edge.bulge:
                    xs.extend(p[0] for p in _circle_line(edge, (0., y), (1., 0.))
                              if edge.on_support(p))
                elif min(edge.a[1], edge.b[1]) < y < max(edge.a[1], edge.b[1]):
                    xs.append(edge.a[0] + (y-edge.a[1])*edge.d[0]/edge.d[1])
            xs.sort()
            for low, high in zip(xs, xs[1:]):
                p = (self._origin[0]+(low+high)/2*self._scale,
                     self._origin[1]+y*self._scale)
                if high-low > _EPS and self.contains(p) and (best is None or high-low > best[0]):
                    best = high-low, p
        if best:
            return best[1]
        raise ValueError("No interior label point could be found in the room.")

    def preview_segments(self, max_sagitta=None):
        sagitta = self._scale*1e-3 if max_sagitta is None else float(max_sagitta)
        if not math.isfinite(sagitta) or sagitta <= 0:
            raise ValueError("Preview tolerance must be finite and greater than zero.")
        points = []
        for edge in self._edges:
            points.append(edge.a)
            if edge.bulge:
                max_angle = 4*math.asin(math.sqrt(min(1., sagitta/self._scale/(2*edge.radius))))
                count = min(512, max(2, math.ceil(abs(edge.theta)/max(max_angle, 1e-12))))
                v = _sub(edge.a, edge.center)
                for i in range(1, count):
                    theta = edge.theta*i/count
                    cm1, s = -2*math.sin(theta/2)**2, math.sin(theta)
                    points.append((edge.a[0]+cm1*v[0]-s*v[1],
                                   edge.a[1]+cm1*v[1]+s*v[0]))
        world = [(self._origin[0]+p[0]*self._scale,
                  self._origin[1]+p[1]*self._scale) for p in points]
        return list(zip(world, world[1:]+world[:1]))


def room_boundary_geometry(points, bulges=None):
    """Validate a simple closed boundary and return its exact native metrics."""
    points = [point2(p) for p in points]
    if bulges is None:
        bulges = [0.] * len(points)
    else:
        try:
            bulges = [float(b) for b in bulges]
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError("Room arc bulges must be finite numbers.") from exc
    if len(points) != len(bulges) or any(not math.isfinite(b) for b in bulges):
        raise ValueError("A room needs one finite bulge per boundary vertex.")
    if len(points) > 1 and points[0] == points[-1]:
        if bulges[-1]:
            raise ValueError("Room edges cannot have zero length.")
        points.pop()
        bulges.pop()
    curved = any(bulges)
    if not curved:
        points = room_polygon(points)
        area, perimeter, center = room_metrics(points)
    elif len(points) < 2 or len(points) > 1000:
        raise ValueError("A curved room needs between 2 and 1000 boundary vertices.")
    origin = points[0]
    span = max(max(p[0] for p in points)-min(p[0] for p in points),
               max(p[1] for p in points)-min(p[1] for p in points))
    if not span or not math.isfinite(span*span):
        raise ValueError("Room coordinates exceed the supported numeric range.")
    local = [((p[0]-origin[0])/span, (p[1]-origin[1])/span) for p in points]
    edges = tuple(_Edge(a, b, bulge) for a, b, bulge
                  in zip(local, local[1:]+local[:1], bulges))
    if curved:
        if any(b and not 1e-12 <= abs(b) <= 1e8 for b in bulges):
            raise ValueError("Room arc curvature exceeds the supported numeric range.")
        _validate(edges)
        masses, moments_x, moments_y, lengths = [], [], [], []
        for edge in edges:
            a, b = edge.a, edge.b
            triangle = _cross(a, b)/2
            masses.append(triangle)
            moments_x.append(triangle*(a[0]+b[0])/3)
            moments_y.append(triangle*(a[1]+b[1])/3)
            if not edge.bulge:
                lengths.append(edge.length)
                continue
            theta, r = edge.theta, edge.radius
            delta = _delta(theta)
            segment = .5*r*r*delta
            masses.append(segment)
            # Segment centroid relative to chord midpoint. The small-angle
            # series avoids subtracting two quantities close to the radius.
            t2 = theta*theta
            if abs(theta) < .05:
                h = r*t2*(1/20 + t2*(-13/16800 + t2*(29/4032000
                         - t2*719/12418560000)))
            else:
                h = r*(4*math.sin(theta/2)**3/(3*delta)-math.cos(theta/2))
            dx, dy = edge.d
            turn = 1 if edge.bulge > 0 else -1
            centroid = ((a[0]+b[0])/2+turn*dy/edge.length*h,
                        (a[1]+b[1])/2-turn*dx/edge.length*h)
            moments_x.append(segment*centroid[0])
            moments_y.append(segment*centroid[1])
            lengths.append(r*abs(theta))
        signed_area, length = math.fsum(masses), math.fsum(lengths)
        if abs(signed_area) <= (length*1e-6)**2:
            raise ValueError("The room must have a nonzero area.")
        area, perimeter = abs(signed_area)*span*span, length*span
        center = (origin[0]+math.fsum(moments_x)/signed_area*span,
                  origin[1]+math.fsum(moments_y)/signed_area*span)
        if not all(math.isfinite(v) for v in (area, perimeter, *center)):
            raise ValueError("Room measurements exceed the supported numeric range.")
    result = RoomBoundaryGeometry(tuple(points), tuple(bulges), area, perimeter,
                                  center, origin, span, edges)
    return result
