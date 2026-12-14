# SPDX-License-Identifier: GPL-3.0-or-later
"""Safe native TRIM of straight and circular intelligent wall centerlines.

The selected visible face is only a hit target. The source axis is retained
until the change is committed, then all generated faces/caps are rebuilt.
Ambiguous cutting geometry is refused unchanged.
"""
from __future__ import annotations
import math
from .axis_walls import AxisWall, CurvedAxisWall
from .axis_scene_dxf import read_scene, projection_wall_id, is_axis_projection

EPS=1e-8

def _cross(a,b): return a[0]*b[1]-a[1]*b[0]

def _segment_crossing(start, end, c, d, *, tol=1e-8):
    vx,vy=end[0]-start[0],end[1]-start[1]
    wx,wy=d[0]-c[0],d[1]-c[1]
    den=_cross((vx,vy),(wx,wy))
    if abs(den) <= tol*max(math.hypot(vx,vy)*math.hypot(wx,wy),1e-12):
        return None
    cx,cy=c[0]-start[0],c[1]-start[1]
    t=_cross((cx,cy),(wx,wy))/den
    u=_cross((cx,cy),(vx,vy))/den
    if tol<t<1-tol and -tol<=u<=1+tol:
        return t
    return None

def _circle_crossings(wall, curved):
    a,b=wall.start,wall.end
    dx,dy=b[0]-a[0],b[1]-a[1]
    x,y=a[0]-curved.center[0],a[1]-curved.center[1]
    aa=dx*dx+dy*dy; bb=2*(x*dx+y*dy); cc=x*x+y*y-curved.radius**2
    discr=bb*bb-4*aa*cc
    if discr < 0: return []
    roots=[(-bb+math.sqrt(max(0,discr)))/(2*aa),(-bb-math.sqrt(max(0,discr)))/(2*aa)]
    cuts=[]
    for t in roots:
        if not EPS<t<1-EPS:continue
        ang=math.degrees(math.atan2(y+t*dy,x+t*dx))%360
        if ((ang-curved.start_angle)%360) <= curved.sweep+1e-7:
            cuts.append(t)
    return cuts

def _arc_position(target, pt, *, tol=1e-7):
    """Unwrapped CCW angular fraction on the authoritative circular axis."""
    dx=pt[0]-target.center[0]; dy=pt[1]-target.center[1]
    angle=math.degrees(math.atan2(dy,dx)) % 360
    delta=(angle-target.start_angle)%360
    if delta > target.sweep+tol: return None
    return max(0.,min(1.,delta/target.sweep))


def _arc_line_crossings(target, a, b):
    """Exact segment-circle roots, restricted to the wall arc and cutter segment."""
    dx=b[0]-a[0]; dy=b[1]-a[1]
    aa=dx*dx+dy*dy
    if aa <= EPS*EPS: return []
    x=a[0]-target.center[0];y=a[1]-target.center[1]
    bb=2*(x*dx+y*dy);cc=x*x+y*y-target.radius**2
    disc=bb*bb-4*aa*cc
    if disc <= 1e-11*max(bb*bb,4*aa*abs(cc),1.):return [] # tangencies ambiguous
    result=[]
    for root in ((-bb+math.sqrt(disc))/(2*aa),(-bb-math.sqrt(disc))/(2*aa)):
        if not -EPS<=root<=1+EPS:continue
        t=_arc_position(target,(a[0]+dx*root,a[1]+dy*root))
        if t is not None and EPS<t<1-EPS:result.append(t)
    return result


