# SPDX-License-Identifier: GPL-3.0-or-later
"""Cut and project the sloping body and attached rails of a plan ramp."""
import math
from dataclasses import replace

from .intelligent_stairs import add, mul, quad, sub, unit
from .railings import BALUSTER_SPACING
from .rampcurved import CurvedRampRoute
from .ramprun import SectionRampRoute
from .roofs import _cross
from .planar_geometry import EPS, intervals, merge
from .stair_railings import GLASS_THICKNESS_M, POST_WIDTH_M, clip_prism, cut_profile, prism_faces, sides


def linked_rise(ramp, sources, depths, index):
    """Connect the starting level to its neighbour in the chosen direction."""
    from .independent_views import is_placed
    if is_placed(sources[index]):return ramp.rise_m
    direction=-1 if ramp.rise_m<0. else 1
    target=index+direction
    if not ramp.linked or not 0<=target<len(sources):
        return ramp.rise_m
    roof=sources[target].roof
    if roof is not None and roof.inclined_slab_m:
        return ramp.rise_m
    lower,upper=sorted((index,target))
    return direction*(sources[lower].height_m+depths[upper])


def section_runs(ramps,sources,depths,index,base):
    for ramp in ramps:
        if not isinstance(ramp,SectionRampRoute):
            rise=linked_rise(ramp,sources,depths,index)
            yield replace(ramp,rise_m=rise),base,(base,base+rise),True
            continue
        rise=ramp.rise_m
        target=linked_rise(ramp,sources,depths,index) if abs(rise)>EPS else rise
        levels=(base,base+target)
        if isinstance(ramp,CurvedRampRoute):
            z=base
            adjustment=(target-rise)/math.fsum(ramp.inclined_lengths_m)
            straight_lengths=dict(zip(ramp.straight_indices,ramp.inclined_lengths_m))
            for i,piece in enumerate(ramp.pieces):
                updated=replace(piece,rise_m=piece.rise_m+adjustment*straight_lengths[i]) if i in straight_lengths else piece
                yield updated,z,levels,True
                z+=updated.rise_m
            continue
        scale=target/rise if target!=rise else 1.
        z=base
        for i,piece in enumerate(ramp.pieces):
            piece=replace(piece,rise_m=piece.rise_m*scale)
            yield piece,z,levels,i%2==0
            z+=piece.rise_m


def section_piece(shape):
    a,b,B,A=shape
    return a[0],b[0],a[1],b[1],A[1],B[1]


def _reverse(piece):
    a,b,z,Z,t,T=piece
    return -b,-a,Z,z,T,t


def seat_upper_contact(ramp,cut,factor,base,levels,receivers):
    """Shorten a straight terminal run that extends into its upper landing."""
    tolerance=2e-6
    rise=ramp.rise_m
    upper=base+max(0.,rise)
    if (getattr(ramp,'outline',()) or ramp.grade_percent is not None or abs(rise)<=EPS
            or abs(upper-max(levels))>tolerance):
        return ramp
    polygon=tuple(mul(p,factor) for p in ramp.corners)
    ranges=intervals(cut,polygon)
    if not ranges:
        return ramp
    top=(base,base+rise,base+rise,base)
    landings=merge((left,right) for left,right,_,_,head in receivers if abs(head-upper)<=tolerance)
    corners=ramp.corners if rise>0. else (ramp.corners[1],ramp.corners[0],ramp.corners[3],ramp.corners[2])
    a,b,c,d=corners
    a0,b0,c0,d0=tuple(mul(p,factor) for p in corners)
    for _,_,B,A in cut_profile(cut,polygon,top,top,ranges):
        backwards=A[1]>B[1]
        if abs(max(A[1],B[1])-upper)>tolerance:
            continue
        start,end=(-B[0],-A[0]) if backwards else (A[0],B[0])
        for left,right in landings:
            edge,far=(-right,-left) if backwards else (left,right)
            if not (start+tolerance<edge<end-tolerance and far>=end-tolerance):
                continue
            p=cut.point(-edge if backwards else edge)
            # Both long edges are parallel. Their interpolated cross-section
            # passes through the cut at the receiving slab's exposed edge.
            d_start=_cross(sub(d0,a0),sub(p,a0))
            d_end=_cross(sub(c0,b0),sub(p,b0))
            if abs(d_start-d_end)<=EPS*EPS:
                continue
            t=d_start/(d_start-d_end)
            if not 0.<t<1.:
                continue
            end_left=add(a,mul(sub(b,a),t))
            end_right=add(d,mul(sub(c,d),t))
            revised=(a,end_left,end_right,d) if rise>0. else (end_left,a,d,end_right)
            return replace(ramp,corners=revised)
    return ramp


