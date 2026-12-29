# SPDX-License-Identifier: GPL-3.0-or-later
"""Section-only detail projection and depth clipping in metric coordinates."""
import math
from .planar_geometry import EPS, dot, sub, scale, intervals, subtract, rectangle_union, edges


def clip_segment_x(line, lo, hi):
    a,b=line; d=b[0]-a[0]
    if abs(d)<=EPS:
        return [line] if lo-EPS<=a[0]<=hi+EPS else []
    l,r=sorted(((lo-a[0])/d,(hi-a[0])/d));l=max(0.,l);r=min(1.,r)
    if r-l<=EPS:return []
    return [(tuple(a[i]+(b[i]-a[i])*l for i in (0,1)),tuple(a[i]+(b[i]-a[i])*r for i in (0,1)))]


def clip_forward(poly):
    """Clip a plan polygon in cut coordinates to the viewing half-plane."""
    out=[]
    for a,b in edges(tuple(poly)):
        ina=a[1]>=-EPS; inb=b[1]>=-EPS
        if ina:out.append((a[0],max(0.,a[1])))
        if ina!=inb:
            t=-a[1]/(b[1]-a[1]);out.append((a[0]+(b[0]-a[0])*t,0.))
    return tuple(out)


def front_edges(poly,key,face=False,pillar=False,circular=False):
    from .automatic_elevations import Edge
    for i,(p,q) in enumerate(edges(tuple(poly))):
        a,c=p;b,d=q
        if abs(b-a)<=EPS:continue
        if a>b:a,b,c,d=b,a,d,c
        yield Edge(a,b,-c,-d,key,face and i in (0,2),pillar,circular)


def visible_surface_line(line, surfaces, occluders, *, strict=1e-6, preserve_unsupported=False):
    """Clip a contour or detail using the depths of its supporting faces."""
    from .intelligent_stairs import clip_face, positive_range

    a, b = line
    if math.dist(a, b) <= EPS:
        return []
    masks = [hit for face in occluders if (hit := clip_face(a, b, face))]
    if not masks:
        return [line]
    covered = [(0., 1.)]
    unsupported = [(0., 1.)] if preserve_unsupported else []
    for face in surfaces:
        # Projected outlines are snapped to the section tolerance by
        # rectangle_union. Match them to their unsnapped supporting faces.
        hit = clip_face(a, b, face, margin=EPS)
        if hit is None:
            continue
        start, end, depth, slope = hit
        if preserve_unsupported:unsupported = subtract(unsupported, [(start, end)])
        hidden = []
        for left, right, nearer, nearer_slope in masks:
            hidden.extend(positive_range(max(start, left), min(end, right),
                                         nearer - depth - strict, nearer_slope - slope))
        covered = subtract(covered, subtract([(start, end)], hidden))
        if not covered:
            return [line]
    if preserve_unsupported:covered = subtract(covered, unsupported)
    dx, dz = sub(b, a)
    return [((a[0] + l*dx, a[1] + l*dz), (a[0] + r*dx, a[1] + r*dz))
            for l, r in subtract([(0., 1.)], covered)]


def railing_components(railings,f):
    """Return metric component solids, relative to the finished floor."""
    for rail,poly,low,high,kind in _local_railing_components(railings,f):
        yield rail,poly,low+rail.base_m,high+rail.base_m,kind


