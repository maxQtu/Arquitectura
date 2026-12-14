# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit planar drafting for sections; no building model or source mutation.

All lengths entered by the user are physical metres, except picked positions
(which are host drawing coordinates). Shapes are immutable preview data.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from ezdxf.entities import Hatch, Text

from .dimensions import _point
from .dimension_chains import Axis
from .elevation_2d import ElevationLines
from .opening_levels import validate_levels

CUT_LAYER='ARQ-SECCION-2D'
OPEN_LAYER='ARQ-CARPINTERIAS-SECCION-2D'
MARK_LAYER='ARQ-SIMBOLOS-SECCION-2D'
MAX_LAYERS=12
MAX_RISERS=200
HATCH_SPACING_M=.025
MAX_HATCH_LINES=2000


@dataclass(frozen=True)
class Label:
    text: str
    insert: tuple
    height: float


@dataclass(frozen=True)
class Shape:
    segments: tuple
    regions: tuple=()
    labels: tuple=()


def _factor(value):
    value=float(value)
    if not math.isfinite(value) or value<=0:
        raise ValueError('Unidades de dibujo no validas.')
    return value


def _lengths(values, factor):
    factor=_factor(factor)
    values=tuple(float(v) for v in values)
    if not 1<=len(values)<=MAX_LAYERS or not all(math.isfinite(v) and v>=1e-6 for v in values):
        raise ValueError('Indica de 1 a 12 espesores positivos en metros (minimo 0,000001 m).')
    result=tuple(v/factor for v in values)
    if not all(math.isfinite(v) and v>0 for v in result) or not math.isfinite(sum(result)):
        raise ValueError('Espesores fuera del rango del dibujo.')
    return result


def _span(a,b,factor):
    if abs(b-a)<=max(1e-6/_factor(factor),4*max(math.ulp(a),math.ulp(b))) or not math.isfinite(b-a):
        raise ValueError('Indica extremos distintos en la direccion de dibujo.')


def _rect(x1,y1,x2,y2):
    return ((x1,y1),(x2,y1),(x2,y2),(x1,y2))


def _shape(regions=(),segments=(),labels=()):
    """Deduplicate shared borders exactly; never explode the hatches."""
    regions=tuple(tuple(_point(p) for p in poly) for poly in regions)
    result={}
    for poly in regions:
        if len(poly)<3 or len(set(poly))!=len(poly):
            raise ValueError('Contorno de seccion degenerado.')
        origin=poly[0]
        area2=math.fsum((a[0]-origin[0])*(b[1]-origin[1])-(a[1]-origin[1])*(b[0]-origin[0])
                       for a,b in zip(poly,poly[1:]+poly[:1]))
        if not math.isfinite(area2) or area2==0:
            raise ValueError('Contorno de seccion sin superficie.')
    edges=(*segments,*(edge for poly in regions for edge in zip(poly,poly[1:]+poly[:1])))
    for a,b in edges:
        a,b=_point(a),_point(b)
        if a==b:
            raise ValueError('Trazo de seccion nulo.')
        result.setdefault(tuple(sorted((a,b))),(a,b))
    if not result:raise ValueError('No hay geometria de seccion.')
    return Shape(tuple(result.values()),regions,tuple(labels))


def _left(x,width,mode):
    if mode not in ('left','center','right'):raise ValueError('Referencia no valida.')
    return x-width*{'left':0.,'center':.5,'right':1.}[mode]


def wall(first,second,thicknesses,factor,mode='left'):
    """Two picks: first X is reference; second Y defines other level.
    Material thicknesses are ordered from left to right, regardless of mode.
    """
    a,b=_point(first),_point(second);widths=_lengths(thicknesses,factor)
    y1,y2=sorted((a[1],b[1]));_span(y1,y2,factor)
    x=_left(a[0],sum(widths),mode);regions=[]
    for w in widths:
        end=x+w;_span(x,end,factor);regions.append(_rect(x,y1,end,y2));x=end
    return _shape(regions)