def trim_lower_contact(piece, receivers, levels):
    """Cut off material below the lower slab, up to the sloping soffit."""
    if abs(piece[4]-piece[5])<=EPS:
        return (piece,),()
    flipped=piece[4]>piece[5]
    a,b,z,Z,t,T=_reverse(piece) if flipped else piece
    if abs(t-min(levels))>2e-6:
        return (piece,),()
    bottoms=[]
    for left,right,bottom,_,head in receivers:
        if flipped:
            left,right=-right,-left
        if left<a-EPS and right>=a-2e-6 and abs(head-t)<=2e-6:
            bottoms.append(bottom)
    if not bottoms or (bottom:=min(bottoms))<=z+EPS:
        return (piece,),()

    stop=min(1.,(bottom-z)/(Z-z))
    x=a+(b-a)*stop
    upper=t+(T-t)*stop
    original=bottom if stop<1. else Z
    parts=[(a,x,bottom,bottom,t,upper)]
    if b-x>EPS:
        parts.append((x,b,bottom,Z,upper,T))
    # Also remove the original projecting underside from the background lines.
    # Winding stays counterclockwise on either side of the cut.
    removed=((a,z),(x,original),(x,bottom),(a,bottom))
    if flipped:
        parts=[_reverse(part) for part in reversed(parts)]
        removed=tuple((-p[0],p[1]) for p in reversed(removed))
    return tuple(parts),removed


def ramp_transitions(pieces, receivers, levels, *, pavements=()):
    """Match the ramp and upper landing soffits within an actual contact."""
    tolerance=2e-6
    for piece in pieces:
        for flipped in (False,True):
            a,end,z,low,start_level,level=_reverse(piece) if flipped else piece
            if not any(abs(level-target)<=tolerance for target in levels):
                continue
            slope=(low-z)/(end-a)
            if slope<=EPS:
                continue
            top_slope=(level-start_level)/(end-a)
            targets=[]
            for left,right,bottom,_,head in receivers:
                if flipped:
                    left,right=-right,-left
                if left<=end+tolerance and right>end+tolerance and abs(head-level)<=tolerance:
                    targets.append((right,bottom))
            if not targets:
                continue
            bottom=min(z for _,z in targets)
            extension=(bottom-low)/slope
            if extension>tolerance and any(end+extension<=right+tolerance for right,z in targets if z==bottom):
                from .pavement_sections import landing_top
                cap=landing_top(pavements,end,end+extension,level,-1 if flipped else 1) if pavements else level
                if cap<=bottom+EPS:continue
                filler=(end,end+extension,low,bottom,cap,cap)
            elif extension<-tolerance and end+extension>=a-tolerance:
                filler=(end+extension,end,bottom,bottom,level+extension*top_slope,level)
            else:
                continue
            yield _reverse(filler) if flipped else filler


