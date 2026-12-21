# SPDX-License-Identifier: GPL-3.0-or-later
"""Manual planar detail outlines with bounded mitred corners and native fills."""
from .textos import _t
import math
from . import section_2d as geo
from .dimensions import _point
from .dimension_chains import Axis

DETAIL_LAYER='ARQ-DETALLE-2D'
BREAK_LAYER='ARQ-ROTURA-DETALLE-2D'
MAX_POINTS=128
MAX_MITER=4.


def _cross(a,b):return a[0]*b[1]-a[1]*b[0]
def _sub(a,b):return a[0]-b[0],a[1]-b[1]


def _points(points,factor,minimum):
    factor=geo._factor(factor);points=tuple(map(_point,points))
    if not minimum<=len(points)<=MAX_POINTS:
        raise ValueError(_t('Indica de {a0} a {a1} puntos.', a0=minimum, a1=MAX_POINTS))
    for a,b in zip(points,points[1:]):Axis.from_points(a,b,factor)
    return points


def _simple_polygon(poly,factor):
    """Reject crossing, touching and overlapping non-adjacent edges.

    The quadratic check is confined to confirmation, never hover. Coordinates
    are translated locally before the tests. Adjacent reversing edges are
    rejected too, including a zero-length closing edge.
    """
    p=tuple(_sub(v,poly[0]) for v in poly);n=len(p)
    tol=max(1e-6/geo._factor(factor),4*max(math.ulp(v) for xy in poly for v in xy))
    edges=list(zip(p,p[1:]+p[:1]));vectors=[_sub(b,a) for a,b in edges]
    lengths=[math.hypot(*v) for v in vectors]
    if min(lengths)<=tol:raise ValueError('Contorno con lado nulo o demasiado corto.')
    for i,(v,l) in enumerate(zip(vectors,lengths)):
        w=vectors[(i+1)%n];m=lengths[(i+1)%n]
        if abs(_cross(v,w))/max(l,m)<=tol and v[0]*w[0]+v[1]*w[1]<0:
            raise ValueError('Contorno con lados que retroceden y se solapan.')
    def sign(a,b,q,length):
        v=_cross(_sub(b,a),_sub(q,a))/length
        return 1 if v>tol else -1 if v<-tol else 0
    for i,(a,b) in enumerate(edges):
        for j in range(i+2,n):
            if i==0 and j==n-1:continue
            c,d=edges[j]
            if any(max(a[k],b[k])+tol<min(c[k],d[k]) or max(c[k],d[k])+tol<min(a[k],b[k]) for k in (0,1)):continue
            if (sign(a,b,c,lengths[i])*sign(a,b,d,lengths[i])<=0 and
                    sign(c,d,a,lengths[j])*sign(c,d,b,lengths[j])<=0):
                raise ValueError('El contorno se cruza o se solapa. Corrige el recorrido.')
    return poly


def area(points,factor,validate=True):
    points=_points(points,factor,3)
    if validate:_simple_polygon(points,factor)
    return geo._shape((points,))


def _offset(points,axes,offset):
    if offset==0:return points
    out=[axes[0].point(0,offset)]
    for p,a,b in zip(points[1:-1],axes,axes[1:]):
        # Intersection of consecutive infinite parallels; equivalently the
        # bisector divided by (1 + dot). No far-away intersections at reversals.
        dot=a.u[0]*b.u[0]+a.u[1]*b.u[1]
        if 1+dot<=1e-9:raise ValueError('No se admite un giro de 180 grados.')
        x=offset*(a.n[0]+b.n[0])/(1+dot);y=offset*(a.n[1]+b.n[1])/(1+dot)
        if math.hypot(x,y)>MAX_MITER*abs(offset):
            raise ValueError('Encuentro demasiado agudo. Reduce el giro o divide la franja.')
        out.append((p[0]+x,p[1]+y))
    out.append(axes[-1].point(axes[-1].length,offset))
    # An inner miter can consume the whole length of a short segment and
    # invert its offset edge even without a self-intersection. Refuse it.
    for a,b,axis in zip(out,out[1:],axes):
        dx,dy=_sub(b,a)
        if dx*axis.u[0]+dy*axis.u[1]<=axis.tol:
            raise ValueError('Tramo demasiado corto para el espesor y encuentro de la franja.')
    return tuple(out)


def band(points,thickness,factor,mode='left',validate=True):
    points=_points(points,factor,2);w,=geo._lengths((thickness,),factor)
    axes=tuple(Axis.from_points(a,b,factor) for a,b in zip(points,points[1:]))
    if mode not in ('left','center','right'):raise ValueError('Referencia no valida.')
    lo={'left':0.,'center':-w/2,'right':-w}[mode];hi=lo+w
    poly=(*_offset(points,axes,lo),*reversed(_offset(points,axes,hi)))
    if validate:_simple_polygon(poly,factor)
    return geo._shape((poly,))


def break_symbol(first,second,paper_unit,factor,reverse=False):
    a,b=_point(first),_point(second);axis=Axis.from_points(a,b,factor)
    unit=float(paper_unit)
    if not math.isfinite(unit) or unit<=0:raise ValueError('Escala de papel no valida.')
    if axis.length<8*unit:raise ValueError('Rotura demasiado corta para la escala de trabajo.')
    mid=axis.length/2;sign=-1 if reverse else 1
    pts=(a,axis.point(mid-2*unit),axis.point(mid-unit,2*unit*sign),
         axis.point(mid+unit,-2*unit*sign),axis.point(mid+2*unit),b)
    return geo._shape(segments=zip(pts,pts[1:]))


class DetailDrawing(geo.SectionDrawing):
    name='Detalle constructivo 2D'
    allowed_layers=(DETAIL_LAYER,BREAK_LAYER)
