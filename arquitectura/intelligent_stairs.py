# SPDX-License-Identifier: GPL-3.0-or-later
"""Catalogue stair data in block-local coordinates, independent of plan strokes.
Vertical dimensions are architectural inputs, not structural sizing.
"""
from dataclasses import dataclass, replace
import math
from .building_defaults import DEFAULT_FLIGHT_RISE_M, DEFAULT_STAIR_THICKNESS_M
from .roomdetect import _visible

APPID='INGECAD_ARCH_STAIR'
MARK='stair-v1'
PLAN_MARK='SIMPLE_PLAN'
LOCAL_RISE_MARK='STAIR_SLAB_RISE_V1'
SLAB_START_MARK='STAIR_SLAB_START_V1'
EPS=1e-8

def add(a,b): return (a[0]+b[0],a[1]+b[1])
def sub(a,b): return (a[0]-b[0],a[1]-b[1])
def mul(a,k): return (a[0]*k,a[1]*k)
def dot(a,b): return a[0]*b[0]+a[1]*b[1]
def unit(a,b): return mul(sub(b,a),1/math.dist(a,b))
def quad(a,b,w):
    u=unit(a,b); n=mul((-u[1],u[0]),w/2)
    return (add(a,n),add(b,n),sub(b,n),sub(a,n))

def quad_offsets(a,b,left,right):
    u=unit(a,b); n=(-u[1],u[0])
    return (add(a,mul(n,left)),add(b,mul(n,left)),sub(b,mul(n,right)),sub(a,mul(n,right)))

def _interior_side(route,leg):
    # +1 when the inside of the turn(s) is on the left of travel.
    signs=[]
    for vertex in (leg,leg+1):
        if 0<vertex<len(route):
            u=unit(*route[vertex-1]); v=unit(*route[vertex])
            cross=u[0]*v[1]-u[1]*v[0]
            if abs(cross)>1e-12: signs.append(1 if cross>0 else -1)
    return signs[0] if signs else 0

def flight_offsets(route,flights,width,widths):
    """(left,right) distances from each centre line. The inner face stays
    where the general width put it; any extra width grows outwards,
    enlarging the stairwell opening instead of narrowing the eye."""
    out=[]
    for i,(_,_,_,leg) in enumerate(flights):
        w=widths[i] if widths else width
        side=_interior_side(route,leg) if widths else 0
        if not side:
            out.append((w/2,w/2))
        elif side>0:
            out.append((width/2,w-width/2))
        else:
            out.append((w-width/2,width/2))
    return tuple(out)

def route_offsets(route,flights,width,widths):
    """(left,right) distances per route leg; landing legs take the wider
    neighbouring flight, anchored on the inner longitudinal edge."""
    per_flight=flight_offsets(route,flights,width,widths)
    out=[]
    for leg in range(len(route)):
        owners=[per_flight[i] for i,f in enumerate(flights) if f[3]==leg]
        if owners:
            out.append(owners[0]); continue
        before=[i for i,f in enumerate(flights) if f[3]<leg]
        after=[i for i,f in enumerate(flights) if f[3]>leg]
        neighbours=[*(before[-1:]),*(after[:1])]
        depth=max((widths[i] if widths else width) for i in neighbours) if neighbours else width
        side=_interior_side(route,leg) if widths else 0
        if not side:
            out.append((depth/2,depth/2))
        elif side>0:
            out.append((width/2,depth-width/2))
        else:
            out.append((depth-width/2,width/2))
    return tuple(out)


