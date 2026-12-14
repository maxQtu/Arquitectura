# SPDX-License-Identifier: GPL-3.0-or-later
"""Circular supports of room boundary edges, without changing room geometry.

Axis wall projections are LINEs. Use the authoritative saved circle and
verify the visible owned chord, never infer a circle from arbitrary corners.
Native bulges already describe exact circles. Retain all other edges.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from .room_tolerance import JOIN_TOLERANCE_M


@dataclass(frozen=True)
class CircularEdge:
    center: tuple[float, float]
    radius: float
    start: float
    sweep: float


def _contains(a, b, p, q, tol):
    """Both ends lie on the finite source segment, not its infinite line."""
    dx, dy = b[0]-a[0], b[1]-a[1]
    length = math.hypot(dx, dy)
    if length <= tol:
        return False
    ux, uy = dx/length, dy/length
    for x, y in (p, q):
        x, y = x-a[0], y-a[1]
        if abs(x*uy-y*ux)>tol or not -tol <= x*ux+y*uy <= length+tol:
            return False
    return True


def _same_circle(a, b, tol):
    return math.dist(a.center,b.center)<=tol and abs(a.radius-b.radius)<=tol


def _from_chord(center, radius, a, b):
    ax,ay = a[0]-center[0],a[1]-center[1]
    bx,by = b[0]-center[0],b[1]-center[1]
    return CircularEdge(center,radius,math.atan2(ay,ax),math.atan2(ax*by-ay*bx,ax*bx+ay*by))


def _similarity_scale(matrix):
    """Return XY scale only when circles remain circles (reflections allowed)."""
    u = matrix.transform_direction((1, 0, 0))
    v = matrix.transform_direction((0, 1, 0))
    sx, sy = u.magnitude, v.magnitude
    if not (math.isfinite(sx) and math.isfinite(sy) and min(sx, sy)>0):
        return None
    if abs(sx-sy)>1e-10*max(sx,sy) or abs(u.dot(v))>1e-10*sx*sy:
        return None
    return (sx+sy)/2


def _projected_sources(source, bounds, tol, matrix=None, overrides=()):
    """Validate the owned source chords before mapping into host WCS."""
    from .axis_scene_dxf import read_scene, projection_wall_id, projection_opening_id
    from .axis_walls import CurvedAxisWall
    from .dimension_xrefs import visible
    from .linework import _line_points

    walls = {w.wall_id:w for w in read_scene(source.doc).walls if isinstance(w,CurvedAxisWall)}
    if not walls:
        return
    scale=1. if matrix is None else _similarity_scale(matrix)
    if scale is None:
        return  # Nonuniform scale/shear maps a circle to an ellipse.
    def host(p):
        if matrix is None:
            return p
        v=matrix.transform(p)
        return (v.x,v.y)
    local_tol=tol/scale
    xmin,ymin,xmax,ymax=bounds
    faces={}
    for key,w in walls.items():
        poly=w.polygon(); n=len(poly)//2
        faces[key]=[(a,b,w.radius+sign*w.thickness/2)
                    for sign,vertices in ((1,poly[:n]),(-1,poly[n:]))
                    for a,b in zip(vertices,vertices[1:])]
    for entity in source.doc.modelspace().query('LINE'):
        owner=projection_wall_id(entity)
        if (owner not in walls or projection_opening_id(entity) is not None
                or not visible(source.doc,entity,overrides)):
            continue
        try:
            a,b=_line_points(entity)
        except ValueError:
            continue
        ha,hb=host(a),host(b)
        if (max(ha[0],hb[0])<xmin or min(ha[0],hb[0])>xmax
                or max(ha[1],hb[1])<ymin or min(ha[1],hb[1])>ymax):
            continue
        # Do not let large source coordinates erase a real short chord.
        lt=max(local_tol,8*max(math.ulp(c) for p in (a,b) for c in p))
        if math.dist(a,b)<=lt*4:
            continue
        matches=[r for p,q,r in faces[owner] if _contains(p,q,a,b,lt)]
        if not matches or max(matches)-min(matches)>lt:
            continue
        yield ha,hb,host(walls[owner].center),matches[0]*scale


def projected_arc_edges(document, points, factor):
    """Recognise visible owned wall chords, locally and in placed drawings.

    Use each source's exact wall scene, not an arbitrary circle fit. Transform
    centres and radii to host WCS only under a planar similarity. Neither
    the source DXF nor its placement is edited. Doors and stale projections
    are not silently bridged.
    """
    from .dimension_xrefs import placed_drawings

    if not points:
        return {}
    tol=max(JOIN_TOLERANCE_M/factor,8*max(math.ulp(c) for p in points for c in p))
    xmin,ymin=(min(p[i] for p in points)-tol for i in (0,1))
    xmax,ymax=(max(p[i] for p in points)+tol for i in (0,1))
    bounds=(xmin,ymin,xmax,ymax)
    sources=list(_projected_sources(document,bounds,tol))
    for insert in document.doc.modelspace().query('INSERT'):
        for source,matrix,overrides in placed_drawings(document,insert):
            sources.extend(_projected_sources(source,bounds,tol,matrix,overrides))
    result={}
    for i,(p,q) in enumerate(zip(points,points[1:]+points[:1])):
        if math.dist(p,q)<=tol*4:
            continue
        candidates=[_from_chord(c,r,p,q) for a,b,c,r in sources if _contains(a,b,p,q,tol)]
        if candidates and all(_same_circle(candidates[0],c,tol) for c in candidates[1:]):
            result[i]=candidates[0]
    return result


def circular_runs(edges, count, factor):
    """Group contiguous edges of the same circular support and direction.

    Includes rings that wrap through index zero and full native circles.
    Separated arcs are not combined across a genuinely straight segment.
    """
    if not edges:
        return []
    tol=JOIN_TOLERANCE_M/factor
    def connected(i,j):
        a,b=edges.get(i),edges.get(j)
        if a is None or b is None or a.sweep*b.sweep<=0 or not _same_circle(a,b,tol):
            return False
        gap=abs(math.remainder(a.start+a.sweep-b.start,math.tau))
        return gap*max(a.radius,b.radius)<=tol*4
    starts=[i for i in edges if not connected((i-1)%count,i)]
    if not starts:
        starts=[min(edges)]
    runs=[]; seen=set()
    for i in sorted(starts):
        if i in seen:continue
        run=[i]; seen.add(i)
        while len(run)<count:
            j=(run[-1]+1)%count
            if j in seen or not connected(run[-1],j):break
            run.append(j);seen.add(j)
        first=edges[i]
        runs.append((tuple(run),CircularEdge(first.center,first.radius,first.start,
                                            math.fsum(edges[j].sweep for j in run))))
    return runs