def _triangles(polygon):
    """Ear-clipping index triples of a simple (possibly concave) ring."""
    n=len(polygon)
    if n<3:return ()
    area=sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(polygon,polygon[1:]+polygon[:1]))
    order=list(range(n)) if area>0 else list(range(n))[::-1]
    def cross(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def inside(p,a,b,c):
        return cross(a,b,p)>1e-12 and cross(b,c,p)>1e-12 and cross(c,a,p)>1e-12
    result=[];guard=0
    while len(order)>3 and guard<n*n:
        guard+=1;clipped=False
        for i in range(len(order)):
            a,b,c=(polygon[order[i-1]],polygon[order[i]],polygon[order[(i+1)%len(order)]])
            if cross(a,b,c)<=1e-12:continue
            if any(inside(polygon[j],a,b,c) for j in order if j not in (order[i-1],order[i],order[(i+1)%len(order)])):
                continue
            result.append((order[i-1],order[i],order[(i+1)%len(order)]))
            del order[i];clipped=True;break
        if not clipped:break
    if len(order)==3:result.append(tuple(order))
    return tuple(result)


def ramp_profile(ramp, cut, factor, base, transform, background):
    polygon=tuple(mul(p,factor) for p in ramp.footprint)
    axis=tuple(mul(p,factor) for p in ramp.axis)
    top=ramp.top_heights(base,polygon,factor)
    bottom=tuple(z-ramp.thickness_m for z in top)
    if ramp.outline:
        def height_at(t):
            point=cut.point(t)
            return ramp.top_heights(base,(point,),factor)[0]
        pieces=tuple(((l,height_at(l)-ramp.thickness_m),(r,height_at(r)-ramp.thickness_m),
                      (r,height_at(r)),(l,height_at(l)))
                     for l,r in intervals(cut,polygon))
    else:
        pieces=tuple(cut_profile(cut,polygon,bottom,top,intervals(cut,polygon)))
    projection=None
    if background:
        above=tuple(transform(p,z) for p,z in zip(polygon,top))
        below=tuple(transform(p,z) for p,z in zip(polygon,bottom))
        if ramp.outline:
            faces=[]
            for tri in _triangles(polygon):
                rear_top,rear_bottom=clip_prism(tuple(above[i] for i in tri),tuple(below[i] for i in tri))
                if len(rear_top)>=3:faces.extend(prism_faces(rear_top,rear_bottom))
            strokes=[]
            for ring in (above,below):
                strokes.extend(zip(ring,ring[1:]+ring[:1]))
            strokes.extend(zip(above,below))
            projection=((),tuple(faces),strokes)
        else:
            rear_top,rear_bottom=clip_prism(above,below)
            strokes=[]
            for ring in (above,below):
                strokes.extend(((ring[0],ring[1]),(ring[2],ring[3])))
                if ramp.ends[0]:
                    strokes.append((ring[3],ring[0]))
                if ramp.ends[1]:
                    strokes.append((ring[1],ring[2]))
            for visible,indices in zip(ramp.ends,((0,3),(1,2))):
                if visible:
                    strokes.extend((above[i],below[i]) for i in indices)
            projection=((),tuple(prism_faces(rear_top,rear_bottom)) if len(rear_top)>=3 else (),strokes)
    return pieces,projection,tuple(ramp_rails(ramp,polygon,base,axis=axis))


def _adapted_rails(ramp,polygon,base,axis):
    from .ramprun import _inset_chain,_station,outline_side_chains
    rect_width=math.dist(ramp.corners[0],ramp.corners[3])
    factor=math.dist(*axis)/math.dist(*ramp.axis) if math.dist(*ramp.axis)>EPS else 1.
    width=min(rect_width*factor*.25,POST_WIDTH_M)
    height=ramp.railing_height_m
    cap=min(.03,height/5);lower=min(.06,height/4)
    chains=outline_side_chains(polygon,*axis)
    for side in sides(ramp.railing_side):
        if side not in chains:continue
        chain=_inset_chain(chains[side],side,width/2)
        legs=tuple(zip(chain,chain[1:]))
        lengths=tuple(math.dist(a,b) for a,b in legs)
        total=sum(lengths)
        if total<=EPS:continue
        def level(point):
            return base+ramp.rise_m*min(1.,max(0.,_station(point,*axis)[0]/math.dist(*axis)))
        def solids_between(start,end,lo,hi,depth=None):
            depth=width if depth is None else depth
            result=[];cursor=0.
            for (a,b),leg in zip(legs,lengths):
                lo_s,hi_s=max(start,cursor),min(end,cursor+leg)
                if hi_s>lo_s+EPS:
                    p=add(a,mul(sub(b,a),(lo_s-cursor)/leg))
                    q=add(a,mul(sub(b,a),(hi_s-cursor)/leg))
                    ring=quad(p,q,depth)
                    levels=(level(p),level(q),level(q),level(p))
                    result.append((ring,tuple(z+lo for z in levels),tuple(z+hi for z in levels),True,True))
                cursor+=leg
            return result
        if ramp.railing_kind=='cristal':
            yield (tuple(solids_between(0.,total,lower,lower+cap))+
                   tuple(solids_between(0.,total,lower+cap,height-cap,min(width,GLASS_THICKNESS_M)))+
                   tuple(solids_between(0.,total,height-cap,height))),()
            continue
        solids=solids_between(0.,total,height-cap,height)+solids_between(0.,total,lower,lower+cap)
        post=min(width,total/3.)
        bays=max(1,math.ceil(total/2.))
        for i in range(bays+1):
            start=max(0.,min(total-post,total*i/bays-post/2.))
            solids.extend(solids_between(start,start+post,0.,height))
        bars=[];count=max(1,math.ceil(total/BALUSTER_SPACING))
        for i in range(1,count):
            target=total*i/count;cursor=0.
            for (a,b),leg in zip(legs,lengths):
                if cursor+leg>=target:
                    point=add(a,mul(sub(b,a),(target-cursor)/leg if leg else 0.))
                    break
                cursor+=leg
            z=level(point)
            bars.append(((*point,z+lower+cap),(*point,z+height-cap)))
        yield tuple(solids),tuple(bars)


def ramp_rails(ramp,polygon,base,axis=None):
    if getattr(ramp,'outline',()):
        yield from _adapted_rails(ramp,polygon,base,axis or ramp.axis)
        return
    width=min(math.dist(polygon[0],polygon[3])*.25,POST_WIDTH_M)
    height=ramp.railing_height_m
    cap=min(.03,height/5)
    lower=min(.06,height/4)
    for side in sides(ramp.railing_side):
        a,b,c,d=polygon if side==-1 else (polygon[3],polygon[2],polygon[1],polygon[0])
        start_normal,end_normal=unit(a,d),unit(b,c)
        a=add(a,mul(start_normal,width/2))
        b=add(b,mul(end_normal,width/2))
        distance=math.dist(a,b)
        if distance<=EPS:
            continue
        post=min(width,distance/3.)
        direction=unit(a,b)
        rise=ramp.rise_m

        def pos(t):
            return add(a,mul(direction,t))

        def level(t):
            return base+rise*t/distance

        def solid(left,right,lo,hi):
            ring=quad(pos(left),pos(right),width)
            levels=(level(left),level(right),level(right),level(left))
            return ring,tuple(z+lo for z in levels),tuple(z+hi for z in levels),True,True

        if ramp.railing_kind=='cristal':
            pitch=(base,base+rise,base+rise,base)
            def profile(lo,hi,depth):
                # Orient each panel end along the matching cross-section,
                # so adjacent facets of a curve share the exact same edges.
                n,m=mul(start_normal,depth/2),mul(end_normal,depth/2)
                ring=(add(a,n),add(b,m),sub(b,m),sub(a,n))
                return ring,tuple(z+lo for z in pitch),tuple(z+hi for z in pitch),*ramp.ends
            yield (profile(lower,lower+cap,width),
                   profile(lower+cap,height-cap,min(width,GLASS_THICKNESS_M)),
                   profile(height-cap,height,width)),()
            continue

        solids=[solid(0.,distance,height-cap,height),solid(0.,distance,lower,lower+cap)]
        bays=max(1,math.ceil(distance/2.))
        for i in range(bays+1):
            start=max(0.,min(distance-post,distance*i/bays-post/2.))
            solids.append(solid(start,start+post,0.,height))
        count=max(1,math.ceil(distance/BALUSTER_SPACING))
        bars=[]
        for i in range(1,count):
            t=distance*i/count
            p=pos(t)
            z=level(t)
            bars.append(((*p,z+lower+cap),(*p,z+height-cap)))
        yield tuple(solids),tuple(bars)