def _local_railing_components(railings,f):
    """Same mandatory/equidistant bays as elevations; metric plan solids.
    Glass and fine balusters are schematic, not constructive sizing.
    """
    from .railings import bays,glass_terminal,BALUSTER_SPACING,trim_torsion_ends,slat_paths,HANDRAIL_TUBE_M,handrail_supports
    railings=trim_torsion_ends(railings)
    from .intelligent_stairs import quad,add,mul,unit
    for rail in railings:
        if rail.kind=='listones':
            # Real 30x100 mm slats with 70 mm clear gaps, no posts or rails:
            # the generic bay model merged them into one solid panel, so
            # sections/elevations/isometrics showed only its outline.
            for ring,_closed in slat_paths(tuple(scale(p,f) for p in rail.points),1.):
                yield rail,tuple(ring),0.,rail.height_m,'frame'
    for rail in railings:
        if rail.kind!='pasamanos':continue
        # Tube at height_m and bracket solids back to the wall line.
        from dataclasses import replace as _replace
        metric=_replace(rail,points=tuple(scale(p,f) for p in rail.points))
        for a,b in zip(metric.points,metric.points[1:]):
            yield rail,quad(a,b,HANDRAIL_TUBE_M),rail.height_m-HANDRAIL_TUBE_M,rail.height_m,'frame'
        for p,q in handrail_supports(metric,1.):
            yield rail,quad(q,p,.02),rail.height_m-.18,rail.height_m-HANDRAIL_TUBE_M,'frame'
    for rail,p,q in bays(tuple(r for r in railings if r.kind not in ("peto","listones","pasamanos")),f):
        a,b=scale(p,f),scale(q,f);length=math.dist(a,b)
        if length<=EPS:continue
        u=unit(a,b);w=rail.width_m;h=rail.height_m
        rail_h=min(.03,h/5);lower=min(.06,h/4);high=h-rail_h;low=lower+rail_h
        start=glass_terminal(rail,p,EPS/f)
        end=glass_terminal(rail,q,EPS/f)
        outer_a=a if start else add(a,mul(u,-w/2))
        outer_b=b if end else add(b,mul(u,w/2))
        if (start or end) and length <= w*(int(start)+int(end))/2+w:
            yield rail,quad(outer_a,outer_b,w),0.,h,'frame'
            continue
        if start: a=add(a,mul(u,w/2))
        if end: b=add(b,mul(u,-w/2))
        post_top=h if rail.kind=='torsion' else high
        for v in (a,b):
            yield rail,quad(add(v,mul(u,-w/2)),add(v,mul(u,w/2)),w),0.,post_top,'frame'
        if rail.kind!='torsion':
            yield rail,quad(outer_a,outer_b,w),high,h,'frame'
        l,r=add(a,mul(u,w/2)),add(b,mul(u,-w/2))
        clear=length-w*(1+(int(start)+int(end))/2)
        if clear<=EPS:continue
        if rail.kind=='torsion':
            yield rail,quad(outer_a,outer_b,w),h,h,'rail'
            yield rail,quad(l,r,w),lower,lower,'rail'
        else:
            yield rail,quad(l,r,w),lower,low,'frame'
        if rail.kind=='cristal':
            yield rail,quad(l,r,min(w,.012)),low,high,'glass'
        elif rail.kind=='torsion':
            yield rail,quad(l,r,w),lower,h,'mesh'
        else:
            count=max(1,math.ceil(clear/BALUSTER_SPACING));fine=min(.01,w,clear/count/2)
            for k in range(1,count):
                v=add(l,mul(u,clear*k/count))
                yield rail,quad(add(v,mul(u,-fine/2)),add(v,mul(u,fine/2)),fine),low,high,'bar'


