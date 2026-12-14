# SPDX-License-Identifier: GPL-3.0-or-later
"""Read and preserve legacy linked views as static 2D geometry.
No automatic or manual reconstruction of spatial views remains here.
"""
from copy import deepcopy
import json
import math
from .facade_setup import FloorSetup, MAX_BASEMENTS, MAX_FLOORS, ORIENTATIONS
from .planar_geometry import Cut
from .section_legacy import TRACE

RECORD='INGECAD_ARCH_AUTO_ELEVATIONS_V1'
APPID='INGECAD_ARCH_AUTO_ELEVATION'
MODES=('auto','manual')
def _validate(rec):
    if not isinstance(rec,dict) or not isinstance(rec.get('id'),str) or rec.get('mode') not in (*MODES,'off'):
        raise ValueError('Registro de alzados vinculados no válido.')
    if not isinstance(rec.get('members'),list) or any(not isinstance(h,str) for h in rec['members']):
        raise ValueError('Identificadores de alzado no válidos.')
    if len(set(rec['members']))!=len(rec['members']):
        raise ValueError('Identificadores de alzado duplicados.')
    project=rec.get('project',False)
    if type(project) is not bool:raise ValueError('Modo de niveles no válido.')
    if project:
        if rec.get('sources')!=[]:raise ValueError('Las vistas de proyecto consultan los niveles vigentes.')
    else:
        if not isinstance(rec.get('sources'),list) or not 1<=len(rec['sources'])<=MAX_FLOORS+MAX_BASEMENTS+1:
            raise ValueError('Referencias de alzado no válidas.')
        for i,s in enumerate(rec['sources']):
            if not all(isinstance(s.get(k),str) for k in ('handle','name','block')) or not isinstance(s.get('roof'),bool):
                raise ValueError('Referencia de alzado no válida.')
            if s['roof'] and (not i or i!=len(rec['sources'])-1):
                raise ValueError('Cubierta fuera de orden.')
            FloorSetup(s['height'],s['slab'])
        if len({s['handle'] for s in rec['sources']})!=len(rec['sources']):
            raise ValueError('Referencias duplicadas.')
    if not isinstance(rec.get('views'),list) or not 1<=len(rec['views'])<=4:
        raise ValueError('Orientaciones no válidas.')
    section=rec.get('section')
    patio=rec.get('patio')
    if 'terrain_m' in rec:
        terrain_m=rec['terrain_m']
        if (type(terrain_m) not in (int,float)
                or not math.isfinite(terrain_m)):
            raise ValueError('Cota de terreno no válida.')
    basements=rec.get('ground_index',0)
    if not project and (type(basements) is not int or not 0<=basements<=MAX_BASEMENTS
                        or basements>=len(rec['sources']) or rec['sources'][basements]['roof']):
        raise ValueError('Nivel de rasante no válido.')
    if patio is not None:
        KIND='Alzado de patio'
        if (project or section is not None or rec.get('isometric') or len(rec['views'])!=1
                or not isinstance(patio,dict) or type(patio.get('level')) is not int
                or not isinstance(patio.get('point'),list) or len(patio['point'])!=2
                or not all(type(p) in (float,int) and math.isfinite(p) for p in patio['point'])):
            raise ValueError('Configuración de alzado de patio no válida.')
        orientations=(KIND,)
    elif rec.get('isometric',False):
        ISO_ORIENTATIONS=('NE', 'NO', 'SO', 'SE')
        if section is not None or len(rec['views'])!=1:
            raise ValueError('Configuración isométrica no válida.')
        orientations=tuple('Isométrica '+name for name in ISO_ORIENTATIONS)
    else:
        orientations=ORIENTATIONS
    if section is None and rec['mode']=='off':
        raise ValueError('Registro de alzados vinculados no válido.')
    if section is not None:
        if not isinstance(section,dict) or len(rec['views'])!=1 or not isinstance(section.get('background'),bool) or not isinstance(section.get('label'),str) or not 1<=len(section['label'])<=80:
            raise ValueError('Configuración de sección no válida.')
        if 'mass_color' in section and type(section['mass_color']) is not bool:
            raise ValueError('Configuración de masa de color no válida.')
        Cut(tuple(section['a']),tuple(section['b']),section['side'])
        basements=section.get('basements',0)
        if project:
            if basements or 'trace_handle' in section or not isinstance(section.get('trace_scope'),str) or not section['trace_scope']:
                raise ValueError('Origen de traza de proyecto no válido.')
        elif (type(basements) is not int or not 0<=basements<=MAX_BASEMENTS
                or basements>=len(rec['sources']) or rec['sources'][basements]['roof']):
            raise ValueError('Configuración de niveles bajo rasante no válida.')
        if not project and 'trace_handle' in section:
            _trace_index(rec['sources'],basements,section['trace_handle'],explicit=True)
    if not project and len(rec['sources'])>MAX_FLOORS+basements+1:
        raise ValueError('Demasiadas referencias de niveles.')
    for v in rec['views']:
        if (v['orientation'] not in orientations if section is None else v['orientation']!='Sección '+section['label']) or len(v['anchor'])!=2 or not all(math.isfinite(x) for x in v['anchor']):
            raise ValueError('Posición de alzado no válida.')
        if 'placement' in v:
            data=v['placement']
            if not isinstance(data,list) or len(data)>9 or any(
                not isinstance(row,list) or len(row)!=5 or not isinstance(row[0],str)
                or any(type(x) not in (int,float) or not math.isfinite(x) for x in row[1:])
                for row in data):
                raise ValueError('Referencias de posición de vista no válidas.')
    if len({v['orientation'] for v in rec['views']})!=len(rec['views']) or not math.isfinite(rec['angle']):
        raise ValueError('Orientación de alzado no válida.')
    if not isinstance(rec.get('signature'),list):
        raise ValueError('Firma de alzados no válida.')


