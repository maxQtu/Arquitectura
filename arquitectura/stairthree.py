# SPDX-License-Identifier: GPL-3.0-or-later
"""Three flights around a central opening, in editable DXF lines."""
import math
from .building_defaults import DEFAULT_FLIGHT_RISE_M, DEFAULT_STAIR_THICKNESS_M
from .stairrun import AddStairRun, stair_geometry, COLOR, MAX_STEPS


def three_geometry(start, turn, second, end, width, tread, gap, alignment=0, *,
                   landing_pattern=None, exit_landing_pattern=None):
    n,_=stair_geometry(start,turn,width,tread,alignment)
    x,y=start[:2]; dx,dy=turn[0]-x,turn[1]-y
    d=math.hypot(dx,dy); ux,uy=dx/d,dy/d
    w=width; h=w/2; a=n*tread; off=alignment*h
    def local(pt):
        ex,ey=pt[0]-x,pt[1]-y
        return ex*ux+ey*uy,-ex*uy+ey*ux-off
    q,r=local(second); side=1 if r>=0 else -1
    def count(distance):
        ratio=distance/tread
        if not math.isfinite(ratio) or ratio<1-1e-9 or ratio>=MAX_STEPS+1:
            raise ValueError('Indica al menos un peldaño completo por tramo (máximo 1000).')
        return math.floor(ratio+1e-9)
    m=count(abs(r)-h); b=m*tread
    if not math.isfinite(gap) or gap<=0 or b<gap-1e-9*tread:
        raise ValueError('El hueco central debe tener al menos 20 cm.')
    q3,r3=local(end); k=count(a-q3); c=k*tread
    if not math.isfinite(r3): raise ValueError('Punto no válido.')
    def p(i,j):
        j=side*j+off
        return x+ux*i-uy*j,y+uy*i+ux*j
    lines=[]
    def seg(i,j,k,l,color=COLOR):
        u,v=p(i,j),p(k,l)
        if u!=v: lines.append((u,v,color))
    near=h+b; far=near+w; center=near+h
    # Outer outline and the continuous inner edge of the stairwell.
    seg(0,-h,a+w,-h); seg(a+w,-h,a+w,far); seg(a+w,far,a-c,far)
    seg(0,h,a,h); seg(a,h,a,near); seg(a,near,a-c,near)
    for i in range(n+1): seg(i*tread,-h,i*tread,h)
    for i in range(m+1): seg(a,h+i*tread,a+w,h+i*tread)
    for i in range(k+1): seg(a-i*tread,near,a-i*tread,far)
    from .stair_winders import quarter_cells
    axis,cross = (ux,uy),(-side*uy,side*ux)
    for origin,incoming,outgoing,pattern in (
            (p(a,0),axis,cross,landing_pattern),
            (p(a+h,near),cross,(-ux,-uy),exit_landing_pattern)):
        if pattern is not None:
            cuts,_ = quarter_cells(origin,incoming,outgoing,w,pattern,biased=True)
            lines.extend((s,t,COLOR) for s,t in cuts)
    route=[(0,0),(a+h,0),(a+h,center),(a-c,center)]
    for u,v in zip(route,route[1:]): seg(*u,*v,1)
    tip=route[-1]; back=tip[0]+min(w*.2,tread*.8); head=min(w*.15,(back-tip[0])*.75)
    seg(*tip,back,center-head,1); seg(back,center-head,back,center+head,1); seg(back,center+head,*tip,1)
    if any(not all(map(math.isfinite,u+v)) for u,v,col in lines): raise ValueError('Geometría no válida.')
    return n,m,k,tuple(lines)


