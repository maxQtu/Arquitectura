# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only, on-demand physical quantities; no model observers."""
from dataclasses import dataclass, replace
from collections import defaultdict
import csv
import hashlib
import math
from . import actions, quantities, roomassoc
from .axis_scene_dxf import read_scene, is_axis_projection
from .axis_walls import CurvedAxisWall
from .dimension_xrefs import visible, layer_visible, placed_drawings
from .tools import _scale_from_header
from .pillars import pillar_data
from .pillarassoc import detail_data as pillar_detail
from .helplines import is_help_entity
from .slabs import APPID as SLAB_APPID
from .foundations import APPID as FOUNDATION_APPID
from core.modify import object_length
from .linework import is_line_opening, line_opening_info
from core import xrefs

@dataclass(frozen=True)
class Row:
    source: str
    group: str
    kind: str
    label: str
    unit: str
    amount: float
    coefficient: float = 1.
    identity: str = ""
    @property
    def computed(self):
        return self.amount * self.coefficient


def coefficient(row, value):
    n=float(str(value).replace(',', '.'))
    if not math.isfinite(n) or not 0 <= n <= 1:
        raise ValueError('Coeficiente entre 0 y 1.')
    return replace(row, coefficient=n)


def collect(document, include_model=True, handles=(), fallback=None, count_placements=False):
    rows=[]; warnings=[]; seen=set()
    def source(doc, name, rules=(), placement=False):
        # A physical source file is counted once, even if placed several times.
        from pathlib import Path
        path=getattr(doc,'path',None)
        key=str(Path(path).resolve()) if path else id(doc.doc)
        if key in seen and not (count_placements and placement):
            warnings.append(f'{name}: origen repetido, no contabilizado otra vez.')
            return
        seen.add(key)
        factor=_scale_from_header(doc) or (fallback if doc is document else None)
        if factor is None or not math.isfinite(factor) or factor<=0:
            warnings.append(f'{name}: unidades sin definir; origen omitido.')
            return
        def add(kind,label,unit,amount,group='',coef=1.,identity=''):
            if math.isfinite(amount) and amount>=0:
                rows.append(Row(name,group,kind,label,unit,amount,coef,identity))
        def shown(layer):
            return layer_visible(doc.doc,layer) and all(layer_visible(d,p+layer) for d,p in rules)
        model=doc.doc.modelspace()
        classification={}
        for e in model.query('MTEXT'):
            data=quantities.quantity_data(e) or {}
            if data.get('type')!='room-table': continue
            try:
                from .room_summary import _table
                data,refs,count=_table(doc,e)
                groups=quantities.room_table_groups(data,len(refs))
                for i,h in enumerate(refs):
                    value=('Útil' if i<count else 'Construida',groups[i] or '')
                    if h in classification and classification[h]!=value:
                        warnings.append(f'{name}: clasificación contradictoria del recinto {h}.')
                        classification[h]=('Sin clasificar','')
                    else: classification[h]=value
            except (ValueError,TypeError,KeyError,AttributeError,IndexError):
                warnings.append(f'{name}: cuadro de superficies no válido.')
        try:
            scene=read_scene(doc.doc)
            walls={w.wall_id:w for w in scene.walls if shown(w.layer)}
            for w in walls.values():
                length=w.radius*math.radians(w.sweep) if isinstance(w,CurvedAxisWall) else math.dist(w.start,w.end)
                add('Muros (eje bruto)',f'{w.thickness*factor:.6g} m de espesor','m',length*factor,w.layer)
            if shown('ARQ-CARPINTERIAS'):
                for o in scene.openings.values():
                    if o.wall_id not in walls:continue
                    height='sin altura' if o.height_m is None else f'{o.height_m:.6g} m'
                    label=f'{o.catalog_command or o.kind} | {o.width*factor:.6g} m × {height}'
                    if o.custom_model:label+=' | personalizado '+hashlib.sha256(o.custom_model.encode()).hexdigest()[:12]
                    add('Carpintería',label,'ud',1)
                if scene.corner_openings:warnings.append(f'{name}: carpinterías de esquina excluidas.')
        except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
            warnings.append(f'{name}: metadatos de muros no válidos: {exc}')
        for e in model:
            if not visible(doc.doc,e,rules):continue
            if is_help_entity(e) or is_axis_projection(e):continue
            if e.dxf.handle in (getattr(doc,'_isolated_hidden',()) or ()):continue
            typ=e.dxftype(); layer=e.dxf.get('layer','0')
            data=actions._data(e) if e.has_xdata(actions.APPID) else None
            try:
                if data and data.get('type')=='room':
                    kind,group=classification.get(e.dxf.handle,('Sin clasificar',''))
                    identity=hashlib.sha256(repr((name,data.get('room_id') or e.dxf.handle,e.dxf.handle)).encode()).hexdigest()[:32]
                    add(kind,quantities.room_table_name(doc,e),'m²',roomassoc._measure(e,data,gross=kind=='Construida'),group,identity=identity)
                    continue
                if e.has_xdata(actions.APPID) and typ in ('LWPOLYLINE','CIRCLE'):
                    pillar=pillar_data(e)
                    if pillar:
                        add('Pilares',pillar['shape'],'ud',1,layer);continue
                if (e.has_xdata(actions.APPID) and pillar_detail(e)) or e.has_xdata(quantities.APPID):continue
                if e.has_xdata(FOUNDATION_APPID):
                    from .foundations import from_entity
                    foundation=from_entity(doc,e)
                    add('Cimentación',foundation.kind,'ud',1,layer)
                    add('Cimentación (área bruta)',foundation.kind,'m²',roomassoc.boundary_geometry(e).area*factor**2,layer)
                    continue
                if e.has_xdata(SLAB_APPID):
                    from .slabs import MARK
                    tags=e.get_xdata(SLAB_APPID)
                    if len(tags)<2 or tags[0].value!=MARK or tags[1].code!=1000:raise ValueError('Metadatos de forjado no válidos.')
                    add('Forjados (área bruta)',str(tags[1].value),'m²',roomassoc.boundary_geometry(e).area*factor**2,layer)
                    continue
                if is_line_opening(e):
                    info=line_opening_info(doc,e)
                    height=info.get('height_m')
                    label=f"{info.get('catalog_command') or info['kind']} | {info['width']*factor:.6g} m × "+('sin altura' if height is None else f'{height:.6g} m')
                    add('Carpintería',label,'ud',1);continue
                if actions.is_wall(e):
                    info=actions.wall_info(e)
                    add('Muros (eje bruto)',f"{info['thickness']*factor:.6g} m de espesor",'m',info['length']*factor,layer)
                    for opening in info['openings']:
                        add('Carpintería',f"{opening['kind']} | {opening['width']*info['scale']*factor:.6g} m × sin altura",'ud',1)
                    continue
                if typ=='INSERT':
                    if not xrefs.is_xref_insert(e):add('Bloques',e.dxf.name,'ud',e.mcount,layer)
                    continue
                if typ=='LINE':
                    add('Longitudes de líneas',layer,'m',object_length(e)*factor,layer)
                elif typ=='ARC':
                    add('Longitudes de líneas',layer,'m',object_length(e)*factor,layer)
                elif typ=='LWPOLYLINE' and not e.closed:
                    add('Longitudes de líneas',layer,'m',object_length(e)*factor,layer)
                elif typ=='CIRCLE':
                    add('Longitudes de líneas',layer,'m',2*math.pi*e.dxf.radius*factor,layer)
                    add('Áreas de contornos',layer,'m²',math.pi*(e.dxf.radius*factor)**2,layer)
                elif (typ=='LWPOLYLINE' and e.closed) or (typ=='POLYLINE' and e.is_2d_polyline and e.is_closed):
                    geom=roomassoc.boundary_geometry(e)
                    add('Áreas de contornos',layer,'m²',geom.area*factor**2,layer)
                    add('Longitudes de líneas',layer,'m',geom.perimeter*factor,layer)
            except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError) as exc:
                warnings.append(f'{name}: entidad {e.dxf.handle} omitida: {exc}')
    if include_model:source(document,'Dibujo activo')
    for handle in dict.fromkeys(handles):
        e=document.doc.entitydb.get(handle)
        if e is None or not e.is_alive or not xrefs.is_xref_insert(e):
            warnings.append(f'{handle}: referencia no disponible.');continue
        found=False
        for i,(doc,_,rules) in enumerate(placed_drawings(document,e)):
            found=True
            name=str(getattr(doc,'path',None) or e.dxf.name)
            if count_placements:name+=f' [{handle}:{i+1}]'
            source(doc,name,rules,placement=True)
        if not found:warnings.append(f'{e.dxf.name}: referencia no disponible o invisible.')
    # Keep room details separate; aggregate repetitive objects by type.
    totals=defaultdict(list); details=[]
    for r in rows:
        if r.kind in ('Útil','Construida','Sin clasificar'):details.append(r)
        else:totals[(r.source,r.group,r.kind,r.label,r.unit)].append(r.amount)
    details.extend(Row(*key,math.fsum(values),identity=hashlib.sha256(repr(key).encode()).hexdigest()[:32]) for key,values in sorted(totals.items()))
    return tuple(details),tuple(dict.fromkeys(warnings))


