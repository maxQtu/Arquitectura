# SPDX-License-Identifier: GPL-3.0-or-later
"""Continuous stair soffit at real landing/slab contacts in the cut plane."""
from .planar_geometry import EPS, dot, sub
from .intelligent_stairs import add,mul,riser_count,sub,unit
from .stair_winders import division_count


def arrivals(stair,cut,f,base,rise):
    rise=stair.rise_m or rise
    if rise<=0:return
    h=rise/riser_count(stair);step=0
    patterns = (stair.landing_pattern,stair.exit_landing_pattern)
    for i,(a,b,n,leg) in enumerate(stair.flights):
        if not n:
            continue
        level = base+(step+n+1)*h
        step += n+1
        if i<len(patterns) and patterns[i] is not None:
            step += division_count(patterns[i])-1
        u=unit(a,b);n=(-u[1],u[0]);lo,ro=stair.offsets_for(i)
        p,q=stair.point(add(b,mul(n,lo))),stair.point(sub(b,mul(n,ro)))
        x,y=cut.xy(p,f);X,Y=cut.xy(q,f)
        if abs(Y-y)<=EPS or y*Y>0 and min(abs(y),abs(Y))>EPS:continue
        t=x+(X-x)*(-y)/(Y-y)
        if t<-EPS or t>cut.length+EPS:continue
        u=unit(stair.point(a),stair.point(b));direction=dot(cut.u,u)
        if abs(direction)<=EPS:continue
        yield t,level,1 if direction>0 else -1,h


def transitions(pieces,receivers,ends,*,pavements=()):
    """Join the inclined intrados to the actual horizontal underside.

    Extend the slope under the receiving slab when it lies lower than the
    slab underside, or extend the latter into the flight until intersection.
    No change to finished levels, treads or nominal thickness. Only apply
    where an actual receiving solid touches the last tread. Never create a
    support across a hole or when the transition cannot fit in the contact.
    """
    result=[];tol=2e-6
    def reverse(p,s):
        return p if s==1 else (-p[1],-p[0],p[3],p[2],p[4])
    for x,level,s,h in ends:
        t=x*s; flight=[reverse(p,s) for p in pieces]; receiving=[reverse(p,s) for p in receivers]
        last=[p for p in flight if abs(p[1]-t)<=tol and abs(p[4]-(level-h))<=tol and p[3]-p[2]>EPS]
        # The nearest landing band touching the last tread; combine same-level
        # bands so a thicker contiguous receiving slab controls its underside.
        targets=[p for p in receiving if p[0]<=t+tol and p[1]>t+tol and abs(p[4]-level)<=tol and abs(p[3]-p[2])<=tol]
        if not last or not targets:continue
        p=max(last,key=lambda p:p[3]);low=p[3];slope=(p[3]-p[2])/(p[1]-p[0]);q=min(targets,key=lambda p:p[2]);bottom=q[2]
        if slope<=EPS or abs(bottom-low)<=tol:continue
        if bottom>low:
            # Wedge follows the unchanged flight soffit until it intersects
            # the receiving horizontal face, entirely inside its footprint.
            end=t+(bottom-low)/slope
            if end>q[1]+tol:continue
            from .pavement_sections import landing_top
            cap=landing_top(pavements,t,end,level,s) if pavements else level
            if cap>=bottom+EPS:result.append(reverse((t,end,low,bottom,cap),s))
        else:
            start=t-(low-bottom)/slope
            # Extend the slab underside over contiguous last-flight panels,
            # not beyond the stair footprint or across the open stairwell.
            chain=[p for p in flight if p[1]>start+tol and p[0]<t-tol and abs((p[3]-p[2])/(p[1]-p[0])-slope)<=tol and abs(p[3]-(low+slope*(p[1]-t)))<=tol]
            from .planar_geometry import merge
            covered=merge((p[0],p[1]) for p in chain)
            if not any(a<=start+tol and b>=t-tol for a,b in covered):continue
            for p in chain:
                a,b=max(start,p[0]),min(t,p[1])
                if b-a>EPS and p[4]>bottom+EPS:result.append(reverse((a,b,bottom,bottom,p[4]),s))
    return result
