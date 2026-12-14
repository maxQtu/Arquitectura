# SPDX-License-Identifier: GPL-3.0-or-later
"""Pair intelligent slab openings with nearby stair footprints in Model space."""
from dataclasses import dataclass
from types import SimpleNamespace

from .intelligent_stairs import add, mul, sub
from .roof_openings import cuts
from .roofs import _contains, _edges, roof_polyline_points
from .roomdetect import _visible
from .planar_geometry import EPS
from .slab_openings import APPID as OPENING, local_opening
from .slabs import APPID as SLAB, Slab


def bounds(points):
    xs,ys=zip(*points)
    return min(xs),min(ys),max(xs),max(ys)


def overlaps(a,b):
    return a[0]<=b[2]+EPS and b[0]<=a[2]+EPS and a[1]<=b[3]+EPS and b[1]<=a[3]+EPS


def elements(drawing):
    if OPENING not in drawing.appids:
        return (),()
    model=drawing.modelspace()
    openings=tuple(e for e in model.query('INSERT') if e.has_xdata(OPENING) and _visible(drawing,e))
    if not openings or SLAB not in drawing.appids:
        return openings,()
    slabs=tuple(e for e in model.query('LWPOLYLINE POLYLINE') if e.has_xdata(SLAB) and _visible(drawing,e))
    return openings,slabs


def signature(openings,slabs):
    opening_state=tuple((e.dxf.handle,tuple(e.matrix44()),e.mcount,tuple(e.get_xdata(OPENING))) for e in openings)
    slab_state=[]
    for e in slabs:
        if e.dxftype()=='LWPOLYLINE':
            shape=tuple(map(tuple,e.get_points('xyb')))
            elevation=e.dxf.get('elevation',0.)
            smooth=0
        else:
            shape=tuple((tuple(v.dxf.location),v.dxf.get('bulge',0.),v.dxf.get('flags',0)) for v in e.vertices)
            elevation=tuple(e.dxf.get('elevation',(0.,0.,0.)))
            smooth=e.dxf.get('smooth_type',0)
        slab_state.append((e.dxf.handle,e.dxf.get('flags',0),elevation,
                           tuple(e.dxf.get('extrusion',(0.,0.,1.))),e.dxf.get('thickness',0.),smooth,shape))
    return opening_state,tuple(slab_state)


@dataclass(frozen=True)
class Footprint:
    ring: tuple
    box: tuple
    z: float


def _samples(ring,boundary):
    for a,b in _edges(ring):
        direction=sub(b,a)
        stations=cuts(a,b,(boundary,),EPS)
        yield a
        yield from (add(a,mul(direction,(l+r)/2)) for l,r in zip(stations,stations[1:]))


def _inside(ring,boundary):
    return all(_contains(boundary,p,EPS) for p in _samples(ring,boundary))


def _crosses(ring,boundary):
    return (any(_contains(boundary,p,EPS,strict=True) for p in _samples(ring,boundary))
            or any(_contains(ring,p,EPS,strict=True) for p in _samples(boundary,ring))
            or _inside(ring,boundary))


def footprints(drawing,elements):
    openings,slabs=elements
    holes=[]
    for e in openings:
        try:
            matrix=e.matrix44()
            if e.mcount!=1 or any(abs(matrix.transform_direction(axis).z)>EPS for axis in ((1,0,0),(0,1,0))):
                continue
            ring=tuple(tuple(matrix.transform((*p,0.)))[:2] for p in local_opening(e))
            holes.append(Footprint(ring,bounds(ring),matrix.transform((0,0,0)).z))
        except (ValueError,TypeError,ArithmeticError):
            continue
    with_openings=[]
    assigned=set()
    for e in slabs:
        try:
            points,bulges=zip(*roof_polyline_points(SimpleNamespace(doc=drawing),e,with_bulges=True))
            ring=Slab(points,bulges=bulges if any(bulges) else ()).footprint
            z=next(e.vertices_in_wcs()).z if e.dxftype()=='LWPOLYLINE' else 0.
        except (ValueError,TypeError,ArithmeticError):
            continue
        box=bounds(ring)
        inside=tuple(hole for hole in holes if abs(hole.z-z)<=EPS
                     and overlaps(box,hole.box) and _inside(hole.ring,ring))
        if inside:
            with_openings.append((Footprint(ring,box,z),inside))
            assigned.update(inside)
    return tuple(with_openings),tuple(hole for hole in holes if hole not in assigned)


def masks(stair_rings,box,z,slabs,standalone):
    """Yield the solid polygon and its voids; an isolated opening defines a view through it."""
    if not any(hole.z>=z-EPS and overlaps(box,hole.box)
               for hole in (*standalone,*(hole for _,holes in slabs for hole in holes))):
        return
    stair=tuple((bounds(ring),ring) for ring in stair_rings)

    def matches(hole):
        return hole.z>=z-EPS and overlaps(box,hole.box) and any(
            overlaps(b,hole.box) and _crosses(r,hole.ring) for b,r in stair)

    for slab,holes in slabs:
        if any(matches(hole) for hole in holes):
            yield slab.ring,tuple(hole.ring for hole in holes)
    holes=tuple(hole.ring for hole in standalone if matches(hole))
    if holes:
        x,y,X,Y=box
        margin=max(X-x,Y-y,EPS)
        yield ((x-margin,y-margin),(X+margin,y-margin),(X+margin,Y+margin),(x-margin,Y+margin)),holes
