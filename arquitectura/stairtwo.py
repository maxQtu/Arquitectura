# SPDX-License-Identifier: GPL-3.0-or-later
"""Two flights with a rectangular landing, editable DXF lines."""
from .textos import _t
import math
from .building_defaults import DEFAULT_FLIGHT_RISE_M, DEFAULT_STAIR_THICKNESS_M
from .stairrun import AddStairRun, stair_geometry, COLOR, MAX_STEPS

DEFAULT_TWO_EYE_CM = 20.
DEFAULT_RETURN_EYE_CM = 0.
EYE_LABEL = 'Ojo de escalera (cm)'


def eye_spin(parent, cm):
    from PySide6.QtWidgets import QDoubleSpinBox

    field = QDoubleSpinBox(parent)
    field.setDecimals(2)
    field.setRange(0., max(10000., cm))
    field.setSingleStep(1.)
    field.setValue(cm)
    field.setToolTip(_t('Distancia libre entre los bordes interiores del tramo de ida y el de vuelta.'))
    return field


def two_geometry(start, turn, end, width, tread, gap, alignment=0, *, landing_pattern=None, return_only=False):
    n, _ = stair_geometry(start, turn, width, tread, alignment)
    if not math.isfinite(gap) or gap < 0:
        raise ValueError('El ojo de escalera debe ser una distancia no negativa.')
    x,y = start[:2]; dx,dy = turn[0]-x,turn[1]-y
    d=math.hypot(dx,dy); ux,uy=dx/d,dy/d
    w=width; h=w/2; a=n*tread; off=alignment*h
    def p(i,j): return (x+ux*i-uy*(j+off),y+uy*i+ux*(j+off))
    ex,ey=end[0]-x,end[1]-y
    q=ex*ux+ey*uy; r=-ex*uy+ey*ux-off
    if not all(map(math.isfinite,(q,r))): raise ValueError('Punto no válido.')
    side=1 if r>=0 else -1
    # Behind the first flight end: return flight. Beyond it: perpendicular flight.
    reverse = q < a - 1e-9*tread
    if return_only and not reverse:
        raise ValueError('Indica el final de un tramo de vuelta junto al primero.')
    if reverse:
        center=w+gap
        distance=a-q
    else:
        center=a+h
        distance=side*r-h
    ratio=distance/tread
    if ratio<1-1e-9 or ratio>=MAX_STEPS+1: raise ValueError('Indica al menos un peldaño completo en el segundo tramo.')
    m=math.floor(ratio+1e-9); b=m*tread
    lines=[]
    def add(u,v,c=COLOR):
        if u!=v: lines.append((p(*u),p(*v),c))
    def local(i,j): return (i,side*j)
    def seg(i,j,k,l,c=COLOR): add(local(i,j),local(k,l),c)
    # The outer edge continues across the landing.
    seg(0,-h,a+w,-h); seg(min(0.,a-b) if reverse and gap==0 else 0.,h,a,h)
    for i in range(n+1): seg(i*tread,-h,i*tread,h)
    if reverse:
        far=center+h; near=center-h
        seg(a+w,-h,a+w,far); seg(a+w,far,a-b,far)
        if gap:
            seg(a,h,a,near); seg(a,near,a-b,near)
        for i in range(m+1): seg(a-i*tread,near,a-i*tread,far)
        route=[(0,0),(a+h,0),(a+h,center),(a-b,center)]
        tip=(a-b,center); back=(a-b+min(w*.2,tread*.8),center)
        head=min(w*.15,(back[0]-tip[0])*.75)
        wings=[(back[0],center-head),(back[0],center+head)]
    else:
        seg(a+w,-h,a+w,h+b); seg(a,h,a,h+b)
        for i in range(m+1): seg(a,h+i*tread,a+w,h+i*tread)
        route=[(0,0),(center,0),(center,h+b)]
        tip=route[-1]; back=(center,h+b-min(w*.2,tread*.8))
        head=min(w*.15,(tip[1]-back[1])*.75)
        wings=[(center-head,back[1]),(center+head,back[1])]
    if landing_pattern is not None:
        from .stair_winders import landing_for_flights
        incoming = (ux,uy)
        outgoing = (-ux,-uy) if reverse else (-side*uy,side*ux)
        second = (a,center) if reverse else (center,h)
        cuts,_ = landing_for_flights(p(*local(a,0)),p(*local(*second)),incoming,outgoing,w,landing_pattern)
        lines.extend((first,second,COLOR) for first,second in cuts)
    for u,v in zip(route,route[1:]): seg(*u,*v,1)
    seg(*tip,*wings[0],1); seg(*wings[0],*wings[1],1); seg(*wings[1],*tip,1)
    if any(u==v or not all(map(math.isfinite,u+v)) for u,v,c in lines): raise ValueError('Geometría no válida.')
    return n,m,reverse,tuple(lines)


class AddStairTwo(AddStairRun):
    name='Escalera dos tramos'
    def __init__(self, document, start, turn, end, width, tread, gap, alignment=0, *, as_block=False, thickness_m=DEFAULT_STAIR_THICKNESS_M, rise_m=DEFAULT_FLIGHT_RISE_M, railing_side="none", railing_height_m=1., handrail_side="none", railing_kind="tipo"):
        if getattr(document,'edit_block',None) is not None or getattr(document,'active_layout',None) is not None:
            raise ValueError('Dibuja la escalera en espacio Modelo.')
        self.drawing=document.doc
        n,m,self.reverse,segments=two_geometry(start,turn,end,width,tread,gap,alignment)
        self.count=n+m+2
        self._init_segments(segments,document,start,as_block,(n,m),width, tread, thickness_m, rise_m, railing_side, railing_height_m, handrail_side, railing_kind)
