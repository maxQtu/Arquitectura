# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional 2D display of ramps; physical XDATA is unchanged."""
import math
from .stair_plan import VARIANTS, HIDDEN, DASH, GAP, START_CUT_OVERHANG_M
from .stairrun import arrowhead
from .intelligent_stairs import add, sub, mul, dot, unit

APPID = 'INGECAD_ARCH_RAMP_DISPLAY'
MODES = ('legacy', *(key for _,key in VARIANTS))


def checked_variant(variant):
    if variant not in MODES:
        raise ValueError('Representación en planta de rampa no válida.')
    return variant


def representation(record):
    if not record.has_xdata(APPID):
        return 'legacy'
    data=record.get_xdata(APPID)
    if len(data)!=1 or data[0].code!=1000:
        raise ValueError('Datos de representación de rampa no válidos.')
    return checked_variant(data[0].value)


def block_options(variant):
    checked_variant(variant)
    return dict(block_xdata=() if variant=='legacy' else ((APPID,((1000,variant),)),),
                linetype=(HIDDEN,[DASH+GAP,DASH,-GAP]) if variant=='start' else None,
                linetype_description='Escalera/rampa - contorno oculto')


def attrs(color, hidden, factor):
    return {'layer':'0','color':9 if hidden else color,'linetype':HIDDEN if hidden else 'CONTINUOUS',
            **({'ltscale':1./factor} if hidden else {})}


def strokes(lines, arcs, first, initial, center, width, factor, variant):
    """Ordered first-leg indices avoid misclassifying a later returning leg.

    Cut at the midpoint of the first inclined tramo. Inicio shows the rest
    as hidden, Intermedio has a diagonal cut and Llegada is entirely visible.
    Geometry is in drawing units; arcs remain native arcs.
    """
    checked_variant(variant)
    if variant in ('legacy','arrival'):
        return tuple((*line,False) for line in lines),tuple((*arc,False) for arc in arcs)
    a,b=center
    axis=unit(a,b); normal=(-axis[1],axis[0]); length=math.dist(a,b)
    tip=mul(add(a,b),.5)
    half=width/2.
    cut=mul(normal,half+START_CUT_OVERHANG_M/factor)
    slant=mul(axis,min(length*.20,.15/factor)) if variant=='middle' else (0.,0.)
    marker=(sub(sub(tip,cut),slant),add(add(tip,cut),slant),7,False)
    if variant=='middle':
        return (*tuple((*line,False) for line in lines),marker),tuple((*arc,False) for arc in arcs)
    result=[]
    def push(p,q,c,hidden):
        if math.dist(p,q)>max(1e-10,length*1e-12):result.append((p,q,c,hidden))
    for i,(p,q,c) in enumerate(lines):
        if c==1:continue # replace the whole uphill arrow with one at the cut
        if i in initial:
            push(p,q,c,False)
        elif i in first:
            u,v=dot(sub(p,tip),axis),dot(sub(q,tip),axis)
            if u*v<0.:
                x=add(p,mul(sub(q,p),u/(u-v)))
                push(p,x,c,u>0.);push(x,q,c,v>0.)
            else:push(p,q,c,max(u,v)>1e-10)
        else:push(p,q,c,True)
    head=min(length*.12,width*.20,.24/factor)
    back=sub(tip,mul(axis,head));wing=mul(normal,min(width*.15,head*.75))
    push(a,tip,1,False)
    for p,q in arrowhead(tip,sub(back,wing),add(back,wing)):push(p,q,1,False)
    result.append(marker)
    return tuple(result),tuple((*arc,True) for arc in arcs if arc[-1]!=1)


def straight_strokes(ramp, factor, rail_count, variant):
    c=ramp.corners
    center=(mul(add(c[0],c[3]),.5),mul(add(c[1],c[2]),.5))
    axis=unit(*center);length=math.dist(*center)
    tol=max(1e-9,length*1e-9)
    first=set();initial=set()
    for i,(a,b) in enumerate(ramp.outline):
        ta,tb=(dot(sub(p,center[0]),axis) for p in (a,b))
        if max(ta,tb)<=tol:
            initial.add(i)
        elif min(ta,tb)<length-tol:
            first.add(i)
    lines=tuple((*p,0) for p in ramp.outline)+tuple((*p,1) for p in ramp.arrow)
    return strokes(lines,(),first,initial,center,math.dist(c[0],c[3]),factor,variant)[0]


def route_strokes(center, outline, arrow, factor, width, rail_count, variant):
    n=len(center)-1
    first={0,n};initial={2*n}
    base=3*n+1
    first.update(base+i*n for i in range(rail_count))
    for i in range(base+rail_count*n,len(outline),2*(n+1)):
        first.update((i,i+2*n));initial.add(i+2*n+1)
    lines=tuple((*p,0) for p in outline)+tuple((*p,1) for p in arrow)
    return strokes(lines,(),first,initial,center[:2],width,factor,variant)[0]


def curved_strokes(plan,factor,width,variant):
    return strokes(plan.lines,plan.arcs,plan.first_lines,plan.initial_lines,plan.parts[0],width,factor,variant)


def native_lines(origin,lines,factor):
    return tuple((sub(a,origin),sub(b,origin),attrs(color,hidden,factor)) for a,b,color,hidden in lines)


def native_arcs(origin,arcs,factor):
    return tuple((sub(c,origin),r,a,b,attrs(color,hidden,factor)) for c,r,a,b,color,hidden in arcs)


def preview_strokes(lines, arcs=()):
    """Linear preview only; DXF insertion retains exact native ARC geometry."""
    result=list(lines)
    for center,radius,start,end,color,hidden in arcs:
        sweep=(end-start)%360.
        count=max(1,math.ceil(sweep/5.))
        pts=tuple(add(center,mul((math.cos(math.radians(start+sweep*i/count)),
                                  math.sin(math.radians(start+sweep*i/count))),radius))
                  for i in range(count+1))
        result.extend((a,b,color,hidden) for a,b in zip(pts,pts[1:]))
    return tuple(result)


def label_anchor(position, center, variant):
    """Keep the first grade label clear of the cut marker."""
    if variant in ('start','middle'):
        a,b=center
        return sub(position,mul(sub(b,a),.25))
    return position
