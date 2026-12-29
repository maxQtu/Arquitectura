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
    """Return metric component solids, relative to the finished floor.

    Each component is (rail, poly, low, high, kind, tops): tops holds
    the top z at each axis end for sloped handrail tubes, else None.
    """
    for rail,poly,low,high,kind,tops in _local_railing_components(railings,f):
        yield (rail,poly,low+rail.base_m,high+rail.base_m,kind,
               None if tops is None else tuple(t+rail.base_m for t in tops))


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
                yield rail,tuple(ring),0.,rail.height_m,'frame',None
    for rail in railings:
        if rail.kind!='pasamanos':continue
        # Tube at height_m and bracket solids back to the wall line.
        from dataclasses import replace as _replace
        from .railings import handrail_profile, handrail_z_at
        metric=_replace(rail,points=tuple(scale(p,f) for p in rail.points))
        profile=handrail_profile(rail)
        for (a,b),(za,zb) in zip(zip(metric.points,metric.points[1:]),
                                 zip(profile,profile[1:])):
            # 'tube': poly is the axis quad (diameter wide); consumers draw
            # a round cylinder, sloped when the profile rises.
            tops=(rail.height_m+za,rail.height_m+zb)
            yield (rail,quad(a,b,HANDRAIL_TUBE_M),min(tops)-HANDRAIL_TUBE_M,
                   max(tops),'tube',tops)
        for p,q in handrail_supports(metric,1.):
            # 'bracket': poly runs wall point q to rail point p;
            # consumers draw one simple anchor tick.
            top=rail.height_m+handrail_z_at(rail,tuple(v/f for v in p))
            yield rail,quad(q,p,.02),top-.16,top,'bracket',(top,top)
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
            yield rail,quad(outer_a,outer_b,w),0.,h,'frame',None
            continue
        if start: a=add(a,mul(u,w/2))
        if end: b=add(b,mul(u,-w/2))
        post_top=h if rail.kind=='torsion' else high
        for v in (a,b):
            yield rail,quad(add(v,mul(u,-w/2)),add(v,mul(u,w/2)),w),0.,post_top,'frame',None
        if rail.kind!='torsion':
            yield rail,quad(outer_a,outer_b,w),high,h,'frame',None
        l,r=add(a,mul(u,w/2)),add(b,mul(u,-w/2))
        clear=length-w*(1+(int(start)+int(end))/2)
        if clear<=EPS:continue
        if rail.kind=='torsion':
            yield rail,quad(outer_a,outer_b,w),h,h,'rail',None
            yield rail,quad(l,r,w),lower,lower,'rail',None
        else:
            yield rail,quad(l,r,w),lower,low,'frame',None
        if rail.kind=='cristal':
            yield rail,quad(l,r,min(w,.012)),low,high,'glass',None
        elif rail.kind=='torsion':
            yield rail,quad(l,r,w),lower,h,'mesh',None
        else:
            count=max(1,math.ceil(clear/BALUSTER_SPACING));fine=min(.01,w,clear/count/2)
            for k in range(1,count):
                v=add(l,mul(u,clear*k/count))
                yield rail,quad(add(v,mul(u,-fine/2)),add(v,mul(u,fine/2)),fine),low,high,'bar',None