def slab(first,second,thicknesses,factor,above=False):
    """First Y is datum; layers ordered from datum outwards."""
    a,b=_point(first),_point(second);widths=_lengths(thicknesses,factor)
    x1,x2=sorted((a[0],b[0]));_span(x1,x2,factor);y=a[1];regions=[]
    for w in widths:
        end=y+w*(1 if above else -1);_span(y,end,factor)
        regions.append(_rect(x1,min(y,end),x2,max(y,end)));y=end
    return _shape(regions)


def foundation(point,width,depth,factor,mode='center'):
    """Top datum; rectangular pad or strip profile, no structural sizing."""
    x,y=_point(point);w,d=_lengths((width,depth),factor)
    x1=_left(x,w,mode);_span(x1,x1+w,factor);_span(y-d,y,factor)
    return _shape((_rect(x1,y-d,x1+w,y),))


def stair(first,second,risers,thickness,factor,waist=True):
    """Straight flight between finished levels, n risers and n-1 treads.
    The optional schematic solid has a vertical thickness below the line
    joining tread ends; no landing, reinforcement, headroom or code checks.
    """
    a,b=_point(first),_point(second);factor=_factor(factor)
    if not isinstance(risers,int) or isinstance(risers,bool) or not 2<=risers<=MAX_RISERS:
        raise ValueError('Indica entre 2 y 200 contrahuellas enteras.')
    t,=_lengths((thickness,),factor)
    if b[1]<a[1]:a,b=b,a
    _span(a[0],b[0],factor);_span(a[1],b[1],factor)
    run=(b[0]-a[0])/(risers-1);rise=(b[1]-a[1])/risers
    _span(a[0],a[0]+run,factor);_span(a[1],a[1]+rise,factor)
    points=[a]
    for i in range(1,risers):
        y=a[1]+i*rise
        points.extend(((points[-1][0],y),(b[0] if i==risers-1 else a[0]+i*run,y)))
    last=points[-1]
    if waist:
        _span(a[1]-t,a[1],factor);_span(last[1]-t,last[1],factor)
        poly=(*points,(b[0],last[1]-t),(a[0],a[1]-t))
        return _shape((poly,),((last,b),))
    return _shape(segments=tuple(zip((*points,b),(*points,b)[1:])))


def roof(first,second,thicknesses,factor,above=False):
    """Constant thickness normal to the selected slope, ordered from datum."""
    a,b=sorted((_point(first),_point(second)));_span(a[0],b[0],factor)
    widths=_lengths(thicknesses,factor);axis=Axis.from_points(a,b,factor)
    regions=[];offset=0.
    for w in widths:
        other=offset+w*(1 if above else -1)
        regions.append((axis.point(0,offset),axis.point(axis.length,offset),
                        axis.point(axis.length,other),axis.point(0,other)))
        offset=other
    return _shape(regions)


def opening(point,thickness,sill,height,frame,factor,kind='window'):
    """Schematic section through an opening, left wall face at picked X.
    Floor level is picked Y. The frame is centred in the wall depth.
    """
    x,y=_point(point);factor=_factor(factor);w,f=_lengths((thickness,frame),factor)
    sill,height=validate_levels(sill,height)
    if sill is None or f>w or kind not in ('window','door','opening'):
        raise ValueError('Indica antepecho, altura y marco no mayor que el espesor de muro.')
    low=y+sill/factor;high=low+height/factor;_span(low,high,factor);_span(x,x+w,factor)
    # The wall faces do not close the empty aperture: only head/sill lines.
    segments=[((x,low),(x+w,low)),((x,high),(x+w,high))]
    if kind=='opening':return _shape(segments=segments)
    left=x+(w-f)*.5;right=left+f;mid=x+w*.5
    h=min(.045/factor,(high-low)/4)
    # Leave the already drawn full-width sill/head as the common border.
    segments.extend((((left,high),(left,high-h)),((left,high-h),(right,high-h)),((right,high-h),(right,high))))
    if kind=='window':
        segments.extend((((left,low),(left,low+h)),((left,low+h),(right,low+h)),((right,low+h),(right,low))))
        g=min(.01/factor,f/4)
        segments.extend((((mid-g,low+h),(mid-g,high-h)),((mid+g,low+h),(mid+g,high-h))))
    else:
        segments.append(((mid,low),(mid,high-h)))
    return _shape(segments=segments)


