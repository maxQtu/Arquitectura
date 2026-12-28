# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan geometry for a straight ramp with a fixed rise and a variable run."""
from dataclasses import dataclass
import math

from .annotations import text_height
from .building_defaults import DEFAULT_FLIGHT_RISE_M as DEFAULT_RISE_M
from .building_defaults import DEFAULT_RAMP_THICKNESS_M as DEFAULT_THICKNESS_M
from .geometry import point2
from .plan_blocks import AddPlanBlock
from .stairrun import arrowhead

LAYER = 'ARQ-RAMPAS'
COLOR = 153
DEFAULT_WIDTH_M = 3.
APPID = 'INGECAD_ARCH_RAMP'
MARK = 'ramp-v1'
PLAN_MARK = 'ramp-v2'
ROUTE_MARK = 'ramp-route-v1'
CURVED_MARK = 'ramp-curved-v1'
FIXED_CURVED_MARK = 'ramp-curved-v2'
OUTLINE_APPID = 'INGECAD_ARCH_RAMP_OUTLINE'
OUTLINE_MARK = 'ramp-outline-v1'


@dataclass(frozen=True)
class Ramp:
    outline: tuple
    corners: tuple
    position: tuple
    rotation: float
    run_m: float
    percent: float
    arrow: tuple
    footprint: tuple = ()

    @property
    def segments(self):
        return self.outline+self.arrow

    @property
    def label(self):
        return grade_label(self.percent)


def grade_label(percent):
    value = f'{percent:.2f}'.rstrip('0').rstrip('.')
    return f'PTE={("0" if value=="-0" else value).replace(".",",")}%'


def _axis(corners):
    a,b,c,d=corners
    return (tuple((x+y)/2 for x,y in zip(a,d)),tuple((x+y)/2 for x,y in zip(b,c)))


def _station(point,start,end):
    """(along, across) of point in the ramp axis frame, drawing units."""
    ux,uy=end[0]-start[0],end[1]-start[1]
    length=math.hypot(ux,uy)
    ux,uy=ux/length,uy/length
    dx,dy=point[0]-start[0],point[1]-start[1]
    return dx*ux+dy*uy,-dx*uy+dy*ux


def _inside(point,polygon):
    x,y=point;inside=False
    for (ax,ay),(bx,by) in zip(polygon,polygon[1:]+polygon[:1]):
        if (ay>y)!=(by>y) and x<(bx-ax)*(y-ay)/(by-ay)+ax:
            inside=not inside
    return inside


def validate_ramp_outline(outline,start,end):
    """Closed straight outline adapted to a straight ramp.

    The slope plane and centreline stay those of the rectangular ramp:
    the outline may trim or widen the footprint (the retranqueo in
    Alfonso's sketch) but may not run past either end, where the
    surface would leave the start/end levels.
    """
    from .imageclip import valid_polygon
    points=valid_polygon(outline)
    start,end=point2(start),point2(end)
    length=math.dist(start,end)
    if length<=1e-10:
        raise ValueError('Marca dos puntos distintos para la rampa.')
    tol=max(1e-7,length*1e-7)
    stations=[_station(p,start,end) for p in points]
    if any(t<-tol or t>length+tol for t,_ in stations):
        raise ValueError('La polilínea no puede pasar del inicio ni del final de la rampa.')
    if not any(_inside(tuple(start[i]+(end[i]-start[i])*f for i in range(2)),points)
               for f in (.1,.25,.5,.75,.9)):
        raise ValueError('La polilínea debe contener el recorrido de la rampa.')
    return points