def totals(rows):
    groups=defaultdict(list)
    for r in rows:groups[(r.source,r.group,r.kind,r.unit)].append(r.computed)
    return tuple((*key,math.fsum(v)) for key,v in sorted(groups.items()))


def _safe(value):
    s=str(value)
    return "'"+s if s.lstrip().startswith(('=','+','-','@')) or s.startswith(('\t','\r','\n')) else s


def export_csv(path, rows, warnings=()):
    with open(path,'w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f,delimiter=';')
        writer.writerow(('Origen','Grupo','Tipo','Concepto','Unidad','Cantidad','Coeficiente','Computable'))
        for r in rows:
            writer.writerow([*map(_safe,(r.source,r.group,r.kind,r.label,r.unit)),
                             *[format(n,'.12g').replace('.',',') for n in (r.amount,r.coefficient,r.computed)]])
        for warning in warnings:
            writer.writerow(['','','AVISO',_safe(warning),'','','',''])


def report_text(rows,warnings=()):
    from pathlib import Path
    from collections import Counter
    sources={r.source for r in rows}
    names={x:Path(x).name for x in sources}
    counts=Counter(names.values())
    def display(source):
        return names[source] if counts[names[source]]==1 else source
    by_group=defaultdict(list)
    for r in rows:by_group[(r.source,r.group,r.kind,r.unit)].append(r)
    def render(details):
        out=['MEDICIONES 2D (instantánea)']
        for (source,group,kind,unit),members in sorted(by_group.items()):
            raw=math.fsum(r.amount for r in members);total=math.fsum(r.computed for r in members)
            out.append('')
            out.append(f'{display(source)} | {group or "—"} | {kind}')
            if details:
                for r in members:
                    extra=f' × {r.coefficient:g} = {r.computed:.3f}' if r.coefficient!=1 else ''
                    out.append(f'  {r.label}: {r.amount:.3f}{extra} {r.unit}')
            out.append(f'  TOTAL: {total:.3f} {unit}'+(f' (bruto {raw:.3f})' if raw!=total else ''))
        out.append('')
        if not details:out.append('Resumen sin desglose por límite de longitud. Exporta el CSV para ver todas las filas.')
        out.append('Cantidades por categorías independientes; no sumar entre tipos. Forjados/cimentación: áreas brutas, sin deducir huecos.')
        if warnings:out.append(f'AVISOS DE MEDICIÓN: {len(warnings)}. Revisa los orígenes antes de usar las cantidades.')
        return '\n'.join(out)
    text=render(True)
    if len(text)>10000:text=render(False)
    if len(text)>10000:raise ValueError('El cuadro supera el tamaño de un MTEXT. Exporta a CSV o selecciona menos plantas.')
    return text


def apply_preferences(rows, preferences):
    result=[]
    for row in rows:
        data=preferences.get(row.identity,{}) if row.identity else {}
        if not isinstance(data,dict):data={}
        group=data.get('group',row.group)
        if not isinstance(group,str) or len(group)>160 or any(ord(c)<32 for c in group):group=row.group
        kind=data.get('kind',row.kind)
        if row.kind not in ('Útil','Construida','Sin clasificar') or kind not in ('Útil','Construida','Sin clasificar'):
            kind=row.kind
        value=data.get('coefficient',row.coefficient) if row.kind in ('Útil','Construida','Sin clasificar') else 1
        try:result.append(coefficient(replace(row,group=str(group)[:160],kind=kind),value))
        except (ValueError,TypeError):result.append(row)
    return tuple(result)


def preferences(original,edited):
    changes={}
    for a,b in zip(original,edited):
        if a.identity and (a.group,a.kind,a.coefficient)!=(b.group,b.kind,b.coefficient):
            changes[a.identity]={'group':b.group,'kind':b.kind,'coefficient':b.coefficient}
    return changes