def tags(segments,origin,counts,width,tread,thickness=DEFAULT_STAIR_THICKNESS_M,rise=DEFAULT_FLIGHT_RISE_M,railing_side="none",railing_height_m=1.,handrail_side="none",railing_kind='tipo', *, landing_pattern=None, exit_landing_pattern=None, local_rise=False, slab_start=False, flight_widths=None):
    """Store exact ordered flights as local centre lines, with tread counts."""
    thickness,rise=float(thickness),float(rise)
    if not all(math.isfinite(x) for x in (thickness,rise)) or not .01<=thickness<=1 or not 0<=rise<=30:
        raise ValueError('Espesor de escalera o desnivel no valido.')
    arrow=[(a,b) for a,b,c in segments if c==1][:-3]
    if len(counts)==1: legs=[0]
    elif len(counts)==2: legs=[0,len(arrow)-1]
    else: legs=[0,2,3] if len(arrow)==4 else [0,1,2]
    data=[(1000,MARK),(1040,thickness),(1040,rise),(1040,float(width))]
    for i,(n,leg) in enumerate(zip(counts,legs)):
        a,b=arrow[leg]; u=unit(a,b)
        if i==0: b=add(a,mul(u,n*tread))
        elif i==len(counts)-1: a=sub(b,mul(u,n*tread))
        else: a=add(a,mul(u,width/2)); b=add(a,mul(u,n*tread))
        data.extend([(1000,'FLIGHT'),(1070,n),(1040,a[0]-origin[0]),(1040,a[1]-origin[1]),(1040,b[0]-origin[0]),(1040,b[1]-origin[1]),(1070,leg)])
    for a,b in arrow:
        data.extend([(1000,'ROUTE'),(1040,a[0]-origin[0]),(1040,a[1]-origin[1]),(1040,b[0]-origin[0]),(1040,b[1]-origin[1])])
    from .stair_railings import railing_code, sides
    code=railing_code(railing_side,railing_kind)
    sides(handrail_side)
    if not math.isfinite(railing_height_m) or not .2<=railing_height_m<=2.:raise ValueError("Altura de barandilla no valida.")
    if railing_side!="none" or railing_kind!='tipo':data.extend([(1000,"RAIL"),(1000,code),(1040,float(railing_height_m))])
    if handrail_side!="none":data.extend([(1000,"HANDRAIL"),(1000,handrail_side),(1040,float(railing_height_m))])
    if landing_pattern is not None:
        from .stair_winders import division_count
        division_count(landing_pattern)
        data.extend(((1000,'WINDER-V1'),(1000,landing_pattern)))
    if exit_landing_pattern is not None:
        if landing_pattern is None:
            raise ValueError('Falta la configuración del primer descanso.')
        division_count(exit_landing_pattern)
        data.extend(((1000,'EXIT-WINDER-V1'),(1000,exit_landing_pattern)))
    if local_rise:
        data.append((1000,LOCAL_RISE_MARK))
    if slab_start:
        data.append((1000,SLAB_START_MARK))
    if flight_widths and any(abs(float(w)-float(width))>1e-12 for w in flight_widths):
        if len(flight_widths)!=len(counts) or any(not math.isfinite(float(w)) or float(w)<=0 for w in flight_widths):
            raise ValueError('Anchos de tramo no válidos.')
        data.append((1000,'FLIGHT-WIDTHS-V1'))
        data.extend((1040,float(w)) for w in flight_widths)
    data.append((1000,PLAN_MARK))
    return data

@dataclass(frozen=True)
class Stair:
    flights: tuple
    route: tuple
    width: float
    thickness_m: float
    rise_m: float
    matrix: object
    handle: str
    railing_side: str = "none"
    railing_height_m: float = 1.
    handrail_side: str = "none"
    railing_kind: str = "tipo"
    landing_pattern: str | None = None
    exit_landing_pattern: str | None = None
    local_rise: bool = False
    slab_start: bool = False
    plan_only: bool = False
    flight_widths: tuple = ()

    def width_for(self,index):
        return self.flight_widths[index] if self.flight_widths else self.width

    def offsets_for(self,index):
        widths=self.flight_widths or tuple(self.width for _ in self.flights)
        return flight_offsets(self.route,self.flights,self.width,widths)[index]

    def route_offsets(self):
        widths=self.flight_widths or tuple(self.width for _ in self.flights)
        return route_offsets(self.route,self.flights,self.width,widths)

    @property
    def uses_slab_levels(self):
        return self.local_rise or self.slab_start

    def point(self,p):
        v=self.matrix.transform((*p,0)); return (float(v.x),float(v.y))

    @property
    def terminal_quarter(self):
        return len(self.flights)==2 and self.flights[1][2]==0

    @property
    def eye(self):
        """Clear gap between parallel opposing flights, in block-local units."""
        if len(self.flights)<2 or self.terminal_quarter:
            return None
        a,b = self.flights[0][:2]
        c,d = self.flights[1][:2]
        u = unit(a,b)
        if dot(u,unit(c,d))>-.999999:
            return None
        gap = abs(dot(sub(c,b),(-u[1],u[0])))-self.width
        return gap if gap>self.width*1e-12 else 0.


def read_stairs(document, entity=None, *, include_plan=False):
    from .stair_plan import APPID as PLAN_APPID, plan_stair_data

    inserts=document.doc.modelspace().query('INSERT') if entity is None else (entity,)
    for ins in inserts:
        if not _visible(document.doc,ins):continue
        block=document.doc.blocks.get(ins.dxf.name)
        if block is None:continue
        # Block record is authoritative: its coordinates are never transformed
        # by native MOVE/ROTATE/MIRROR of an individual INSERT.
        rec=block.block_record
        if rec.has_xdata(APPID):
            yield stair_from_tags(ins, rec.get_xdata(APPID))
        elif include_plan and rec.has_xdata(PLAN_APPID):
            stair, variant, _ = plan_stair_data(ins, rec)
            if variant != 'arrival':
                yield replace(stair, plan_only=True)