def cut_marker(first,second,label,paper_unit,factor,reverse=False):
    """Section line with end arrows, two horizontal labels. No linked view."""
    a,b=_point(first),_point(second);axis=Axis.from_points(a,b,factor)
    unit=float(paper_unit);label=str(label).strip()
    if not math.isfinite(unit) or unit<=0 or not 1<=len(label)<=24 or not label.isprintable():
        raise ValueError('Indica una referencia de corte de 1 a 24 caracteres y escala valida.')
    if axis.length<8*unit:raise ValueError('La linea de corte es demasiado corta para la escala de papel.')
    direction=-1. if reverse else 1.;segments=[(a,b)];labels=[]
    for station in (0.,axis.length):
        root=axis.point(station);tip=axis.point(station,5*unit*direction)
        shoulders=(axis.point(station-1.4*unit,3*unit*direction),axis.point(station+1.4*unit,3*unit*direction))
        segments.extend(((root,tip),(shoulders[0],tip),(tip,shoulders[1])))
        labels.append(Label(label,axis.point(station+2*unit,5*unit*direction),2.25*unit))
    return _shape(segments=segments,labels=labels)


def _hatch(poly,index,factor,layer):
    # Fixed physical spacing, independent of INSUNITS. Pattern origin is
    # local to the polygon (also safe for georeferenced drawings).
    spacing=HATCH_SPACING_M/_factor(factor);angle=45. if index%2==0 else 135.
    r=math.radians(angle);nx,ny=-math.sin(r),math.cos(r);x,y=poly[0]
    projected=[(p[0]-x)*nx+(p[1]-y)*ny for p in poly]
    if not math.isfinite(spacing) or spacing<=0 or (max(projected)-min(projected))/spacing>MAX_HATCH_LINES:
        raise ValueError('Rayado demasiado denso. Desactiva el rayado (R) o reduce el elemento.')
    hatch=Hatch.new(dxfattribs={'layer':layer,'color':256,'lineweight':-1})
    hatch.set_pattern_fill('ARQ-SECCION',color=256,angle=0,scale=1,pattern_type=0,
                           definition=[[angle,(x,y),(nx*spacing,ny*spacing),[]]])
    hatch.dxf.associative=0
    hatch.paths.add_polyline_path(poly,is_closed=True,flags=1)
    return hatch


class SectionDrawing(ElevationLines):
    """One native history entry per item: linework, optional hatches, labels.
    Reuses the validated atomic layer/entity lifecycle of the facade helpers.
    """
    name='Dibujo de seccion 2D'
    allowed_layers=(CUT_LAYER,OPEN_LAYER,MARK_LAYER)

    def __init__(self,document,shape,factor,layer=CUT_LAYER,hatched=False,
                 materials=None,material_scale=1.,material_angle=0.):
        factor=_factor(factor)
        super().__init__(document,shape.segments,layer)
        if hatched and shape.regions:
            if document.doc.dxfversion<'AC1015':
                raise ValueError('El formato DXF no admite HATCH. Desactiva el rayado (R).')
            if materials is None:
                self.entities.extend(_hatch(p,i,factor,layer) for i,p in enumerate(shape.regions))
            else:
                from .detail_materials import material_hatch, MAX_PATTERN_SEGMENTS
                if len(materials)!=len(shape.regions):raise ValueError('Indica un material por capa.')
                remaining=MAX_PATTERN_SEGMENTS
                for i,(poly,mat) in enumerate(zip(shape.regions,materials)):
                    if mat is None:
                        self.entities.append(_hatch(poly,i,factor,layer))
                    else:
                        hatch,cost=material_hatch(poly,mat,factor,layer,material_scale,material_angle,remaining)
                        remaining-=cost
                        if hatch is not None:self.entities.append(hatch)
        for label in shape.labels:
            self.entities.append(Text.new(dxfattribs={'layer':layer,'color':256,'text':label.text,
                'insert':_point(label.insert),'height':label.height,'rotation':0.}))
