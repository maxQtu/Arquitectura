# SPDX-License-Identifier: GPL-3.0-or-later
"""Tangent circular ramp connectors with a constant grade along their centreline."""
from dataclasses import dataclass
import math

from .annotations import text_height
from .geometry import point2
from .intelligent_stairs import add, dot, mul, sub, unit
from .plan_blocks import AddPlanBlock
from .ramprun import (
    APPID, COLOR, CURVED_MARK, DEFAULT_THICKNESS_M, FIXED_CURVED_MARK, LAYER, SectionRamp, SectionRampRoute,
    _validate_section_data, grade_label, ramp_geometry,
)
from .stairrun import arrowhead

MIN_INNER_RADIUS_M = 4.5
CURVE_PERCENT = 12.


def normal(direction):
    return -direction[1],direction[0]


@dataclass(frozen=True)
class RampArc:
    center: tuple
    radius: float
    start: float
    sweep: float

    @property
    def sign(self):
        return math.copysign(1.,self.sweep)

    def point(self,t,offset=0.):
        angle=self.start+t*self.sweep
        return add(self.center,mul((math.cos(angle),math.sin(angle)),self.radius-self.sign*offset))

    def tangent(self,t):
        angle=self.start+t*self.sweep
        return mul((-math.sin(angle),math.cos(angle)),self.sign)

    @property
    def divisions(self):
        return math.ceil(abs(self.sweep)/math.radians(5.))

    def dxf(self,offset,color):
        a,b=sorted((self.start,self.start+self.sweep))
        return self.center,self.radius-self.sign*offset,math.degrees(a)%360,math.degrees(b)%360,color


def _turn(start,heading,radius,sweep):
    left=normal(heading)
    sign=math.copysign(1.,sweep)
    center=add(start,mul(left,sign*radius))
    radial=mul(left,-sign)
    return RampArc(center,radius,math.atan2(radial[1],radial[0]),sweep)


def _path(points,width_m,factor,alignment,radius_m=None):
    if not all(map(math.isfinite,(width_m,factor))) or min(width_m,factor)<=0. or alignment not in (-1,0,1):
        raise ValueError('Ancho, escala o alineación de rampa no válidos.')
    points=tuple(map(point2,points))
    if radius_m is not None and (not math.isfinite(radius_m) or radius_m<MIN_INNER_RADIUS_M):
        raise ValueError('El radio interior mínimo de la curva es 4,50 m.')
    half=width_m/(2.*factor)
    shift=alignment*half
    reference=[points[0]]
    parts=[]
    heading=None
    for i,pick in enumerate(points[1:]):
        start=reference[-1]
        delta=sub(pick,start)
        if i%2==0:
            if heading is None:
                if math.dist(start,pick)*factor<=1e-7:
                    raise ValueError('Marca el final del tramo recto.')
                heading=unit(start,pick)
            length=dot(delta,heading)
            if length*factor<=1e-7:
                raise ValueError('Marca el final del tramo recto avanzando por la tangente.')
            pick=add(start,mul(heading,length))
            offset=mul(normal(heading),shift)
            parts.append((add(start,offset),add(pick,offset)))
        else:
            left=normal(heading)
            x,y=dot(delta,heading),dot(delta,left)
            if abs(y)*factor<=1e-7:
                raise ValueError('Marca el final de una curva de hasta 180°.')
            sign=math.copysign(1.,y)
            if radius_m is None:
                if x*factor< -1e-7:
                    raise ValueError('Marca el final de una curva de hasta 180°.')
                sweep=sign*2.*math.atan2(abs(y),max(0.,x))
                radius=(x*x+y*y)/(2.*abs(y))
                if (radius-sign*shift-half)*factor<MIN_INNER_RADIUS_M-1e-8:
                    raise ValueError('El radio interior mínimo de la curva es 4,50 m.')
            else:
                radius=radius_m/factor+half+sign*shift
                sweep=sign*math.atan2(max(0.,x),radius-abs(y))
                if 2.*radius*factor*math.sin(sweep/2.)**2<=1e-7:
                    raise ValueError('Mueve el cursor hacia el lado de la curva.')
            reference_arc=_turn(start,heading,radius,sweep)
            if radius_m is not None:
                pick=reference_arc.point(1.)
            arc=RampArc(reference_arc.center,radius-sign*shift,reference_arc.start,sweep)
            parts.append(arc)
            heading=arc.tangent(1.)
        reference.append(pick)
    return tuple(reference),tuple(parts),half