def stair_from_tags(ins, tags):
    from .stair_railings import decode_railing, sides

    values = [tag.value for tag in tags]
    if len(values)<4 or values[0]!=MARK:raise ValueError('Datos de escalera inteligente no validos.')
    depth,rise,width=map(float,values[1:4]); flights=[];route=[];i=4;rail_side="none";rail_height=1.;handrail_side="none"
    rail_kind='tipo'
    landing_pattern=exit_landing_pattern=None
    local_rise=slab_start=False;flight_widths=()
    while i<len(values):
        if values[i]=='FLIGHT':
            n=int(values[i+1]);a=tuple(map(float,values[i+2:i+4]));b=tuple(map(float,values[i+4:i+6]));leg=int(values[i+6]);i+=7
            if not 0<=n<=1000 or (n>0 and math.dist(a,b)<=EPS) or (n==0 and math.dist(a,b)>EPS):raise ValueError('Tramo de escalera no valido.')
            flights.append((a,b,n,leg))
        elif values[i]=='ROUTE':route.append((tuple(map(float,values[i+1:i+3])),tuple(map(float,values[i+3:i+5]))));i+=5
        elif values[i] in ('WINDER-V1','EXIT-WINDER-V1'):
            from .stair_winders import PATTERNS
            is_exit = values[i]=='EXIT-WINDER-V1'
            existing = exit_landing_pattern if is_exit else landing_pattern
            if (existing is not None or i+1>=len(values)
                    or values[i+1] not in dict(PATTERNS).values()):
                raise ValueError('División del descanso no válida.')
            if is_exit:
                exit_landing_pattern = values[i+1]
            else:
                landing_pattern = values[i+1]
            i+=2
        elif values[i]==PLAN_MARK:
            i+=1
        elif values[i]==LOCAL_RISE_MARK:
            local_rise=True
            i+=1
        elif values[i]==SLAB_START_MARK:
            slab_start=True
            i+=1
        elif values[i]=='FLIGHT-WIDTHS-V1':
            # Widths follow, one per flight; count known once flights parsed,
            # but tag is written last, so take remaining numeric values.
            j=i+1
            while j<len(values) and isinstance(values[j],(int,float)):
                j+=1
            flight_widths=tuple(map(float,values[i+1:j]));i=j
        elif values[i] in ('RAIL','HANDRAIL'):
            side=str(values[i+1]);rail_height=float(values[i+2])
            if values[i]=='RAIL':
                rail_side,rail_kind=decode_railing(side)
            else:
                sides(side)
                handrail_side=side
            i+=3
            if not .2<=rail_height<=2.:raise ValueError('Altura de barandilla no valida.')
        else:raise ValueError('Datos de escalera no validos.')
    if flight_widths and (len(flight_widths)!=len(flights) or any(w<=0 for w in flight_widths)):raise ValueError('Anchos de tramo no válidos.')
    if not 1<=len(flights)<=3 or width<=0 or not .01<=depth<=1 or not 0<=rise<=30 or any(not 0<=leg<len(route) for a,b,n,leg in flights):raise ValueError('Datos de escalera no validos.')
    terminal_quarter=(len(flights)==2 and len(route)==2 and landing_pattern is not None
                      and exit_landing_pattern is None)
    terminal_three=(len(flights)==3 and len(route)==4 and exit_landing_pattern is not None)
    if any(n==0 for _,_,n,_ in flights) and (not (terminal_quarter or terminal_three) or any(n==0 for _,_,n,_ in flights[:-1])):
        raise ValueError('Tramo de escalera no válido.')
    if exit_landing_pattern is not None and landing_pattern is None:
        raise ValueError('Falta la configuración del primer descanso.')
    stair = Stair(tuple(flights),tuple(route),width,depth,rise,ins.matrix44(),str(ins.dxf.handle),
                  rail_side,rail_height,handrail_side,rail_kind,landing_pattern,exit_landing_pattern,local_rise,slab_start,False,flight_widths)
    if landing_pattern is not None:
        from .stair_winders import model_landings
        expected = 3 if exit_landing_pattern is not None else 2
        route_lengths = (3,4) if exit_landing_pattern is not None else (2,3)
        if len(flights)!=expected or len(route) not in route_lengths:
            raise ValueError('Datos de tramos y descansos incompatibles.')
        model_landings(stair)
    return stair

