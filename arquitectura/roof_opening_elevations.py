# SPDX-License-Identifier: GPL-3.0-or-later
"""Orthographic visibility of a perforated sloped roof (only physical edges).

A roof face is a plane over its plan polygon. In projected (x,z), solve its
near depth exactly, ignoring the voids. Split candidate edges at occluder
boundaries and at equal-depth events before deciding visibility. Gable and
shed end faces are opaque down to the eave datum.
"""
import math
from .roofs import _dot,_sub,_at,_edges,_contains,_area2
from .roof_openings import cuts,roof_net_segments


def trim_at_shunts(g,segments,shunts):
    """Cut roof edges at the actual plan footprint of a protruding shaft."""
    if not shunts:
        return segments
    eps=max(g.epsilon*8,1e-8)
    rings=tuple(polygon for polygon,_ in shunts)
    result=[]
    for p,q in segments:
        v=_sub(q,p)
        z,Z=g.height_at(p),g.height_at(q)
        stations=list(cuts(p,q,rings,eps))
        if abs(Z-z)>eps:
            crossings=((height-z)/(Z-z) for _,height in shunts)
            stations.extend(t for t in crossings if 0.<t<1.)
        stations.sort()
        for left,right in zip(stations,stations[1:]):
            a,b=_at(p,v,left),_at(p,v,right)
            if math.dist(a,b)<=eps:
                continue
            mid=(left+right)/2
            point,height=_at(p,v,mid),z+(Z-z)*mid
            if not any(height<top-eps and _contains(ring,point,eps,strict=True) for ring,top in shunts):
                result.append((a,b))
    return tuple(result)


