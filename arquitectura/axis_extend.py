# SPDX-License-Identifier: GPL-3.0-or-later
"""Native EXTEND of authoritative straight wall centerlines.

Cutter walls are taken from their persistent axes, not approximated faces.
The nearest valid boundary beyond the picked endpoint is used; ambiguous
and unsupported targets do not change the DXF document.
"""
from __future__ import annotations
import math
from .axis_walls import AxisWall, CurvedAxisWall
from .axis_scene_dxf import read_scene, selected_axis_ids
from .axis_trim import _entity_cutters, _cross

_EPS=1e-8

def _line_boundary_t(target, a, b):
    sx,sy=target.start;dx=target.end[0]-sx;dy=target.end[1]-sy
    ux,uy=b[0]-a[0],b[1]-a[1]
    denominator=_cross((dx,dy),(ux,uy))
    if abs(denominator)<=1e-10*max(math.hypot(dx,dy)*math.hypot(ux,uy),1e-12):
        return ()
    offset=(a[0]-sx,a[1]-sy)
    t=_cross(offset,(ux,uy))/denominator
    u=_cross(offset,(dx,dy))/denominator
    return (t,) if -_EPS<=u<=1+_EPS and math.isfinite(t) else ()

def _arc_boundary_t(target, curved):
    sx,sy=target.start;dx=target.end[0]-sx;dy=target.end[1]-sy
    x=sx-curved.center[0];y=sy-curved.center[1]
    aa=dx*dx+dy*dy;bb=2*(x*dx+y*dy);cc=x*x+y*y-curved.radius**2
    disc=bb*bb-4*aa*cc
    if disc<0:return ()
    roots=((-bb+math.sqrt(max(disc,0)))/(2*aa),(-bb-math.sqrt(max(disc,0)))/(2*aa))
    accepted=[]
    for t in roots:
        if not math.isfinite(t):continue
        angle=math.degrees(math.atan2(y+t*dy,x+t*dx))%360
        if (angle-curved.start_angle)%360<=curved.sweep+1e-7:
            accepted.append(t)
    return tuple(accepted)

def _arc_line_extension_angles(target, a, b):
    """Circle / finite line intersections, excluding tangential contacts."""
    dx=b[0]-a[0]; dy=b[1]-a[1]
    aa=dx*dx+dy*dy
    if aa<=_EPS*_EPS:return ()
    x=a[0]-target.center[0]; y=a[1]-target.center[1]
    bb=2*(x*dx+y*dy); cc=x*x+y*y-target.radius**2
    disc=bb*bb-4*aa*cc
    if disc<=1e-11*max(bb*bb,4*aa*abs(cc),1.):return ()
    angles=[]
    for u in ((-bb-math.sqrt(disc))/(2*aa),(-bb+math.sqrt(disc))/(2*aa)):
        if -_EPS<=u<=1+_EPS:
            angles.append(math.degrees(math.atan2(y+u*dy,x+u*dx))%360)
    return tuple(angles)


def _arc_arc_extension_angles(target, other):
    """Full target circle vs finite cutter arc, including angle wrap."""
    x=other.center[0]-target.center[0];y=other.center[1]-target.center[1]
    distance=math.hypot(x,y);r=target.radius;R=other.radius
    if distance<=_EPS or distance>=r+R-_EPS or distance<=abs(r-R)+_EPS:return ()
    along=(r*r-R*R+distance*distance)/(2*distance)
    h2=r*r-along*along
    if h2<=_EPS*_EPS:return ()
    h=math.sqrt(h2);ux=x/distance;uy=y/distance
    result=[]
    for sign in (-1,1):
        px=target.center[0]+along*ux-sign*h*uy
        py=target.center[1]+along*uy+sign*h*ux
        other_angle=math.degrees(math.atan2(py-other.center[1],px-other.center[0]))%360
        if (other_angle-other.start_angle)%360<=other.sweep+1e-7:
            result.append(math.degrees(math.atan2(py-target.center[1],px-target.center[0]))%360)
    return tuple(result)