def resize_reference(start,parts,width_m,factor,alignment,radius_m,*,lengths=(),old_width_m=None):
    """Rebuild the route using the original directions and turn angles."""
    points=[start]
    heading=unit(*parts[0])
    for i,part in enumerate(parts):
        if isinstance(part,RampArc):
            if radius_m is None:
                radius=part.radius+part.sign*alignment*old_width_m/(2.*factor)
            else:
                radius=(radius_m+(1.+part.sign*alignment)*width_m/2.)/factor
            arc=_turn(points[-1],heading,radius,part.sweep)
            points.append(arc.point(1.))
            heading=arc.tangent(1.)
        else:
            length=lengths[i//2]/factor if lengths else math.dist(*part)
            points.append(add(points[-1],mul(heading,length)))
    return tuple(points)


def _lengths(parts,factor):
    return tuple((piece.radius*abs(piece.sweep) if isinstance(piece,RampArc) else math.dist(*piece))*factor
                 for piece in parts)


def _fixed_rise(lengths,curve_percent):
    return curve_percent*math.fsum(lengths[1::2])/100.


def _grades(lengths,rise,grades,curve_percent):
    if grades is None:
        grade=100.*(rise-_fixed_rise(lengths,curve_percent))/math.fsum(lengths[::2])
        grades=(grade,)*len(lengths[::2])
    if len(grades)!=len(lengths[::2]) or not all(map(math.isfinite,grades)):
        raise ValueError('Pendientes de rampa no válidas.')
    return grades


@dataclass(frozen=True)
class CurvedRampPlan:
    points: tuple
    lines: tuple
    arcs: tuple
    labels: tuple
    lengths: tuple
    grades: tuple
    parts: tuple
    first_lines: tuple = ()
    initial_lines: tuple = ()

    @property
    def preview(self):
        lines=list(self.lines)
        for center,radius,a,b,color in self.arcs:
            start,sweep=math.radians(a),math.radians((b-a)%360)
            arc=RampArc(center,radius,start,sweep)
            points=tuple(arc.point(i/arc.divisions) for i in range(arc.divisions+1))
            lines.extend((p,q,color) for p,q in zip(points,points[1:]))
        return tuple(lines)


def curved_plan(points,width_m,rise,factor,*,alignment=0,railing_side='none',handrail_side='none',grades=None,
                radius_m=None,curve_percent=None):
    from .handrails import WIDTH_M
    from .stair_railings import POST_WIDTH_M, sides

    reference,parts,half=_path(points,width_m,factor,alignment,radius_m)
    lengths=_lengths(parts,factor)
    curve_grade=math.copysign(CURVE_PERCENT,rise) if curve_percent is None else curve_percent
    if not math.isfinite(curve_grade):
        raise ValueError('Pendiente de la curva no válida.')
    grades=_grades(lengths,rise,grades,curve_grade)
    rail=half-min(half*.5,POST_WIDTH_M/factor)
    hand_width=WIDTH_M/factor
    hand_offset=max(0.,half-1.5*hand_width)
    hands=tuple(dict.fromkeys((s*hand_offset-hand_width/2.,s*hand_offset+hand_width/2.)
                              for s in sides(handrail_side)))
    offsets=((-half,0),(half,0),(0.,1),
             *((s*rail,0) for s in sides(railing_side)),*((x,0) for pair in hands for x in pair))
    lines=[]; arcs=[]; labels=[]; first_lines=();initial_lines=[]
    for i,(part,length) in enumerate(zip(parts,lengths)):
        if isinstance(part,RampArc):
            arcs.extend(part.dxf(offset,color) for offset,color in offsets)
            a=part.tangent(.5)
            rotation=(math.degrees(math.atan2(a[1],a[0]))+90.)%180.-90.
            labels.append((grade_label(curve_grade),part.point(.5,-part.sign*half/2.),rotation))
            cross=part.point(0.,-half),part.point(0.,half)
            if i==len(parts)-1:
                length_units=length/factor
                head=min(length_units*.22,width_m*.20/factor,.24/factor)
                t=1.-head/length_units
                base=part.point(t)
                spread=min(.30*half,head*.75)
                shift=mul(normal(part.tangent(t)),spread)
                lines.extend((p,q,1) for p,q in arrowhead(part.point(1.),sub(base,shift),add(base,shift)))
        else:
            a,b=part
            left=normal(unit(a,b))
            for offset,color in offsets:
                shift=mul(left,offset)
                lines.append((add(a,shift),add(b,shift),color))
            sample=ramp_geometry(a,b,width_m,length*grades[i//2]/100.,factor)
            labels.append((sample.label,sample.position,sample.rotation))
            cross=sample.corners[0],sample.corners[3]
            if i==len(parts)-1:
                lines.extend((p,q,1) for p,q in sample.arrow[1:])
        if i==0:
            first_lines=tuple(range(len(lines)))
            initial_lines.append(len(lines))
        lines.append((*cross,0))

    for part,t in ((parts[0],0.),(parts[-1],1.)):
        if isinstance(part,RampArc):
            at=lambda offset:part.point(t,offset)
        else:
            at=lambda offset:add(part[int(t)],mul(normal(unit(*part)),offset))
        if t==1.:
            lines.append((at(-half),at(half),0))
        if t==0.:initial_lines.extend(range(len(lines),len(lines)+len(hands)))
        lines.extend((at(a),at(b),0) for a,b in hands)
    return CurvedRampPlan(reference,tuple(lines),tuple(arcs),tuple(labels),lengths,grades,parts,first_lines,tuple(initial_lines))


@dataclass(frozen=True)
class CurvedRampRoute(SectionRampRoute):
    alignment: int
    straight_indices: tuple
    straight_lengths: tuple
    nominal_rise_m: float
    width_m: float
    radius_m: float | None
    curve_percent: float

    @property
    def inclined_lengths_m(self):
        return self.straight_lengths

    @property
    def straight_pieces(self):
        return tuple(self.pieces[i] for i in self.straight_indices)

    @property
    def rise_m(self):
        return self.nominal_rise_m

    @property
    def fixed_rise_m(self):
        return math.fsum(piece.rise_m for piece in self.pieces if piece.grade_percent is not None)

    def reference_for(self,width_m,radius_m,lengths=()):
        if ((radius_m is None or (width_m==self.width_m and radius_m==self.radius_m))
                and (not lengths or lengths==self.inclined_lengths_m)):
            return self.points
        _,parts,_=_path(self.points,self.width_m,self.factor,self.alignment,self.radius_m)
        return resize_reference(self.points[0],parts,width_m,self.factor,self.alignment,radius_m,
                                lengths=lengths,old_width_m=self.width_m)

    def measure(self,width_m,radius_m,lengths=(),*,curve_percent=None):
        points=self.reference_for(width_m,radius_m,lengths)
        _,parts,_=_path(points,width_m,self.factor,self.alignment,radius_m)
        lengths=_lengths(parts,self.factor)
        percent=self.curve_percent if curve_percent is None else curve_percent
        return lengths[::2],_fixed_rise(lengths,percent)


def read_curved_route(insert,tags,local):
    from .stair_railings import decode_railing

    header=(1000,1000,1000,1040,1040,1040,1070,1040,1070,1040)
    if (tuple(c for c,_ in tags[:10])!=header or tags[6][1] not in (0,1) or
            any(c!=1040 or not math.isfinite(v) for c,v in tags[10:])):
        raise ValueError('Datos de rampa curva no válidos.')
    mark,rail,hand,thickness,height,factor,linked,width,alignment,rise,*data=(v for _,v in tags)
    rail,kind=decode_railing(rail)
    _validate_section_data(rise,thickness,rail,height,hand)
    radius_m=None
    percent=math.copysign(CURVE_PERCENT,rise)
    if mark==FIXED_CURVED_MARK:
        if len(data)<9 or not float(data[1]).is_integer():
            raise ValueError('Datos de rampa curva no válidos.')
        radius_m,n=data[0],int(data[1])
        core_size=2+2*n+n//2
        if n<3 or len(data) not in (core_size,core_size+1):
            raise ValueError('Datos de rampa curva no válidos.')
        if len(data)>core_size:
            percent=data.pop()
        coords=data[2:2+2*n]
        points=tuple(zip(coords[::2],coords[1::2]))
        grades=data[2+2*n:]
    else:
        if len(data)>=11 and len(data)%5==1:
            percent=data.pop()
        if len(data)<10 or len(data)%5:
            raise ValueError('Datos de rampa curva no válidos.')
        points=tuple(p for a,b,c,d in zip(data[::5],data[1::5],data[2::5],data[3::5]) for p in ((a,b),(c,d)))
        grades=data[4::5]
    points,parts,half=_path(points,width,factor,alignment,radius_m)
    lengths=_lengths(parts,factor)
    matrix=insert.matrix44()

    def transform(p):
        return point2(p if local else matrix.transform((*p,0.)))

    pieces=[]; straights=[]
    for i,(part,length) in enumerate(zip(parts,lengths)):
        key=f'{insert.dxf.handle}:{i}'
        if isinstance(part,RampArc):
            n=part.divisions
            edges=tuple((part.point(j/n,-half),part.point(j/n,half)) for j in range(n+1))
            for j,((r,l),(R,L)) in enumerate(zip(edges,edges[1:])):
                ring=tuple(map(transform,(r,R,L,l)))
                pieces.append(SectionRamp(ring,length*percent/(100.*n),thickness,rail,height,
                                          bool(linked),key,hand,(j==0,j==n-1),percent,railing_kind=kind))
        else:
            a,b=part
            offset=mul(normal(unit(a,b)),half)
            ring=tuple(map(transform,(sub(a,offset),sub(b,offset),add(b,offset),add(a,offset))))
            straights.append(len(pieces))
            pieces.append(SectionRamp(ring,length*grades[i//2]/100.,thickness,rail,height,bool(linked),key,hand,railing_kind=kind))
    return CurvedRampRoute(tuple(map(transform,points)),tuple(pieces),factor,alignment,tuple(straights),
                           lengths[::2],rise,width,radius_m,percent)


class AddCurvedRamp(AddPlanBlock):
    def __init__(self,document,points,width_m,rise_m,factor,*,thickness_m=DEFAULT_THICKNESS_M,
                 alignment=0,railing_side='none',railing_height_m=1.,linked=True,
                 handrail_side='none',grades=None,radius_m=None,curve_percent=None,railing_kind='tipo',variant='legacy'):
        from .stair_railings import railing_code

        if len(points)<3 or (radius_m is None and len(points)%2):
            raise ValueError('Marca el tramo recto y el final de la primera curva.')
        _validate_section_data(rise_m,thickness_m,railing_side,railing_height_m,handrail_side)
        plan=curved_plan(points,width_m,rise_m,factor,alignment=alignment,railing_side=railing_side,
                         handrail_side=handrail_side,grades=grades,radius_m=radius_m,curve_percent=curve_percent)
        origin=point2(points[0])
        mark=FIXED_CURVED_MARK if radius_m is not None else CURVED_MARK
        tags=((1000,mark),(1000,railing_code(railing_side,railing_kind)),(1000,handrail_side),(1040,thickness_m),
              (1040,railing_height_m),(1040,factor),(1070,int(linked)),(1040,width_m),(1070,alignment),
              (1040,rise_m))
        if radius_m is None:
            data=(v for a,b,grade in zip(plan.points[::2],plan.points[1::2],plan.grades)
                  for v in (*sub(a,origin),*sub(b,origin),grade))
        else:
            data=(radius_m,float(len(plan.points)),*(v for p in plan.points for v in sub(p,origin)),*plan.grades)
        tags+=tuple((1040,v) for v in data)
        if curve_percent is not None and curve_percent!=math.copysign(CURVE_PERCENT,rise_m):
            tags+=((1040,curve_percent),)
        height=text_height(document,factor,text_type='body')
        from .ramp_plan_display import block_options, curved_strokes, native_lines, native_arcs, label_anchor
        attrs=lambda color:{'layer':'0','color':color,'linetype':'BYBLOCK'}
        if variant=='legacy':
            lines=((sub(a,origin),sub(b,origin),attrs(color)) for a,b,color in plan.lines)
            arcs=((sub(c,origin),r,a,b,attrs(color)) for c,r,a,b,color in plan.arcs)
        else:
            strokes,arc_strokes=curved_strokes(plan,factor,width_m/factor,variant)
            lines=native_lines(origin,strokes,factor);arcs=native_arcs(origin,arc_strokes,factor)
        super().__init__(document,name='Rampa con tramo curvo',prefix='ARQ_RAMPA_',layer=LAYER,
                         color=COLOR,origin=origin,appid=APPID,tags=tags,
                         lines=lines,arcs=arcs,
                         texts=((label,sub(label_anchor(p,plan.parts[0],variant) if i==0 else p,origin),height,rotation)
                                for i,(label,p,rotation) in enumerate(plan.labels[:1] if variant=='start' else plan.labels)),**block_options(variant))
