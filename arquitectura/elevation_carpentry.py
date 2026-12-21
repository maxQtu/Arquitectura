# SPDX-License-Identifier: GPL-3.0-or-later
"""DXF elevation symbols: fixed window profiles and resizable clear glazing.

Read-only source library, bundled fallbacks and user overrides by catalogue
model and type name.
"""
from .textos import _t
from dataclasses import dataclass, replace
from pathlib import Path
import hashlib
import json
import math
import re
import ezdxf
from ezdxf.units import conversion_factor
from .carpentry_models import DOORS as EXTERIOR_DOORS, SIDE_WINDOWS, WINDOW
from .carpentry_type import type_name as normalized_type_name
from .doorstyles import WICKET_COMMAND

DEFAULTS = {
    'ARCHDOORENTRANCE': 'CARP_PE-1',
    'ARCHDOORENTRANCEFIXED': 'CARP_PE-2',
    'ARCHDOOREXTERIORLAV': 'CARP_PELC-1',
    'ARCHDOOREXTERIORCOM': 'CARP_PEC-1',
    'ARCHDOOREXTERIORLAVB1': 'CARP_PEB-1A',
    'ARCHDOOREXTERIORLAVB2': 'CARP_PEB-1C',
    'ARCHDOORGARAGE': 'CARP_PE-COCHERA',
    WICKET_COMMAND: 'CARP_PE-COCHERA-PEATONAL',
    'ARCHDOORELEVATOR': 'CARP_P-ASC',
    'ARCHWINDOW': 'CARP_VA-1',
    'ARCHWINDOWDOUBLE': 'CARP_VA-2A',
    'ARCHWINDOWSLIDING': 'CARP_VA-2C',
    WINDOW: 'CARP_VAM-2C',
    'ARCHWINDOWFLOORSINGLE': 'CARP_VLA-1',
    'ARCHWINDOWFLOORCASEMENT': 'CARP_VLA-2A',
    'ARCHWINDOWFLOOR': 'CARP_VLA-2C',
    'ARCHWINDOWFLOORTRIPLE': 'CARP_VLA-3C',
}
BUNDLED = Path(__file__).parent / 'elevation_blocks' / 'CARPINTERIAS'
HINGED_SINGLE = ('interior', 'interior_glazed', 'entrance', 'entrance_fixed', *EXTERIOR_DOORS.values())
HINGED_DOUBLE = ('interior_double', 'interior_double_glazed')
RESIZABLE_DOORS=tuple(command for command,style in EXTERIOR_DOORS.items() if style in SIDE_WINDOWS)
PROFILE_PANES={
    'CARP_PEB-1A':((1.05,1.65,1.20,2.10),),
    'CARP_PEB-1C':((1.05,1.42,1.20,2.10),(1.48,1.85,1.20,2.10)),
    'CARP_VAM-2C':((.10,.57,.40,1.30),(.63,1.10,.40,1.30)),
}


def door_mirrored(info, reversed_axis):
    """Bundled single-leaf door symbols have the hinges at the left jamb."""
    return (info.get('handing') == 'right') != reversed_axis