def rail_geometry(source,cut,f,base,spans=(),background=True,occluder_height=math.inf):
    from .automatic_elevations import _front_spans
    from .stair_railings import wall_faces
    cut_rects={};back_rects={};back_faces={}
    mesh_lines=[];mesh_faces=[];handrail=[];handrail_detail=[]
    for rail,poly,low,high,kind,tops in railing_components(source.railings,f):
        z,Z=base+low,base+high
        if kind=='rail':
            pp=tuple((x,y*cut.side) for x,y in (cut.xy(v) for v in poly))
            if max(y for x,y in pp)>EPS:
                x0=min(x for x,y in pp);x1=max(x for x,y in pp)
                mesh_lines.extend(clip_segment_x(((x0,z),(x1,z)),0.,cut.length))
                near=_front_spans(list(front_edges(clip_forward(pp),'railing',False)),EPS)
                mesh_faces.extend(wall_faces(near,z,z))
            continue
        if kind=='mesh':
            # Diagonal chain-link in the bay plane, projected to the cut.
            from .railings import mesh_segments,TORSION_MESH_M
            pp=tuple((x,y*cut.side) for x,y in (cut.xy(v) for v in poly))
            if max(y for x,y in pp)>EPS:
                near=_front_spans(list(front_edges(clip_forward(pp),'railing',False)),EPS)
                mesh_faces.extend(wall_faces(near,z,Z))
                x0=min(x for x,y in pp);x1=max(x for x,y in pp)
                if x1-x0>EPS:
                    for seg in mesh_segments(x0,x1,z,Z,TORSION_MESH_M):
                        mesh_lines.extend(clip_segment_x(seg,0.,cut.length))
            continue
        if kind in ('tube','bracket'):
            # Wall handrail: round tube + plate/diagonal bracket. The
            # generic rectangle union drew it square, with bracket slabs
            # hanging and ends crossing the wall in the section.
            axis=((poly[0][0]+poly[3][0])/2,(poly[0][1]+poly[3][1])/2),((poly[1][0]+poly[2][0])/2,(poly[1][1]+poly[2][1])/2)
            pp=tuple((x,y*cut.side) for x,y in (cut.xy(v) for v in axis))
            if kind=='tube':
                # Cut across the tube: a 4 cm circle, not a square.
                (x0,y0),(x1,y1)=pp
                ta,tb=(base+t for t in tops)
                if y0*y1<0:
                    t=y0/(y0-y1);xc=x0+(x1-x0)*t;r=.02;zc=ta+(tb-ta)*t-r
                    ring=[(xc+r*math.cos(k*math.tau/16),zc+r*math.sin(k*math.tau/16)) for k in range(16)]
                    handrail_detail.extend(part for seg in zip(ring,ring[1:]+ring[:1]) for part in clip_segment_x(seg,0.,cut.length))
                elif abs(y0)<=EPS and abs(y1)<=EPS:
                    for dy in (0.,-.04):
                        handrail_detail.extend(clip_segment_x(((x0,ta+dy),(x1,tb+dy)),0.,cut.length))
            if background and max(y for _x,y in pp)>EPS:
                handrail.append((kind,axis,pp,z,Z,tops))
            continue
        for a,b in intervals(cut,poly):
            cut_rects.setdefault(kind,[]).append((a,b,z,Z))
        if not background:
            continue
        pp=tuple((x,y*cut.side) for x,y in (cut.xy(v) for v in poly))
        if max(y for x,y in pp)<=EPS:
            continue
        near=_front_spans(list(front_edges(clip_forward(pp),'railing',False)),EPS)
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
    if handrail or handrail_detail:
        # Background profile of the round tube: top/bottom lines with
        # semicircular free ends and simple anchor ticks. Each tube or
        # bracket component is clipped with its OWN supporting face and
        # returned as its own entry: pooling every face let the handrail
        # behind a wall borrow the nearer handrail's face, so its cap
        # arcs and end-on circles showed through the wall in section.
        ends={}
        for kind,axis,pp,z,Z,tops in handrail:
            if kind=='tube':
                for pt in axis:ends[pt]=ends.get(pt,0)+1
        from .automatic_elevations import Edge
        from .railings import HANDRAIL_TUBE_M
        entries=[]
        # Nearer components first, so coincident silhouettes of the two
        # handrails on opposite wall faces are kept once, owned by the
        # nearer one; the farther copy is subtracted below.
        ordered=sorted(handrail,key=lambda item:min(y for _x,y in item[2]))
        for kind,axis,pp,z,Z,tops in ordered:
            (x0,y0),(x1,y1)=pp
            lo,hi=min(x0,x1),max(x0,x1)
            depth_lo=-y0 if x0<=x1 else -y1
            depth_hi=-y1 if x0<=x1 else -y0
            ta,tb=(base+t for t in tops)
            lines=[];faces=[]
            def add_face(lo,hi,depth_lo,depth_hi,z0,z1,faces=faces):
                # Supporting face for wall clipping, here and downstream
                # in sections.py, where these lines are clipped again
                # against the projected wall faces. A line with no
                # supporting face of its own collapses to a zero-length
                # point there: that is what erased every frontal bracket
                # in Alfonso's B-B section.
                if hi-lo>EPS and z1-z0>EPS:
                    e=Edge(lo,hi,depth_lo,depth_hi,'railing',False)
                    faces.extend(wall_faces([(lo,hi,e)],z0,z1))
            if kind=='tube':
                r=HANDRAIL_TUBE_M/2
                if hi-lo<=EPS:
                    # End-on leg: a circle only at a nearer FREE end.
                    # At a bend the tube turns into the longitudinal
                    # leg, whose silhouette already carries the outline;
                    # drawing the circle there put stray rings inside
                    # the tube profile.
                    near=0 if y0<=y1 else 1
                    if ends.get(axis[near],0)<=1:
                        top_pt=(ta,tb)[near];zc=top_pt-r
                        add_face(x0-r,x0+r,-min(y0,y1),-min(y0,y1),zc-r,zc+r)
                        ring=[(x0+r*math.cos(k*math.tau/16),
                               zc+r*math.sin(k*math.tau/16))
                              for k in range(16)]
                        lines.extend(zip(ring,ring[1:]+ring[:1]))
                else:
                    ext_lo=r if ends.get(axis[0] if x0<=x1 else axis[1],0)<=1 else 0.
                    ext_hi=r if ends.get(axis[1] if x0<=x1 else axis[0],0)<=1 else 0.
                    add_face(lo-ext_lo,hi+ext_hi,depth_lo,depth_hi,
                             min(ta,tb)-HANDRAIL_TUBE_M,max(ta,tb))
                    lines.append(((x0,ta),(x1,tb)))
                    lines.append(((x0,ta-HANDRAIL_TUBE_M),
                                  (x1,tb-HANDRAIL_TUBE_M)))
                    for pt,x,sign,top_pt in ((axis[0],x0,-1 if x0<x1 else 1,ta),
                                             (axis[1],x1,1 if x0<x1 else -1,tb)):
                        if ends.get(pt,0)>1:continue
                        arc=[(x+sign*r*math.sin(k*math.pi/8),
                              top_pt-r+r*math.cos(k*math.pi/8))
                             for k in range(9)]
                        lines.extend(zip(arc,arc[1:]))
            else:
                top=ta;bottom=top-.16
                add_face(x1-.01,x1+.01,-y1,-y1,bottom,top-HANDRAIL_TUBE_M)
                add_face(lo,hi,depth_lo,depth_hi,bottom,bottom+.02)
                lines.append(((x1,top-HANDRAIL_TUBE_M),(x1,bottom)))
                if hi-lo>EPS:
                    lines.append(((x1,bottom),(x0,bottom)))
            visible=[part for line in lines
                     for vis in visible_surface_line(line,faces,wall_masks,
                                                     strict=-EPS)
                     for part in clip_segment_x(vis,0.,cut.length)
                     if math.dist(*part)>EPS]
            if visible:
                entries.append((visible,faces))
        # Drop exact duplicates and the overlapping part of coincident
        # horizontals (the two wall faces project onto one silhouette),
        # keeping the nearer component's stroke and supporting face.
        seen=set();kept_ranges={}
        for visible,faces in entries:
            kept=[]
            for a,b in visible:
                key=tuple(sorted((tuple(round(v,9) for v in a),
                                  tuple(round(v,9) for v in b))))
                if key in seen:continue
                seen.add(key)
                if abs(a[1]-b[1])<=EPS and abs(a[0]-b[0])>EPS:
                    zz=round(a[1],9)
                    for l,r in subtract([(min(a[0],b[0]),max(a[0],b[0]))],
                                        kept_ranges.get(zz,[])):
                        kept.append(((l,a[1]),(r,a[1])))
                        kept_ranges.setdefault(zz,[]).append((l,r))
                else:
                    kept.append((a,b))
            if kept:
                back.append(('frame',kept,faces))
        detail=detail+[line for line in handrail_detail
                       if math.dist(*line)>EPS]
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