def _arc_arc_crossings(target, other):
    """Exact intersections of two circular axes with finite angular spans."""
    x=other.center[0]-target.center[0]; y=other.center[1]-target.center[1]
    dist=math.hypot(x,y); r=target.radius; R=other.radius
    if dist <= EPS or dist >= r+R-EPS or dist <= abs(r-R)+EPS:return []
    along=(r*r-R*R+dist*dist)/(2*dist)
    h2=r*r-along*along
    if h2 <= EPS*EPS:return []
    height=math.sqrt(h2); ux=x/dist;uy=y/dist
    out=[]
    for sign in (-1,1):
        pt=(target.center[0]+along*ux-sign*height*uy,
            target.center[1]+along*uy+sign*height*ux)
        t=_arc_position(target,pt)
        u=_arc_position(other,pt)
        if t is not None and u is not None and EPS<t<1-EPS and -EPS<=u<=1+EPS:
            out.append(t)
    return out

def cutting_parameters(scene, target, ordinary_lines=(), *, selected_wall_ids=None):
    """Intersect authoritative target axis with approved cutter axes/LINEs."""
    selected=None if selected_wall_ids is None else set(selected_wall_ids)
    cuts=[]
    for other in scene.walls:
        if other.wall_id == target.wall_id or (selected is not None and other.wall_id not in selected):
            continue
        if isinstance(target,CurvedAxisWall):
            if isinstance(other,CurvedAxisWall): cuts.extend(_arc_arc_crossings(target,other))
            else: cuts.extend(_arc_line_crossings(target,other.start,other.end))
        elif isinstance(other, CurvedAxisWall):
            cuts.extend(_circle_crossings(target,other))
        else:
            t=_segment_crossing(target.start,target.end,other.start,other.end)
            if t is not None:cuts.append(t)
    for a,b in ordinary_lines:
        if isinstance(target,CurvedAxisWall):cuts.extend(_arc_line_crossings(target,a,b))
        else:
            t=_segment_crossing(target.start,target.end,a,b)
            if t is not None: cuts.append(t)
    cuts.sort()
    result=[]
    for t in cuts:
        if not result or abs(t-result[-1])>1e-7:
            result.append(t)
    return tuple(result)

def remaining_segments(target, pick, cuts):
    """Delete the interval under the cursor, not the other wall pieces."""
    if isinstance(target,CurvedAxisWall):
        t=_arc_position(target,pick)
        if t is None:raise ValueError('Seleccione un punto dentro del arco del muro')
    else:
        vx=target.end[0]-target.start[0];vy=target.end[1]-target.start[1]
        length2=vx*vx+vy*vy
        t=((pick[0]-target.start[0])*vx+(pick[1]-target.start[1])*vy)/length2
        t=min(1.,max(0.,t))
    boundaries=(0.,*cuts,1.)
    if len(boundaries)<=2:
        raise ValueError('Ningun limite cruza el eje del muro')
    # If the cursor is precisely on a cutter, reject rather than guessing side.
    if any(abs(t-c)<=1e-7 for c in cuts):
        raise ValueError('Seleccione el tramo a eliminar, lejos del punto de corte')
    remove=next((i for i,(lo,hi) in enumerate(zip(boundaries,boundaries[1:]))
                 if lo<=t<=hi),None)
    if remove is None:raise ValueError('Seleccione un tramo del muro')
    segments=[]
    for i,(lo,hi) in enumerate(zip(boundaries,boundaries[1:])):
        if i==remove or hi-lo<=1e-8:continue
        if isinstance(target,CurvedAxisWall):
            segments.append((target.start_angle+target.sweep*lo,target.sweep*(hi-lo)))
        else:
            p=lambda v:(target.start[0]+vx*v,target.start[1]+vy*v)
            segments.append((p(lo),p(hi)))
    return tuple(segments)


