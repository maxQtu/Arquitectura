# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan railings and orthographic projections, using native DXF blocks.

Centreline coordinates are block-local (plain XDATA doubles, not WCS points).
The INSERT matrix is authoritative after MOVE/COPY/ROTATE/MIRROR. All lengths
except centreline coordinates are in metres, as for other catalogue objects.
"""
from dataclasses import dataclass, replace
import hashlib
import math
import uuid

from core.commands import Command
from ezdxf.entities import Insert
from .actions import _check_modelspace
from .annotations import unit_factor

LAYER = 'ARQ-BARANDILLAS'
COLOR = 153
VALLADO_LAYER = 'ARQ-VALLADOS'
VALLADO_COLOR = 8
VALLADO_KINDS = ('peto', 'torsion')


def layer_for(kind):
    return VALLADO_LAYER if kind in VALLADO_KINDS else LAYER
APPID = 'INGECAD_ARCH_RAILING'
MARK = 'railing-plan-v1'
CURVED_MARK = 'railing-plan-v2'
PREFIX = 'ARQ_BARANDILLA_'
KINDS = ('tipo', 'cristal', 'peto', 'listones', 'torsion', 'pasamanos')
SLAT_ALONG_M = .03
SLAT_DEPTH_M = .10
SLAT_GAP_M = .07
SLAT_PITCH_M = SLAT_ALONG_M + SLAT_GAP_M
PETO_MARK = 'railing-peto-v1'
PETO_ENDS_TAG = 'peto-ends-v1'
PETO_COPING_ENDS_TAG = 'peto-coping-ends-v1'
DEFAULT_PETO_WIDTH = .20
DEFAULT_HEIGHT = 1.0
DEFAULT_WIDTH = .05
DEFAULT_SPACING = 2.0
DEFAULT_GLASS_WIDTH = .020
DEFAULT_GLASS_SPACING = 1.000
DEFAULT_TORSION_HEIGHT = 2.0
DEFAULT_HANDRAIL_DISTANCE = .05  # Wall face to handrail axis, metres.
DEFAULT_HANDRAIL_SPACING = 1.5   # Maximum bracket spacing, metres.
HANDRAIL_TUBE_M = .04            # Square 4x4 cm handrail profile, metres.
TORSION_MESH_M = .10  # Diamond pitch of the chain-link mesh in elevation.
BALUSTER_SPACING = .10
GLASS_RGB = (128, 191, 247)


def _p(point):
    p = (float(point[0]), float(point[1]))
    if not all(math.isfinite(v) for v in p):
        raise ValueError('Punto de barandilla no valido.')
    return p


def _sub(a,b): return (a[0]-b[0],a[1]-b[1])
def _add(a,b): return (a[0]+b[0],a[1]+b[1])
def _mul(a,s): return (a[0]*s,a[1]*s)
def _dot(a,b): return a[0]*b[0]+a[1]*b[1]
def _cross(a,b): return a[0]*b[1]-a[1]*b[0]
def _lerp(a,b,t): return _add(a,_mul(_sub(b,a),t))


@dataclass(frozen=True)
class Railing:
    points: tuple
    kind: str = 'tipo'
    height_m: float = DEFAULT_HEIGHT
    width_m: float = DEFAULT_WIDTH
    spacing_m: float = DEFAULT_SPACING
    bulges: tuple = ()
    view_points: tuple = ()
    coping: str = "none"
    coping_scale: float = 1.
    base_m: float = 0.  # Relative to the finished floor; not the height.
    end_slopes: tuple = (0., 0.)  # Longitudinal shift per transverse unit, at start/end.
    coping_end_offsets: tuple = (0., 0.)  # Additional longitudinal shifts in metres.
    side: int = 1  # Pasamanos: +1 rail left of drawing direction, -1 right.
    profile_m: tuple = ()  # Pasamanos: walking-surface rise per point, m.

    def checked(self, factor):
        if not math.isfinite(self.base_m) or abs(self.base_m)>1000.:
            raise ValueError('Cota de arranque entre -1000 y +1000 m.')
        if self.kind not in KINDS: raise ValueError('Tipo de barandilla no valido.')
        if self.side not in (1,-1): raise ValueError('Lado de pasamanos no valido.')
        if self.profile_m and (len(self.profile_m)!=len(self.points)
                or not all(math.isfinite(v) and abs(v)<=1000. for v in self.profile_m)):
            raise ValueError('Perfil de pasamanos no valido.')
        if not (math.isfinite(self.height_m) and .20 <= self.height_m <= 5):
            raise ValueError('Altura de barandilla entre 0.20 y 5 m.')
        if not (math.isfinite(self.width_m) and .01 <= self.width_m <= .30):
            raise ValueError('Ancho de barandilla entre 0.01 y 0.30 m.')
        if not (math.isfinite(self.spacing_m) and .10 <= self.spacing_m <= 2):
            raise ValueError('Separacion maxima de postes entre 0.10 y 2 m.')
        if self.coping not in ("none", "left", "right", "flat") or (self.kind != "peto" and self.coping != "none"):
            raise ValueError("Albardilla no válida.")
        pts = tuple(_p(p) for p in self.points)
        if not 2 <= len(pts) <= 150:
            raise ValueError('La barandilla necesita entre 2 y 150 vertices.')
        lengths = [math.dist(a,b)*factor for a,b in zip(pts,pts[1:])]
        bulges=tuple(self.bulges)
        if bulges and (len(bulges)!=len(lengths) or not all(map(math.isfinite,bulges))):
            raise ValueError('Arcos de barandilla no válidos.')
        if min(lengths)<=1e-6:
            raise ValueError('Tramos de barandilla nulos o longitud superior a 1000 m.')
        for i,bulge in enumerate(bulges):
            if bulge:
                b=abs(bulge)
                lengths[i]*=math.atan(b)*(b+1./b)
        if not math.isfinite(sum(lengths)) or sum(lengths)>1000.:
            raise ValueError('La barandilla no puede medir más de 1000 m.')
        slopes=tuple(self.end_slopes)
        offsets=tuple(self.coping_end_offsets)
        if (len(slopes)!=2 or len(offsets)!=2 or not all(map(math.isfinite,(*slopes,*offsets)))
                or any((*slopes,*offsets)) and (self.kind!='peto' or math.dist(pts[0],pts[-1])<=1e-9)
                or any(offsets) and self.coping=='none'):
            raise ValueError('Remates de peto no válidos.')
        r=replace(self,points=pts,bulges=bulges,end_slopes=slopes,coping_end_offsets=offsets)
        if r.kind == 'listones':
            if any(bulges):
                raise ValueError('Los listones separadores admiten tramos rectos.')
            r = replace(r, width_m=SLAT_DEPTH_M, spacing_m=SLAT_PITCH_M)
            if not slat_paths(r.points, factor, count_only=True):
                raise ValueError('El recorrido es demasiado corto para un listón de 3 cm.')
        if r.kind=="pasamanos" and any(bulges):
            raise ValueError("El pasamanos admite tramos rectos en esta versión.")
        if r.kind=="peto":
            if any(bulges): raise ValueError("El peto admite tramos rectos en esta versión.")
            from .railing_peto import cells
            tuple(cells(r,factor))
        return r


def aligned_centerline(points, width, modes):
    """Convert clicked reference segments to the actual railing centreline.

    Mode 0 is centred, +1 builds to the left of the drawing direction,
    -1 to the right. A mode is frozen for each accepted segment. Adjacent
    offset axes intersect at their miter, so the stored centreline, the
    native double-line block and the automatic elevations stay in sync.
    Keep the old geometry verbatim for an entirely centred path.
    """
    pts = tuple(_p(p) for p in points)
    modes = tuple(modes)
    if len(pts)<2 or len(modes)!=len(pts)-1 or any(v not in (0,1,-1) for v in modes):
        raise ValueError('Indica una alineacion por tramo de barandilla.')
    if not math.isfinite(width) or width<=0:
        raise ValueError('Ancho de barandilla no valido.')
    if not any(modes):
        return pts
    closed=len(pts)>3 and math.dist(pts[0],pts[-1])<=1e-9
    origin=pts[0]
    local=tuple(_sub(p,origin) for p in (pts[:-1] if closed else pts))
    n=len(modes); directions=[]; normals=[]
    tol=max(width*1e-8,1e-12)
    for i in range(n):
        delta=_sub(local[(i+1)%len(local)],local[i]); length=math.hypot(*delta)
        if length<=tol: raise ValueError('Indica otro punto de barandilla.')
        u=_mul(delta,1/length); directions.append(u); normals.append((-u[1],u[0]))
    offsets=tuple(mode*width/2 for mode in modes)
    out=[]
    for i,p in enumerate(local):
        if not closed and i in (0,len(local)-1):
            j=0 if i==0 else n-1
            out.append(_add(p,_mul(normals[j],offsets[j])))
            continue
        j=(i-1)%n; k=i%n
        u,v=directions[j],directions[k]; den=_cross(u,v); dot=_dot(u,v)
        a=_add(p,_mul(normals[j],offsets[j])); b=_add(p,_mul(normals[k],offsets[k]))
        if dot<-.999999:
            raise ValueError('Evita volver sobre el mismo tramo de barandilla.')
        if abs(den)<=1e-8:
            if modes[j]!=modes[k]:
                raise ValueError('Cambia la alineacion en una esquina o inicia otra barandilla para un tramo recto.')
            q=a
        else:
            q=_add(a,_mul(u,_cross(_sub(b,a),v)/den))
            if math.dist(q,p)>10*width:
                raise ValueError('Angulo demasiado cerrado para la alineacion de barandilla.')
        out.append(q)
    if closed: out.append(out[0])
    for i,(a,b) in enumerate(zip(out,out[1:])):
        if _dot(_sub(b,a),directions[i])<=tol:
            raise ValueError('La alineacion reduce demasiado un tramo de barandilla.')
    return tuple(_add(p,origin) for p in out)


def plan_paths(points, width):
    """Two offset paths with miter joints (bevel acute corners), capped ends."""
    pts = tuple(_p(p) for p in points)
    closed = len(pts)>3 and math.dist(pts[0],pts[-1])<=1e-9
    if closed: pts=pts[:-1]
    if len(pts)<2: raise ValueError('Indica al menos dos puntos.')
    dirs=[]
    for a,b in zip(pts,pts[1:]+(pts[:1] if closed else ())):
        delta=_sub(b,a); length=math.hypot(*delta)
        if length<=1e-12: raise ValueError('Indica otro punto.')
        dirs.append(_mul(delta,1/length))
    def side(offset):
        out=[]
        for i,p in enumerate(pts):
            if not closed and i in (0,len(pts)-1):
                d=dirs[0] if i==0 else dirs[-1]
                out.append(_add(p,(-d[1]*offset,d[0]*offset)))
                continue
            a,b=dirs[i-1],dirs[i%len(dirs)]
            if _dot(a,b)<-.999999: raise ValueError('Evita volver sobre el mismo tramo de barandilla.')
            na=(-a[1],a[0]); nb=(-b[1],b[0]); n=_add(na,nb)
            v=_mul(n,offset/(1+_dot(a,b)))
            if math.hypot(*v)>4*abs(offset):
                out.extend((_add(p,_mul(na,offset)),_add(p,_mul(nb,offset))))
            else: out.append(_add(p,v))
        return tuple(out)
    a,b=side(width/2),side(-width/2)
    if closed: return ((a,True),(b,True))
    return ((a+tuple(reversed(b)),True),)


def slat_paths(points, factor, *, max_count=10000, count_only=False):
    """Fixed 30 x 100 mm rectangles, 70 mm clear gap. Centre remainder per leg.

    At corners reserve the angle-bisector clearance; end gaps may vary.
    Collinear legs share a pitch. No connector lines are drawn.
    """
    along, depth, pitch = (v/factor for v in (SLAT_ALONG_M, SLAT_DEPTH_M, SLAT_PITCH_M))
    # Extra clicked points on a straight run must not interrupt its 100 mm pitch.
    cleaned=[]
    for p in points:
        if len(cleaned)>=2:
            u,v=_sub(cleaned[-1],cleaned[-2]),_sub(p,cleaned[-1])
            if _dot(u,v)>0 and abs(_cross(u,v))<=1e-10*math.hypot(*u)*math.hypot(*v):
                cleaned.pop()
        cleaned.append(p)
    points=tuple(cleaned)
    closed = len(points)>3 and math.dist(points[0],points[-1])<=1e-9
    directions=[]
    for a,b in zip(points,points[1:]):
        length=math.dist(a,b)
        if length<=1e-12:raise ValueError('Indica otro punto para los listones.')
        directions.append(_mul(_sub(b,a),1/length))
    def clearance(a,b):
        # Partition adjacent pieces by the angle bisector, including acute turns.
        cosine=max(-1.,min(1.,_dot(a,b)))
        if cosine<=-1+1e-8:raise ValueError('Evita volver sobre el mismo tramo de listones.')
        return depth/2*math.sqrt(max(0.,(1-cosine)/(1+cosine)))
    result=[]; total=0
    for i,(a,b) in enumerate(zip(points,points[1:])):
        length=math.dist(a,b)
        d=directions[i]; n=(-d[1],d[0])
        lead=clearance(directions[i-1],d) if i or closed else 0.
        tail=clearance(d,directions[(i+1)%len(directions)]) if i<len(directions)-1 or closed else 0.
        available=length-lead-tail
        count=max(0,math.floor((available-along+pitch*1e-9)/pitch)+1)
        total+=count
        if total>max_count:
            raise ValueError('Demasiados listones en un único recorrido; divídelo en tramos.')
        if not count or count_only: continue
        start=lead+(available-(along+(count-1)*pitch))/2
        for k in range(count):
            p=_add(a,_mul(d,start+k*pitch)); q=_add(p,_mul(d,along)); v=_mul(n,depth/2)
            result.append(((_sub(p,v),_sub(q,v),_add(q,v),_add(p,v)),True))
    return total if count_only else tuple(result)


def plan_segments(points,width):
    return tuple((a,b) for path,closed in plan_paths(points,width)
                 for a,b in zip(path,path[1:]+(path[:1] if closed else ())))


def handrail_wall_points(rail, factor):
    """Wall line the user clicked, recovered from the stored rail axis.

    The axis sits ``width_m`` (the wall distance) to ``side`` of the wall
    line, so offsetting back by the same amount with mitred corners
    returns the clicked polyline.
    """
    modes=[-rail.side]*(len(rail.points)-1)
    return aligned_centerline(rail.points, 2*rail.width_m/factor, modes)


def handrail_supports(rail, factor):
    """(rail point, wall point) for every simple anchor.

    Anchors sit 3 cm in from each free end, 5 cm before every bend on
    each leg reaching it (never on the bend/bisector), and fill long
    legs with equal bays of at most ``spacing_m``. A very short leg
    gets a single anchor at its midpoint instead of overlapping ones.
    """
    wall=handrail_wall_points(rail,factor)
    supports=[]
    pts=rail.points; last=len(pts)-2
    for i,(a,b) in enumerate(zip(pts,pts[1:])):
        length=math.dist(a,b)*factor
        if length<=1e-9: continue
        lead=.03 if i==0 else .05
        tail=.03 if i==last else .05
        if length<=lead+tail+.02:
            offsets=[length/2]
        else:
            span=length-lead-tail
            count=max(1,math.ceil(span/rail.spacing_m-1e-9))
            offsets=[lead+span*k/count for k in range(count+1)]
        for offset in offsets:
            pt=_lerp(a,b,offset/length)
            w0,w1=wall[i],wall[i+1]; d=_sub(w1,w0)
            t=min(1.,max(0.,_dot(_sub(pt,w0),d)/max(_dot(d,d),1e-18)))
            supports.append((pt,_lerp(w0,w1,t)))
    return tuple(supports)


def handrail_outline(points, width):
    """Mitred plan outline of the square profile, as (point, vertex).

    Corners meet at the miter of the two offset faces (bevelled only
    at very acute bends), so isometric/IGZ prisms built from this
    ring intersect cleanly at bends instead of butting square ends.
    """
    pts=tuple(_p(p) for p in points)
    if len(pts)<2: raise ValueError('Indica al menos dos puntos.')
    dirs=[]
    for a,b in zip(pts,pts[1:]):
        delta=_sub(b,a); length=math.hypot(*delta)
        if length<=1e-12: raise ValueError('Indica otro punto.')
        dirs.append(_mul(delta,1/length))
    def side(offset):
        out=[]
        for i,p in enumerate(pts):
            if i in (0,len(pts)-1):
                d=dirs[0] if i==0 else dirs[-1]
                out.append((_add(p,(-d[1]*offset,d[0]*offset)),i))
                continue
            a,b=dirs[i-1],dirs[i]
            if _dot(a,b)<-.999999:
                raise ValueError('Evita volver sobre el mismo tramo de pasamanos.')
            na=(-a[1],a[0]); nb=(-b[1],b[0]); n=_add(na,nb)
            v=_mul(n,offset/(1+_dot(a,b)))
            if math.hypot(*v)>4*abs(offset):
                out.extend(((_add(p,_mul(na,offset)),i),
                            (_add(p,_mul(nb,offset)),i)))
            else: out.append((_add(p,v),i))
        return out
    return tuple(side(width/2)+list(reversed(side(-width/2))))


def handrail_plan_paths(rail, factor):
    """Plan: closed square-profile outline (mitred at bends) plus one
    simple tick per anchor, from the near face to the wall. No plate."""
    paths=list(plan_paths(rail.points, HANDRAIL_TUBE_M/factor))
    radius=HANDRAIL_TUBE_M/2/factor
    for pt,q in handrail_supports(rail,factor):
        d=_sub(q,pt); length=math.hypot(*d)
        if length<=radius+1e-12: continue
        face=_add(pt,_mul(d,radius/length))
        paths.append(((face,q),False))
    return tuple(paths)


def handrail_profile(rail):
    if rail.profile_m and len(rail.profile_m)==len(rail.points):
        return rail.profile_m
    return (0.,)*len(rail.points)


def handrail_z_at(rail, point):
    """Walking-surface rise (m) at a point on the rail axis."""
    profile=handrail_profile(rail)
    best=(math.inf,0.)
    for (a,b),(za,zb) in zip(zip(rail.points,rail.points[1:]),
                             zip(profile,profile[1:])):
        d=_sub(b,a); length2=_dot(d,d)
        t=0. if length2<=0 else min(1.,max(0.,_dot(_sub(point,a),d)/length2))
        dist=math.dist(point,_lerp(a,b,t))
        if dist<best[0]: best=(dist,za+(zb-za)*t)
    return best[1]


def _slope_runs(ramps, stairs, factor):
    """(a, b, rise_a_m, rise_b_m, half_width_units) per straight run."""
    runs=[]
    for ramp in ramps or ():
        pieces=getattr(ramp,'pieces',None) or (ramp,)
        rise=0.
        for piece in pieces:
            corners=getattr(piece,'corners',None)
            if not corners or len(corners)!=4: continue
            a=_mul(_add(corners[0],corners[3]),.5)
            b=_mul(_add(corners[1],corners[2]),.5)
            half=math.dist(corners[0],corners[3])/2
            runs.append((a,b,rise,rise+piece.rise_m,half))
            rise+=piece.rise_m
    for stair in stairs or ():
        total_rise=getattr(stair,'rise_m',0.) or 0.
        if not total_rise: continue
        from .intelligent_stairs import riser_count
        risers=max(1,riser_count(stair)); done=0
        for i,flight in enumerate(stair.flights):
            a,b,n=flight[0],flight[1],flight[2]
            za=total_rise*done/risers; done+=n
            zb=total_rise*done/risers
            try: half=stair.width_for(i)/2
            except Exception: half=.5/factor
            runs.append((stair.point(a),stair.point(b),za,zb,half))
    return runs


def handrail_with_slope(rail, ramps, stairs, factor):
    """Attach a walking profile when the rail runs beside a ramp/stair.

    A leg matches a straight ramp/stair run when it is roughly
    parallel, beside its footprint (a wall may sit between) and
    overlapping lengthwise. Legs are split where the run starts/ends
    so the slope begins and ends there; outside the run the tube
    stays level at the end rise. Unmatched legs inherit the nearest
    known rise. No match: the rail is returned unchanged (horizontal).
    """
    if rail.kind!='pasamanos': return rail
    runs=_slope_runs(ramps,stairs,factor)
    if not runs: return rail
    tol=.60/factor
    points=[rail.points[0]]; profile=[None]
    for a,b in zip(rail.points,rail.points[1:]):
        d=_sub(b,a); length=math.hypot(*d)
        if length<=1e-12: continue
        u=_mul(d,1/length)
        cuts={0.:None,1.:None}
        for ra,rb,za,zb,half in runs:
            rd=_sub(rb,ra); rlen=math.hypot(*rd)
            if rlen<=1e-12: continue
            ru=_mul(rd,1/rlen)
            if abs(_dot(u,ru))<.85: continue
            # Lateral distance of the leg midpoint to the run axis.
            mid=_mul(_add(a,b),.5)
            lat=abs(_cross(ru,_sub(mid,ra)))
            if lat>half+tol: continue
            for rp,rz in ((ra,za),(rb,zb)):
                t=_dot(_sub(rp,a),u)/length
                if 0.<t<1.: cuts[t]=rz
            # Rise at the leg ends, clamped to the run.
            for t in (0.,1.):
                pt=_lerp(a,b,t)
                rt=min(1.,max(0.,_dot(_sub(pt,ra),ru)/rlen))
                if abs(_cross(ru,_sub(pt,ra)))<=half+tol:
                    cuts[t]=za+(zb-za)*rt
        ts=sorted(cuts)
        for t in ts:
            pt=_lerp(a,b,t)
            if points and math.dist(pt,points[-1])<=1e-9:
                if profile[-1] is None: profile[-1]=cuts[t]
                continue
            points.append(pt); profile.append(cuts[t])
    if all(v is None for v in profile): return rail
    # Fill gaps from the nearest known rise.
    known=[i for i,v in enumerate(profile) if v is not None]
    for i,v in enumerate(profile):
        if v is None:
            j=min(known,key=lambda k:abs(k-i)); profile[i]=profile[j]
    if all(abs(v-profile[0])<=1e-9 for v in profile):
        profile=[v-profile[0] for v in profile]
        return replace(rail,points=tuple(points),profile_m=tuple(profile))
    return replace(rail,points=tuple(points),profile_m=tuple(profile))


def _layer_locked(drawing, layer=LAYER):
    if layer in drawing.layers and drawing.layers.get(layer).is_locked():
        raise ValueError(f'La capa {layer} esta bloqueada.')


def normalize_layer_case(drawing):
    """Migrate the display spelling of the old layer, preserving its handle.

    DXF layer lookup is case-insensitive, so a case-only change cannot use
    Layer.rename (it rejects an existing name). The table key remains valid.
    Do not create a layer or modify a source XREF merely by reading it.
    """
    if LAYER not in drawing.layers:
        return False
    layer = drawing.layers.get(LAYER)
    old = str(layer.dxf.name)
    if old == LAYER:
        return False
    layer.dxf.name = LAYER
    layer._rename_layer_references(old,LAYER)
    if str(drawing.header.get('$CLAYER','0')).casefold()==LAYER.casefold():
        drawing.header['$CLAYER']=LAYER
    return True


def ensure_layer(drawing, kind=None):
    layer = layer_for(kind) if kind else LAYER
    _layer_locked(drawing, layer)
    if layer not in drawing.layers:
        drawing.layers.add(layer, color=VALLADO_COLOR if layer == VALLADO_LAYER else COLOR)
        return True
    if layer == LAYER:
        normalize_layer_case(drawing)
    return False


def remove_unused_layer(drawing, kind=None):
    layer = layer_for(kind) if kind else LAYER
    if layer not in drawing.layers or str(drawing.header.get('$CLAYER','0')).casefold()==layer.casefold(): return
    if not any(str(e.dxf.get('layer','0')).casefold()==layer.casefold() for block in drawing.blocks for e in block):
        drawing.layers.remove(layer)


class AddRailing(Command):
    name = 'Crear barandilla inteligente'
    needs_regen = True
    touches_blocks = True

    def __init__(self,document,railing):
        _check_modelspace(document)
        self.drawing=document.doc; self.space(document)
        _layer_locked(self.drawing, layer_for(railing.kind))
        factor=unit_factor(document)
        r=railing.checked(factor)
        self.railing=r
        origin=r.points[0]; local=tuple(_sub(p,origin) for p in r.points)
        self.curved=any(r.bulges)
        if self.curved:
            from .railing_curves import outline_paths
            self.paths=tuple((path,True) for path in outline_paths(local,r.bulges,r.width_m/factor))
            vertices=tuple((*p,b) for p,b in zip(local,(*r.bulges,0.)))
        else:
            vertices=local
        self.tags=[(1000,CURVED_MARK if self.curved else MARK),(1000,r.kind),
                   (1040,r.height_m),(1040,r.width_m),(1040,r.spacing_m)]
        if r.kind=="peto":
            from .railing_peto import paths
            local_rail=replace(r,points=local)
            self.paths=paths(local_rail,factor)
            if r.coping!="none":
                self.paths+=paths(local_rail,factor,coping=True)
            self.tags[0]=(1000,PETO_MARK)
            self.tags.append((1000,r.coping))
        elif r.kind == "torsion" and not self.curved:
            # Plan: single centreline with a circle at every post.
            local_rail=replace(r,points=local)
            posts=[]
            for _,a,b in bays((local_rail,),factor):
                if not posts:posts.append(a)
                posts.append(b)
            radius=0.025/factor  # 5 cm diameter post circles
            # Inset end posts so the circle does not invade a wall the
            # fence starts or ends against.
            def inset(post,towards):
                d=math.dist(post,towards)
                if d<=radius:return post
                return tuple(post[i]+(towards[i]-post[i])*radius/d for i in (0,1))
            if len(posts)>1:
                posts[0]=inset(posts[0],posts[1])
                posts[-1]=inset(posts[-1],posts[-2])
            centreline=(posts[0],*local[1:-1],posts[-1]) if len(local)>1 else local
            self.paths=[(centreline,False)]
            for cx,cy in posts:
                circle=tuple((cx+radius*math.cos(math.tau*i/24),
                              cy+radius*math.sin(math.tau*i/24)) for i in range(24))
                self.paths.append((circle,True))
            self.paths=tuple(self.paths)
        elif r.kind == "pasamanos":
            self.paths=handrail_plan_paths(replace(r,points=local),factor)
        elif r.kind == "listones":
            self.paths=slat_paths(local,factor)
        elif not self.curved:
            self.paths=plan_paths(local,r.width_m/factor)
        self.tags.extend((1040,v) for p in vertices for v in p)
        if any(r.end_slopes):
            self.tags.extend(((1000,PETO_ENDS_TAG),*((1040,v) for v in r.end_slopes)))
        if any(r.coping_end_offsets):
            self.tags.extend(((1000,PETO_COPING_ENDS_TAG),*((1040,v) for v in r.coping_end_offsets)))
        if r.kind=="pasamanos":
            self.tags.extend(((1000,"pasamanos-side-v1"),(1040,float(r.side))))
        if r.base_m:
            self.tags.extend(((1000,"base-m-v1"),(1040,r.base_m)))
        self.block_name=PREFIX+uuid.uuid4().hex
        self.entity=Insert.new(dxfattribs={'name':self.block_name,'insert':(*origin,0),'layer':layer_for(r.kind),'color':256})
        self.entity.set_xdata(APPID,self.tags)
        self.entities=[self.entity]
        self._applied=False; self._created_layer=False; self._block=None

    def _check(self,document):
        if document.doc is not self.drawing: raise ValueError('Usa el dibujo original de la barandilla.')

    def define(self,base_point=(0,0,0)):
        block=self.drawing.blocks.new(self.block_name,base_point=base_point)
        try:
            # Also tag the definition for copies that omit the INSERT XDATA.
            block.block_record.set_xdata(APPID,self.tags)
            for pts,closed in self.paths:
                block.add_lwpolyline(pts,format='xyb' if self.curved else 'xy',close=closed,
                                     dxfattribs={'layer':'0','color':0,'linetype':'BYBLOCK'})
        except Exception:
            self.drawing.blocks.delete_block(self.block_name,safe=False)
            raise
        self._block=block.block_record

    def do(self,document):
        self._check(document)
        if self._applied: raise ValueError('La barandilla ya esta insertada.')
        _layer_locked(self.drawing, layer_for(self.railing.kind))
        created_layer=ensure_layer(self.drawing, self.railing.kind)
        self._created_layer |= created_layer
        created_block=False
        try:
            if APPID not in self.drawing.appids: self.drawing.appids.new(APPID)
            if self.block_name not in self.drawing.blocks:
                self.define()
                created_block=True
            elif self.drawing.blocks.get(self.block_name).block_record is not self._block:
                raise ValueError('El nombre del bloque de barandilla ya esta ocupado.')
            self._space.add_entity(self.entity)
        except Exception:
            if self.entity.dxf.get('owner')==self._space.block_record_handle: self._space.unlink_entity(self.entity)
            if created_block: self.drawing.blocks.delete_block(self.block_name,safe=False); self._block=None
            if created_layer: remove_unused_layer(self.drawing); self._created_layer=False
            raise
        self._applied=True; self.removed_handles=[]; document.dirty=True

    def undo(self,document):
        self._check(document)
        if not self._applied: return
        self._space.unlink_entity(self.entity)
        self.removed_handles=[self.entity.dxf.handle]
        try:
            self.drawing.blocks.delete_block(self.block_name,safe=True); self._block=None
        except Exception:
            # A copied independent INSERT may still need the definition.
            pass
        if self._created_layer: remove_unused_layer(self.drawing, self.railing.kind)
        self._applied=False; document.dirty=True


def railing_data(entity,block,factor):
    """Read the untransformed path and settings of a single railing."""
    owner=entity
    if not owner.has_xdata(APPID):
        if block is None or not str(entity.dxf.name).startswith(PREFIX):
            return None
        owner=block.block_record
    if not owner.has_xdata(APPID):
        return None
    tags=owner.get_xdata(APPID)
    names=[str(t.value) for t in tags if t.code==1000]
    values=[float(t.value) for t in tags if t.code==1040]
    base_m=0.
    if names and names[-1]=="base-m-v1":
        if not values: raise ValueError('Cota de arranque no válida.')
        names.pop();base_m=values.pop()
    side=1
    if names and names[-1]=="pasamanos-side-v1":
        if not values: raise ValueError('Lado de pasamanos no válido.')
        names.pop();side=int(values.pop())
    offsets=(0.,0.)
    if names and names[-1]==PETO_COPING_ENDS_TAG:
        if names[0]!=PETO_MARK or len(values)<2:
            raise ValueError('Remates de albardilla no válidos.')
        names.pop()
        offsets=tuple(values[-2:])
        del values[-2:]
    slopes=(0.,0.)
    if names and names[-1]==PETO_ENDS_TAG:
        if names[0]!=PETO_MARK or len(values)<2:
            raise ValueError('Remates de peto no válidos.')
        names.pop()
        slopes=tuple(values[-2:])
        del values[-2:]
    peto=names and names[0]==PETO_MARK
    if len(names)!=(3 if peto else 2) or names[0] not in (MARK,CURVED_MARK,PETO_MARK):
        raise ValueError('Datos de barandilla no válidos.')
    step=3 if names[0]==CURVED_MARK else 2
    if len(values)<3+2*step or (len(values)-3)%step:
        raise ValueError('Recorrido de barandilla no válido.')
    local=tuple(zip(values[3::step],values[4::step]))
    bulges=tuple(values[5::3][:-1]) if step==3 else ()
    if peto and names[1]!="peto": raise ValueError("Datos de peto no válidos.")
    return Railing(local,names[1],*values[:3],bulges,coping=names[2] if peto else "none",
                   base_m=base_m,end_slopes=slopes,coping_end_offsets=offsets,side=side).checked(factor)


class EditRailing(Command):
    name='Modificar barandilla'
    needs_regen=True
    touches_blocks=True

    def __init__(self,document,entity,railing):
        self.plan=AddRailing(document,railing)
        self.entity=entity
        self.entities=[entity]
        self.original=entity.dxf.name
        self.original_layer=entity.dxf.layer
        self.old_tags=tuple(entity.get_xdata(APPID)) if entity.has_xdata(APPID) else ()
        base=document.doc.blocks[self.original].block.dxf.base_point
        self.base=base-self.plan.entity.dxf.insert

    def _rewrite(self,name,tags,layer=None):
        self.entity.dxf.name=name
        if layer is not None:
            self.entity.dxf.layer=layer
        if tags:
            self.entity.set_xdata(APPID,tags)
        elif self.entity.has_xdata(APPID):
            self.entity.discard_xdata(APPID)

    def do(self,document):
        plan=self.plan
        entity=self.entity
        if (document.doc is not plan.drawing or not entity.is_alive or entity.dxf.name!=self.original
                or entity.dxf.owner!=plan._space.block_record_handle):
            raise ValueError('La barandilla ha cambiado.')
        if document.doc.layers.get(entity.dxf.layer).is_locked():
            raise ValueError('La capa de la barandilla está bloqueada.')
        created=plan.block_name not in plan.drawing.blocks
        if created:
            plan.define(self.base)
        elif plan.drawing.blocks[plan.block_name].block_record is not plan._block:
            raise ValueError('El nombre del bloque de barandilla ya está ocupado.')
        try:
            ensure_layer(plan.drawing, plan.railing.kind)
            self._rewrite(plan.block_name,plan.tags,layer_for(plan.railing.kind))
        except Exception:
            self._rewrite(self.original,self.old_tags,self.original_layer)
            if created:
                plan.drawing.blocks.delete_block(plan.block_name,safe=True)
            raise
        document.dirty=True

    def undo(self,document):
        self._rewrite(self.original,self.old_tags,self.original_layer)
        document.dirty=True


def read_railings(model, *, entity=None):
    """Read visible native plan INSERTs, never identify ordinary lines by color."""
    from .roomdetect import _visible
    factor=unit_factor(model.doc)
    found=[]
    for e in (model.query('INSERT') if entity is None else (entity,)):
        if not _visible(model.doc,e): continue
        try:
            if not e.has_xdata(APPID) and not str(e.dxf.name).startswith(PREFIX): continue
            original=railing_data(e,model.doc.blocks.get(e.dxf.name),factor)
            if original is None: continue
            matrix=e.matrix44()
            transformed=tuple(matrix.transform((*p,0.)) for p in original.points)
            if any(abs(p.z)>1e-6/factor for p in transformed): continue
            # Height is a metric architectural property, not a 2D scale.
            sx,sy=abs(float(e.dxf.xscale)),abs(float(e.dxf.yscale))
            view_points=()
            if original.bulges:
                from .railing_curves import bay_points
                stations=bay_points(original.points,original.bulges,original.spacing_m/(factor*max(sx,sy)))
                view_points=tuple((p.x,p.y) for p in (matrix.transform((*v,0.)) for v in stations))
            w=original.width_m*math.sqrt(sx*sy)
            coping=original.coping
            slopes=original.end_slopes
            if original.kind=="peto":
                # A nonuniform XY scale does not preserve the metric thickness.
                if abs(sx-sy)>1e-7*max(sx,sy): continue
                ex,ey=matrix.transform_direction((1,0,0)),matrix.transform_direction((0,1,0))
                if ex.x*ey.y-ex.y*ey.x<0:
                    slopes=tuple(-slope for slope in slopes)
                    coping={"left":"right","right":"left"}.get(coping,coping)
            side=original.side
            if original.kind=="pasamanos":
                ex,ey=matrix.transform_direction((1,0,0)),matrix.transform_direction((0,1,0))
                if ex.x*ey.y-ex.y*ey.x<0: side=-side
            r=Railing(tuple((p.x,p.y) for p in transformed),original.kind,original.height_m,w,
                      original.spacing_m,view_points=view_points,coping=coping,
                      coping_scale=sx if original.kind=="peto" else 1.,base_m=original.base_m,
                      end_slopes=slopes,coping_end_offsets=tuple(sx*v for v in original.coping_end_offsets),
                      side=side).checked(factor)
            found.append(r)
        except (ValueError,TypeError,KeyError,IndexError,ArithmeticError):
            continue
    if any(r.kind=='pasamanos' for r in found):
        try:
            from .ramprun import read_ramps
            from .intelligent_stairs import read_stairs
            shim=type('Shim',(),{'doc':model.doc})()
            ramps=tuple(read_ramps(shim)); stairs=tuple(read_stairs(shim,include_plan=True))
        except Exception:
            ramps=stairs=()
        found=[handrail_with_slope(r,ramps,stairs,factor) if r.kind=='pasamanos' else r
               for r in found]
    yield from found


def _intersection(a,b,c,d,tol):
    """Return split parameters on both segments, including T/collinear joins."""
    v,w=_sub(b,a),_sub(d,c); lv,lw=math.hypot(*v),math.hypot(*w)
    den=_cross(v,w); delta=_sub(c,a)
    if abs(den)>1e-10*lv*lw:
        t=_cross(delta,w)/den; q=_cross(delta,v)/den
        if -tol/lv<=t<=1+tol/lv and -tol/lw<=q<=1+tol/lw:
            return (min(1,max(0,t)),),(min(1,max(0,q)),)
        return (),()
    if abs(_cross(delta,v))/lv>tol: return (),()
    def params(p,q,vec,length):
        out=[]
        for r in (p,q):
            t=_dot(r,vec)/(length*length)
            if -tol/length<=t<=1+tol/length: out.append(min(1,max(0,t)))
        return tuple(out)
    return params(_sub(c,a),_sub(d,a),v,lv),params(_sub(a,c),_sub(b,c),w,lw)


def mandatory_spans(railings,factor):
    """Split at ends, corners and real intersections, before adding posts."""
    from .railing_curves import bay_points

    segments=[]
    for r in railings:
        points=r.view_points or (bay_points(r.points,r.bulges,r.spacing_m/factor) if any(r.bulges) else r.points)
        segments.extend((r,a,b) for a,b in zip(points,points[1:]))
    cuts=[{0.,1.} for _ in segments]; tol=1e-6/factor
    # Bounding-box sweep avoids comparing every unrelated railing segment.
    order=sorted(range(len(segments)),key=lambda i:min(segments[i][1][0],segments[i][2][0]))
    for n,i in enumerate(order):
        rail,a,b=segments[i]; hi=max(a[0],b[0])
        for j in order[n+1:]:
            other,c,d=segments[j]
            if min(c[0],d[0])>hi+tol: break
            if min(c[1],d[1])>max(a[1],b[1])+tol or max(c[1],d[1])<min(a[1],b[1])-tol: continue
            # Plan crossings at disjoint vertical levels are not junctions.
            if min(rail.base_m+rail.height_m,other.base_m+other.height_m)<=max(rail.base_m,other.base_m)+1e-9: continue
            ti,tj=_intersection(a,b,c,d,tol)
            cuts[i].update(ti); cuts[j].update(tj)
    for (r,a,b),values in zip(segments,cuts):
        length=math.dist(a,b)
        ts=[]
        for t in sorted(values):
            if not ts or (t-ts[-1])*length>tol: ts.append(t)
            elif t==1.: ts[-1]=1.  # retain the true terminal vertex
        for l,h in zip(ts,ts[1:]):
            yield r,_lerp(a,b,l),_lerp(a,b,h)


def _divide_span(r,a,b,factor):
    count=max(1,math.ceil((math.dist(a,b)*factor-1e-9)/r.spacing_m))
    previous=a
    for k in range(1,count+1):
        current=b if k==count else _lerp(a,b,k/count)
        yield r,previous,current
        previous=current


def bays(railings,factor):
    """Equal bays between mandatory posts, each at most spacing_m long."""
    for r,a,b in mandatory_spans(railings,factor):
        yield from _divide_span(r,a,b,factor)


def glass_terminal(rail, point, tolerance):
    """True open glass railing endpoints, excluding closed loops and corners."""
    if rail.kind != 'cristal' or math.dist(rail.points[0],rail.points[-1])<=tolerance:
        return False
    return any(math.dist(point,end)<=tolerance for end in (rail.points[0],rail.points[-1]))


@dataclass(frozen=True)
class RailSymbol:
    name: str
    strokes: tuple
    glass: tuple
    fine: tuple = ()

    def segments(self): return iter(self.strokes+self.fine)

    def define(self,doc,name):
        block=doc.blocks.new(name,base_point=(0,0,0))
        try:
            for l,b,r,t in self.glass:
                hatch=block.add_hatch(dxfattribs={'layer':'0','color':5})
                hatch.set_solid_fill(rgb=GLASS_RGB)
                hatch.transparency=.20
                hatch.paths.add_polyline_path(((l,b),(r,b),(r,t),(l,t)),is_closed=True)
            for a,b in self.strokes:
                block.add_line(a,b,dxfattribs={'layer':'0','color':0,'linetype':'BYBLOCK'})
            for a,b in self.fine:
                block.add_line(a,b,dxfattribs={'layer':'0','color':9,'linetype':'BYBLOCK','lineweight':9})
        except Exception:
            doc.blocks.delete_block(name,safe=False); raise
        return block


def mesh_segments(left, right, bottom, top, step):
    """Chain-link (simple torsion) diamonds clipped to a bay rectangle.

    Diagonals at 45 degrees in both directions, ``step`` apart along the
    edges, so the mesh reads as the usual romboidal pattern between posts.
    """
    if right-left <= 0 or top-bottom <= 0 or step <= 0:
        return
    width, height = right-left, top-bottom
    # Lines x - y = c (rising) and x + y = c (falling), in local coords.
    c = -height
    while c < width:
        x0, x1 = max(0., c), min(width, c+height)
        if x1 > x0:
            yield (left+x0, bottom+x0-c), (left+x1, bottom+x1-c)
        c += step
    c = step
    while c < width+height:
        x0, x1 = max(0., c-height), min(width, c)
        if x1 > x0:
            yield (left+x0, bottom+c-x0), (left+x1, bottom+c-x1)
        c += step

def trim_torsion_ends(railings):
    # End posts sit inside the centreline ends so the fence does not
    # invade a wall it starts or ends against (same as in plan).
    out=[]
    for r in railings:
        if r.kind!='torsion' or len(r.points)<2:out.append(r);continue
        pts=list(r.points);inset=r.width_m/2
        for i,j in ((0,1),(-1,-2)):
            d=math.dist(pts[i],pts[j])
            if d>inset:
                pts[i]=tuple(pts[i][k]+(pts[j][k]-pts[i][k])*inset/d for k in (0,1))
        out.append(replace(r,points=tuple(pts)))
    return tuple(out)

def project_railings(document,railings,source_factor,u,d,wall_spans=(),base=0.,occluder_height=None,*,opaque_masks=(),datum_m=0.):
    railings=trim_torsion_ends(railings)
    """Project at the finished floor level, clipping behind nearer wall faces.

    This is 2D orthographic geometry: no automatic 3D stairs or height ramps.
    Glass is an actual DXF solid hatch, outlines remain native LINEs.
    """
    from .elevation_carpentry import Placement
    factor=unit_factor(document); m=1/factor; eps=1e-6*m
    lines={}; fine={}; glass=set(); posts={}
    occlusion_top=math.inf if occluder_height is None else max(0.,occluder_height)
    def projected(p): return (_dot(p,u)*source_factor,_dot(p,d)*source_factor)
    def clipped_stroke(a,b,depth_at):
        if opaque_masks and depth_at is not None:
            from .elevation_occlusion import clip_at_depth
            return clip_at_depth((a,b),depth_at,opaque_masks,factor,datum_m+base*factor)
        return [(a,b)]
    def line(a,b,*,thin=False,depth_at=None):
        for p,q in clipped_stroke(a,b,depth_at):
            if math.dist(p,q)<=eps: continue
            key=tuple(sorted((tuple(round(v/eps) for v in p),tuple(round(v/eps) for v in q))))
            (fine if thin else lines).setdefault(key,(p,q))
    def add_glass(pane,depth_at):
        if not opaque_masks:
            glass.add(pane);return
        from .elevation_occlusion import visible_pane
        panes,strokes=visible_pane(pane,depth_at,opaque_masks,factor,datum_m+base*factor)
        glass.update(panes)
        for a,b in strokes:line(a,b)
    def visible_ranges(x0,x1,z0,z1):
        # x0 < x1, depth is affine. Split at wall-span and depth crossings.
        # A coplanar opaque face takes precedence over railing geometry.
        if x1-x0<=eps: return []
        if not wall_spans: return [(x0,x1)]
        def depth(x): return z0+(z1-z0)*(x-x0)/(x1-x0)
        cuts={x0,x1}; active=[]
        for l,r,e in wall_spans:
            l,r=max(l,x0),min(r,x1)
            if r-l<=eps: continue
            active.append((l,r,e)); cuts.update((l,r))
            dl=e.depth(l)-depth(l); dr=e.depth(r)-depth(r)
            if dl*dr<0: cuts.add(l+(r-l)*dl/(dl-dr))
        xs=sorted(cuts); ranges=[]
        for l,r in zip(xs,xs[1:]):
            if r-l<=eps: continue
            x=(l+r)/2; z=depth(x)
            if any(a<=x<=b and e.depth(x)>=z-eps for a,b,e in active): continue
            if ranges and abs(ranges[-1][1]-l)<=eps: ranges[-1]=(ranges[-1][0],r)
            else: ranges.append((l,r))
        return ranges

    def end_limit(x,z,w,side):
        """Visible outer edge of a post starting at an exposed endpoint.

        Keep the normal half-width extension at a free end. If that extension
        meets an opaque face, return the exact face limit instead.
        """
        a,b=sorted((x,x+side*w/2))
        ranges=visible_ranges(a,b,z,z)
        for l,r in ranges:
            if side<0 and r>=x-eps: return l
            if side>0 and l<=x+eps: return r
        return x
    # Collect projected posts first. Coincident projections on a return
    # perpendicular to the facade must not draw duplicate profiles.
    rows=[]; widths={}; top_edges={}
    def post_key(x,h,off): return (round(x/eps),round(h/eps),round(off/eps))
    def add_top(h,y,l,r,depth_at=None,*,off=0.):
        if r-l>eps:
            for a,b in clipped_stroke((l,y),(r,y),depth_at):
                if b[0]-a[0]>eps:top_edges.setdefault((off,h,y),[]).append((a[0],b[0]))
    def merge_ranges(ranges):
        merged=[]
        for l,r in sorted(ranges):
            if merged and l<=merged[-1][1]+eps:
                merged[-1]=(merged[-1][0],max(merged[-1][1],r))
            else: merged.append((l,r))
        return merged

    def add_post(x,z,w,h,off):
        if w<=eps: return
        key=post_key(x,h,off)
        widths[key]=max(w,widths.get(key,0.))
        if h+off<=occlusion_top+eps and not visible_ranges(x-w/2,x+w/2,z,z): return
        prior=posts.get(key)
        # Use the closest coincident post for depth visibility, while retaining
        # the widest profile (the existing intersection/return convention).
        if prior is None: posts[key]=(x,w,h,z,off)
        else: posts[key]=(prior[0],max(w,prior[1]),h,max(z,prior[3]),off)

    def add_row(r,a,b,pa,pb,h,w):
        rows.append((r,a,b,pa,pb,h))
        for x,z in (pa,pb): add_post(x,z,w,h,r.base_m*m)

    petos=tuple(r for r in railings if r.kind=="peto")
    if petos:
        from .railing_peto import elevation
        for a,b in elevation(document,petos,source_factor,u,d,wall_spans,base,occluder_height,opaque_masks=opaque_masks,datum_m=datum_m):
            line(a,b)
    for r in railings:
        if r.kind!='listones':continue
        # Separator slats: each real 30x100 mm piece, 70 mm clear between
        # them, full height and no posts/rails (as in plan and IGZ).
        off=r.base_m*m;top=off+r.height_m*m
        for ring,_closed in slat_paths(r.points,source_factor):
            corners=[projected(p) for p in ring]
            x0=min(x for x,_z in corners);x1=max(x for x,_z in corners)
            if x1-x0<=eps:continue
            def depth_at(x,corners=corners,x0=x0,x1=x1):
                near=[z for cx,z in corners if abs(cx-x)<=eps]
                if near:return max(near)
                z0=max(z for cx,z in corners if cx<=x0+eps)
                z1=max(z for cx,z in corners if cx>=x1-eps)
                return z0+(z1-z0)*(x-x0)/(x1-x0)
            ranges=[(x0,x1)] if top>occlusion_top+eps else visible_ranges(x0,x1,depth_at(x0),depth_at(x1))
            for y in (off,top):
                for l,right in ranges:
                    if right-l>eps:line((l,y),(right,y),depth_at=depth_at)
            for x in sorted({round(cx/eps)*eps for cx,_z in corners}):
                if not x0-eps<=x<=x1+eps:continue
                visible=any(l-eps<=x<=right+eps for l,right in ranges)
                y=off if visible else max(off,occlusion_top)
                if top-y>eps:line((x,y),(x,top),depth_at=depth_at)
    for r in railings:
        if r.kind!='pasamanos':continue
        # Wall handrail: square 4x4 cm profile following the walking
        # profile (sloped beside a ramp/stair), simple anchor ticks.
        # Outline only, no centre line, no arcs or circles.
        off=r.base_m*m;tube=min(HANDRAIL_TUBE_M*m,r.height_m*m/2)
        profile=handrail_profile(r)
        segments=list(zip(zip(r.points,r.points[1:]),
                          zip(profile,profile[1:])))
        for index,((a,b),(za,zb)) in enumerate(segments):
            pa,pb=projected(a),projected(b)
            top_a=off+(r.height_m+za)*m; top_b=off+(r.height_m+zb)*m
            swapped=pa[0]>pb[0]
            if swapped:pa,pb,top_a,top_b=pb,pa,top_b,top_a
            x0,z0=pa;x1,z1=pb
            depth_at=lambda x,z0=z0,z1=z1,x0=x0,x1=x1:z0+(z1-z0)*(x-x0)/max(x1-x0,eps)
            if x1-x0<=eps:
                # End-on leg: the 4 cm square only at a nearer free
                # end, and never through the wall in front of it. At
                # a bend the longitudinal leg already carries the
                # outline; drawing the square there would put a stray
                # box inside the profile and behind the wall.
                ends=((a,pa,off+(r.height_m+za)*m,index==0),
                      (b,pb,off+(r.height_m+zb)*m,index==len(segments)-1))
                # pa/pb may have been swapped; recover each end's depth.
                depths={id(a):projected(a)[1],id(b):projected(b)[1]}
                nearer=max(ends,key=lambda item:depths[id(item[0])])
                if nearer[3] and not any(
                        l-eps<=x0<=right+eps
                        and e.depth(x0)>=depths[id(nearer[0])]-eps
                        for l,right,e in wall_spans):
                    r_tube=tube/2;zc=nearer[2]-r_tube
                    ring=[(x0-r_tube,zc-r_tube),(x0+r_tube,zc-r_tube),
                          (x0+r_tube,zc+r_tube),(x0-r_tube,zc+r_tube)]
                    for p1,p2 in zip(ring,ring[1:]+ring[:1]):
                        line(p1,p2,
                             depth_at=lambda _x,z=depths[id(nearer[0])]:z)
                continue
            ranges=[(x0,x1)] if max(top_a,top_b)>occlusion_top+eps else visible_ranges(x0,x1,z0,z1)
            for dy in (0.,-tube):
                for l,right in ranges:
                    if right-l<=eps:continue
                    ya=top_a+(top_b-top_a)*(l-x0)/(x1-x0)+dy
                    yb=top_a+(top_b-top_a)*(right-x0)/(x1-x0)+dy
                    line((l,ya),(right,yb),depth_at=depth_at)
            # Straight end caps only at the two free ends of the whole
            # handrail, never at bends (the mitred corner already
            # closes the profile there).
            for pt,x,sign,top_pt,free in (
                    ((b if swapped else a),pa[0],-1,top_a,
                     (index==len(segments)-1) if swapped else index==0),
                    ((a if swapped else b),pb[0],1,top_b,
                     index==0 if swapped else index==len(segments)-1)):
                if not free:continue
                if not any(l-eps<=x<=right+eps for l,right in ranges):continue
                line((x,top_pt-tube),(x,top_pt),depth_at=depth_at)
        for pt,q in handrail_supports(r,source_factor*factor):
            pp,pq=projected(pt),projected(q)
            if any(l-eps<=pp[0]<=right+eps and e.depth(pp[0])>=pp[1]-eps
                   for l,right,e in wall_spans):
                continue
            top_p=off+(r.height_m+handrail_z_at(r,pt))*m
            line((pp[0],top_p-tube),(pp[0],top_p-.16*m),
                 depth_at=lambda _x,z=max(pp[1],pq[1]):z)
            if abs(pq[0]-pp[0])>eps:
                line((pp[0],top_p-.16*m),(pq[0],top_p-.16*m),
                     depth_at=lambda _x,z=max(pp[1],pq[1]):z)
    for r,a,b in mandatory_spans(tuple(r for r in railings if r.kind not in ("peto","listones","pasamanos")),source_factor*factor):
        pa,pb=projected(a),projected(b)
        if pa[0]>pb[0]: a,b,pa,pb=b,a,pb,pa
        x0,z0=pa; x1,z1=pb
        h=r.height_m*m; w=r.width_m*m; off=r.base_m*m
        tol=eps/source_factor
        terminal_left=glass_terminal(r,a,tol)
        terminal_right=glass_terminal(r,b,tol)
        bound_ends=terminal_left or terminal_right
        fully_exposed=h+off>occlusion_top+eps or not wall_spans
        # Low parapets must not change the real post rhythm: the upper part
        # remains visible. Ordinary unoccluded spans also retain their layout.
        if fully_exposed and (not bound_ends or x1-x0<=eps):
            for _,aa,bb in _divide_span(r,a,b,source_factor*factor):
                add_row(r,aa,bb,projected(aa),projected(bb),h,w)
            continue
        if x1-x0<=eps:
            # End-on return: only one projected post. Fit it to a facade
            # edge in the same way as a terminal post on a longitudinal span.
            z=max(z0,z1); x=(x0+x1)/2
            l=end_limit(x,z,w,-1); right=end_limit(x,z,w,1)
            if right-l<=eps: continue
            if right-l<w-eps:
                if right-x>=w/2-eps:
                    x=l+w/2
                elif x-l>=w/2-eps:
                    x=right-w/2
                else: x=(l+right)/2; w=right-l
            add_post(x,z,w,h,off)
            continue
        def depth(x): return z0+(z1-z0)*(x-x0)/(x1-x0)
        # Repartition each visible run *before* generating the posts. An
        # endpoint at a wall is moved inward by half a profile, not left
        # centred on the facade line. A free endpoint keeps its old position.
        ranges=[(x0,x1)] if fully_exposed else visible_ranges(x0,x1,z0,z1)
        for l,right in ranges:
            if terminal_left or l>x0+eps: outer_l=l
            elif fully_exposed: outer_l=l-w/2
            else: outer_l=end_limit(l,depth(l),w,-1)
            if terminal_right or right<x1-eps: outer_r=right
            elif fully_exposed: outer_r=right+w/2
            else: outer_r=end_limit(right,depth(right),w,1)
            first=outer_l+w/2; last=outer_r-w/2
            clipped=outer_l>x0-w/2+eps or outer_r<x1+w/2-eps
            if last-first<=eps or (clipped and last-first<w-eps):
                # A very short exposed fragment is at most one clipped post;
                # avoid overlapping profiles or generating negative glass widths.
                if outer_r-outer_l>eps:
                    x=(outer_l+outer_r)/2
                    short_width=outer_r-outer_l
                    if not bound_ends: short_width=min(w,short_width)
                    add_post(x,depth(max(x0,min(x1,x))),short_width,h,off)
                continue
            aa=_lerp(a,b,(first-x0)/(x1-x0)); bb=_lerp(a,b,(last-x0)/(x1-x0))
            for _,p,q in _divide_span(r,aa,bb,source_factor*factor):
                add_row(r,p,q,projected(p),projected(q),h,w)
    for r,a,b,pa,pb,h in rows:
        x0,z0=pa; x1,z1=pb
        if x1-x0<=eps: continue
        depth_at=lambda x:z0+(z1-z0)*(x-x0)/(x1-x0)
        off=r.base_m*m
        w0=widths[post_key(x0,h,off)]; w1=widths[post_key(x1,h,off)]
        rail=min(.03*m,h/5); lower=min(.06*m,h/4)
        ranges=visible_ranges(x0,x1,z0,z1)
        pl,pr=x0+w0/2,x1-w1/2; low,high=off+lower+rail,off+h-rail
        top=off+h; lower+=off
        if pr-pl<=eps or high-low<=eps: continue
        # All horizontal profiles end at the inner faces of the posts.
        # The top strip is completed over the posts and merged below; the
        # bottom rail remains between posts, without strokes into the stems.
        ys=(top,lower) if r.kind=='torsion' else (top,high,lower,low)
        for y in ys:
            for l,right in ([(pl,pr)] if y>occlusion_top+eps else ranges):
                l,right=max(l,pl),min(right,pr)
                if right-l<=eps: continue
                if y in (top,high): add_top(h,y,l,right,depth_at,off=off)
                else: line((l,y),(right,y),depth_at=depth_at)
        if r.kind=='cristal':
            # Draw the upper portion above a low wall/peto even when its lower
            # portion is occluded. No false post at a depth-visibility cut.
            if high>max(low,occlusion_top)+eps:
                add_glass((pl,max(low,occlusion_top),pr,high),depth_at)
            if min(high,occlusion_top)>low+eps:
                for l,right in ranges:
                    l,right=max(l,pl),min(right,pr)
                    if right-l<=eps: continue
                    add_glass((l,low,right,min(high,occlusion_top)),depth_at)
        elif r.kind=='torsion':
            step=TORSION_MESH_M*m
            occ=occlusion_top if math.isfinite(occlusion_top) else low
            rects=[(max(l,pl),lower,min(right,pr),min(top,occ))
                   for l,right in ranges]
            if top>occ+eps:
                rects.append((pl,max(lower,occ),pr,top))
            for rl,rb,rr,rt in rects:
                for p,q in mesh_segments(rl,rr,rb,rt,step):
                    line(p,q,thin=True,depth_at=depth_at)
        else:
            physical_length=math.dist(a,b)*source_factor
            count=max(1,math.ceil(max(0.,physical_length-(w0+w1)/2)/(BALUSTER_SPACING*m)))
            for k in range(1,count):
                x=pl+(pr-pl)*k/count
                y=low if any(l-eps<=x<=right+eps for l,right in ranges) else max(low,occlusion_top)
                if high-y>eps: line((x,y),(x,high),thin=True,depth_at=depth_at)
    # The handrail is a continuous strip. Post stems terminate at its
    # underside; only the true ends of the strip have vertical end caps.
    # Never add a cap simply because a wall clipped a bay.
    post_geometry=[]
    for x,w,h,z,off in posts.values():
        l,r=x-w/2,x+w/2; top=off+h; high=top-min(.03*m,h/5)
        visible=visible_ranges(l,r,z,z)
        if railings and all(rr.kind in VALLADO_KINDS for rr in railings):high=top
        post_geometry.append((x,w,h,high,visible,z,off))
        depth_at=lambda _,z=z:z
        # Clip the real width, not merely the centre point. Draw a stem only
        # at its actual side, with the parapet height as the lower visible
        # limit if that side is hidden. No invented vertical edge at a cut.
        for side in (l,r):
            y=off if any(a-eps<=side<=b+eps for a,b in visible) else max(off,occlusion_top)
            if high-y>eps: line((side,y),(side,high),depth_at=depth_at)
        for a,b in ([(l,r)] if off>occlusion_top+eps else visible): line((a,off),(b,off),depth_at=depth_at)
        top_ys=(top,) if railings and all(rr.kind in VALLADO_KINDS for rr in railings) else (top,high)
        for y in top_ys:
            for a,b in ([(l,r)] if y>occlusion_top+eps else visible): add_top(h,y,a,b,depth_at,off=off)
    merged={key:merge_ranges(ranges) for key,ranges in top_edges.items()}
    for (off,h,y),ranges in merged.items():
        for l,r in ranges: line((l,y),(r,y))
    for x,w,h,high,visible,z,off in post_geometry:
        top=off+h
        depth_at=lambda _,z=z:z
        for side in (x-w/2,x+w/2):
            y=off if any(l-eps<=side<=r+eps for l,r in visible) else max(off,occlusion_top)
            if top-max(y,high)>eps and not any(l+eps<side<r-eps for l,r in merged.get((off,h,top),())):
                line((side,max(y,high)),(side,top),depth_at=depth_at)
    if not (lines or fine or glass): return None
    lo=min([p[0] for ab in (*lines.values(),*fine.values()) for p in ab]+[p[0] for p in glass])
    strokes=tuple(((a[0]-lo,a[1]),(b[0]-lo,b[1])) for a,b in lines.values())
    thin=tuple(((a[0]-lo,a[1]),(b[0]-lo,b[1])) for key,(a,b) in fine.items() if key not in lines)
    panes=tuple((l-lo,b,r-lo,t) for l,b,r,t in sorted(glass))
    digest=hashlib.sha256(repr((strokes,panes,thin)).encode('ascii')).hexdigest()[:16]
    return Placement(RailSymbol('ARQ_ALZ_BARANDILLA_'+digest,strokes,panes,thin),lo,base,1.,1.,uniform_scale=1.,layer=VALLADO_LAYER if railings and all(r.kind in VALLADO_KINDS for r in railings) else LAYER)
