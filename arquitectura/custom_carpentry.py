# SPDX-License-Identifier: GPL-3.0-or-later
"""Portable, immutable drawings of custom straight smart carpentry.

The canonical JSON string is deliberately part of each AxisOpening: old models
and the exact-content geometry caches need no global mutable registry. XY
coordinates are normalized to explicitly picked aperture references.
"""
from __future__ import annotations
from .textos import _t

from functools import lru_cache
import hashlib
import json
import math
import uuid

BASE_COMMANDS = {'door': 'ARCHDOOR', 'window': 'ARCHWINDOW', 'floor': 'ARCHWINDOWFLOOR'}
MAX_SEGMENTS = 5000


def _point(p):
    if len(p) != 2:
        raise ValueError('Se requiere un punto XY.')
    a = tuple(float(v) for v in p)
    if not all(math.isfinite(v) for v in a):
        raise ValueError('Coordenadas no válidas.')
    return a


def _segments(raw, *, bounded):
    if not isinstance(raw, (tuple, list)) or not 1 <= len(raw) <= MAX_SEGMENTS:
        raise ValueError('Cada vista debe contener entre 1 y 5000 trazos.')
    result = []
    for a, b in raw:
        a, b = _point(a), _point(b)
        for p in (a, b):
            if bounded and any(v < -1e-6 or v > 1+1e-6 for v in p):
                raise ValueError('El alzado contiene geometría fuera del hueco de referencia.')
            if max(map(abs, p)) > 100:
                raise ValueError('Geometría demasiado alejada del hueco de referencia.')
        if math.dist(a, b) > 1e-10:
            if bounded:
                a, b = (tuple(max(0.,min(1.,v)) for v in p) for p in (a,b))
            result.append((a, b))
    if not result:
        raise ValueError('La vista no contiene trazos válidos.')
    return tuple(result)


def canonical(raw):
    """Return a validated, hashable payload, never references to local files."""
    if isinstance(raw, str):
        if len(raw) > 4_000_000:
            raise ValueError('Definición de carpintería demasiado extensa.')
        raw = json.loads(raw)
    if not isinstance(raw, dict) or raw.get('version') != 1:
        raise ValueError('Formato de carpintería personalizada no válido.')
    uid = uuid.UUID(str(raw['id'])).hex
    name = str(raw['name']).strip()
    group = raw['group']
    if not name or len(name)>120 or group not in BASE_COMMANDS or type(raw.get('resizable')) is not bool:
        raise ValueError('Nombre, familia o modo dimensional no válido.')
    dimensions = {k:float(raw[k]) for k in ('width_m','height_m','depth_m')}
    if any(not math.isfinite(v) or not .01<=v<=30 for v in dimensions.values()):
        raise ValueError('Las dimensiones nominales deben estar entre 0,01 y 30 m.')
    return json.dumps(dict(version=1,id=uid,name=name,group=group,resizable=raw['resizable'],
        **dimensions,plan=_segments(raw['plan'],bounded=False),
        elevation=_segments(raw['elevation'],bounded=True),
        section=_segments(raw['section'],bounded=False)),ensure_ascii=True,sort_keys=True,separators=(',',':'))


@lru_cache(maxsize=128)
def validated_payload(payload):
    return canonical(payload)


@lru_cache(maxsize=128)
def model(payload):
    """Read an already validated payload. Consumers must not mutate it."""
    return json.loads(payload)


def check_model(payload, kind, command):
    data = model(payload)
    expected_kind = 'door' if data['group']=='door' else 'window'
    if kind != expected_kind or command != BASE_COMMANDS[data['group']]:
        raise ValueError('Familia de carpintería personalizada incompatible.')
    return data


def check_dimensions(opening, thickness, metres_per_unit):
    if not opening.custom_model:
        return
    data = model(opening.custom_model)
    if not data['resizable']:
        dims = ((opening.width*metres_per_unit,data['width_m']),
                (opening.height_m,data['height_m']),
                (thickness*metres_per_unit,data['depth_m']))
        if any(a is None or not math.isclose(a,b,abs_tol=1e-5,rel_tol=1e-7) for a,b in dims):
            raise ValueError('Modelo personalizado de medidas fijas: ancho, altura y espesor de muro deben coincidir con la definición. Elija un modelo redimensionable para otras medidas.')