def rail_geometry(source,cut,f,base,spans=(),background=True,occluder_height=math.inf):
    from .automatic_elevations import _front_spans
    from .stair_railings import wall_faces
    cut_rects={};back_rects={};back_faces={}
    mesh_lines=[];mesh_faces=[]
    for rail,poly,low,high,kind in railing_components(source.railings,f):
        z,Z=base+low,base+high
        if kind=='rail':
            pp=tuple((x,y*cut.side) for x,y in (cut.xy(v) for v in poly))
            if max(y for x,y in pp)>EPS:
                x0=min(x for x,y in pp);x1=max(x for x,y in pp)
                mesh_lines.extend(clip_segment_x(((x0,z),(x1,z)),0.,cut.length))
                near=_front_spans(list(front_edges(clip_forward(pp),'railing')),EPS)
                mesh_faces.extend(wall_faces(near,z,z))
            continue
        if kind=='mesh':
            # Diagonal chain-link in the bay plane, projected to the cut.
            from .railings import mesh_segments,TORSION_MESH_M
            pp=tuple((x,y*cut.side) for x,y in (cut.xy(v) for v in poly))
            if max(y for x,y in pp)>EPS:
                near=_front_spans(list(front_edges(clip_forward(pp),'railing')),EPS)
                mesh_faces.extend(wall_faces(near,z,Z))
                x0=min(x for x,y in pp);x1=max(x for x,y in pp)
                if x1-x0>EPS:
                    for seg in mesh_segments(x0,x1,z,Z,TORSION_MESH_M):
                        mesh_lines.extend(clip_segment_x(seg,0.,cut.length))
            continue
        for a,b in intervals(cut,poly):
            cut_rects.setdefault(kind,[]).append((a,b,z,Z))
        if not background:
            continue
        pp=tuple((x,y*cut.side) for x,y in (cut.xy(v) for v in poly))
        if max(y for x,y in pp)<=EPS:
            continue
        near=_front_spans(list(front_edges(clip_forward(pp),'railing')),EPS)
        key=id(rail),kind
        for a,b,_ in near:
            back_rects.setdefault(key,[]).append((a,b,z,Z))
        back_faces.setdefault(key,[]).extend(wall_faces(near,z,Z))

    cuts=[r for kind,rs in cut_rects.items() if kind!='glass' for r in rs]
    detail=[line for rs in cut_rects.values() for line in rectangle_union(rs)]
    highest=max((Z for rectangles in back_rects.values() for _,_,_,Z in rectangles),default=base)
    wall_top=min(highest,base+occluder_height)
    wall_masks=tuple(wall_faces(spans,base,wall_top))
    back=[]
    for key,rectangles in back_rects.items():
        faces=back_faces[key]
        # Take the full profile first. Trimming rectangles at the wall or
        # view extents would close the profile with an invented end stroke.
        lines=[part for line in rectangle_union(rectangles)
               for visible in visible_surface_line(line,faces,wall_masks,strict=-EPS)
               for part in clip_segment_x(visible,0.,cut.length)]
        back.append((key[1],lines,faces))
    if mesh_lines:
        back.append(('mesh',mesh_lines,mesh_faces))
    return detail,back,cuts


def clip_outside(line,polygons,*,keep_shared_boundary=False):
    """Subtract convex opaque silhouettes from an arbitrary 2D line."""
    A,B=line;v=sub(B,A);hidden=[]
    for poly in polygons:
        if max(A[0],B[0])<min(p[0] for p in poly)-EPS or min(A[0],B[0])>max(p[0] for p in poly)+EPS or max(A[1],B[1])<min(p[1] for p in poly)-EPS or min(A[1],B[1])>max(p[1] for p in poly)+EPS:continue
        # Input convex polygons are CCW.
        lo,hi=0.,1.
        for p,q in edges(tuple(poly)):
            d=sub(q,p);length=math.hypot(*d)
            if length<=EPS:continue
            c=(d[0]*(A[1]-p[1])-d[1]*(A[0]-p[0]))/length
            slope=(d[0]*v[1]-d[1]*v[0])/length
            if abs(slope)<=EPS:
                if c < -EPS or (keep_shared_boundary and abs(c)<=EPS and dot(d,v)>0):
                    lo,hi=1.,0.;break
            elif slope>0:lo=max(lo,-c/slope)
            else:hi=min(hi,-c/slope)
            if hi-lo<=EPS:break
        if hi-lo>EPS:hidden.append((lo,hi))
    return [((A[0]+v[0]*a,A[1]+v[1]*a),(A[0]+v[0]*b,A[1]+v[1]*b)) for a,b in subtract([(0.,1.)],hidden) if math.hypot(*v)*(b-a)>EPS]