def outline_side_chains(outline,start,end):
    """Longest boundary chain on each side, ordered start -> end.

    Railings and handrails run along the sides, parallel to the ramp:
    the transverse edge closing the start or the arrival is never part
    of a side chain, even when an asymmetric outline puts its midpoint
    on one side of the centreline (it used to be swallowed by that
    side's chain and the railing crossed the arrival).  A lateral step
    (retranqueo) stays: both its ends are on the same side, away from
    the ends, so the chain follows the new width without closing
    either end.
    """
    points=tuple(outline)
    length=math.dist(start,end)
    tol=max(1e-9,length*1e-9)
    end_tol=max(1e-7,length*1e-7)
    chains={}
    for side in (-1,1):
        runs=[];run=[]
        for a,b in zip(points,points[1:]+points[:1]):
            (ta,ca),(tb,cb)=_station(a,start,end),_station(b,start,end)
            mid=tuple((x+y)/2 for x,y in zip(a,b))
            closing=(max(ta,tb)<=end_tol or min(ta,tb)>=length-end_tol
                     or (ca>tol and cb<-tol) or (ca<-tol and cb>tol))
            if not closing and side*_station(mid,start,end)[1]>tol:
                if not run:run=[a]
                run.append(b)
            elif run:
                runs.append(run);run=[]
        if run:runs.append(run)
        # The outline is a ring: a chain split by wherever the polyline
        # happens to start is one chain, not two competing runs.
        if len(runs)>1 and runs[-1][-1]==runs[0][0]:
            runs=[runs[-1]+runs[0][1:]]+runs[1:-1]
        if runs:
            chain=max(runs,key=lambda r:sum(math.dist(a,b) for a,b in zip(r,r[1:])))
            if _station(chain[0],start,end)[0]>_station(chain[-1],start,end)[0]:
                chain=chain[::-1]
            chains[side]=tuple(chain)
    return chains


def _inset_chain(chain,side,inset):
    from .stair_railings import offset_path
    if len(chain)<2 or inset<=0.:
        return tuple(chain)
    try:
        return offset_path(chain,-side*inset)
    except ValueError:
        return tuple(chain)


def ramp_geometry(start, end, width_m, rise_m, metres_per_unit, *, alignment=0, railing_side='none', handrail_side='none', outline=()):
    from .handrails import plan_lines
    from .stair_railings import POST_WIDTH_M, sides

    start,end=point2(start),point2(end)
    if not all(map(math.isfinite,(width_m,rise_m,metres_per_unit))) or min(width_m,metres_per_unit)<=0.:
        raise ValueError('El ancho debe ser positivo y el desnivel válido.')
    length=math.dist(start,end)
    run=length*metres_per_unit
    if not math.isfinite(run) or run<=1e-7:
        raise ValueError('Marca dos puntos distintos para la rampa.')
    percent=rise_m/run*100.
    width=width_m/metres_per_unit
    if not math.isfinite(percent) or not math.isfinite(width):
        raise ValueError('Las dimensiones de la rampa son demasiado grandes.')
    ux,uy=((b-a)/length for a,b in zip(start,end))
    if alignment not in (-1,0,1):
        raise ValueError('Alineación de rampa no válida.')
    half=width/2.

    def pt(along,across):
        across+=alignment*half
        return (start[0]+ux*along-uy*across,start[1]+uy*along+ux*across)

    corners=(pt(0.,-half),pt(length,-half),pt(length,half),pt(0.,half))
    base_arrow=length-min(length*.22,width*.20,.24/metres_per_unit)
    spread=min(width*.15,(length-base_arrow)*.75)
    tip=pt(length,0.)
    footprint=validate_ramp_outline(outline,pt(0.,0.),tip) if outline else ()
    if footprint:
        chains=outline_side_chains(footprint,pt(0.,0.),tip)
        inset=min(width*.25,POST_WIDTH_M/metres_per_unit)
        rails=tuple(segment for side in sides(railing_side) if side in chains
                    for segment in zip(_inset_chain(chains[side],side,inset),
                                       _inset_chain(chains[side],side,inset)[1:]))
        from .handrails import WIDTH_M as HANDRAIL_M
        size=HANDRAIL_M/metres_per_unit
        handrails=[]
        for side in sides(handrail_side):
            if side not in chains:continue
            outer=_inset_chain(chains[side],side,size)
            inner=_inset_chain(chains[side],side,2.*size)
            handrails.extend(zip(outer,outer[1:]))
            handrails.extend(zip(inner,inner[1:]))
            handrails.extend(((outer[0],inner[0]),(outer[-1],inner[-1])))
        segments=tuple(zip(footprint,footprint[1:]+footprint[:1]))+rails+tuple(handrails)
    else:
        rail_offset=half-min(width*.25,POST_WIDTH_M/metres_per_unit)
        rails=tuple((pt(0.,side*rail_offset),pt(length,side*rail_offset))
                    for side in sides(railing_side))
        segments=tuple(zip(corners,corners[1:]+corners[:1]))+rails
        segments+=plan_lines((pt(0.,0.),tip),width,metres_per_unit,handrail_side)
    arrow=((pt(0.,0.),tip),*arrowhead(tip,pt(base_arrow,-spread),pt(base_arrow,spread)))
    angle=math.degrees(math.atan2(uy,ux))
    turn=(angle+90.)%180.-90.
    position=pt(length/2.,width/4. if -90.<=angle<90. else -width/4.)
    if any(a==b or not all(map(math.isfinite,(*a,*b))) for a,b in segments+arrow):
        raise ValueError('Las dimensiones son demasiado pequeñas para este dibujo.')
    return Ramp(segments,corners,position,turn,run,percent,arrow,footprint)