def project_visible(g,a,b,*,surface_lines=None,vertical_faces=(),tile_depth=0.,extra_masks=()):
    """Project roof edges with depth clipping against roof faces and shafts."""
    length=math.dist(a,b)
    u=((b[0]-a[0])/length,(b[1]-a[1])/length); d=(u[1],-u[0])
    eps=max(g.epsilon*8,1e-8)
    def xy(p): return _dot(_sub(p,a),u),_dot(_sub(p,a),d)
    def project(p,z=None):
        x,y=xy(p); return (x,g.height_at(p) if z is None else z,y)
    def point(x,y): return _at(_at(a,u,x),d,y)
    segments=roof_net_segments(g) if surface_lines is None else surface_lines
    candidates=[(project(p),project(q)) for p,q in segments]
    occluders=[]; boundaries=[]
    # Roof planes; holes in fixed-direction roofs are checked at the exact
    # plan point, not merely by their projected bounding boxes.
    for face in g.faces:
        n=face.normal
        slope=g.face_slope(face)/100.
        nu,nd=_dot(n,u),_dot(n,d)
        z0=g.face_height(face,a)
        def z(p,face=face): return g.face_height(face,p)
        ring=tuple(project(p,z(p))[:2] for p in face.points)
        if abs(nd)<=1e-12 or abs(_area2(ring))<=eps*eps: continue
        def near(x,h,nu=nu,nd=nd,z0=z0,slope=slope): return ((h-z0)/slope-nu*x)/nd
        def opaque(x,h,y):
            return not any(_contains(hole,point(x,y),eps,strict=True) for hole in g.holes)
        occluders.append((ring,near,opaque,None)); boundaries.append(ring)
        if tile_depth:
            upper=tuple((x,h+tile_depth) for x,h in ring)
            def upper_near(x,h,near=near):
                return near(x,h-tile_depth)
            occluders.append((upper,upper_near,opaque,near))
            boundaries.append(upper)
        # Include projections of hole-edge segments on this particular plane.
        for h in g.holes:
            for p,q in _edges(h):
                ts=cuts(p,q,(face.points,),eps); v=_sub(q,p)
                for l,r in zip(ts,ts[1:]):
                    if not _contains(face.points,_at(p,v,(l+r)/2),eps): continue
                    p0,p1=_at(p,v,l),_at(p,v,r)
                    edge=(project(p0,z(p0))[:2],project(p1,z(p1))[:2])
                    boundaries.append(edge)
                    if tile_depth:
                        boundaries.append(tuple((x,h+tile_depth) for x,h in edge))
    # Close the outer gables down to the eave datum. Only the true corner
    # lines, roof profile and base are candidate edges; no artificial seams.
    for p,q in _edges(g.eaves):
        px,py=xy(p); qx,qy=xy(q)
        if surface_lines is None or tile_depth:
            candidates.append((project(p,0.),project(q,0.)))
            for t in (p,q):
                if g.height_at(t)>eps: candidates.append((project(t,0.),project(t)))
        if abs(qx-px)<=eps: continue
        ts=cuts(p,q,tuple(f.points for f in g.faces),eps); v=_sub(q,p)
        for l,r in zip(ts,ts[1:]):
            p0,p1=_at(p,v,l),_at(p,v,r); h0,h1=g.height_at(p0),g.height_at(p1)
            if max(h0,h1)<=eps: continue
            x0,y0=xy(p0); x1,y1=xy(p1)
            if abs(x1-x0)<=eps: continue
            ring=((x0,0.),(x1,0.),(x1,h1),(x0,h0))
            def near(x,h,x0=x0,x1=x1,y0=y0,y1=y1): return y0+(x-x0)*(y1-y0)/(x1-x0)
            occluders.append((ring,near,lambda x,h,y:True,None));boundaries.append(ring)
    if tile_depth:
        # The strips of tile at the eaves and hips close the space between the
        # two skins in projection. Their depth varies along the actual edge.
        for p,q in roof_net_segments(g):
            x0,h0,y0=project(p); x1,h1,y1=project(q)
            if abs(x1-x0)<=eps or max(h0,h1)<=eps:
                continue
            ring=((x0,h0),(x1,h1),(x1,h1+tile_depth),(x0,h0+tile_depth))
            def near(x,h,x0=x0,x1=x1,y0=y0,y1=y1):
                return y0+(x-x0)*(y1-y0)/(x1-x0)
            occluders.append((ring,near,lambda x,h,y:True,None))
            boundaries.append(ring)
    for polygon,top in vertical_faces:
        for p,q in _edges(polygon):
            x0,y0=xy(p);x1,y1=xy(q)
            if abs(x1-x0)<=eps:
                continue
            ring=((x0,0.),(x1,0.),(x1,top),(x0,top))
            def near(x,h,x0=x0,x1=x1,y0=y0,y1=y1): return y0+(x-x0)*(y1-y0)/(x1-x0)
            occluders.append((ring,near,lambda x,h,y:True,None));boundaries.append(ring)
    # Other roofs share the same projection, expressed in this roof's local
    # units. Their true near-depth planes clip the native candidate edges.
    for ring,origin,dep,gradient,bb,holes,nearest,structural in extra_masks:
        def near(x,h,origin=origin,dep=dep,gradient=gradient):
            return dep+(x-origin[0])*gradient[0]+(h-origin[1])*gradient[1]
        def opaque(x,h,y,holes=holes):
            return not any(_contains(hole,(x,h),eps,strict=True) for hole in holes)
        occluders.append((ring,near,opaque,None))
        boundaries.append(ring); boundaries.extend(holes)
    # Project and clip only the physical edge segments, preserving depth.
    out=[]
    for p,q in candidates:
        aa,bb=p[:2],q[:2]
        size=math.dist(aa,bb)
        if size<=eps: continue
        ts=list(cuts(aa,bb,boundaries,eps));v=_sub(bb,aa)
        y0,y1=p[2],q[2]
        active=[]
        for ring,near,opaque,support in occluders:
            if max(aa[0],bb[0])<min(t[0] for t in ring)-eps or min(aa[0],bb[0])>max(t[0] for t in ring)+eps: continue
            if support and abs(support(*aa)-y0)<=eps and abs(support(*bb)-y1)<=eps:
                continue
            active.append((ring,near,opaque))
            c0=near(*aa)-y0; c1=near(*bb)-y1
            if (c0<0<c1) or (c1<0<c0): ts.append(c0/(c0-c1))
        ts=sorted(set(ts));
        for l,r in zip(ts,ts[1:]):
            if (r-l)*size<=eps: continue
            m=(l+r)/2; x,z=_at(aa,v,m); depth=y0+(y1-y0)*m
            hidden=False
            for ring,near,opaque in active:
                if not _contains(ring,(x,z),eps): continue
                y=near(x,z)
                if y>depth+eps and opaque(x,z,y): hidden=True; break
            if not hidden: out.append((_at(aa,v,l),_at(aa,v,r)))
    return merge_projected_lines(out,eps)


def merge_projected_lines(lines,eps):
    """Merge collinear visible fragments in projection without closing gaps."""
    groups=[]
    for p,q in lines:
        vx,vy=_sub(q,p); span=math.hypot(vx,vy)
        if span<=eps: continue
        v=(vx/span,vy/span)
        if v[0]<-1e-10 or (abs(v[0])<=1e-10 and v[1]<0): v=(-v[0],-v[1])
        n=(-v[1],v[0]); c=_dot(n,p); lo,hi=sorted((_dot(v,p),_dot(v,q)))
        for vv,nn,cc,intervals in groups:
            if abs(_dot(nn,v))<=1e-8 and abs(cc-c)<=eps:
                intervals.append((lo,hi)); break
        else: groups.append((v,n,c,[(lo,hi)]))
    merged=[]
    for v,n,c,intervals in groups:
        spans=[]
        for lo,hi in sorted(intervals):
            if spans and lo<=spans[-1][1]+eps: spans[-1]=(spans[-1][0],max(hi,spans[-1][1]))
            else: spans.append((lo,hi))
        for lo,hi in spans:
            origin=(n[0]*c,n[1]*c); merged.append((_at(origin,v,lo),_at(origin,v,hi)))
    return tuple(merged)