def riser_count(stair):
    from .stair_winders import division_count
    extra = sum(division_count(pattern)-1 for pattern in
                (stair.landing_pattern,stair.exit_landing_pattern) if pattern is not None)
    return sum(n+1 for _,_,n,_ in stair.flights)+extra


def panels(stair,base,rise,*,section=False):
    """(footprint in source units, top elevation m, underside at each vertex).
    Landings are at the level after the final riser of each flight. The
    flight underside is a sloping plane whose depth is measured vertically.
    Section projection uses a common underside for a divided landing.
    """
    for poly,z,under,_ in _panels(stair,base,rise,section):
        yield poly,z,under


def _panels(stair,base,rise,section):
    rise=stair.rise_m or rise
    if rise<=0:return
    count=riser_count(stair);h=rise/count;step=0;depth=stair.thickness_m
    def transformed(poly,z,bottom,turn=None):
        return tuple(stair.point(p) for p in poly),z,tuple(bottom),turn
    from .stair_winders import model_landings
    landings = model_landings(stair) if stair.landing_pattern is not None else ()
    for i,(a,b,n,leg) in enumerate(stair.flights):
        if i and landings:
            _,cells = landings[i-1]
            landing_bottom = base+step*h-depth
            for j,poly in enumerate(cells):
                z = base+(step+j)*h
                bottom = landing_bottom if section else z-depth
                yield transformed(poly,z,(bottom,)*len(poly),i-1)
            step += len(cells)-1
        elif i:
            prev=stair.flights[i-1]; path=[prev[1]]+[stair.route[k][1] for k in range(prev[3],leg)]+[a]
            z=base+step*h
            offsets=stair.route_offsets()
            segments=[(p,q,offsets[prev[3]+j]) for j,(p,q) in enumerate(zip(path,path[1:]))
                      if math.dist(p,q)>EPS]
            for p,q,(left,right) in segments:
                yield transformed(quad_offsets(p,q,left,right),z,[z-depth]*4)
            for (p,q,off_a),(r,s,off_b) in zip(segments,segments[1:]):
                if math.dist(q,r)>EPS:continue
                u,v=unit(p,q),unit(r,s)
                if abs(dot(u,v))>.999:continue
                def meet(sign_a,sign_b):
                    na=(-u[1],u[0]); nb=(-v[1],v[0])
                    A=add(q,mul(na,sign_a)); B=add(q,mul(nb,sign_b))
                    det=u[0]*v[1]-u[1]*v[0]
                    t=((B[0]-A[0])*v[1]-(B[1]-A[1])*v[0])/det
                    return add(A,mul(u,t))
                poly=(meet(off_a[0],off_b[0]),meet(off_a[0],-off_b[1]),
                      meet(-off_a[1],-off_b[1]),meet(-off_a[1],off_b[0]))
                yield transformed(poly,z,[z-depth]*4)
        for j in range(n):
            p=add(a,mul(sub(b,a),j/n));q=add(a,mul(sub(b,a),(j+1)/n));z=base+(step+j+1)*h
            # The underside is parallel to the flight's lower tread-corner
            # pitch line. Its vertical offset is constant and the adjacent
            # tread panels share the very same sloping bottom surface.
            lo=z-h-depth;hi=z-depth
            yield transformed(quad_offsets(p,q,*stair.offsets_for(i)),z,(lo,hi,hi,lo))
        step+=n+1


@dataclass(frozen=True)
class LandingSoffit:
    start: float
    end: float
    datum: float
    lift: float

    def at(self,x):
        return self.datum+self.lift*max(0.,min(1.,(x-self.start)/(self.end-self.start)))


@dataclass(frozen=True)
class LandingCut:
    returns: bool
    strips: tuple
    axial: bool
    soffit: LandingSoffit | None = None


def _landing_cut(stair,cut,index,strips):
    """Use a developed profile where the cutting line crosses consecutive treads."""
    if len(strips)<2:
        return None
    strips=tuple(sorted(strips))
    tolerance=1e-7
    if any(abs(a[1]-b[0])>tolerance for a,b in zip(strips,strips[1:])):
        return None
    heights=[strip[4] for strip in strips]
    if not (all(b-a>EPS for a,b in zip(heights,heights[1:]))
            or all(a-b>EPS for a,b in zip(heights,heights[1:]))):
        return None
    a,b,_,_=stair.flights[index]
    c,d,n,leg=stair.flights[index+1]
    outgoing=unit(c,d) if n else unit(*stair.route[leg])
    alignment=abs(dot(unit(stair.point(a),stair.point(b)),cut.u))
    from .stair_winders import division_count
    pattern=(stair.landing_pattern,stair.exit_landing_pattern)[index]
    axial=(alignment<EPS or alignment>1-EPS) and len(strips)==division_count(pattern)
    return LandingCut(dot(unit(a,b),outgoing)<-.999,strips,axial)