def door_face_details(info, left, right, bottom, head, reversed_axis=False):
    """Show a pull on schematic single-leaf doors and the meeting stile at a fixed panel."""
    style = info.get('door_style')
    if style == 'swing_glass':
        mirror = door_mirrored(info, reversed_axis)
        width = right-left
        x = left+width*.10 if mirror else right-width*.10
        strokes=[];y=bottom;dash=(head-bottom)/28
        while y < head-1e-9:
            strokes.append(((x,y),(x,min(head,y+dash))));y+=2*dash
        # Pull handle near the free edge, opposite the pivot.
        hx=right-width*.08 if mirror else left+width*.08
        hw=width*.015;hz0=bottom+(head-bottom)*.42;hz1=bottom+(head-bottom)*.54
        strokes.extend((((hx-hw,hz0),(hx+hw,hz0)),((hx+hw,hz0),(hx+hw,hz1)),
                        ((hx+hw,hz1),(hx-hw,hz1)),((hx-hw,hz1),(hx-hw,hz0))))
        return tuple(strokes)
    if style not in HINGED_SINGLE:
        return ()
    mirror = door_mirrored(info, reversed_axis)
    width = right-left
    moving = .65 if style == 'entrance_fixed' else 1.
    pull_z = bottom+(head-bottom)*.45

    def along(fraction):
        return right-width*fraction if mirror else left+width*fraction

    strokes = [((along(moving*.82),pull_z),(along(moving*.91),pull_z))]
    if style == 'entrance_fixed':
        x = along(moving+.06/.95)
        strokes.append(((x,bottom),(x,head)))
    return tuple(strokes)


def config_path():
    from .lugares import config_file
    return config_file('arquitectura_bloques_alzado.json')


def load_overrides(path=None):
    path = Path(path) if path is not None else config_path()
    if not path.exists(): return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or any(v is not None and not isinstance(v,str) for v in data.values()):
        raise ValueError('Configuracion de bloques de alzado no valida.')
    return data


def override_key(command, type_name=''):
    name = normalized_type_name(type_name)
    return f'{command}:{name.casefold()}' if name else command


def override_signature():
    """Track associations and file changes without reading the full blocks."""
    try:
        overrides = load_overrides()
    except (OSError, ValueError, TypeError):
        return []
    stamps = []
    for key, value in sorted(overrides.items()):
        stamp = None
        if value:
            try:
                info = Path(value).stat()
                stamp = [info.st_size, info.st_mtime_ns, info.st_ctime_ns]
            except OSError:
                pass
        stamps.append([key, value, stamp])
    return stamps


def save_override(command, value, *, reset=False, path=None, type_name=''):
    from .carpentry_catalog import INFO
    if command not in INFO: raise ValueError('Tipo de carpinteria no valido.')
    path = Path(path) if path is not None else config_path()
    data = load_overrides(path)
    key = override_key(command, type_name)
    if reset: data.pop(key,None)
    else:
        if value is not None: read_symbol(Path(value))
        data[key] = None if value is None else str(Path(value).resolve())
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(path)


def library_root():
    try:
        from PySide6.QtCore import QSettings
        root=QSettings('IngeCAD','biblioteca_bloques').value('folder','',type=str)
        return Path(root).expanduser() if root else None
    except (ImportError, RuntimeError):
        return None


