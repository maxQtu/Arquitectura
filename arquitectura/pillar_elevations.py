# SPDX-License-Identifier: GPL-3.0-or-later
"""Read catalogue pillar outlines for orthographic, floor-height elevations.

Native DXF geometry, not the original insertion parameters or the auxiliary
white mask/axis entities, is authoritative. Coordinates stay in source units.
"""
from dataclasses import dataclass
import math

from .pillars import pillar_data
from .roomdetect import _visible


@dataclass(frozen=True)
class Pillar:
    key: str
    points: tuple = ()
    center: tuple = ()
    radius: float = 0.

    @property
    def circular(self):
        return self.radius > 0.


def read_pillars(model):
    """Only tagged, visible, planar catalogue outlines; never the mask/axes."""
    for entity in model.query('LWPOLYLINE CIRCLE'):
        if not _visible(model.doc, entity):
            continue
        info = pillar_data(entity)
        if info is None:
            continue
        try:
            normal = entity.dxf.get('extrusion', (0., 0., 1.))
            if abs(normal[0]) > 1e-9 or abs(normal[1]) > 1e-9 or abs(normal[2]) < 1e-12:
                continue
            key = 'pillar:' + str(entity.dxf.handle)
            if info['shape'] == 'circular':
                c = entity.ocs().to_wcs(entity.dxf.center)
                radius = float(entity.dxf.radius)
                if radius > 0 and abs(c.z) <= 1e-9 and all(math.isfinite(v) for v in (c.x,c.y,radius)):
                    yield Pillar(key, center=(c.x,c.y), radius=radius)
            else:
                if not entity.closed or entity.has_arc:
                    continue
                vertices = tuple(entity.vertices_in_wcs())
                if len(vertices) < 3 or any(abs(p.z)>1e-9 or not all(math.isfinite(v) for v in p) for p in vertices):
                    continue
                pts = tuple((float(p.x),float(p.y)) for p in vertices)
                yield Pillar(key, points=pts)
        except (AttributeError, ValueError, TypeError, KeyError, ArithmeticError):
            continue


def projected_edges(pillar, u, d, factor, eps):
    """Projected near-envelope edges; circular extent is exact in every view.

    Circular depth is a 64-segment approximation of the front semicircle.
    The caller suppresses internal seams of that continuous curved face.
    """
    def project(p):
        return ((p[0]*u[0]+p[1]*u[1])*factor,
                (p[0]*d[0]+p[1]*d[1])*factor)
    if pillar.circular:
        x,z = project(pillar.center)
        r = pillar.radius*factor
        pts = [(x-r*math.cos(i*math.pi/64),z+r*math.sin(i*math.pi/64))
               for i in range(65)]
        pairs = zip(pts,pts[1:])
    else:
        pts = [project(p) for p in pillar.points]
        pairs = zip(pts,pts[1:]+pts[:1])
    for a,b in pairs:
        if abs(a[0]-b[0])<=eps:
            continue
        if a[0]>b[0]: a,b=b,a
        yield a,b
