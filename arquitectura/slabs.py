# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent slab footprints. The native closed polyline is authoritative.

XDATA records the catalogue type and metric depth, not a duplicate polygon.
Native move/copy/rotate/grip edits therefore retain the correct footprint.
All slabs of one level share the finished datum. Optional flooring occupies
the band below that datum, without changing the nominal storey heights.
"""
from dataclasses import dataclass,replace
from functools import cached_property
import math
from core.commands import Command
from ezdxf.entities import LWPolyline
from .actions import _check_modelspace
from .building_defaults import DEFAULT_SLAB_M
from .roofs import _point, _area2, _clean, _simple, roof_polyline_points
from .slab_grades import Grade

LAYER = 'ARQ-FORJADOS'
COLOR = 9
APPID = 'INGECAD_ARCH_SLAB'
MARK = 'slab-plan-v1'
EDGE_MARK = 'slab-local-edges-v1'
PAVEMENT_MARK = 'slab-pavement-v1'
GRADE_MARK = 'slab-grade-v1'
DEFAULT_PAVEMENT_M = .10
DEFAULT_TYPES = (('Forjado tipo', DEFAULT_SLAB_M, 0.), ('Forjado de balcón', .25, 0.))

def checked_pavement(value):
    value=float(value)
    if not math.isfinite(value) or not (value==0. or .005<=value<=1.):
        raise ValueError('Pavimento: desactivado o espesor entre 0,5 y 100 cm.')
    return value


def checked_type(name, thickness):
    name = str(name).strip()
    thickness = float(thickness)
    if not name or len(name) > 80 or len(name.encode('utf-8')) > 230 or any(ord(c) < 32 for c in name):
        raise ValueError('Indica un nombre de tipo de 1 a 80 caracteres.')
    if not math.isfinite(thickness) or not .01 <= thickness <= 2.:
        raise ValueError('El espesor del forjado debe estar entre 0,01 y 2,00 m.')
    return name, thickness


def polygon(points):
    pts = tuple(_point(p) for p in points)
    if len(pts) > 1 and pts[0] == pts[-1]: pts = pts[:-1]
    msg = 'El forjado necesita un contorno cerrado simple, sin cruces y de lados rectos.'
    if not 3 <= len(pts) <= 512: raise ValueError(msg)
    origin = pts[0]
    scale = max(max(p[k] for p in pts)-min(p[k] for p in pts) for k in (0,1))
    if not math.isfinite(scale*scale) or scale <= 0: raise ValueError(msg)
    eps = max(1e-10, max(math.ulp(v) for p in pts for v in p)*8/scale)
    if eps > 1e-4: raise ValueError(msg)
    local = tuple(((p[0]-origin[0])/scale,(p[1]-origin[1])/scale) for p in pts)
    local = _clean(local,eps*2)
    if len(local)<3: raise ValueError(msg)
    if _area2(local)<0: local = tuple(reversed(local))
    _simple(local,eps,msg)
    return tuple((origin[0]+x*scale,origin[1]+y*scale) for x,y in local)


@dataclass(frozen=True)
class Slab:
    points: tuple
    name: str = DEFAULT_TYPES[0][0]
    thickness_m: float = DEFAULT_SLAB_M

    edge_steps: int = 1
    edge_setback_m: float = 0.
    bulges: tuple = ()
    edge_profiles: tuple = ()  # per canonical straight edge; None inherits global profile

    pavement_m: float = 0.  # zero preserves the historical structural-only slab
    grade: Grade = Grade()

    @property
    def total_depth_m(self):
        return self.thickness_m+self.pavement_m

    @cached_property
    def footprint(self):
        if not self.bulges:
            return self.points
        from .slab_openings import arc_points

        points=[]
        for a,b,bulge in zip(self.points,self.points[1:]+self.points[:1],self.bulges):
            if math.dist(a,b)<=1e-12:
                raise ValueError('Cada tramo del forjado debe tener dos extremos distintos.')
            points.extend(arc_points(a,b,bulge)[:-1])
        try:
            return polygon(points)
        except ValueError as exc:
            raise ValueError('El forjado necesita un contorno cerrado y sin cruces.') from exc

    def checked(self):
        name, depth = checked_type(self.name,self.thickness_m)
        steps=int(self.edge_steps); setback=float(self.edge_setback_m)
        if steps!=self.edge_steps or not 1<=steps<=6 or not math.isfinite(setback) or not 0<=setback<=1. or (steps>1 and setback<=0):
            raise ValueError('Borde de forjado: entre 1 y 6 escalones y retranqueo positivo (m).')
        bulges=tuple(self.bulges)
        if bulges and (len(bulges)!=len(self.points) or not all(math.isfinite(b) for b in bulges)):
            raise ValueError('Arcos del forjado no válidos.')
        points=tuple(map(_point,self.points)) if any(bulges) else polygon(self.points)
        grade=self.grade.checked()
        if grade.kind!='flat' and (steps>1 or self.edge_profiles):
            raise ValueError('Los tramos inclinados y los saltos requieren canto recto.')
        slab=Slab(points,name,depth,steps,setback if steps>1 else 0.,bulges if any(bulges) else (),
                  pavement_m=checked_pavement(self.pavement_m),grade=grade)
        profiles=tuple(self.edge_profiles)
        if profiles:
            if any(bulges) or len(points)!=len(self.points) or len(profiles)!=len(points):
                raise ValueError('Los bordes por tramo requieren un contorno de lados rectos sin vertices redundantes.')
            profiles=_map_profiles(self.points,points,tuple(None if p is None else _checked_profile(*p) for p in profiles))
            slab=replace(slab,edge_profiles=profiles if any(p is not None for p in profiles) else ())
        # Validate the same footprint later used by the views.
        _=slab.footprint
        return slab


# Per-side edge profile codes, stored as (1070 code, 1040 value) in DXF:
#   1 canto recto · 2-6 escalonado (value=retranqueo por escalón)
#   0 retorno horizontal (value=descuelgue; bajo él retorna esa distancia)
#   7 chaflán (value=retranqueo del borde inferior, cara inclinada)
#   8 goterón (value=distancia desde el borde; retranqueo inferior de 2 cm)
EDGE_RETURN=0; EDGE_CHAMFER=7; EDGE_DRIP=8; DRIP_HEIGHT_M=.02

def _checked_profile(steps,setback):
    n=int(steps); d=float(setback)
    if n!=steps or not math.isfinite(d):
        raise ValueError('Borde de forjado no válido.')
    if 1<=n<=6:
        if not 0<=d<=1 or (n>1 and d<=0):
            raise ValueError('Borde: entre 1 y 6 escalones; retranqueo positivo hasta 1 m.')
        return n,d if n>1 else 0.
    if n==EDGE_RETURN and .001<=d<=.5: return n,d
    if n==EDGE_CHAMFER and .005<=d<=1.: return n,d
    if n==EDGE_DRIP and .005<=d<=.5: return n,d
    raise ValueError('Tipo de borde de forjado no válido o medida fuera de rango.')


def _map_profiles(source,target,profiles):
    """Associate native DXF segment indices with CCW physical edges, including mirrors."""
    from .roofs import _edges
    span=max(math.dist(a,b) for a,b in _edges(source))
    eps=max(span*1e-8,max(math.ulp(v) for p in source for v in p)*16)
    rows=tuple(zip(_edges(source),profiles)); out=[]
    for a,b in _edges(target):
        matches=[profile for (c,d),profile in rows if min(max(math.dist(a,c),math.dist(b,d)),max(math.dist(a,d),math.dist(b,c)))<=eps]
        if len(matches)!=1: raise ValueError('El contorno ha cambiado; revisa sus bordes por tramo.')
        out.append(matches[0])
    return tuple(out)


def _tags(name,depth,steps=1,setback=0.,profiles=(),pavement=0.):
    name,depth=checked_type(name,depth)
    tags=[(1000,MARK),(1000,name),(1040,depth)]+([(1070,int(steps)),(1040,float(setback))] if steps>1 else [])
    if profiles:
        tags.append((1000,EDGE_MARK))
        for p in profiles:
            n,d=p if p is not None else (0,0.)
            tags.extend(((1070,n),(1040,d)))
    pavement=checked_pavement(pavement)
    if pavement: tags.extend(((1000,PAVEMENT_MARK),(1040,pavement)))
    return tags


def entity_tags(slab,raw=None):
    profiles=slab.edge_profiles
    if profiles and raw is not None: profiles=_map_profiles(slab.points,raw,profiles)
    tags=_tags(slab.name,slab.thickness_m,slab.edge_steps,slab.edge_setback_m,profiles,slab.pavement_m)
    grade=slab.grade
    if grade!=Grade():
        tags.extend(((1000,GRADE_MARK),(1000,grade.kind),(1040,grade.start),(1040,grade.end),
                     (1013,(*grade.direction,0.))))
    return tags


def slab_from_entity(document,entity):
    if entity is None or not entity.is_alive or not entity.has_xdata(APPID):
        raise ValueError('Selecciona un forjado inteligente.')
    tags=list(entity.get_xdata(APPID))
    grade=Grade()
    if len(tags)>=5 and tags[-5].value==GRADE_MARK:
        _,kind,start,end,direction=tags[-5:]
        if (kind.code,start.code,end.code,direction.code)!=(1000,1040,1040,1013):
            raise ValueError('Datos de cota del forjado no válidos.')
        # DXF 1013 is a native world-space direction, transformed with the entity.
        grade=Grade(kind.value,start.value,end.value,tuple(direction.value)[:2]).checked()
        tags=tags[:-5]
    pavement=0.
    if len(tags)>=2 and tags[-2].code==1000 and tags[-2].value==PAVEMENT_MARK:
        if tags[-1].code!=1040:raise ValueError('Datos de pavimento no válidos.')
        pavement=checked_pavement(tags[-1].value);tags=tags[:-2]
    profiles=()
    marker=next((i for i,t in enumerate(tags) if t.code==1000 and t.value==EDGE_MARK),None)
    if marker is not None:
        data=tags[marker+1:]; tags=tags[:marker]
        if not data or len(data)%2 or any(t.code!=1070 or d.code!=1040 for t,d in zip(data[::2],data[1::2])):
            raise ValueError('Datos de bordes por tramo no validos.')
        profiles=tuple(None if t.value==0 and d.value==0 else _checked_profile(t.value,d.value) for t,d in zip(data[::2],data[1::2]))
    names=[str(t.value) for t in tags if t.code==1000]
    values=[float(t.value) for t in tags if t.code==1040]
    steps=[int(t.value) for t in tags if t.code==1070]
    if len(names)!=2 or names[0]!=MARK or not ((len(values)==1 and not steps) or (len(values)==2 and len(steps)==1)):
        raise ValueError('Datos de forjado no validos.')
    points,bulges=zip(*roof_polyline_points(document,entity,with_bulges=True))
    slab=Slab(points,names[1],values[0],steps[0] if steps else 1,values[1] if steps else 0.,
              bulges,profiles,pavement,grade).checked()
    from .annotations import unit_factor
    bands(slab,unit_factor(document)) # validate edited native footprints
    return slab


def read_slabs(document):
    from .roomdetect import _visible
    for entity in document.doc.modelspace().query('LWPOLYLINE POLYLINE'):
        if not entity.has_xdata(APPID) or not _visible(document.doc,entity): continue
        try:
            yield slab_from_entity(document,entity)
        except (ValueError,TypeError,ArithmeticError) as exc:
            # Never silently revert to the guessed wall-derived slab if the
            # user supplied an invalid intelligent outline.
            raise ValueError(f'Forjado {entity.dxf.handle}: {exc}') from exc


def _unlocked(drawing,name):
    if name in drawing.layers and drawing.layers.get(name).is_locked():
        raise ValueError(f'La capa {name} esta bloqueada.')


class AddSlab(Command):
    name='Crear forjado inteligente'
    needs_regen=True
    layer=LAYER; appid=APPID

    def __init__(self,document,slab):
        _check_modelspace(document); self._drawing=document.doc; self.space(document)
        _unlocked(self._drawing,self.layer)
        self.slab=slab.checked()
        if self.slab.edge_profiles:
            from .annotations import unit_factor
            bands(self.slab,unit_factor(document))
        self.entity=LWPolyline.new(dxfattribs={'layer':self.layer,'color':256,'linetype':'BYLAYER'})
        if self.slab.bulges:
            self.entity.set_points(((*p,b) for p,b in zip(self.slab.points,self.slab.bulges)),format='xyb')
        else:
            self.entity.set_points(self.slab.points,format='xy')
        self.entity.closed=True
        self.entity.set_xdata(APPID,entity_tags(self.slab))
        self.entities=[self.entity]; self._created_layer=False; self._applied=False

    def _check(self,document):
        _check_modelspace(document)
        if document.doc is not self._drawing: raise ValueError('Utiliza el dibujo original.')

    def _cleanup(self):
        if self._created_layer and self.layer in self._drawing.layers and str(self._drawing.header.get('$CLAYER','0')).casefold()!=self.layer.casefold():
            if not any(str(e.dxf.get('layer','0')).casefold()==self.layer.casefold() for b in self._drawing.blocks for e in b):
                self._drawing.layers.remove(self.layer); self._created_layer=False

    def do(self,document):
        self._check(document); _unlocked(self._drawing,self.layer)
        if self._applied: raise ValueError('El forjado ya esta insertado.')
        if self.layer not in self._drawing.layers:
            self._drawing.layers.add(self.layer,color=COLOR); self._created_layer=True
        if self.appid not in self._drawing.appids: self._drawing.appids.add(self.appid)
        try: self._space.add_entity(self.entity)
        except Exception:
            self._cleanup(); raise
        self._applied=True; self.removed_handles=[]; document.dirty=True

    def undo(self,document):
        self._check(document)
        if not self._applied: return
        self._space.unlink_entity(self.entity); self.removed_handles=[self.entity.dxf.handle]
        self._applied=False; self._cleanup(); document.dirty=True


class EditSlab(Command):
    name='Editar espesor de forjado'
    needs_regen=True

    def __init__(self,document,entity,depth,*,steps=None,setback=None,profiles=None,pavement=None,grade=None):
        from .annotations import unit_factor

        _check_modelspace(document)
        slab=slab_from_entity(document,entity)
        self._drawing=document.doc; self.entity=entity; self.space(document)
        _unlocked(self._drawing,entity.dxf.layer)
        updated=replace(slab,thickness_m=slab.thickness_m if depth is None else depth,
                        edge_steps=slab.edge_steps if steps is None else steps,
                        edge_setback_m=slab.edge_setback_m if setback is None else setback,
                        edge_profiles=slab.edge_profiles if profiles is None else profiles,
                        pavement_m=slab.pavement_m if pavement is None else pavement,
                        grade=slab.grade if grade is None else grade).checked()
        bands(updated,unit_factor(document))
        self.before=list(entity.get_xdata(APPID))
        self.after=entity_tags(updated,tuple(p for p,b in roof_polyline_points(document,entity,with_bulges=True)))
        self.entities=[entity]

    def _set(self,document,tags,check_lock=False):
        if document.doc is not self._drawing or not self.entity.is_alive or self.entity.dxf.owner!=self._space.block_record_handle:
            raise ValueError('El forjado ya no esta en su dibujo original.')
        if check_lock: _unlocked(self._drawing,self.entity.dxf.layer)
        self.entity.set_xdata(APPID,tags); document.dirty=True

    def do(self,document): self._set(document,self.after,True)
    def undo(self,document): self._set(document,self.before)


def inset(points,amount):
    """Mitered inward offset. Refuse collapsed or topology-changing offsets."""
    if amount==0:return points
    from .roofs import _contains,_segments_intersect,_edges
    normals=[];constants=[];origin=points[0];local=[(p[0]-origin[0],p[1]-origin[1]) for p in points]
    for a,b in zip(local,local[1:]+local[:1]):
        dx,dy=b[0]-a[0],b[1]-a[1];length=math.hypot(dx,dy);n=(-dy/length,dx/length)
        normals.append(n);constants.append(n[0]*a[0]+n[1]*a[1]+amount)
    out=[]
    msg='El retranqueo del borde no cabe en este forjado. Reduce el numero de escalones o su vuelo.'
    eps=max(1e-9,amount*1e-8)
    for i,(n,c) in enumerate(zip(normals,constants)):
        m,k=normals[i-1],constants[i-1];det=m[0]*n[1]-m[1]*n[0]
        if abs(det)<1e-10:raise ValueError(msg)
        out.append(((k*n[1]-m[1]*c)/det,(m[0]*c-k*n[0])/det))
    for (a,b),(A,B) in zip(_edges(local),_edges(tuple(out))):
        if (b[0]-a[0])*(B[0]-A[0])+(b[1]-a[1])*(B[1]-A[1])<=eps:raise ValueError(msg)
        if not all(_contains(tuple(local),q,eps) for q in (A,B,((A[0]+B[0])/2,(A[1]+B[1])/2))):raise ValueError(msg)
        if any(_segments_intersect(A,B,c,d,eps) for c,d in _edges(tuple(local))):raise ValueError(msg)
    try:return polygon(tuple((x+origin[0],y+origin[1]) for x,y in out))
    except ValueError as exc:raise ValueError(msg) from exc


def _local_inset(points,amounts):
    """Variable inward offsets, retaining intersections of adjacent shifted edges."""
    if not any(amounts): return points
    from .roofs import _edges,_contains
    from .roof_openings import cuts
    origin=points[0]; local=tuple((x-origin[0],y-origin[1]) for x,y in points)
    normals=[];constants=[]
    for (a,b),d in zip(_edges(local),amounts):
        dx,dy=b[0]-a[0],b[1]-a[1]; length=math.hypot(dx,dy); n=(-dy/length,dx/length)
        normals.append(n);constants.append(n[0]*a[0]+n[1]*a[1]+d)
    msg='El remate por tramo no cabe en este forjado. Reduce el retranqueo o los escalones.'
    eps=max(1e-9,max(amounts)*1e-8); out=[]
    for i,(n,c) in enumerate(zip(normals,constants)):
        m,k=normals[i-1],constants[i-1];det=m[0]*n[1]-m[1]*n[0]
        if abs(det)<1e-10:raise ValueError(msg)
        out.append(((k*n[1]-m[1]*c)/det,(m[0]*c-k*n[0])/det))
    for (a,b),(A,B) in zip(_edges(local),_edges(tuple(out))):
        if (b[0]-a[0])*(B[0]-A[0])+(b[1]-a[1])*(B[1]-A[1])<=eps: raise ValueError(msg)
        ts=cuts(A,B,(local,),eps)
        if not all(_contains(local,p,eps*8) for p in (A,B,*[(A[0]+(B[0]-A[0])*(l+r)/2,A[1]+(B[1]-A[1])*(l+r)/2) for l,r in zip(ts,ts[1:])])): raise ValueError(msg)
    try:
        result=polygon(tuple((x+origin[0],y+origin[1]) for x,y in out))
        if len(result)!=len(points): raise ValueError(msg)
        return result
    except ValueError as exc: raise ValueError(msg) from exc


def _profile_amount(profile,thickness,t,side):
    """Inward offset (m) of one side at depth fraction t; side='top'|'bottom'|'mid'."""
    n,d=profile
    if n==1: return 0.
    if 2<=n<=6:
        k=min(n-1,int(t*n)) if side!='bottom' else max(0,math.ceil(t*n)-1)
        return k*d
    if n==EDGE_CHAMFER: return t*d
    if n==EDGE_RETURN:
        station=d/thickness
        return 0. if t<station or (t==station and side=='top') else d
    if n==EDGE_DRIP:
        station=max(0.,1.-DRIP_HEIGHT_M/thickness)
        return 0. if t<station or (t==station and side=='top') else d
    return 0.


def _unshifted_layers(slab,metres_per_unit):
    """Layers (ring_top, ring_bottom, lo, hi); depths down from upper face."""
    if not slab.edge_profiles:
        count=slab.edge_steps;h=slab.thickness_m/count
        return tuple((ring,ring,(k+1)*h,k*h) for k in range(count)
                     for ring in (inset(slab.footprint,k*slab.edge_setback_m/metres_per_unit),))
    from fractions import Fraction
    profiles=tuple(p or (slab.edge_steps,slab.edge_setback_m) for p in slab.edge_profiles)
    thickness=slab.thickness_m
    for n,d in profiles:
        if n==EDGE_RETURN and d>=thickness:
            raise ValueError('El descuelgue del retorno debe ser menor que el espesor del forjado.')
    stations={Fraction(0),Fraction(1)}
    for n,d in profiles:
        if 2<=n<=6: stations.update(Fraction(k,n) for k in range(n+1))
        elif n==EDGE_RETURN: stations.add(Fraction(d/thickness).limit_denominator(10**6))
        elif n==EDGE_DRIP: stations.add(Fraction(max(0.,1.-DRIP_HEIGHT_M/thickness)).limit_denominator(10**6))
    stations=sorted(stations)
    from .roofs import _edges,_contains
    from .roof_openings import cuts
    eps=max(1e-8, max(math.ulp(x) for p in slab.footprint for x in p)*16)
    out=[];previous=slab.footprint
    for l,r in zip(stations,stations[1:]):
        rings=[]
        for t,side in ((float(l),'top'),(float(r),'bottom')):
            # Stepped profiles keep one outline per band (sampled mid-band);
            # only the chamfer slopes continuously between its two rings.
            amounts=tuple((_profile_amount(p,thickness,t,side) if p[0]==EDGE_CHAMFER
                           else _profile_amount(p,thickness,float(l+r)/2,'mid'))/metres_per_unit
                          for p in profiles)
            rings.append(_local_inset(slab.footprint,amounts))
        top,bottom=rings
        for ring in rings:
            if ring!=previous:
                for a,b in _edges(ring):
                    ts=cuts(a,b,(previous,),eps)
                    if not all(_contains(previous,(a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t),eps*8) for t in (0.,1.,*((p+q)/2 for p,q in zip(ts,ts[1:])))):
                        raise ValueError('Los bordes de los tramos no forman un forjado continuo. Reduce el retranqueo.')
            previous=ring
        out.append((top,bottom,float(r)*thickness,float(l)*thickness))
    return tuple(out)


def _unshifted_bands(slab,metres_per_unit):
    """Band view of the layers: ring is the lower outline of each layer."""
    return tuple((bottom,lo,hi) for top,bottom,lo,hi in _unshifted_layers(slab,metres_per_unit))


def layers(slab,metres_per_unit):
    """Complete occupied envelope as layers, including the finish band."""
    p=slab.pavement_m; grade=slab.grade
    if grade.kind=='step':
        ring=slab.footprint
        return ((ring,ring,slab.thickness_m+p-grade.start,p-grade.end),)
    offset=grade.start if grade.kind=='flat' else 0.
    structure=tuple((top,bottom,lo+p-offset,hi+p-offset)
                    for top,bottom,lo,hi in _unshifted_layers(slab,metres_per_unit))
    hi=_upper_depth(slab)
    if p:
        ring=slab.footprint
        return ((ring,ring,p+hi,hi),*structure)
    return structure


def structural_bands(slab,metres_per_unit):
    """Structural material, measured down from finished floor."""
    p=slab.pavement_m
    grade=slab.grade
    if grade.kind=='step':
        return ((slab.footprint,slab.thickness_m+p-grade.start,p-grade.end),)
    offset=grade.start if grade.kind=='flat' else 0.
    return tuple((ring,lo+p-offset,hi+p-offset) for ring,lo,hi in _unshifted_bands(slab,metres_per_unit))


def _upper_depth(slab):
    return -slab.grade.end if slab.grade.kind!='slope' else 0.


def bands(slab,metres_per_unit):
    """Complete occupied envelope, including the optional finish band."""
    structure=structural_bands(slab,metres_per_unit)
    hi=_upper_depth(slab)
    return ((slab.footprint,slab.pavement_m+hi,hi),*structure) if slab.pavement_m else structure


def projection_bands(slab,metres_per_unit):
    """Draw the full slab envelope as one material, retaining stepped edges."""
    first,*rest=structural_bands(slab,metres_per_unit)
    ring,lower,_=first
    return ((ring,lower,_upper_depth(slab)),*rest)


def structural_layers(slab,metres_per_unit):
    """Structural material as layers, keeping both outlines of a chamfer."""
    p=slab.pavement_m
    grade=slab.grade
    if grade.kind=='step':
        ring=slab.footprint
        return ((ring,ring,slab.thickness_m+p-grade.start,p-grade.end),)
    offset=grade.start if grade.kind=='flat' else 0.
    return tuple((top,bottom,lo+p-offset,hi+p-offset)
                 for top,bottom,lo,hi in _unshifted_layers(slab,metres_per_unit))


def projection_layers(slab,metres_per_unit):
    """Layer view of projection_bands: a chamfer keeps its sloped face."""
    first,*rest=structural_layers(slab,metres_per_unit)
    top,bottom,lower,_=first
    return ((top,bottom,lower,_upper_depth(slab)),*rest)


def edge_profile(slab,index):
    return (slab.edge_profiles[index] if slab.edge_profiles else None) or (slab.edge_steps,slab.edge_setback_m)


class EditSlabSegment(EditSlab):
    name='Editar tramo de borde de forjado'
    def __init__(self,document,entity,index,profile):
        slab=slab_from_entity(document,entity)
        if slab.bulges:raise ValueError('Por ahora el borde por tramo requiere lados rectos.')
        if not 0<=index<len(slab.points):raise ValueError('Tramo de forjado no valido.')
        profiles=list(slab.edge_profiles or (None,)*len(slab.points))
        profiles[index]=None if profile is None else _checked_profile(*profile)
        super().__init__(document,entity,None,profiles=tuple(profiles))


class EditSlabEdge(EditSlab):
    name='Editar borde de forjado'
    def __init__(self,document,entity,steps,setback):
        super().__init__(document,entity,None,steps=steps,setback=setback)