def _landing_soffit(landing, riser):
    strips=landing.strips
    if not landing.returns and len(strips)==2:
        return None
    forward=strips[0][4]<strips[-1][4]
    lowest,highest=(strips[0],strips[-1]) if forward else (strips[-1],strips[0])
    end=highest[1] if forward else highest[0]
    start=(lowest[1] if forward else lowest[0]) if landing.returns else (strips[0][0]+strips[-1][1])/2
    lift=highest[4]-lowest[4]-(0. if landing.returns else riser)
    if lift<=EPS or abs(end-start)<=EPS:
        return None
    profile=LandingSoffit(start,end,lowest[2],lift)

    # Oblique cuts can pass briefly through a low tread near the pivot.
    # Retain the common underside if the ramp would cross its tread.
    if any(max(profile.at(x),profile.at(X))>=z-EPS for x,X,_,_,z in strips):
        return None
    return profile


def _developed_strips(strips,soffit):
    result=[]
    for x,X,_,_,z in strips:
        stations=(x,soffit.start,X) if x+EPS<soffit.start<X-EPS else (x,X)
        result.extend((a,b,soffit.at(a),soffit.at(b),z) for a,b in zip(stations,stations[1:]))
    return result


def cut_geometry(stair,cut,f,base,rise):
    from .planar_geometry import intervals
    result=[]
    turns={}
    for poly,z,under,turn in _panels(stair,base,rise,True):
        if max(under)-min(under)<=EPS:
            strips=[(x,X,under[0],under[0],z) for x,X in intervals(cut,poly,f)]
            (result if turn is None else turns.setdefault(turn,[])).extend(strips)
            continue
        a,b,c,d=poly; v=sub(b,a);w=sub(d,a);det=v[0]*w[1]-v[1]*w[0]
        if abs(det)<EPS:continue
        def low(t):
            p=sub(cut.point(t,f),a);s=(p[0]*w[1]-p[1]*w[0])/det
            return under[0]+max(0.,min(1.,s))*(under[1]-under[0])
        for x,X in intervals(cut,poly,f):result.append((x,X,low(x),low(X),z))
    landing_cuts={}
    riser=(stair.rise_m or rise)/riser_count(stair) if turns else 0.
    for index,strips in turns.items():
        landing=_landing_cut(stair,cut,index,strips)
        if landing is None:
            result.extend(strips)
            continue
        soffit=_landing_soffit(landing,riser)
        landing_cuts[index]=LandingCut(landing.returns,landing.strips,landing.axial,soffit)
        result.extend(_developed_strips(strips,soffit) if soffit else strips)
    return result,landing_cuts


def cut_polygons(stair,cut,f,base,rise):
    return cut_geometry(stair,cut,f,base,rise)[0]


def outline(pieces):
    """Union of cut strips, with a constant or inclined top and bottom."""
    from .planar_geometry import subtract
    if not pieces:return []
    def low(p,x):return p[2]+(p[3]-p[2])*(x-p[0])/(p[1]-p[0])
    def high(p,x):
        return p[4]+(p[5]-p[4])*(x-p[0])/(p[1]-p[0]) if len(p)==6 else p[4]
    xs=sorted({x for p in pieces for x in p[:2]}); events=set(xs)
    # Add intersections of overlapping lower/upper boundaries so the order
    # of the vertical intervals cannot change inside a sweep strip.
    for a,b in zip(xs,xs[1:]):
        if b-a<=EPS:continue
        active=[p for p in pieces if p[0]<(a+b)/2<p[1]]
        edges=[(low(p,a),low(p,b)) for p in active]+[(high(p,a),high(p,b)) for p in active]
        for i,(l,r) in enumerate(edges):
            for L,R in edges[i+1:]:
                if (l-L)*(r-R)<0:events.add(a+(b-a)*(l-L)/((l-L)-(r-R)))
    out=[];prev=[];xs=sorted(events)
    for a,b in zip(xs,xs[1:]):
        if b-a<=EPS:continue
        mid=(a+b)/2; active=sorted((p for p in pieces if p[0]<mid<p[1]),key=lambda p:low(p,mid));groups=[]
        for p in active:
            if groups and low(p,mid)<=high(groups[-1][1],mid)+EPS:
                lower,upper=groups[-1]
                if high(p,mid)>high(upper,mid):
                    groups[-1]=(lower,p)
            else:groups.append((p,p))
        start=[(low(p,a),high(q,a)) for p,q in groups];end=[(low(p,b),high(q,b)) for p,q in groups]
        out.extend(((a,l),(a,r)) for l,r in subtract(start,prev)+subtract(prev,start))
        for p,q in groups:
            out.extend([((a,high(q,a)),(b,high(q,b))),((a,low(p,a)),(b,low(p,b)))])
        prev=end
    out.extend(((xs[-1],l),(xs[-1],r)) for l,r in prev if r-l>EPS)
    return out