@dataclass(frozen=True)
class Symbol:
    name: str
    # Each shape is (points, closed); two open points represent a LINE.
    shapes: tuple
    # Source bounds in metres and the glass rectangles in shape coordinates.
    # Library symbols are normalized, fitted symbols use metres.
    size_m: tuple = ()
    panes: tuple = ()

    def fit_glass(self, width_m, height_m):
        """Resize ONLY the clear glass spans; translate all other coordinates.

        Return a metric block with fixed profile widths. No anisotropic INSERT
        is needed. Reject unknown layouts and sizes that collapse any glass.
        """
        if not self.size_m or not self.panes:
            raise ValueError('No se identifican los paños de vidrio y perfiles fijos del DXF.')
        sw,sh=self.size_m
        # In each axis, the complement of the glass intervals is rigid.
        x_spans=tuple((a,b) for a,b,_,_ in self.panes)
        y_spans=((self.panes[0][2],self.panes[0][3]),)
        def axis_mapper(source, target, spans):
            if not math.isfinite(target) or target<=0:
                raise ValueError('Dimensiones de hueco no validas.')
            clear=sum((b-a)*source for a,b in spans)
            fixed=source-clear
            if clear<=1e-9 or target-fixed<=1e-6:
                raise ValueError('Hueco demasiado pequeño para conservar los perfiles.')
            ratio=(target-fixed)/clear
            def map_value(v):
                # Only the length inside a glass interval contributes to stretch.
                stretched=sum(max(0.,min(v,b)-a)*source for a,b in spans)
                return v*source+(ratio-1.)*stretched
            return map_value
        fx=axis_mapper(sw,width_m,x_spans); fy=axis_mapper(sh,height_m,y_spans)
        shapes=tuple((tuple((fx(x),fy(y)) for x,y in pts),closed) for pts,closed in self.shapes)
        digest=hashlib.sha256(repr(shapes).encode('ascii')).hexdigest()[:16]
        panes=tuple((fx(a),fx(b),fy(c),fy(d)) for a,b,c,d in self.panes)
        return Symbol(self.name.rsplit('_',1)[0]+'_F_'+digest,shapes,panes=panes)

    def segments(self):
        for pts,closed in self.shapes:
            yield from zip(pts,pts[1:])
            if closed: yield pts[-1],pts[0]

    def define(self, doc, name):
        block=doc.blocks.new(name,base_point=(0,0,0))
        try:
            for pts,closed in self.shapes:
                # Layer 0/BYBLOCK makes the symbol use the alzado layer's style.
                attrs={'layer':'0','color':0,'linetype':'BYBLOCK'}
                if len(pts)==2 and not closed:
                    block.add_line(pts[0],pts[1],dxfattribs=attrs)
                else:
                    block.add_lwpolyline(pts,close=closed,dxfattribs=attrs)
        except Exception:
            doc.blocks.delete_block(name,safe=False)
            raise
        return block


def _glass_rectangles(shapes):
    """Conservative recognition: nested rectangular frame, one row of panes.

    The supplied eleven DXF files contain seven window/door-height window
    symbols. All seven use an outer rectangle, inner frame rectangle and one
    or more closed clear-glass rectangles. Unknown arrangements must not be
    guessed: fall back to the simple opening instead of deforming profiles.
    """
    tol=1e-7
    rects=[]
    for pts,closed in shapes:
        if not closed or len(pts)!=4: continue
        a,b=min(x for x,y in pts),max(x for x,y in pts)
        c,d=min(y for x,y in pts),max(y for x,y in pts)
        if min(b-a,d-c)<=tol: continue
        corners=((a,c),(a,d),(b,c),(b,d))
        if (all(any(abs(x-u)<=tol and abs(y-v)<=tol for x,y in pts) for u,v in corners)
                and all(abs(x-u)<=tol or abs(y-v)<=tol for (x,y),(u,v) in zip(pts,pts[1:]+pts[:1]))):
            rect=(a,b,c,d)
            if rect not in rects: rects.append(rect)
    def contains(outer,inner):
        a,b,c,d=outer; e,f,g,h=inner
        return a+tol<e and f<b-tol and c+tol<g and h<d-tol
    leaves=[r for r in rects if not any(contains(r,q) for q in rects)]
    if not leaves: return ()
    # Two nested enclosing rectangles (outer frame and inner sash boundary).
    enclosing=[r for r in rects if all(contains(r,q) for q in leaves)]
    if not any(contains(a,b) for a in enclosing for b in enclosing): return ()
    if any(r not in enclosing and r not in leaves for r in rects): return ()
    leaves.sort()
    c,d=leaves[0][2:]
    if any(abs(r[2]-c)>tol or abs(r[3]-d)>tol for r in leaves): return ()
    if any(a[1]+tol>=b[0] for a,b in zip(leaves,leaves[1:])): return ()
    return tuple(leaves)