def read_links(drawing):
    r=drawing.rootdict.get(RECORD)
    if r is None: return {}
    if r.dxftype()!='XRECORD': raise ValueError('Registro de alzados no válido.')
    data=json.loads(''.join(str(t.value) for t in r.tags if t.code==1))
    if data.get('schema')!=1 or not isinstance(data.get('groups'),list): raise ValueError('Registro de alzados no válido.')
    result={}
    handles=set()
    for rec in data['groups']:
        _validate(rec)
        if rec['id'] in result or handles.intersection(rec['members']): raise ValueError('Registro de alzados duplicado.')
        result[rec['id']]=rec;handles.update(rec['members'])
    return result


def _store(drawing, groups):
    for rec in groups.values(): _validate(rec)
    payload=json.dumps({'schema':1,'groups':list(groups.values())},ensure_ascii=True,separators=(',',':'),allow_nan=False)
    if len(payload)>4000000: raise ValueError('Demasiados datos de alzados vinculados.')
    r=drawing.rootdict.get(RECORD)
    if r is None: r=drawing.rootdict.add_xrecord(RECORD)
    if r.dxftype()!='XRECORD': raise ValueError('Registro de alzados no válido.')
    r.reset([(1,payload[i:i+240]) for i in range(0,len(payload),240)])


def _put(drawing, group_id, value):
    groups=read_links(drawing)
    if value is None: groups.pop(group_id,None)
    else: groups[group_id]=deepcopy(value)
    _store(drawing,groups)


def _live(document, handle):
    e=document.doc.entitydb.get(handle)
    if e is not None and e.is_alive and e.dxf.get('owner')==document.doc.modelspace().block_record_handle:
        return e
    return None


def marker(entity):
    try:
        tags=entity.get_xdata(APPID)
        return tags[0].value if len(tags)==1 and tags[0].code==1000 else None
    except Exception:
        return None


def group_for(document, entity):
    ident=marker(entity)
    if not ident: return None
    rec=read_links(document.doc).get(ident)
    if rec and rec['mode'] in MODES and str(entity.dxf.handle) in rec['members'] and _live(document,entity.dxf.handle) is entity:
        return rec
    return None


def members(document, rec, *, strict=True):
    out=[]
    for handle in rec['members']:
        e=_live(document,handle)
        if e is None: continue  # Deleted generated geometry may be rebuilt.
        if marker(e)!=rec['id']:
            if strict: raise ValueError('Ha cambiado la identidad de una entidad de alzado. Se conserva la geometría existente.')
            continue
        out.append(e)
    return out


def _trace_index(specs,basements,trace_handle=None,*,explicit=False):
    """The cut is in shared metres; the trace belongs to one exact XREF INSERT.

    Historical sections have no trace_handle and retain the ground reference.
    Never silently fall back to another source for an explicit choice.
    """
    if trace_handle is None and not explicit:return basements
    if not isinstance(trace_handle,str) or not trace_handle:
        raise ValueError('Referencia de la marca de sección no válida.')
    for i,spec in enumerate(specs):
        if spec['handle']==trace_handle:return i
    raise ValueError('La referencia de la marca de sección no pertenece al conjunto.')


class SectionTraceEraseReactor:
    """Erase the trace once all original section strokes are gone."""

    def before(self, document):
        if document is None or RECORD not in document.doc.rootdict:
            return None
        state=[]
        for rec in read_links(document.doc).values():
            if rec.get('section') is None:
                continue
            entities=members(document,rec,strict=False)
            traces=[e for e in entities if e.dxf.layer.upper()==TRACE]
            body=[e.dxf.handle for e in entities if e.dxftype()=='LINE' and e.dxf.layer.upper()!=TRACE]
            if traces and body:
                state.append((rec,body,traces))
        return state or None

    def react(self, document, state):
        from core.actions import EraseCommand

        removed=[]
        for rec,body,traces in state:
            if any(_live(document,handle) is not None for handle in body):
                continue
            # A regeneration replaces the handles under the same registry ID.
            if read_links(document.doc).get(rec['id'])!=rec:
                continue
            removed.extend(e for e in traces if _live(document,e.dxf.handle) is e)
        if not removed:
            return None
        command=EraseCommand(removed)
        command._space=document.doc.modelspace()
        return command


TRACE_ERASE_REACTOR=SectionTraceEraseReactor()
