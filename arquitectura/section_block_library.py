# SPDX-License-Identifier: GPL-3.0-or-later
"""User section symbols, stored by catalogue model as self-contained geometry.

The DXF is the drawing of the complete opening in section. Its XY bounding
box represents the wall depth (X) and the clear opening height (Y). The left
edge is the selected installation/opening face. Other section geometry is
never replaced by the symbol. Built-in profiles remain the default.
"""
from pathlib import Path
import json
import math

from .elevation_carpentry import read_symbol
from .intelligent_stairs import dot, mul, sub, unit
from .section_carpentry import _clip_span


def config_path():
    from .lugares import config_file
    return config_file('arquitectura_bloques_seccion.json')


def _record(raw):
    if not isinstance(raw,dict) or not isinstance(raw.get('name'),str):
        raise ValueError('Asociación de sección no válida.')
    shapes=raw.get('shapes')
    if not isinstance(shapes,(list,tuple)) or not 1<=len(shapes)<=10000:
        raise ValueError('Geometría de sección vacía o demasiado extensa.')
    lines=[]
    count=0
    for shape in shapes:
        if not isinstance(shape,(list,tuple)) or len(shape)!=2:
            raise ValueError('Geometría de sección no válida.')
        pts,closed=shape
        if not isinstance(pts,(list,tuple)) or len(pts)<2 or type(closed) is not bool:
            raise ValueError('Trazo de sección no válido.')
        count+=len(pts)
        if count>50000: raise ValueError('Demasiados vértices en el bloque de sección.')
        out=[]
        for p in pts:
            if not isinstance(p,(list,tuple)) or len(p)!=2:
                raise ValueError('Punto de sección no válido.')
            x,y=map(float,p)
            if not all(math.isfinite(v) and -1e-8<=v<=1.+1e-8 for v in (x,y)):
                raise ValueError('Coordenadas del bloque de sección no válidas.')
            out.append((max(0.,min(1.,x)),max(0.,min(1.,y))))
        lines.append((tuple(out),closed))
    if not any(math.dist(a,b)>1e-9 for pts,closed in lines
               for a,b in zip(pts,pts[1:]+pts[:1] if closed else pts[1:])):
        raise ValueError('El bloque de sección no contiene trazos válidos.')
    return dict(name=raw['name'],shapes=tuple(lines))


def load_overrides(path=None):
    path=Path(path) if path is not None else config_path()
    if not path.exists(): return {}
    raw=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(raw,dict): raise ValueError('Catálogo de secciones no válido.')
    return {command:_record(value) for command,value in raw.items()}


def save_override(command, filename=None, *, reset=False, path=None):
    from .carpentry_catalog import INFO
    if command not in INFO: raise ValueError('Modelo de carpintería no válido.')
    path=Path(path) if path is not None else config_path()
    data=load_overrides(path)
    if reset:
        data.pop(command,None)
    else:
        # Same strict planar LINE / straight LWPOLYLINE validation as the
        # existing elevation symbol library. The source is not required again.
        symbol=read_symbol(filename)
        data[command]=_record(dict(name=Path(filename).name,shapes=symbol.shapes))
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(path)


class SectionLibrary:
    """Immutable snapshot for one section regeneration; no per-opening IO."""
    def __init__(self, path=None):
        self.warning=None
        try:
            self.overrides=load_overrides(path)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            self.overrides={}
            self.warning='No se pudieron leer los bloques de sección: '+str(exc)

    def profile(self, cut, wall, info, factor, low, head, span, *, extension_span=None):
        payload=info.get('custom_model')
        if payload:
            from .custom_carpentry import model
            data={'shapes':[(tuple(map(tuple,(a,b))),False) for a,b in model(payload)['section']]}
        else:
            data=self.overrides.get(info.get('catalog_command',''))
        if data is None: return None
        if head-low<=1e-7: return None
        axis=unit(wall.start,wall.end)
        normal=(-axis[1],axis[0])
        crossing=dot(cut.u,normal)
        if abs(crossing)<=1e-7: return None
        thickness=wall.thickness*factor
        offset=dot(sub(mul(wall.start,factor),cut.a),normal)
        side=info.get('side',1) or (-1 if info.get('centered_reflected',False) else 1)
        def project(p):
            x,y=p
            return ((offset+side*thickness*(.5-x))/crossing,low+(head-low)*y)
        segments=[]
        for pts,closed in data['shapes']:
            pp=tuple(project(p) for p in pts)
            segments.extend((a,b) for a,b in zip(pp,pp[1:]+pp[:1] if closed else pp[1:]) if math.dist(a,b)>1e-9)
        if payload:
            left,right=sorted(project((x,0.))[0] for x in (0.,1.))
            # A cut through both wall faces can show external guides and fittings.
            if span[0]<=left+1e-7 and span[1]>=right-1e-7:
                span=extension_span if extension_span is not None else (0.,cut.length)
        return list(_clip_span(segments,span))