def _drawing_geometry(entities, visited=()):
    for entity in entities:
        if entity.dxftype()!='INSERT':
            yield entity
            continue
        name = entity.dxf.name.casefold()
        block = entity.block()
        if block is None or block.block.is_xref or block.block.is_xref_overlay:
            raise ValueError('El alzado debe contener el bloque en el propio DXF.')
        if name in visited or len(visited)>=32:
            raise ValueError('El DXF contiene bloques circulares o demasiados niveles de anidación.')
        def skipped(part, reason):
            raise ValueError(_t('No se puede leer {a0} del bloque de alzado: {a1}', a0=part.dxftype(), a1=reason))
        inserts = entity.multi_insert() if entity.mcount>1 else (entity,)
        for insert in inserts:
            if insert.attribs or any(block.attdefs()):
                raise ValueError('El bloque de alzado debe contener geometría sin atributos.')
            yield from _drawing_geometry(insert.virtual_entities(skipped_entity_callback=skipped), (*visited,name))


def read_symbol(path):
    path=Path(path)
    if path.suffix.lower()!='.dxf': raise ValueError('Selecciona un archivo DXF.')
    doc=ezdxf.readfile(path)
    shapes=[]
    def xy(p):
        x,y,z=float(p[0]),float(p[1]),float(p[2])
        if not all(math.isfinite(v) for v in (x,y,z)) or abs(z)>1e-7:
            raise ValueError('El bloque debe ser geometria plana XY.')
        return (x,y)
    for e in _drawing_geometry(doc.modelspace()):
        kind=e.dxftype()
        if kind=='LINE':
            pts=(xy(e.dxf.start),xy(e.dxf.end)); closed=False
        elif kind=='LWPOLYLINE':
            if abs(e.dxf.elevation)>1e-7 or abs(e.dxf.get('const_width',0))>1e-9 or any(abs(v)>1e-9 for p in e.get_points('xyseb') for v in p[2:]):
                raise ValueError('Solo se admiten polilineas rectas sin anchura.')
            pts=tuple(xy(p) for p in e.vertices_in_wcs()); closed=e.closed
        else:
            raise ValueError(_t('Bloque de alzado no compatible: ')+kind)
        if len(pts)<2: raise ValueError('Geometria de bloque incompleta.')
        shapes.append((pts,bool(closed)))
    if not shapes: raise ValueError('El DXF no contiene geometria de alzado.')
    xs=[p[0] for pts,_ in shapes for p in pts]; ys=[p[1] for pts,_ in shapes for p in pts]
    lo,hi,bot,top=min(xs),max(xs),min(ys),max(ys)
    if hi-lo<1e-9 or top-bot<1e-9: raise ValueError('El bloque no tiene ancho y alto positivos.')
    shapes=tuple((tuple(((x-lo)/(hi-lo),(y-bot)/(top-bot)) for x,y in pts),closed) for pts,closed in shapes)
    digest=hashlib.sha256(repr(shapes).encode('ascii')).hexdigest()[:16]
    stem=re.sub(r'[^a-zA-Z0-9_-]','_',path.stem)[:48]
    try:
        factor=conversion_factor(doc.units,6)
        size_m=((hi-lo)*factor,(top-bot)*factor)
    except (ValueError,TypeError,IndexError,ZeroDivisionError):
        size_m=()
    panes=_glass_rectangles(shapes)
    profiles=PROFILE_PANES.get(path.stem.upper())
    if profiles and size_m and all(0.<a<b<size_m[0] and 0.<c<d<size_m[1] for a,b,c,d in profiles):
        w,h=size_m
        panes=tuple((a/w,b/w,c/h,d/h) for a,b,c,d in profiles)
    return Symbol('ARQ_ALZ_'+stem+'_'+digest,shapes,size_m,panes)


