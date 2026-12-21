# SPDX-License-Identifier: GPL-3.0-or-later
"""Lightweight drafting palette. Physical, schematic DXF hatches, not BIM data."""
from .textos import _t
from dataclasses import dataclass
from functools import lru_cache
import math
import unicodedata

from ezdxf.entities import Hatch

MAX_PATTERN_SEGMENTS = 12000  # conservative per committed item, not per layer
MAX_PATTERN_LINES = 2000


@dataclass(frozen=True)
class Material:
    key: str
    label: str
    pattern: str
    multiplier: float = 1.
    aliases: tuple = ()


# ISO pattern definitions are in millimetres. Multipliers control drafting
# density, not the actual size of bricks, aggregate or insulation fibres.
MATERIALS = (
    Material('hormigon','Hormigón','AR-CONC',.8,('concreto',)),
    Material('ladrillo','Ladrillo','AR-BRSTD',1.,('ceramica','fabrica')),
    Material('lana mineral','Lana mineral','ZIGZAG',2.5,('lana','aislamiento','lana de roca')),
    Material('eps','EPS','INSUL',2.,('poliestireno expandido',)),
    Material('xps','XPS','INSULATION',3.,('poliestireno extruido',)),
    Material('madera','Madera','WOOD1',3.),
    Material('acero','Acero','ANSI31',3.),
    Material('mortero','Mortero','AR-SAND',2.),
    Material('yeso','Yeso','ANSI31',1.8,('enlucido',)),
    Material('grava','Grava','ARQ-GRAVA',2.5,('encachado',)),
    Material('terreno','Terreno','EARTH',4.,('suelo','tierra')),
    Material('impermeabilizacion','Impermeabilización','SOLID',1.,('lamina','membrana')),
    Material('camara','Cámara de aire','',1.,('camara de aire','aire','vacio')),
    Material('revestimiento','Revestimiento','ANSI32',2.,('solado','alicatado','enfoscado')),
)


def _key(value):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFD',str(value).casefold())
                           if not unicodedata.combining(c)).split())


_BY_NAME = {_key(name): m for m in MATERIALS for name in (m.key,m.label,*m.aliases)}
CATALOG_TEXT = ', '.join(m.label for m in MATERIALS)


def material(name):
    try:
        return _BY_NAME[_key(name)]
    except KeyError:
        raise ValueError(_t('Material desconocido: {a0}. Materiales: {a1}.', a0=name, a1=CATALOG_TEXT)) from None


def parse_layers(answer):
    """Backward compatible thicknesses or material:thickness; mixed permitted."""
    widths=[];mats=[]
    fields=str(answer).split(';')
    if not 1<=len(fields)<=12:
        raise ValueError('Indica de 1 a 12 capas.')
    for field in fields:
        name,sep,value=field.partition(':')
        mats.append(material(name) if sep else None)
        try: w=float((value if sep else name).strip().replace(',','.'))
        except (ValueError,TypeError):
            raise ValueError('Introduce espesores en metros o material:espesor, separados por ;.') from None
        if not math.isfinite(w) or w<1e-6:
            raise ValueError('Los espesores deben ser positivos (minimo 0,000001 m).')
        widths.append(w)
    return tuple(widths),tuple(mats)


def _gravel_definition():
    # Lightweight, schematic rounded-octagon aggregate motif repeated on a
    # square lattice. Eight families instead of the dense 41-line GRAVEL.
    points=((8,4),(14,4),(18,8),(18,14),(14,18),(8,18),(4,14),(4,8))
    lines=[]
    for a,b in zip(points,points[1:]+points[:1]):
        dx,dy=b[0]-a[0],b[1]-a[1]
        angle=math.degrees(math.atan2(dy,dx))%360
        period=22*math.sqrt(2) if dx and dy else 22.
        offset=(22.,0.) if dy else (0.,22.)
        length=math.hypot(dx,dy)
        lines.append([angle,a,offset,[length,length-period]])
    return lines


@lru_cache(maxsize=1)
def _patterns():
    from ezdxf.tools import pattern
    return {**pattern.load(measurement=1), 'ARQ-GRAVA': _gravel_definition()}


def _budget(poly,pattern,remaining):
    """Bound the number of clipped lines/dashes before creating a hatch.

    Use local projections rather than a full drawing diagonal: long narrow
    details remain usable without allowing overly dense hatches.
    """
    origin=poly[0];points=[(p[0]-origin[0],p[1]-origin[1]) for p in poly]
    total=0
    for ln in pattern.lines:
        r=math.radians(ln.angle);ux,uy=math.cos(r),math.sin(r);nx,ny=-uy,ux
        delta=abs(ln.offset.x*nx+ln.offset.y*ny)
        along=[x*ux+y*uy for x,y in points];across=[x*nx+y*ny for x,y in points]
        if not math.isfinite(delta) or delta<=0:
            raise ValueError('Separacion de trama no valida.')
        lines=(max(across)-min(across))/delta+2
        period=sum(abs(v) for v in ln.dash_length_items)
        drawn=sum(v>=0 for v in ln.dash_length_items)
        # A concave polygon can clip a single pattern line into several
        # disjoint intervals. Count potential boundary splits as well.
        intervals=max(1,len(poly)//2)
        per_line=((max(along)-min(along))/period*drawn+2*drawn+intervals-1) if period>0 and drawn else intervals
        total+=lines*per_line
        if not math.isfinite(total) or lines>MAX_PATTERN_LINES or total>remaining:
            raise ValueError('Trama demasiado densa. Reduce el contorno, aumenta escala de trama (area/franja) o desactiva el rayado (R).')
    return total


def material_hatch(poly,mat,factor,layer,scale=1.,angle=0.,remaining=MAX_PATTERN_SEGMENTS):
    """Return (detached HATCH or None, conservative segment estimate)."""
    factor=float(factor);scale=float(scale);angle=float(angle)
    if not all(math.isfinite(v) for v in (factor,scale,angle)) or factor<=0 or not .1<=scale<=100:
        raise ValueError('Escala de trama de 0,1 a 100 y unidades validas.')
    if not mat.pattern:return None,0
    hatch=Hatch.new(dxfattribs={'layer':layer,'color':256,'lineweight':-1})
    if mat.pattern=='SOLID':
        hatch.set_solid_fill(color=256);cost=0
    else:
        definition=_patterns().get(mat.pattern)
        if definition is None:raise ValueError(_t('Trama no disponible: {a0}.', a0=mat.pattern))
        size=.001/factor*mat.multiplier*scale
        if not math.isfinite(size) or size<=0:raise ValueError('Escala de trama fuera de rango.')
        hatch.set_pattern_fill(mat.pattern,color=256,scale=size,angle=angle%360,pattern_type=2 if mat.pattern.startswith('ARQ-') else 1,definition=definition)
        cost=_budget(poly,hatch.pattern,remaining)
        # Store a local phase origin, also in georeferenced drawings.
        from ezdxf.math import Vec2
        for ln in hatch.pattern.lines:ln.base_point=ln.base_point+Vec2(poly[0])
    hatch.dxf.associative=0
    hatch.paths.add_polyline_path(poly,is_closed=True,flags=1)
    return hatch,cost