def _oblique_cap_skew(wall, point, ordinary_lines):
    """Get the exact end-cap inclination from the LINE responsible for TRIM.

    Both physical faces must meet the *finite* cutting segment.  Merely
    intersecting the centre axis is insufficient; guessing the inclination
    from a short line would create a wall outside the selected boundary.
    """
    dx=wall.end[0]-wall.start[0]
    dy=wall.end[1]-wall.start[1]
    length=math.hypot(dx,dy)
    ux,uy=dx/length,dy/length
    nx,ny=uy,-ux  # Positive face, same convention as AxisWall.quad().
    threshold=max(1e-7,1e-7*length)
    candidates=[]
    for a,b in ordinary_lines:
        vx,vy=b[0]-a[0],b[1]-a[1]
        denominator=_cross((ux,uy),(vx,vy))
        if abs(denominator)<1e-9*max(1.,math.hypot(vx,vy)):
            continue
        # The line must actually pass through this new axis endpoint.
        offset=(a[0]-point[0],a[1]-point[1])
        along=_cross(offset,(vx,vy))/denominator
        if abs(along)>threshold:
            continue
        tangent_parameters=[]
        half=wall.thickness/2
        for sign in (1.,-1.):
            face=(point[0]+sign*nx*half,point[1]+sign*ny*half)
            # c + t*v = face + s*u
            t=_cross((face[0]-a[0],face[1]-a[1]),(ux,uy))/_cross((vx,vy),(ux,uy))
            tangent_parameters.append(t)
        if not all(-1e-8<=t<=1.+1e-8 for t in tangent_parameters):
            continue
        positive=(point[0]+nx*half,point[1]+ny*half)
        skew=_cross((a[0]-positive[0],a[1]-positive[1]),(vx,vy))/denominator
        if math.isfinite(skew):
            candidates.append(skew)
    if len(candidates)!=1:
        # Ambiguous coincident cutters, or no cutter crossing both faces:
        # preserve the historic perpendicular cap instead of guessing.
        return 0.
    return candidates[0]


def straight_trim_caps(target, segments, ordinary_lines):
    """Oblique slopes for the two ends of each surviving straight wall.

    Retain an earlier oblique cap when TRIM changes only the opposite end.
    Newly introduced ends inherit their plane from the crossing CAD LINE.
    """
    if not isinstance(target,AxisWall):
        return None
    tolerance=max(1e-7,math.dist(target.start,target.end)*1e-7)
    def skew_for(point):
        if math.dist(point,target.start)<=tolerance:
            return target.start_skew
        if math.dist(point,target.end)<=tolerance:
            return target.end_skew
        return _oblique_cap_skew(target,point,ordinary_lines)
    return tuple((skew_for(a),skew_for(b)) for a,b in segments)

def _entity_cutters(doc, handles, target_id):
    """Return cutter wall IDs and ordinary LINEs from the TRIM edge set.

    None means Quick/all entities. A selected wall face represents its logical
    axis, never a segment of the generated approximation.
    """
    from .native_edit_selection import reference_background
    from .roomdetect import _visible

    projected=set(); ordinary=[]
    chosen=set(handles) if handles is not None else None
    for e in doc.modelspace().query('LINE'):
        if chosen is not None and e.dxf.handle not in chosen:continue
        if chosen is None and (not _visible(doc, e) or reference_background(e)):
            continue
        if is_axis_projection(e):
            ident=projection_wall_id(e)
            if ident and ident!=target_id:projected.add(ident)
        else:
            a=e.dxf.start;b=e.dxf.end
            ordinary.append(((a.x,a.y),(b.x,b.y)))
    # Arc cutters are always authoritative intelligent walls; ordinary ARC
    # boundaries are intentionally rejected until exact arc support exists.
    return projected,ordinary

def prepare_native_trim(doc, entity, pick, edges=None, *, include_caps=False):
    from .axis_scene_dxf import selected_axis_ids
    scene=read_scene(doc)
    ids=selected_axis_ids(scene,[entity]);
    if len(ids)!=1:raise ValueError('No se identifica un unico muro')
    target=scene.get(ids[0])
    others,lines=_entity_cutters(doc,edges,target.wall_id)
    selected=None if edges is None else others
    cuts=cutting_parameters(scene,target,lines,selected_wall_ids=selected)
    segments=remaining_segments(target,pick,cuts)
    if include_caps:
        return target.wall_id,segments,straight_trim_caps(target,segments,lines)
    return target.wall_id,segments