class Library:
    """One per command preview; cache source files for deterministic redo."""
    def __init__(self, root=None, overrides=None, bundled=BUNDLED):
        self.root=library_root() if root is None else Path(root)
        try: self.overrides=load_overrides() if overrides is None else dict(overrides)
        except (OSError,ValueError,TypeError): self.overrides={}
        self.bundled=Path(bundled)
        self.cache={}
        self.fitted={}
        self.files=None
        self.warnings={}

    def paths(self):
        if self.files is None:
            self.files={}
            if self.root and self.root.is_dir():
                from .block_library.model import discover
                try:
                    for path in discover(self.root):
                        if path.parent.name.casefold()=='carpinterias' or self.root.name.casefold()=='carpinterias':
                            self.files.setdefault(path.stem.casefold(),[]).append(path)
                except OSError: pass
        return self.files

    def association_key(self, command, type_name=''):
        key = override_key(command, type_name)
        return key if key in self.overrides else command

    def candidates(self,command,*,type_name=''):
        key = self.association_key(command, type_name)
        if key in self.overrides:
            value=self.overrides[key]
            return [Path(value)] if value else []
        stem=DEFAULTS.get(command)
        if not stem: return []
        paths=self.paths().get(stem.casefold(),[])
        # Avoid ambiguous external names; default to the verified supplied file.
        return ([paths[0]] if len(paths)==1 else [])+[self.bundled/(stem+'.dxf')]

    def get(self,command,*,type_name=''):
        key = self.association_key(command, type_name)
        if key not in self.cache:
            self.cache[key]=None
            candidates=self.candidates(command,type_name=type_name)
            for path in candidates:
                try:
                    self.cache[key]=read_symbol(path)
                    break
                except (OSError,ValueError,ezdxf.DXFError,TypeError,IndexError) as exc:
                    self.warnings[key]=str(exc)
        return self.cache[key]

    def place(self, command, x, y, width, height, units_per_metre, *, mirror=False, width_factor=1., type_name=''):
        symbol=self.get(command,type_name=type_name)
        if symbol is None: return None
        if not command.startswith('ARCHWINDOW') and command not in RESIZABLE_DOORS:
            return Placement(symbol,x+width,y,-width,height) if mirror else Placement(symbol,x,y,width,height)
        # Use metric dimensions (quantized at one nanometre) so identical
        # openings share a definition, even after float projection noise.
        wm=round(width/(units_per_metre*width_factor),9)
        hm=round(height/units_per_metre,9)
        key=(symbol.name,symbol.size_m,wm,hm)
        try:
            if key not in self.fitted:
                self.fitted[key]=symbol.fit_glass(wm,hm)
            return Placement(self.fitted[key],x+width if mirror else x,y,width,height,units_per_metre,
                             mirrored=mirror,width_factor=width_factor)
        except ValueError as exc:
            self.warnings[self.association_key(command,type_name)]=str(exc)
            return None


@dataclass(frozen=True)
class Placement:
    symbol: Symbol
    x: float
    y: float
    width: float
    height: float
    uniform_scale: float = 0.
    layer: str = ""
    mirrored: bool = False
    width_factor: float = 1.

    @property
    def scales(self):
        if self.uniform_scale:
            sx=self.uniform_scale*self.width_factor
            return (-sx if self.mirrored else sx,self.uniform_scale,self.uniform_scale)
        return self.width,self.height,1.

    def shifted(self,x,y):
        return replace(self,x=self.x+x,y=self.y+y)

    def segments(self):
        sx,sy,_=self.scales
        def transform(p): return (self.x+p[0]*sx,self.y+p[1]*sy)
        return tuple((transform(a),transform(b)) for a,b in self.symbol.segments())

    def glass_rectangles(self):
        sx,sy,_=self.scales
        for a,b,c,d in self.symbol.panes:
            x,X=sorted((self.x+a*sx,self.x+b*sx))
            y,Y=sorted((self.y+c*sy,self.y+d*sy))
            yield x,X,y,Y


class Views(tuple):
    """Backward-compatible view triples, plus embedded carpentry placements."""
    def __new__(cls, views, blocks=(), warnings=(), *, roof_details=(), roof_hatches=()):
        obj=super().__new__(cls,views)
        obj.blocks=tuple(blocks)
        obj.warnings=tuple(warnings)
        obj.roof_details=tuple(roof_details)
        obj.roof_hatches=tuple(roof_hatches)
        return obj