def _extend_curved_axis(scene, target, pick, ordinary_lines, selected_wall_ids):
    from .axis_trim import _arc_line_crossings  # Existing exact finite-arc intersection conventions.
    selected=None if selected_wall_ids is None else set(selected_wall_ids)
    angles=[]
    for other in scene.walls:
        if other.wall_id==target.wall_id or (selected is not None and other.wall_id not in selected):continue
        if isinstance(other,CurvedAxisWall):
            angles.extend(_arc_arc_extension_angles(target,other))
        else:
            angles.extend(_arc_line_extension_angles(target,other.start,other.end))
    for a,b in ordinary_lines:
        angles.extend(_arc_line_extension_angles(target,a,b))
    if not all(math.isfinite(float(v)) for v in pick[:2]):
        raise ValueError('Punto de seleccion no valido')
    pick_angle=math.degrees(math.atan2(pick[1]-target.center[1],pick[0]-target.center[0]))%360
    position=(pick_angle-target.start_angle)%360
    # Project click onto the nearest endpoint when the rendered face deviates
    # slightly from the exact axis, including arcs crossing the 0-degree ray.
    dist_start=min(position,360-position)
    dist_end=min(abs(position-target.sweep),360-abs(position-target.sweep))
    extend_start=dist_start<dist_end
    if abs(dist_start-dist_end)<=1e-7:
        raise ValueError('Extremo curvo ambiguo: seleccione mas cerca de un extremo')
    remaining=360-target.sweep
    # Only intersections outside the original arc are candidates. The new
    # sweep must stay strictly below one complete turn.
    outside=[]
    for angle in angles:
        delta=(angle-target.start_angle)%360
        if target.sweep+1e-7 < delta < 360-1e-7:
            outside.append(delta)
    if not outside:
        raise ValueError('Ningun limite valido mas alla del extremo del arco')
    if extend_start:
        # CCW start moves backwards: largest delta is closest to old start.
        chosen=max(outside)
        extension=360-chosen
        new_start=(target.start_angle-extension)%360
        new_sweep=target.sweep+extension
    else:
        chosen=min(outside)
        new_start=target.start_angle
        new_sweep=chosen
    if not 0<new_sweep<360-1e-7 or new_sweep-target.sweep<=1e-7:
        raise ValueError('Alargamiento de arco no valido')
    return new_start,new_sweep


def extend_axis(scene,target,pick, ordinary_lines=(), *, selected_wall_ids=None):
    if isinstance(target,CurvedAxisWall):
        return _extend_curved_axis(scene,target,pick,ordinary_lines,selected_wall_ids)
    if not isinstance(target,AxisWall):
        raise ValueError('Tipo de muro no soportado')
    if not all(math.isfinite(float(v)) for v in pick[:2]):
        raise ValueError('Punto de seleccion no valido')
    dx=target.end[0]-target.start[0];dy=target.end[1]-target.start[1]
    length2=dx*dx+dy*dy
    t_pick=((pick[0]-target.start[0])*dx+(pick[1]-target.start[1])*dy)/length2
    # Like native EXTEND, choose the end nearest to the pick.
    extend_start=t_pick<0.5
    selected=None if selected_wall_ids is None else set(selected_wall_ids)
    boundaries=[]
    for other in scene.walls:
        if other.wall_id==target.wall_id or (selected is not None and other.wall_id not in selected):continue
        if isinstance(other,CurvedAxisWall):boundaries.extend(_arc_boundary_t(target,other))
        else:boundaries.extend(_line_boundary_t(target,other.start,other.end))
    for a,b in ordinary_lines:
        boundaries.extend(_line_boundary_t(target,a,b))
    if extend_start:
        candidates=[t for t in boundaries if t < -_EPS]
        if not candidates:raise ValueError('Ningun limite valido mas alla del inicio del muro')
        t=max(candidates)
        return ((target.start[0]+t*dx,target.start[1]+t*dy),target.end)
    candidates=[t for t in boundaries if t > 1+_EPS]
    if not candidates:raise ValueError('Ningun limite valido mas alla del final del muro')
    t=min(candidates)
    return (target.start,(target.start[0]+t*dx,target.start[1]+t*dy))

def prepare_native_extend(doc,entity,pick,edges=None):
    scene=read_scene(doc)
    ids=selected_axis_ids(scene,[entity])
    if len(ids)!=1:raise ValueError('No se identifica un unico muro')
    target=scene.get(ids[0])
    if not isinstance(target,(AxisWall,CurvedAxisWall)):
        raise ValueError('Tipo de muro no soportado')
    chosen,ordinary=_entity_cutters(doc,edges,target.wall_id)
    selected=None if edges is None else chosen
    start,end=extend_axis(scene,target,pick,ordinary,selected_wall_ids=selected)
    return target.wall_id,start,end