class AddStairThree(AddStairRun):
    name='Escalera tres tramos'
    def __init__(self,document,start,turn,second,end,width,tread,gap,alignment=0, *, as_block=False, thickness_m=DEFAULT_STAIR_THICKNESS_M, rise_m=DEFAULT_FLIGHT_RISE_M, railing_side="none", railing_height_m=1., handrail_side="none", railing_kind="tipo"):
        if getattr(document,'edit_block',None) is not None or getattr(document,'active_layout',None) is not None:
            raise ValueError('Dibuja la escalera en espacio Modelo.')
        self.drawing=document.doc
        n,m,k,segments=three_geometry(start,turn,second,end,width,tread,gap,alignment)
        self.count=n+m+k+3
        self._init_segments(segments,document,start,as_block,(n,m,k),width, tread, thickness_m, rise_m, railing_side, railing_height_m, handrail_side, railing_kind)


def return_three_geometry(start, turn, second, end, width, tread, alignment=0,
                          *, landing_pattern, exit_landing_pattern, gap=0.):
    """A return flight followed by a square outward turn."""
    from .stair_winders import landing_cells, quarter_cells

    n,_ = stair_geometry(start,turn,width,tread,alignment)
    x,y = start[:2]
    dx,dy = turn[0]-x,turn[1]-y
    length = math.hypot(dx,dy)
    ux,uy = dx/length,dy/length
    w,h = width,width/2
    a,off = n*tread,alignment*h
    if not math.isfinite(gap) or gap < 0:
        raise ValueError('El ojo de escalera debe ser una distancia no negativa.')
    near,center,far = h+gap,w+gap,3*h+gap

    def local(point):
        px,py = point[0]-x,point[1]-y
        return px*ux+py*uy,-px*uy+py*ux-off

    q,r = local(second)
    side = 1 if r>=0 else -1
    _,finish = local(end)
    if not all(map(math.isfinite,(q,r,finish))):
        raise ValueError('Punto no válido.')
    if side*finish < center-1e-9*tread:
        raise ValueError('Marca la salida por el exterior del segundo descanso.')
    m = math.floor((a-q)/tread+1e-9)
    k = max(0,math.floor((side*finish-far)/tread+1e-9))
    if not 1<=m<=MAX_STEPS or k>MAX_STEPS:
        raise ValueError('Indica un segundo tramo de 1 a 1000 huellas y una salida de hasta 1000.')
    b,c = a-m*tread,k*tread
    finish = far+c

    def p(i,j):
        j = side*j+off
        return x+ux*i-uy*j,y+uy*i+ux*j

    lines = []
    def seg(i,j,k,l,color=COLOR):
        u,v = p(i,j),p(k,l)
        if u!=v:
            lines.append((u,v,color))

    seg(0,-h,a+w,-h)
    seg(a+w,-h,a+w,far)
    seg(a+w,far,b,far)
    seg(b,far,b,finish)
    if gap:
        seg(0.,h,a,h)
        seg(a,h,a,near)
        seg(a,near,b-w,near)
    else:
        seg(min(0.,b-w),h,a,h)
    seg(b-w,near,b-w,finish)
    for i in range(n+1):
        seg(i*tread,-h,i*tread,h)
    for i in range(m+1):
        seg(a-i*tread,near,a-i*tread,far)
    for i in range(k+1):
        seg(b-w,far+i*tread,b,far+i*tread)
    u,cross = (ux,uy),(-side*uy,side*ux)
    first,_ = landing_cells(p(a,0),p(a,center),u,w,landing_pattern)
    last,_ = quarter_cells(p(b,center),(-ux,-uy),cross,w,exit_landing_pattern)
    lines.extend((s,t,COLOR) for s,t in (*first,*last))
    route = ((0,0),(a+h,0),(a+h,center),(b-h,center),(b-h,finish))
    for s,t in zip(route,route[1:]):
        seg(*s,*t,1)
    tip = route[-1]
    size = min(w*.2,tread*.8)
    back = finish-size
    wings = ((tip[0]-size*.75,back),(tip[0]+size*.75,back))
    seg(*tip,*wings[0],1)
    seg(*wings[0],*wings[1],1)
    seg(*wings[1],*tip,1)
    return n,m,k,tuple(lines)