def end_riser(stair,base,rise):
    rise=stair.rise_m or rise
    if rise<=0:return None
    a,b,n,leg=stair.flights[-1]
    u=unit(a,b) if n else unit(*stair.route[leg])
    left,right=stair.offsets_for(len(stair.flights)-1)
    n=(-u[1],u[0]); h=rise/riser_count(stair)
    return stair.point(add(b,mul(n,left))),stair.point(sub(b,mul(n,right))),base+rise-h,base+rise


def risers(stair,base,rise):
    rise = stair.rise_m or rise
    if rise<=0:
        return
    if stair.landing_pattern is not None:
        from .stair_winders import model_landings
        h = rise/riser_count(stair)
        step = 0
        for flight,(divisions,cells) in zip(stair.flights,model_landings(stair)):
            step += flight[2]+1
            for j,(a,b) in enumerate(divisions):
                z = base+(step+j)*h
                yield stair.point(a),stair.point(b),z,z+h
            step += len(cells)-1
    if terminal := end_riser(stair,base,rise):
        yield terminal


def section_risers(stair,cut,f,base,rise):
    result=[]
    for a,b,z,Z in risers(stair,base,rise):
        x,y=cut.xy(a,f);X,Y=cut.xy(b,f)
        if y*Y<0 or abs(y)<=EPS or abs(Y)<=EPS:
            if abs(Y-y)>EPS:
                t=x+(X-x)*(-y)/(Y-y)
                if -EPS<=t<=cut.length+EPS:result.append(((t,z),(t,Z)))
            elif abs(y)<=EPS:
                # A cut exactly along the terminal riser only sees its face.
                for t in (max(0.,min(x,X)),min(cut.length,max(x,X))):
                    if 0<=t<=cut.length:result.append(((t,z),(t,Z)))
    return result


def section_stair(stair,cut,f,base,rise):
    return outline(cut_polygons(stair,cut,f,base,rise))+section_risers(stair,cut,f,base,rise)


def hide_cut_line(line,pieces):
    """Hide a horizontal/vertical projected line behind actual stair solids."""
    from .planar_geometry import subtract
    a,b=line;x,z=a;X,Z=b;hidden=[]
    if abs(X-x)<EPS:
        for l,r,y,Y,top in pieces:
            if l-EPS<=x<=r+EPS:
                low=y+(Y-y)*max(0.,min(1.,(x-l)/(r-l)))
                hidden.append((low,top))
        return [((x,l),(x,r)) for l,r in subtract([tuple(sorted((z,Z)))],hidden)]
    if abs(Z-z)<EPS:
        for l,r,y,Y,top in pieces:
            if z>top+EPS:continue
            if abs(Y-y)<EPS:
                if y<=z+EPS:hidden.append((l,r))
            else:
                t=l+(r-l)*(z-y)/(Y-y)
                if Y>y:hidden.append((l,min(r,t)))
                else:hidden.append((max(l,t),r))
        return [((l,z),(r,z)) for l,r in subtract([tuple(sorted((x,X)))],hidden)]
    return [line]


def projection_pieces(top,bottom):
    """Projected volume of a single tread/landing; underside is affine."""
    xs=sorted({p[0] for p in bottom});z=top[0][2];result=[]
    def height(p,q,x):return p[2]+(q[2]-p[2])*(x-p[0])/(q[0]-p[0])
    for a,b in zip(xs,xs[1:]):
        if b-a<=EPS:continue
        mid=(a+b)/2
        es=[(p,q) for p,q in zip(bottom,bottom[1:]+bottom[:1]) if min(p[0],q[0])<mid<max(p[0],q[0])]
        if not es:continue
        p,q=min(es,key=lambda e:height(*e,mid))
        result.append((a,b,height(p,q,a),height(p,q,b),z))
    return result