def entity_segments(entities, metres_per_unit):
    """Read only planar linework; sample curved entities at <=0.5 mm."""
    from ezdxf.path import make_path
    from .axis_scene_dxf import is_axis_projection
    result = []
    for entity in entities:
        kind = entity.dxftype()
        if is_axis_projection(entity):
            raise ValueError('Selecciona el dibujo original, no las líneas generadas de un muro inteligente.')
        if kind not in ('LINE','LWPOLYLINE','ARC','CIRCLE','ELLIPSE','SPLINE','POLYLINE'):
            raise ValueError(_t('Entidad no admitida en carpintería personalizada: ')+kind+_t(' (descompón bloques y omite textos/cotas/sombreados).'))
        if kind == 'LWPOLYLINE' and (abs(entity.dxf.get('const_width',0))>1e-9 or any(abs(v)>1e-9 for p in entity.get_points('xyse') for v in p[2:])):
            raise ValueError('No se admiten polilíneas con anchura gráfica.')
        if kind == 'POLYLINE' and not entity.is_2d_polyline:
            raise ValueError('Solo se admite POLYLINE 2D.')
        if kind == 'POLYLINE' and any(abs(v.dxf.get(k,0))>1e-9 for v in entity.vertices for k in ('start_width','end_width')):
            raise ValueError('No se admiten polilíneas con anchura gráfica.')
        def xy(p):
            if abs(p.z*metres_per_unit)>1e-7:
                raise ValueError('Dibuja las tres vistas en el plano XY, Z=0.')
            return _point((p.x,p.y))
        points = []
        for p in make_path(entity).flattening(.0005/metres_per_unit, segments=8):
            points.append(xy(p))
            if len(result)+len(points)>MAX_SEGMENTS+1:
                raise ValueError('Demasiados trazos; simplifica la vista.')
        result.extend((a,b) for a,b in zip(points,points[1:]) if math.dist(a,b)>1e-12)
    if not result:
        raise ValueError('Selecciona geometría de dibujo válida.')
    return tuple(result)


def plan_reference(lines, p1, p2, face):
    p1,p2,face = map(_point,(p1,p2,face))
    w=math.dist(p1,p2)
    if w<=1e-10: raise ValueError('Las dos jambas deben ser distintas.')
    ux,uy=(p2[0]-p1[0])/w,(p2[1]-p1[1])/w
    nx,ny=-uy,ux
    d=(face[0]-p1[0])*nx+(face[1]-p1[1])*ny
    if abs(d)<=w*1e-8: raise ValueError('Marca un punto fuera del eje para indicar la cara de referencia.')
    sign=1 if d>0 else -1
    def local(p):
        x,y=p[0]-p1[0],p[1]-p1[1]
        return ((x*ux+y*uy)/w,sign*(x*nx+y*ny))
    return w,tuple((local(a),local(b)) for a,b in lines)


def view_reference(lines, low, high, *, section=False):
    low,high=map(_point,(low,high))
    w,h=high[0]-low[0],high[1]-low[1]
    if min(w,h)<=1e-10: raise ValueError('Marca primero la esquina inferior izquierda y luego la superior derecha del hueco en XY.')
    def local(p): return ((p[0]-low[0])/w,(p[1]-low[1])/h)
    return w,h,_segments(tuple((local(a),local(b)) for a,b in lines),bounded=not section)


def build_model(name, group, resizable, plan, elevation, section, metres_per_unit):
    """Normalize three independently picked views. They must be drawn 1:1."""
    w,pl=plan; ew,h,el=elevation; depth,sh,se=section
    if not math.isclose(w,ew,rel_tol=1e-5,abs_tol=.0001/metres_per_unit) or not math.isclose(h,sh,rel_tol=1e-5,abs_tol=.0001/metres_per_unit):
        raise ValueError('Las dimensiones de las referencias no coinciden entre planta, alzado y sección. Dibuja las tres vistas a escala real.')
    return canonical(dict(version=1,id=uuid.uuid4().hex,name=name,group=group,resizable=resizable,
        width_m=w*metres_per_unit,height_m=h*metres_per_unit,depth_m=depth*metres_per_unit,
        plan=tuple(((a[0],a[1]/depth),(b[0],b[1]/depth)) for a,b in pl),elevation=el,section=se))


def plan_strokes(opening, thickness):
    from .carpentry_models import CARPENTRY_ACI
    data=model(opening.custom_model)
    hand=-1 if opening.handing=='right' else 1
    side=opening.side or (-1 if opening.centered_reflected else 1)
    def pt(p): return (hand*(p[0]-.5)*opening.width,side*p[1]*thickness)
    return tuple((pt(a),pt(b),{'color':CARPENTRY_ACI}) for a,b in data['plan'])


def placement(payload,x,y,width,height,*,mirror=False):
    from .elevation_carpentry import Symbol, Placement
    data=model(payload)
    digest=hashlib.sha256(payload.encode('utf-8')).hexdigest()[:20]
    symbol=Symbol('ARQ_ALZ_CUSTOM_'+digest,tuple((tuple(map(tuple,(a,b))),False) for a,b in data['elevation']))
    return Placement(symbol,x+width if mirror else x,y,-width if mirror else width,height)


def place_info(library, info, x, y, width, height, units_per_metre, *, mirror=False, width_factor=1., reversed_axis=False):
    from .carpentry_models import VANO_COMMAND, VANO_STYLE
    from .doorstyles import WICKET_COMMAND
    if info.get('catalog_command') == VANO_COMMAND or info.get('window_style') == VANO_STYLE:
        return None
    payload=info.get('custom_model')
    if payload:
        return placement(payload,x,y,width,height,mirror=(info.get('handing')=='right')!=reversed_axis)
    if info.get('catalog_command')==WICKET_COMMAND:
        mirror=(info.get('handing')=='right')!=reversed_axis
    elif info.get('kind')=='window' and info.get('handing')=='right':
        # Standard window elevations use their original viewing convention.
        mirror=True
    return library.place(info.get('catalog_command',''),x,y,width,height,units_per_metre,mirror=mirror,
                         width_factor=width_factor,type_name=info.get('type_name','')) if library is not None else None
