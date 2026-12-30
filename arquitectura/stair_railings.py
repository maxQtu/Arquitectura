# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional type railing attached to the intelligent stair block.
All vertical properties are metric. Plan side is relative to ascent.
"""
import math
from .intelligent_stairs import add,sub,mul,dot,unit,quad,face,clip_face,positive_range,riser_count
from .planar_geometry import EPS,merge,subtract,intervals
from .railings import BALUSTER_SPACING,plan_segments

POST_WIDTH_M = .05
GLASS_THICKNESS_M = .012
RAILING_KINDS = (('Barrotes','tipo'),('Cristal','cristal'))


def sides(value):
    if value not in ('none','left','right','both'):raise ValueError('Lado de barandilla no valido.')
    return {'none':(),'left':(1,),'right':(-1,),'both':(1,-1)}[value]


def railing_code(side, kind):
    sides(side)
    if kind not in ('tipo','cristal'):
        raise ValueError('Tipo de barandilla no válido.')
    return 'cristal:'+side if kind=='cristal' else side


def decode_railing(value):
    kind='cristal' if value.startswith('cristal:') else 'tipo'
    side=value.partition(':')[2] if kind=='cristal' else value
    sides(side)
    return side,kind


def railing_kind_combo(parent, kind='tipo'):
    from PySide6.QtWidgets import QComboBox

    control=QComboBox(parent)
    for label,value in RAILING_KINDS:
        control.addItem(label,value)
    control.setCurrentIndex(control.findData(kind))
    return control


def offset_path(points,offset):
    dirs=[unit(a,b) for a,b in zip(points,points[1:])]
    out=[]
    for i,p in enumerate(points):
        a=dirs[max(0,i-1)];b=dirs[min(i,len(dirs)-1)]
        den=1+dot(a,b)
        if den<=1e-6:raise ValueError('No se puede rematar un giro de 180 grados.')
        n=(-a[1]-b[1],a[0]+b[0]);out.append(add(p,mul(n,offset/den)))
    return tuple(out)


def offset_path_widths(points,offsets):
    """Offset polyline with a different offset per leg (miter joins)."""
    dirs=[unit(a,b) for a,b in zip(points,points[1:])]
    lines=[]
    for (a,b),u,off in zip(zip(points,points[1:]),dirs,offsets):
        n=(-u[1],u[0]); lines.append((add(a,mul(n,off)),u))
    out=[]
    for i,p in enumerate(points):
        if i==0:
            a,u=lines[0]; out.append(a); continue
        if i==len(points)-1:
            a,u=lines[-1]; out.append(add(a,mul(u,math.dist(points[-2],p)))); continue
        (a,u),(b,v)=lines[i-1],lines[i]
        det=u[0]*v[1]-u[1]*v[0]
        if abs(det)<1e-12:
            out.append(b); continue
        t=((b[0]-a[0])*v[1]-(b[1]-a[1])*v[0])/det
        out.append(add(a,mul(u,t)))
    return tuple(out)


def plan_lines(segments,width,factor,side,*,divided=False,route_widths=None,route_offsets=None):
    if not sides(side):return ()
    route=[(a,b) for a,b,c in segments if c==1][:-3]
    if not route:return ()
    points=(route[0][0],)+tuple(b for a,b in route)
    w=min(POST_WIDTH_M/factor,width)
    inset=min(w,width/4) if divided else w/2
    # Existing stair outlines may already contain part of the rail edge.
    # Only append uncovered portions, so coincident LINEs are not duplicated.
    out=[];tol=1e-6/factor
    for s in sides(side):
        if route_offsets:
            offsets=[(lo-inset) if s>0 else -(ro-inset) for lo,ro in route_offsets]
            path=offset_path_widths(points,offsets)
        elif route_widths:
            offsets=[s*(rw/2-inset) for rw in route_widths]
            path=offset_path_widths(points,offsets)
        else:
            path=offset_path(points,s*(width/2-inset))
        for a,b in plan_segments(path,w):
            L=math.dist(a,b)
            if L<=tol:continue
            u=unit(a,b);n=(-u[1],u[0]);covered=[]
            for p,q,c in (*segments,*out):
                if c!=153 or max(abs(dot(sub(p,a),n)),abs(dot(sub(q,a),n)))>tol:continue
                covered.append(tuple(sorted((dot(sub(p,a),u),dot(sub(q,a),u)))))
            for l,r in subtract([(0.,L)],covered):
                if r-l>tol:out.append((add(a,mul(u,l)),add(a,mul(u,r)),153))
    return tuple(out)


def plan_accessories(segments,width,factor,railing_side,handrail_side,*,divided=False,route_widths=None,route_offsets=None):
    """Use a single plan symbol where both accessories occupy the same side."""
    from .handrails import stair_plan

    rail=plan_lines(segments,width,factor,railing_side,divided=divided,route_widths=route_widths,route_offsets=route_offsets)
    remaining=set(sides(handrail_side))-set(sides(railing_side))
    hand_side={frozenset():'none',frozenset({1}):'left',frozenset({-1}):'right',
               frozenset({1,-1}):'both'}[frozenset(remaining)]
    return rail+stair_plan(segments,width,factor,hand_side,route_widths=route_widths,route_offsets=route_offsets)


def paths(stair,f,base,rise,*,side=None,inset_m=None):
    for points,levels,width,_ in _paths(stair,f,base,rise,side=side,inset_m=inset_m):
        yield points,levels,width


def _paths(stair,f,base,rise,*,side=None,inset_m=None):
    """Ordered path split at each flight/landing boundary. Heights follow
    the same cumulative riser counts as the stair section. Offset in block
    coordinates before applying the INSERT transformation (incl. mirrors).
    """
    rise=stair.rise_m or rise
    side=stair.railing_side if side is None else side
    if rise<=0 or not sides(side):return
    h=rise/riser_count(stair)
    points, levels, turns = [], [], {}
    segment_offsets=[]
    step = 0
    route_off=stair.route_offsets()

    def extend(point, start, end, offsets=None):
        if not points:
            points.append(point)
        elif math.dist(points[-1],point)>1e-10:
            points.append(point)
            levels.append((start,end))
            segment_offsets.append(offsets or (stair.width/2,stair.width/2))

    from .stair_winders import division_count, model_landings
    patterns = (stair.landing_pattern,stair.exit_landing_pattern)
    landings=model_landings(stair) if stair.landing_pattern is not None else ()
    for i,(a,b,n,leg) in enumerate(stair.flights):
        landing = base+step*h
        if i and patterns[i-1] is not None:
            extra = (division_count(patterns[i-1])-1+int(n==0))*h
            start = landing+int(n==0)*h-extra
            begin=len(points)-1
            for k in range(stair.flights[i-1][3],leg):
                extend(stair.route[k][1],start,start,route_off[k])
            extend(a,start,start+extra,stair.offsets_for(i))
            turns[begin]=(len(points)-1,landings[i-1][0],start,start+extra,i-1)
        elif i:
            previous_leg=stair.flights[i-1][3]
            for k in range(previous_leg,leg):
                extend(stair.route[k][1],landing,landing,route_off[k])
        extend(a,landing,landing,stair.offsets_for(i))
        step+=n+1
        # The next landing starts one riser after this flight's last nosing.
        extend(b,landing+h,base+step*h,stair.offsets_for(i))
        if i<len(patterns) and patterns[i] is not None:
            step += division_count(patterns[i])-1

    a,b=stair.flights[0][:2]
    scale=math.dist(stair.point(a),stair.point(b))*f/math.dist(a,b)
    if scale<=EPS:return
    width=min(POST_WIDTH_M/scale,stair.width)
    if inset_m is None:
        inset=min(width,stair.width/4) if any(p not in (None,'one') for p in patterns) else width/2
    else:
        inset=min(stair.width/2,inset_m/scale)
    for sign in sides(side):
        offsets=[(lo-inset) if sign>0 else -(ro-inset) for lo,ro in segment_offsets]
        local=offset_path_widths(tuple(points),offsets)
        route=[local[0]]
        grades=[]; turn_joints=set(); turn_starts=set(); turn_segments={}; i=0
        while i<len(levels):
            if i in turns:
                end,rays,z,Z,turn=turns[i]
                pieces=_turn_profile(local[i:end+1],rays,z,Z,h)
                if rays:
                    turn_starts.add(len(grades))
                    stop=len(grades)+len(pieces)
                    turn_joints.update(range(len(grades)+1,stop))
                    turn_segments[turn]=range(len(grades),stop)
                i=end
            else:
                pieces=((local[i+1],levels[i]),)
                i+=1
            for point,grade in pieces:
                route.append(point)
                grades.append(grade)
        metric=tuple(mul(stair.point(v),f) for v in route)
        yield metric,tuple(grades),min(POST_WIDTH_M,stair.width*scale/2),(turn_starts,turn_joints,turn_segments)


def _turn_profile(points,rays,low,high,riser):
    """Set the rake from nosing heights at the actual rail-side crossings."""
    from bisect import bisect_right
    from itertools import accumulate
    from .railings import _intersection

    lengths=tuple(math.dist(a,b) for a,b in zip(points,points[1:]))
    stations=tuple(accumulate(lengths,initial=0.))
    knots=[(0.,low),(stations[-1],high)]
    tol=stations[-1]*1e-8
    for j,(c,d) in enumerate(rays,1):
        hits=[s+t*length for a,b,s,length in zip(points,points[1:],stations,lengths)
              for t in _intersection(a,b,c,d,tol)[0]]
        if hits and tol<min(hits)<stations[-1]-tol:
            knots.append((min(hits),low+j*riser))
    knots.sort()
    breaks=sorted({*stations,*(s for s,_ in knots)})
    result=[]; start=low
    for l,r in zip(breaks,breaks[1:]):
        if r-l<=tol:
            continue
        i=min(len(lengths)-1,bisect_right(stations,(l+r)/2)-1)
        j=min(len(knots)-2,bisect_right(knots,(r,math.inf))-1)
        x,z=knots[j]; X,Z=knots[j+1]
        stop=z+(Z-z)*(r-x)/(X-x)
        point=add(points[i],mul(sub(points[i+1],points[i]),(r-stations[i])/lengths[i]))
        result.append((point,(start,stop)))
        start=stop
    return tuple(result)


def _section_turn_runs(points,segments,cut,landing,width):
    """Find continuous landing rails seen lengthwise in the cutting plane."""
    stations=[cut.xy(point) for point in points]
    runs=[]
    for i in segments:
        x,y=stations[i]
        X,Y=stations[i+1]
        if abs(Y-y)>EPS or abs(X-x)<=EPS or y*cut.side<-width/2-EPS:
            continue
        if runs and runs[-1][-1]+1==i:
            runs[-1].append(i)
        else:
            runs.append([i])
    start,end=landing.strips[0][0],landing.strips[-1][1]
    for run in runs:
        a,b=sorted((stations[run[0]][0],stations[run[-1]+1][0]))
        if min(b,end)-max(a,start)>=.8*max(b-a,end-start):
            yield run,a,b,stations[run[0]][1]


def _section_turn_components(cut,landing,start,end,offset,width,height,cap):
    """One upper rail with a horizontal lower rail on each cut tread."""
    strips=landing.strips
    left,right=strips[0][4],strips[-1][4]
    rising=left<right
    low,high=sorted((left,right))
    # A two-part quarter turn is level. For further divisions the railing
    # stays level to the last riser, then rises to meet the outgoing flight.
    knee=None
    if not landing.returns and len(strips)>2:
        knee=strips[-1][0] if rising else strips[0][1]
        knee=max(start,min(end,knee))
        low=strips[-2][4] if rising else strips[1][4]

    def upper(x):
        if landing.returns:
            t=(x-start)/(end-start)
            return (left+(right-left)*t)+height
        if knee is None:
            return high+height
        distance=x-knee if rising else knee-x
        run=end-knee if rising else knee-start
        return low+height+(high-low)*max(0.,distance)/run if run>EPS else low+height

    def point(x):
        return add(cut.point(x),mul(cut.n,offset))

    def prism(a,b,low_a,low_b,high_a,high_b,ends=False):
        return (quad(point(a),point(b),width),(low_a,low_b,low_b,low_a),
                (high_a,high_b,high_b,high_a),ends,ends)

    stations=(start,knee,end) if knee is not None and start+EPS<knee<end-EPS else (start,end)
    solids=[prism(a,b,upper(a)-cap,upper(b)-cap,upper(a),upper(b))
            for a,b in zip(stations,stations[1:])]
    bars=[]
    post_width=min(width,(end-start)/4)
    for a,b,z in ((start,start+post_width,left),(end-post_width,end,right)):
        foot=min(z,upper(a)-cap,upper(b)-cap)
        solids.append(prism(a,b,foot,foot,upper(a),upper(b),True))
    clearance=min(.05,height/4)
    for i,(a,b,_,_,z) in enumerate(strips):
        a=start if i==0 else max(a,start)
        b=end if i+1==len(strips) else min(b,end)
        if b-a<=EPS:
            continue
        inset=min(width,(b-a)/4)
        a+=inset if i else post_width
        b-=inset if i+1<len(strips) else post_width
        if b-a<=EPS:
            continue
        lower=z+clearance
        solids.append(prism(a,b,lower,lower,lower+cap,lower+cap,True))
        count=math.ceil((b-a)/BALUSTER_SPACING)
        for j in range(count+1):
            x=a+(b-a)*j/count
            if upper(x)-cap>lower+cap:
                bars.append(((*point(x),lower+cap),(*point(x),upper(x)-cap)))
    return solids,bars


def components(stair,f,base,rise,*,cut=None,landing_cuts=None):
    """Straight raked profiles, horizontal landing profiles and vertical posts."""
    from .intelligent_stairs import panels
    from .roofs import _contains

    walking=[(tuple(mul(p,f) for p in poly),z) for poly,z,_ in panels(stair,base,rise)]
    height=stair.railing_height_m; cap=min(.03,height/5); lower=min(.06,height/4)
    for points,levels,width,(turn_starts,turn_joints,turn_segments) in _paths(stair,f,base,rise):
        left=offset_path(points,width/2)
        right=offset_path(points,-width/2)
        if stair.railing_kind=='cristal':
            glass=min(width,GLASS_THICKNESS_M)
            panel_left=offset_path(points,glass/2)
            panel_right=offset_path(points,-glass/2)
            solids=[]
            for i,(z,Z) in enumerate(levels):
                pitch=(z,Z,Z,z)
                frame=(left[i],left[i+1],right[i+1],right[i])
                pane=(panel_left[i],panel_left[i+1],panel_right[i+1],panel_right[i])
                for poly,lo,hi in ((frame,lower,lower+cap),(pane,lower+cap,height-cap),
                                   (frame,height-cap,height)):
                    pane_joint=poly is pane
                    solids.append((poly,tuple(v+lo for v in pitch),tuple(v+hi for v in pitch),
                                   pane_joint or i not in turn_joints,
                                   pane_joint or i+1 not in turn_joints))
            yield solids,()
            continue
        solids=[];posts=[];bars=[];replaced=set()
        if cut is not None and landing_cuts:
            for turn,landing in landing_cuts.items():
                for run,a,b,offset in _section_turn_runs(points,turn_segments.get(turn,()),cut,landing,width):
                    rails,balusters=_section_turn_components(cut,landing,a,b,offset,width,height,cap)
                    solids.extend(rails)
                    bars.extend(balusters)
                    replaced.update(run)
        for i,(a,b,(z,Z)) in enumerate(zip(points,points[1:],levels)):
            if i in replaced:
                continue
            first=i==0
            last=i+1==len(levels)
            length=math.dist(a,b)
            bays=max(1,math.ceil((length-1e-9)/2.))
            bay=length/bays
            u=unit(a,b)
            slope=(Z-z)/length
            incoming_rake=i>0 and levels[i-1][1]>levels[i-1][0]
            at_turn=i in turn_starts or i in turn_joints
            corner_support=(i in turn_joints and length>2*width and math.dist(points[i-1],a)>2*width
                            and abs(dot(unit(points[i-1],a),u))<.99999)
            start_post=i not in turn_joints or corner_support
            anchored=(first or slope>0. or incoming_rake) and start_post
            # On a flight the first post occupies the first 5 cm of the
            # tread. At its upper edge the next post belongs to the landing.
            if anchored and not at_turn and width<length-EPS:
                start=add(a,mul(u,width))
                normal=mul((-u[1],u[0]),width/2)
                polygon=(add(start,normal),left[i+1],right[i+1],sub(start,normal))
                pitch=(z+slope*width,Z,Z,z+slope*width)
            else:
                polygon=(left[i],left[i+1],right[i+1],right[i])
                pitch=(z,Z,Z,z)
            if at_turn or not anchored or width<length-EPS:
                for low,high in ((height-cap,height),(lower,lower+cap)):
                    solids.append((polygon,tuple(v+low for v in pitch),
                                   tuple(v+high for v in pitch),False,False))

            # Anchor the outer face to the nosing, using the full post
            # section. The upper terminal post is on the landing side.
            for j in range(bays+int(last)):
                if j==0 and not start_post:
                    continue
                distance=length if j==bays else j*bay
                point=add(a,mul(u,distance))
                level=z+distance*slope
                previous=levels[i-1][1] if i and j==0 else level
                junction=i>0 and j==0
                terminal=last and j==bays
                at_edge=(anchored and j==0) or terminal
                back=0. if at_edge else -width/2
                forward=(width if terminal else min(width,length)) if at_edge else width/2
                top=max(level,previous)+height
                if at_edge:
                    top0=top
                    top1=top+(0. if terminal else forward*slope)
                else:
                    top-=cap/2
                    top0=top+(0. if junction else back*slope)
                    top1=top+(0. if junction else forward*slope)
                foot=min(level,previous) if at_edge else max((v for poly,v in walking if _contains(poly,point,EPS)),default=level)
                if junction and not at_edge:
                    foot=min(foot,level,previous)
                foot=min(foot,top0-cap,top1-cap)
                post=quad(add(point,mul(u,back)),add(point,mul(u,forward)),width)
                if junction and at_edge:
                    # Match the miter of the arriving profile. An ordinary
                    # square start leaves its inner corner unsupported.
                    post=(left[i],post[1],post[2],right[i])
                posts.append((post,(foot,)*4,(top0,top1,top1,top0),True,True))

            next_rake=not last and levels[i+1][1]>levels[i+1][0]
            end_anchored=last or slope>0. or next_rake
            for j in range(bays):
                start=j*bay+(0. if j==0 and not start_post else width if j==0 and anchored else width/2)
                end=(j+1)*bay-(0. if j+1==bays and end_anchored else width/2)
                count=math.ceil((end-start)/BALUSTER_SPACING)
                for k in range(1,count):
                    distance=start+(end-start)*k/count
                    point=add(a,mul(u,distance))
                    level=z+distance*slope
                    bars.append(((*point,level+lower+cap),(*point,level+height-cap)))
        yield solids+posts,bars


def draw_prism(drawing, ring, bottom, top, structural=True, ends=(True, True)):
    high = tuple((*p, z) for p, z in zip(ring, top))
    low = tuple((*p, z) for p, z in zip(ring, bottom))
    drawing.surface(high, structural=structural)
    drawing.surface(low, structural=structural)
    for i in range(len(ring)):
        j = (i + 1) % len(ring)
        drawing.surface((high[i], high[j], low[j], low[i]), structural=structural)
        if len(ring)!=4 or i not in (1, 3) or ends[0 if i == 3 else 1]:
            drawing.line(high[i], high[j], joint=structural)
            drawing.line(low[i], low[j], joint=structural)
        if len(ring)!=4 or ends[0 if i in (0, 3) else 1]:
            drawing.line(high[i], low[i], joint=structural)


def draw_components(drawing, groups):
    with drawing.accessory('railing'):
        for solids, bars in groups:
            for ring, low, high, start, end in solids:
                draw_prism(drawing, ring, low, high, False, (start, end))
            for a, b in bars:
                drawing.line(a, b)


def prism_faces(top,bottom):
    sides = zip(top, top[1:] + top[:1], bottom[1:] + bottom[:1], bottom)
    for verts in (top, bottom, *sides):
        F=face(verts)
        if F:yield F


def clip_prism(top,bottom):
    """Keep the part of a prism behind the section plane (depth <= 0)."""
    if min(p[1] for p in top)>=-EPS:
        return (),()
    clipped_top=[];clipped_bottom=[]
    for i,a in enumerate(top):
        j=(i+1)%len(top);b=top[j]
        if a[1]<=0.:
            clipped_top.append(a)
            clipped_bottom.append(bottom[i])
        if a[1]*b[1]<0.:
            t=a[1]/(a[1]-b[1])
            x=a[0]+t*(b[0]-a[0])
            clipped_top.append((x,0.,a[2]+t*(b[2]-a[2])))
            p,q=bottom[i],bottom[j]
            clipped_bottom.append((x,0.,p[2]+t*(q[2]-p[2])))
    return tuple(clipped_top),tuple(clipped_bottom)


def wall_faces(spans,z,Z,scale=1.):
    if Z - z <= EPS:
        return
    for a,b,e in spans:
        F=face(((a*scale,e.depth(a)*scale,z),(b*scale,e.depth(b)*scale,z),(b*scale,e.depth(b)*scale,Z),(a*scale,e.depth(a)*scale,Z)))
        if F:yield F


def visible_line(P,Q,faces,strict=1e-6,*,flush_faces=()):
    A=(P[0],P[2]);B=(Q[0],Q[2])
    if math.dist(A,B)<=EPS:return []
    hidden=[]
    for F in faces:
        hit=clip_face(A,B,F)
        if hit:
            a,b,y,dy=hit
            hidden.extend(positive_range(a,b,y-P[1]-strict,dy-(Q[1]-P[1])))
    # A coplanar member can bury the edge of another member at a joint.
    # Only its interior covers that edge; touching outlines stay visible.
    for F in flush_faces:
        hit=clip_face(A,B,F,margin=-EPS)
        if hit:
            a,b,y,dy=hit
            hidden.extend(positive_range(a,b,y-P[1]+EPS,dy-(Q[1]-P[1])))
    return [((A[0]+(B[0]-A[0])*a,A[1]+(B[1]-A[1])*a),(A[0]+(B[0]-A[0])*b,A[1]+(B[1]-A[1])*b)) for a,b in subtract([(0.,1.)],hidden)]


def cut_profile(cut,poly,lower,upper,ranges):
    a,b,c,d=poly
    first=unit(d,a);last=unit(b,c)

    def heights(t):
        p=cut.point(t)
        l=abs((p[0]-a[0])*first[1]-(p[1]-a[1])*first[0])
        r=abs((p[0]-b[0])*last[1]-(p[1]-b[1])*last[0])
        w=l/(l+r) if l+r>EPS else 0.
        return tuple(v[0]+w*(v[1]-v[0]) for v in (lower,upper))

    for l,r in ranges:
        z,Z=heights(l);low,high=heights(r)
        yield ((l,z),(r,low),(r,high),(l,Z))


def cut_profile_faces(profiles):
    for outline in profiles:
        surface=face(tuple((x,0.,z) for x,z in outline))
        if surface:
            yield surface


def section_masks(railing,transform,cut=None):
    """Occluding faces of the solid part of a stair railing behind the cut."""
    faces=[]
    for solids,_ in railing:
        for poly,lower,upper,_,_ in solids:
            top=tuple(transform(p,z) for p,z in zip(poly,upper))
            bottom=tuple(transform(p,z) for p,z in zip(poly,lower))
            top,bottom=clip_prism(top,bottom)
            if top:
                faces.extend(prism_faces(top,bottom))
            elif cut is not None:
                # A face exactly on the section plane can belong to a
                # member on the discarded side and still be sectioned.
                ranges=intervals(cut,poly)
                if not ranges:
                    continue
                faces.extend(cut_profile_faces(cut_profile(cut,poly,lower,upper,ranges)))
    return faces


def project(stair,f,base,rise,transform,occluders=(),cut=None,background=True,*,railing=None):
    if railing is None:
        railing=components(stair,f,base,rise)
    return project_components(railing,transform,occluders,cut,background)


def project_components(railing,transform,occluders=(),cut=None,background=True):
    """Return section cut and visible projected lines, in metres.
    transform takes metric XY and z -> horizontal position, viewing depth
    (larger = closer), elevation. In section depth <= 0 is behind cut.
    """
    from .section_visibility import clip_segment_x

    faces=list(occluders);own_faces=[];lines=[];pieces=[]
    for solids,bars in railing:
        joints={}
        for index,(poly,lower,upper,_,_) in enumerate(solids):
            xs=[transform(point,0.)[0] for point in poly]
            for point,x,z,Z in zip(poly,xs,lower,upper):
                key=tuple(round(c,7) for c in point)
                side=(min(xs)<x-EPS,max(xs)>x+EPS)
                joints.setdefault(key,[]).append((index,z,Z,side))
        for index,(poly,lower,upper,start,end) in enumerate(solids):
            top=tuple(transform(p,v) for p,v in zip(poly,upper))
            bottom=tuple(transform(p,v) for p,v in zip(poly,lower))
            ranges=intervals(cut,poly) if cut is not None else ()
            profiles=list(cut_profile(cut,poly,lower,upper,ranges)) if ranges else []
            pieces.extend(profiles)
            if background:
                front_top,front_bottom=clip_prism(top,bottom) if cut is not None else (top,bottom)
                if front_top:
                    own_faces.extend(prism_faces(front_top,front_bottom))
                else:
                    own_faces.extend(cut_profile_faces(profiles))
                tangent=bool(front_top) and cut is not None and not ranges
                for ring in (top,bottom):
                    lines.extend(((ring[0],ring[1],tangent),(ring[2],ring[3],tangent)))
                    if start:lines.append((ring[3],ring[0],tangent))
                    if end:lines.append((ring[1],ring[2],tangent))
                corners=([0,3] if start else [])+([1,2] if end else [])
                for i in corners:
                    point=poly[i]
                    key=tuple(round(c,7) for c in point)
                    entries=joints[key]
                    own=next(side for owner,_,_,side in entries if owner==index)
                    adjoining=[(lo,hi) for owner,lo,hi,side in entries if owner!=index
                               and (own[0] and side[1] or own[1] and side[0])]
                    for lo,hi in subtract([(lower[i],upper[i])],adjoining):
                        lines.append((transform(point,lo),transform(point,hi),tangent))
        lines.extend((transform(p[:2],p[2]),transform(q[:2],q[2]),False) for p,q in bars)
    # Piece edges inside another cut profile are internal seams. Keep
    # shared boundary segments only once in the section detail layer.
    cross=[]
    if pieces:
        from .section_visibility import clip_outside
        for i,poly in enumerate(pieces):
            others=pieces[:i]+pieces[i+1:]
            cross.extend(part for line in zip(poly,poly[1:]+poly[:1])
                         for part in clip_outside(line,others,keep_shared_boundary=True))
    out=[];seen=set()
    if background:
        faces.extend(own_faces)
        for P,Q,tangent in lines:
            if cut is not None:
                if min(P[1],Q[1])>=-EPS:
                    if not tangent or max(abs(P[1]),abs(Q[1]))>EPS:
                        continue
                    P=(P[0],0.,P[2]);Q=(Q[0],0.,Q[2])
                if P[1]>0 or Q[1]>0:
                    if P[1]>0:P,Q=Q,P
                    t=-P[1]/(Q[1]-P[1]);Q=tuple(P[i]+(Q[i]-P[i])*t for i in range(3))
            for a,b in visible_line(P,Q,faces,flush_faces=own_faces if cut is not None else ()):
                for A,B in (clip_segment_x((a,b),0.,cut.length) if cut else [(a,b)]):
                    key=tuple(sorted(tuple(round(x,6) for x in p) for p in (A,B)))
                    if key not in seen and math.dist(A,B)>EPS:seen.add(key);out.append((A,B))
    return cross,out