@dataclass(frozen=True)
class SectionRamp:
    corners: tuple
    rise_m: float
    thickness_m: float
    railing_side: str
    railing_height_m: float
    linked: bool = True
    handle: str = ''
    handrail_side: str = 'none'
    ends: tuple = (True, True)
    grade_percent: float | None = None
    factor: float | None = None
    railing_kind: str = 'tipo'
    outline: tuple = ()

    @property
    def footprint(self):
        return self.outline or self.corners

    @property
    def axis(self):
        return _axis(self.corners)

    def top_heights(self,base,ring=None,factor=1.):
        """Surface level of each ring vertex on the unchanged slope plane."""
        start,end=self.axis
        start=tuple(v*factor for v in start);end=tuple(v*factor for v in end)
        length=math.dist(start,end)
        return tuple(base+self.rise_m*min(1.,max(0.,_station(point,start,end)[0]/length))
                     for point in (ring if ring is not None else self.footprint))


@dataclass(frozen=True)
class SectionRampRoute:
    points: tuple
    pieces: tuple
    factor: float

    @property
    def inclined_lengths_m(self):
        return tuple(math.dist(a,b)*self.factor for a,b in zip(self.points[::2],self.points[1::2]))

    @property
    def straight_pieces(self):
        return self.pieces[::2]

    @property
    def fixed_rise_m(self):
        return 0.

    def reference_for(self,width_m,radius_m,lengths):
        if not lengths or lengths==self.inclined_lengths_m:
            return self.points
        points=[self.points[0]]
        for i,(a,b) in enumerate(zip(self.points,self.points[1:])):
            dx,dy=b[0]-a[0],b[1]-a[1]
            scale=1. if i%2 else lengths[i//2]/(math.hypot(dx,dy)*self.factor)
            x,y=points[-1]
            points.append((x+dx*scale,y+dy*scale))
        return tuple(points)

    def measure(self,width_m,radius_m,lengths):
        points=self.reference_for(width_m,radius_m,lengths)
        _route_corners(points,width_m/self.factor)
        return lengths,self.fixed_rise_m

    @property
    def rise_m(self):
        return sum(piece.rise_m for piece in self.pieces)

    @property
    def linked(self):
        return self.pieces[0].linked


def _validate_section_data(rise,thickness,side,height,handrail_side='none'):
    from .stair_railings import sides
    sides(side)
    sides(handrail_side)
    if not all(map(math.isfinite,(rise,thickness,height))) or thickness<=0. or not .2<=height<=2.:
        raise ValueError('Grosor, desnivel o altura de barandilla de rampa no válidos.')


def read_ramps(document, entity=None, *, local=False, exclude_arrival=False):
    from .roomdetect import _visible
    from .stair_railings import decode_railing

    inserts=document.doc.modelspace().query('INSERT') if entity is None else (entity,)
    for insert in inserts:
        if not _visible(document.doc,insert):
            continue
        block=document.doc.blocks.get(insert.dxf.name)
        if block is None or not block.block_record.has_xdata(APPID):
            continue
        if exclude_arrival:
            from .ramp_plan_display import representation
            if representation(block.block_record)=='arrival':continue
        tags=tuple((tag.code,tag.value) for tag in block.block_record.get_xdata(APPID))
        if tags and tags[0] in ((1000,CURVED_MARK),(1000,FIXED_CURVED_MARK)):
            from .rampcurved import read_curved_route
            yield read_curved_route(insert,tags,local)
            continue
        if tags and tags[0]==(1000,ROUTE_MARK):
            yield _read_route(insert,tags,local)
            continue
        if (len(tags) not in (13,14,15,16) or tags[0] not in ((1000,MARK),(1000,PLAN_MARK))
                or tuple(c for c,_ in tags[1:13])!=(1000,)+(1040,)*11
                or (len(tags)>=14 and tags[13] not in ((1070,0),(1070,1)))
                or (len(tags)>=15 and tags[14][0]!=1000)
                or (len(tags)==16 and (tags[15][0]!=1040 or not math.isfinite(tags[15][1]) or tags[15][1]<=0.))):
            raise ValueError('Datos de rampa no válidos.')
        side,kind=decode_railing(tags[1][1])
        rise,thickness,height,*coords=(float(value) for _,value in tags[2:13])
        handrail_side=tags[14][1] if len(tags)>=15 else 'none'
        factor=tags[15][1] if len(tags)==16 else None
        _validate_section_data(rise,thickness,side,height,handrail_side)
        matrix=insert.matrix44()
        corners=tuple(point2((x,y) if local else matrix.transform((x,y,0.)))
                      for x,y in zip(coords[::2],coords[1::2]))
        if min(math.dist(a,b) for a,b in zip(corners,corners[1:]+corners[:1]))<=1e-10:
            raise ValueError('Contorno de rampa no válido.')
        linked=len(tags)==13 or bool(tags[13][1])
        outline=()
        if block.block_record.has_xdata(OUTLINE_APPID):
            data=tuple((tag.code,tag.value) for tag in block.block_record.get_xdata(OUTLINE_APPID))
            if (len(data)<8 or data[0]!=(1000,OUTLINE_MARK) or len(data)%2==0
                    or any(c!=1040 or not math.isfinite(v) for c,v in data[1:])):
                raise ValueError('Contorno adaptado de rampa no válido.')
            raw=tuple(zip((v for _,v in data[1::2]),(v for _,v in data[2::2])))
            # Stored in block coordinates, exactly like the corners.
            outline=tuple(point2((x,y) if local else matrix.transform((x,y,0.)))
                          for x,y in raw)
            validate_ramp_outline(outline,*_axis(corners))
        yield SectionRamp(corners,rise,thickness,side,height,linked,str(insert.dxf.handle),handrail_side,
                          factor=factor,railing_kind=kind,outline=outline)


class AddRampRun(AddPlanBlock):
    def __init__(self,document,start,end,width_m,rise_m,factor,*,thickness_m=DEFAULT_THICKNESS_M,
                 alignment=0,railing_side='none',railing_height_m=1.,linked=True,handrail_side='none',railing_kind='tipo',variant='legacy',outline=()):
        from .stair_railings import railing_code

        origin=point2(start)
        _validate_section_data(rise_m,thickness_m,railing_side,railing_height_m,handrail_side)
        self.ramp=ramp_geometry(origin,end,width_m,rise_m,factor,alignment=alignment,
                                railing_side=railing_side,handrail_side=handrail_side,outline=outline)
        ramp=self.ramp
        def local(p):
            return p[0]-origin[0],p[1]-origin[1]
        from .ramp_plan_display import block_options, native_lines, straight_strokes, label_anchor
        from .stair_railings import sides
        lines=(_plan_lines(origin,ramp.outline,ramp.arrow) if variant=='legacy' else
               native_lines(origin,straight_strokes(ramp,factor,len(sides(railing_side)),variant),factor))
        tags=((1000,PLAN_MARK),(1000,railing_code(railing_side,railing_kind)),(1040,rise_m),(1040,thickness_m),(1040,railing_height_m),
              *((1040,v) for point in ramp.corners for v in local(point)),(1070,int(linked)),
              (1000,handrail_side),(1040,factor))
        height=text_height(document,factor,text_type='body')
        center=(tuple((a+b)/2 for a,b in zip(ramp.corners[0],ramp.corners[3])),
                tuple((a+b)/2 for a,b in zip(ramp.corners[1],ramp.corners[2])))
        label_position=label_anchor(ramp.position,center,variant)
        options=block_options(variant)
        if ramp.footprint:
            options['block_xdata']=(*options['block_xdata'],
                (OUTLINE_APPID,((1000,OUTLINE_MARK),
                                 *((1040,v) for point in ramp.footprint for v in local(point)))))
        super().__init__(document,name='Rampa de tramo recto',prefix='ARQ_RAMPA_',layer=LAYER,
                         color=COLOR,origin=origin,lines=lines,appid=APPID,tags=tags,
                         texts=((ramp.label,local(label_position),height,ramp.rotation),),**options)


def _plan_lines(origin,outline,arrow):
    def local(p):
        return tuple(v-o for v,o in zip(p,origin))

    for color,segments in ((0,outline),(1,arrow)):
        attrs={'layer':'0','color':color,'linetype':'BYBLOCK'}
        for a,b in segments:
            yield local(a),local(b),attrs


def _route_corners(points,width,alignment=0):
    from .stair_railings import offset_path

    if not math.isfinite(width) or width<=0. or alignment not in (-1,0,1):
        raise ValueError('Ancho o alineación de rampa no válidos.')
    if any(math.dist(a,b)<=1e-10 for a,b in zip(points,points[1:])):
        raise ValueError('Marca dos puntos distintos para la rampa.')
    right=offset_path(points,(alignment-1)*width/2.)
    left=offset_path(points,(alignment+1)*width/2.)
    rings=tuple(zip(right,right[1:],left[1:],left))
    for (a,b),(r,R,L,l) in zip(zip(points,points[1:]),rings):
        dx,dy=b[0]-a[0],b[1]-a[1]
        if min((q[0]-p[0])*dx+(q[1]-p[1])*dy for p,q in ((r,R),(l,L)))<=0.:
            raise ValueError('Alarga el tramo o el descanso para que quepa el giro.')
    return rings


def route_geometry(points,width_m,rise_m,factor,*,alignment=0,railing_side='none',handrail_side='none',grades=None):
    from .handrails import plan_lines
    from .stair_railings import POST_WIDTH_M, offset_path, sides

    points=tuple(map(point2,points))
    if not math.isfinite(factor) or factor<=0.:
        raise ValueError('Escala de rampa no válida.')
    width=width_m/factor
    rings=_route_corners(points,width,alignment)
    center=offset_path(points,alignment*width/2.)
    lengths=tuple(math.dist(a,b)*factor for a,b in zip(center,center[1:]))
    if min(lengths)<=1e-7:
        raise ValueError('Marca dos puntos distintos para la rampa.')
    if grades is None:
        grades=(100.*rise_m/sum(lengths[::2]),)*(len(points)//2)
    if len(grades)!=len(points)//2 or not all(map(math.isfinite,grades)):
        raise ValueError('Pendientes de rampa no válidas.')
    rises=tuple(length*grades[i//2]/100. if i%2==0 else 0. for i,length in enumerate(lengths))
    outline=[(r,R) for r,R,_,_ in rings]+[(l,L) for _,_,L,l in rings]
    outline.extend((r,l) for r,_,_,l in rings)
    outline.append((rings[-1][1],rings[-1][2]))
    for side in sides(railing_side):
        rail=offset_path(center,side*(width/2.-min(width*.25,POST_WIDTH_M/factor)))
        outline.extend(zip(rail,rail[1:]))
    outline.extend(plan_lines(center,width,factor,handrail_side))
    samples=tuple(ramp_geometry(a,b,width_m,rise,factor) for a,b,rise in zip(center,center[1:],rises))
    arrow=(*zip(center,center[1:]),*samples[-1].arrow[1:])
    return center,tuple(outline),arrow,samples,rises


def _read_route(insert,tags,local):
    from .stair_railings import decode_railing

    if (len(tags)<19 or tuple(c for c,_ in tags[:7])!=(1000,1000,1000,1040,1040,1040,1070)
            or tags[6][1] not in (0,1) or (len(tags)-10)%6!=3
            or any(c!=1040 or not math.isfinite(v) for c,v in tags[7:])):
        raise ValueError('Datos de rampa con descanso no válidos.')
    _,side,hand,thickness,height,factor,linked,*data=(v for _,v in tags)
    side,kind=decode_railing(side)
    width,x,y,*stations=data
    if not math.isfinite(factor) or factor<=0. or any(stations[5::6]):
        raise ValueError('Datos de rampa con descanso no válidos.')
    points=((x,y),*zip(stations[::3],stations[1::3]))
    rises=stations[2::3]
    rings=_route_corners(points,width)
    matrix=insert.matrix44()

    def transform(p):
        return point2(p if local else matrix.transform((*p,0.)))

    pieces=[]
    for i,(ring,rise) in enumerate(zip(rings,rises)):
        _validate_section_data(rise,thickness,side,height,hand)
        pieces.append(SectionRamp(tuple(map(transform,ring)),rise,thickness,side,height,
                                  bool(linked),f'{insert.dxf.handle}:{i}',hand,railing_kind=kind))
    return SectionRampRoute(tuple(map(transform,points)),tuple(pieces),factor)


class AddRampRoute(AddPlanBlock):
    def __init__(self,document,points,width_m,rise_m,factor,*,thickness_m=DEFAULT_THICKNESS_M,
                 alignment=0,railing_side='none',railing_height_m=1.,linked=True,
                 handrail_side='none',grades=None,railing_kind='tipo',variant='legacy'):
        from .stair_railings import railing_code

        if len(points)<4 or len(points)%2:
            raise ValueError('Marca dos tramos inclinados unidos por un descanso.')
        _validate_section_data(rise_m,thickness_m,railing_side,railing_height_m,handrail_side)
        center,outline,arrow,samples,rises=route_geometry(
            points,width_m,rise_m,factor,alignment=alignment,railing_side=railing_side,
            handrail_side=handrail_side,grades=grades)
        origin=point2(points[0])

        def local(p):
            return tuple(v-o for v,o in zip(p,origin))

        tags=((1000,ROUTE_MARK),(1000,railing_code(railing_side,railing_kind)),(1000,handrail_side),(1040,thickness_m),
              (1040,railing_height_m),(1040,factor),(1070,int(linked)),(1040,width_m/factor),
              *((1040,v) for v in local(center[0])),
              *((1040,v) for p,rise in zip(center[1:],rises) for v in (*local(p),rise)))
        height=text_height(document,factor,text_type='body')
        from .ramp_plan_display import block_options, native_lines, route_strokes, label_anchor
        from .stair_railings import sides
        lines=(_plan_lines(origin,outline,arrow) if variant=='legacy' else
               native_lines(origin,route_strokes(center,outline,arrow,factor,width_m/factor,len(sides(railing_side)),variant),factor))
        self.label=samples[0].label
        super().__init__(document,name='Rampa con descanso',prefix='ARQ_RAMPA_',layer=LAYER,color=COLOR,
                         origin=origin,lines=lines,appid=APPID,tags=tags,
                         texts=((sample.label,local(label_anchor(sample.position,center[:2],variant) if i==0 else sample.position),height,sample.rotation)
                                for i,sample in enumerate(samples[:1] if variant=='start' else samples[::2])),**block_options(variant))