def face(vertices):
    """Convex projected face and its affine viewing depth."""
    p=tuple((v[0],v[2]) for v in vertices)
    a=p[0]
    bounds=(min(v[0] for v in p),max(v[0] for v in p),min(v[1] for v in p),max(v[1] for v in p))
    span=max(bounds[1]-bounds[0],bounds[3]-bounds[2])
    local=tuple(sub(v,a) for v in p)
    area=sum(x*Z-X*z for (x,z),(X,Z) in zip(local,local[1:]+local[:1]))
    # Test projected thickness, not just an absolute area. Otherwise a
    # nearly edge-on face can get an enormous fictitious depth gradient.
    if abs(area)<=EPS*span:
        return None
    det,i,j=max(((local[i][0]*local[j][1]-local[i][1]*local[j][0],i,j)
                 for i in range(1,len(p)-1) for j in range(i+1,len(p))),
                key=lambda pair:abs(pair[0]))
    if det==0.:
        return None
    b,c=local[i],local[j]
    depth=vertices[0][1]
    y,Y=vertices[i][1]-depth,vertices[j][1]-depth
    gradient=((y*c[1]-Y*b[1])/det,(b[0]*Y-c[0]*y)/det)
    if area<0:
        p=tuple(reversed(p))
    return p,a,depth,gradient,bounds


def clip_face(A,B,F,*,margin=EPS):
    p,o,y,k,bb=F;dx,dz=B[0]-A[0],B[1]-A[1]
    pad=max(EPS,margin)
    if (max(A[0],B[0])<bb[0]-pad or min(A[0],B[0])>bb[1]+pad
            or max(A[1],B[1])<bb[2]-pad or min(A[1],B[1])>bb[3]+pad):
        return None
    lo,hi=0.,1.
    for a,b in zip(p,p[1:]+p[:1]):
        v=sub(b,a);l=math.hypot(*v)
        if l<=EPS:continue
        c=(v[0]*(A[1]-a[1])-v[1]*(A[0]-a[0]))/l+margin
        d=(v[0]*dz-v[1]*dx)/l
        if abs(d)<EPS:
            if c<0:return None
        elif d>0:lo=max(lo,-c/d)
        else:hi=min(hi,-c/d)
        if hi-lo<=EPS:return None
    return lo,hi,y+dot(sub(A,o),k),dot(sub(B,A),k)


def positive_range(a,b,v,slope):
    # t in [a,b] where v+slope*t >= 0
    if abs(slope)<=EPS:return [(a,b)] if v>=0 and b-a>EPS else []
    if slope>0:a=max(a,-v/slope)
    else:b=min(b,-v/slope)
    return [(a,b)] if b-a>EPS else []


def _split_landing_x(ring,x):
    left=[];right=[]
    for a,b in zip(ring,ring[1:]+ring[:1]):
        if a[0]<=x:left.append(a)
        if a[0]>=x:right.append(a)
        if (a[0]-x)*(b[0]-x)<0:
            p=(x,a[1]+(b[1]-a[1])*(x-a[0])/(b[0]-a[0]),a[2])
            left.append(p)
            right.append(p)
    return tuple(left),tuple(right)


def _projected_landing(top,underside,landing):
    """Split the projected tread at changes in the developed underside pitch."""
    z=top[0][2]
    if landing.axial:
        # A full transverse section uses the nosings at the cut. The
        # diagonal nosings further back would otherwise cover the lower rail.
        strip=next((s for s in landing.strips if abs(z-s[4])<=EPS),None)
        if strip is not None:
            _,top=_split_landing_x(top,strip[0])
            top,_=_split_landing_x(top,strip[1])
            if len(top)<3:
                return
    soffit=landing.soffit
    if soffit is None:
        yield top,tuple((x,y,underside) for x,y,_ in top)
        return
    ceiling=z-10*EPS
    stop=soffit.end
    if soffit.datum<ceiling<soffit.datum+soffit.lift:
        stop=soffit.start+(soffit.end-soffit.start)*(ceiling-soffit.datum)/soffit.lift
    polygons=[top]
    for x in sorted((soffit.start,stop)):
        far=polygons[-1]
        if not min(p[0] for p in far)+EPS<x<max(p[0] for p in far)-EPS:
            continue
        polygons[-1:]=_split_landing_x(far,x)
    for ring in polygons:
        yield ring,tuple((x,y,min(soffit.at(x),ceiling)) for x,y,_ in ring)


def projected_geometry(stairs, f, base, rise, transform, *, section=False, landing_cuts=None):
    """Build the 2D envelope and depth masks of the visible-side stair solids."""
    from .stair_railings import clip_prism, prism_faces

    def point(p, z):
        return transform(mul(p, f), z)

    pieces, faces, strokes = [], [], []
    for stair in stairs:
        for poly,z,underside,turn in _panels(stair,base,rise,section):
            top = tuple(point(p, z) for p in poly)
            bottom = tuple(point(p, h) for p, h in zip(poly, underside))
            if abs(underside[1] - underside[0]) > EPS:
                strokes.append((top[0], top[3]))
            landing=landing_cuts.get(turn) if landing_cuts else None
            prisms=_projected_landing(top,underside[0],landing) if landing else ((top,bottom),)
            for upper,lower in prisms:
                if section:
                    upper,lower=clip_prism(upper,lower)
                if upper:
                    pieces.extend(projection_pieces(upper,lower))
                    faces.extend(prism_faces(upper,lower))
        for a,b,z,Z in risers(stair,base,rise):
            strokes.extend(((point(a, z), point(a, Z)), (point(b, z), point(b, Z)),
                            (point(a, Z), point(b, Z))))
    return outline(pieces), faces, strokes


def projected_lines(geometry, occluders, *, cut=None):
    """Hide stair outlines and nosings behind nearer opaque surfaces."""
    from .section_visibility import clip_segment_x, visible_surface_line
    from .stair_railings import visible_line

    outline_lines, faces, strokes = geometry
    lines = [part for line in outline_lines
             for part in visible_surface_line(line, faces, occluders, strict=-1e-6)]
    masks = (*faces, *occluders)
    for P, Q in strokes:
        if cut is not None:
            if min(P[1], Q[1]) >= -EPS:
                continue
            if P[1] > Q[1]:
                P, Q = Q, P
            if Q[1] > 0:
                t = P[1] / (P[1] - Q[1])
                Q = (P[0]+t*(Q[0]-P[0]), 0., P[2]+t*(Q[2]-P[2]))
        lines.extend(visible_line(P, Q, masks))
    if cut is not None:
        lines = [part for line in lines for part in clip_segment_x(line, 0., cut.length)]
    return lines


def elevation_lines(stairs, f, u, d, base, rise, occluders):
    """Orthographic stair outline, nosings and railings in metres."""
    from .stair_railings import paths,project
    from .handrails import WIDTH_M,project as project_handrails

    def transform(p, z):
        return dot(p, u), dot(p, d), z

    geometry = projected_geometry(stairs, f, base, rise, transform)
    lines = projected_lines(geometry, occluders)
    masks = (*occluders, *geometry[1])
    for stair in stairs:
        if stair.railing_side != "none":
            _, railing = project(stair, f, base, rise, transform, masks)
            lines.extend(railing)
        if stair.handrail_side!="none":
            rail=paths(stair,f,base,rise,side=stair.handrail_side,inset_m=1.5*WIDTH_M)
            _,visible=project_handrails(rail,stair.railing_height_m,transform,masks)
            lines.extend(visible)
    # Exterior views start at grade, including when the first tread's
    # structural underside dips below the finished ground-floor datum.
    visible = []
    for a, b in lines:
        if a[1] > b[1]:
            a, b = b, a
        if b[1] <= EPS:
            continue
        if a[1] < 0.:
            t = -a[1] / (b[1] - a[1])
            a = (a[0] + t * (b[0] - a[0]), 0.)
        visible.append((a, b))
    return visible


def draw_stairs(drawing, stairs, factor, base):
    """Send stair faces and accessories to the architectural 3D projections."""
    from .handrails import WIDTH_M, draw as draw_handrail
    from .stair_railings import components, draw_components, draw_prism, paths

    for stair in stairs:
        if stair.rise_m<=0:
            continue
        def xy(point):
            return mul(point,factor)
        for ring,top,bottom in panels(stair,base,stair.rise_m):
            draw_prism(drawing,tuple(map(xy,ring)),bottom,(top,)*len(ring))
        for a,b,z,Z in risers(stair,base,stair.rise_m):
            a,b = xy(a),xy(b)
            drawing.surface(((*a,z),(*b,z),(*b,Z),(*a,Z)),outline=True)
        if stair.railing_side != 'none':
            draw_components(drawing,components(stair,factor,base,stair.rise_m))
        if stair.handrail_side != 'none':
            path = paths(stair,factor,base,stair.rise_m,side=stair.handrail_side,inset_m=1.5*WIDTH_M)
            draw_handrail(drawing,path,stair.railing_height_m)
