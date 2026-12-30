# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit, read-only projection of saved architectural plans to a separate DXF.

No reactors, timers, viewport hooks or model-space changes.  The historical
projection engines are imported only from commands that request a view.
"""
from dataclasses import dataclass, asdict
from functools import partial
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile

RECORD = 'INGECAD_ARCH_AUTOVIEWS_2D_V1'
VIEW_APPID = 'INGECAD_ARCH_AUTOVIEW_V2'
ELEVATIONS = ('Norte', 'Sur', 'Este', 'Oeste')
ISOMETRICS = ('NE', 'NO', 'SO', 'SE')


@dataclass(frozen=True)
class SectionSpec:
    label: str
    a: tuple
    b: tuple
    side: int = 1
    background: bool = True
    mass: bool = True
    reference_handle: str | None = None

    def __post_init__(self):
        from .planar_geometry import Cut
        if not isinstance(self.label, str) or not self.label.strip() or len(self.label) > 40 or any(ord(c)<32 for c in self.label):
            raise ValueError('Indica un nombre de sección de hasta 40 caracteres.')
        if type(self.side) is not int or type(self.background) is not bool or type(self.mass) is not bool:
            raise ValueError('Opciones de sección no válidas.')
        if self.reference_handle is not None and (not isinstance(self.reference_handle, str)
                or not self.reference_handle or any(c not in '0123456789ABCDEF' for c in self.reference_handle)):
            raise ValueError('Referencia de la sección no válida.')
        if any(type(v) not in (int,float) for v in (*self.a,*self.b)):
            raise ValueError('Las coordenadas de corte deben ser números en metros.')
        Cut(tuple(self.a),tuple(self.b),self.side)
        object.__setattr__(self,'a',tuple(self.a));object.__setattr__(self,'b',tuple(self.b))


@dataclass(frozen=True)
class ViewOptions:
    elevations: tuple = ELEVATIONS
    sections: tuple = ()
    isometrics: tuple = ('SE',)
    graphic: bool = True
    levels: bool = True

    def __post_init__(self):
        if type(self.graphic) is not bool or type(self.levels) is not bool:raise ValueError('Opciones gráficas inválidas.')
        for seq,allowed in ((self.elevations,ELEVATIONS),(self.isometrics,ISOMETRICS)):
            if any(v not in allowed for v in seq) or len(set(seq))!=len(seq):
                raise ValueError('Orientaciones inválidas o duplicadas.')
        if len(self.sections)>20 or any(not isinstance(s,SectionSpec) for s in self.sections):
            raise ValueError('Admite hasta 20 secciones por archivo.')
        if len({s.label.strip().casefold() for s in self.sections})!=len(self.sections):
            raise ValueError('Utiliza nombres de sección diferentes.')
        for key in ('elevations','sections','isometrics'):
            object.__setattr__(self,key,tuple(getattr(self,key)))
        if not (self.elevations or self.sections or self.isometrics):
            raise ValueError('Selecciona al menos una vista.')


def merge_options(existing, new):
    """Union of the views already in a DXF and the ones just requested.

    Generating over an existing views DXF adds to it instead of replacing
    its contents: elevations/isometrics are unioned, sections keep their
    stored order, a section whose name already exists is replaced in place
    by the new cut, and genuinely new sections are appended.  Presentation
    (graphic hierarchy, level marks) stays as the existing file had it, so
    adding one section does not restyle the views already placed.
    """
    elevations=tuple(o for o in ELEVATIONS if o in existing.elevations or o in new.elevations)
    isometrics=tuple(o for o in ISOMETRICS if o in existing.isometrics or o in new.isometrics)
    sections=list(existing.sections)
    positions={spec.label.strip().casefold():i for i,spec in enumerate(sections)}
    for spec in new.sections:
        key=spec.label.strip().casefold()
        if key in positions:
            sections[positions[key]]=spec
        else:
            positions[key]=len(sections);sections.append(spec)
    return ViewOptions(elevations,tuple(sections),isometrics,existing.graphic,existing.levels)


@dataclass(frozen=True)
class Prepared:
    document: object
    setup: object
    building: object
    stamps: dict
    bounds: tuple
    warnings: tuple = ()


@dataclass(frozen=True)
class Result:
    path: Path
    counts: tuple
    warnings: tuple
    backup: Path | None = None
    manual_entities: int = 0


def _stamp(path):
    s=path.stat()
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)


def _same_path(a,b):
    a,b=Path(a),Path(b)
    if a.resolve()==b.resolve():return True
    try:return a.samefile(b)
    except OSError:return False


def _check_stamps(stamps):
    for path,before in stamps.items():
        try: unchanged=_stamp(path)==before
        except OSError: unchanged=False
        if not unchanged:raise ValueError(f'{path.name}: el archivo cambió durante la generación. Repite el comando.')


def _source_files(master,document):
    from core import xrefs
    stamps={master:_stamp(master)};notes=[]
    def walk(owner,doc,depth):
        if depth>32:raise ValueError('Demasiadas referencias anidadas.')
        for block in xrefs.xref_blocks(doc):
            raw=xrefs.xref_path_of(block); path=xrefs.resolve_path(owner,raw)
            if path is None:
                notes.append(f'{owner.name}: referencia no encontrada ({raw}).');continue
            path=path.resolve()
            if path in stamps:continue
            stamps[path]=_stamp(path)
            # Refresh only the input cache, and only during the explicit command.
            xrefs.forget(path)
            child=xrefs.load(path)
            if child is None:
                notes.append(f'{owner.name}: referencia no legible ({path.name}).');continue
            walk(path,child.doc,depth+1)
    walk(master,document.doc,0)
    return stamps,tuple(dict.fromkeys(notes))


def prepare(master):
    """Use exactly the saved DXF and saved references, never the active model."""
    from core.document import Document
    from .facade_setup import read_managed_setup, assigned_sources
    from .managed_zones import load_zoned_building
    from .igz_levels import level_rows, _source
    from .tools import _scale_from_header
    from .annotations import unit_factor
    from .level_zones import objects_for_scope
    from .independent_views import trace_source
    from core import xrefs
    from ezdxf.xclip import XClip
    master=Path(master).resolve()
    if master.suffix.casefold()!='.dxf' or not master.is_file():
        raise ValueError('Guarda primero el dibujo maestro como DXF.')
    before=_stamp(master);doc=Document.load(master)
    setup=read_managed_setup(doc)
    if setup is None:raise ValueError('Asigna y guarda las plantas en el Gestor de niveles del dibujo maestro.')
    if _scale_from_header(doc) is None:raise ValueError('Define las unidades del dibujo maestro.')
    stamps,notes=_source_files(master,doc)
    if stamps[master]!=before:raise ValueError('El dibujo maestro cambió durante su lectura.')
    for row in level_rows(setup):
        path=_source(doc,row)
        child=xrefs.load(path)
        if child is None or _scale_from_header(child) is None:
            raise ValueError(f'{row.name}: DXF no legible o sin unidades definidas.')
        ins=doc.doc.entitydb[row.handle]
        clip=XClip(ins)
        if clip.has_clipping_path and clip.is_clipping_enabled:
            raise ValueError(f'{row.name}: desactiva el recorte XCLIP en una copia antes de generar vistas.')
    sources=assigned_sources(doc,setup)
    building=load_zoned_building(doc,sources,include_unzoned=True)
    if building is None:raise ValueError('No se pudo interpretar el gestor de niveles guardado.')
    # The historical engines use common original XY; undo presentation transforms
    # before proposing the transverse and longitudinal finite cuts.
    points=[]
    for scope in building.scopes:
        f=trace_source(doc,building,scope.key).factor*unit_factor(doc)
        matrix=doc.doc.entitydb[scope.key].matrix44();matrix.inverse()
        for obj in objects_for_scope(doc,scope):
            for ring in obj.rings:
                for p in ring:
                    v=matrix.transform((*p,0.));points.append((v.x*f,v.y*f))
    if not points:raise ValueError('No hay huellas arquitectónicas reconocidas en las plantas.')
    bounds=(min(x for x,y in points),min(y for x,y in points),max(x for x,y in points),max(y for x,y in points))
    if not all(math.isfinite(v) for v in bounds):raise ValueError('Coordenadas de planta no válidas.')
    _check_stamps(stamps)
    return Prepared(doc,setup,building,stamps,bounds,notes)


def suggested_sections(prepared):
    x,y,X,Y=prepared.bounds;gap=max(.5,.05*max(X-x,Y-y));cx=(x+X)/2;cy=(y+Y)/2
    return (SectionSpec('A-A',(x-gap,cy),(X+gap,cy)),SectionSpec('B-B',(cx,y-gap),(cx,Y+gap)))


def _project_ref(master,target):
    try:return os.path.relpath(master,target.parent)
    except ValueError:return str(master)


# Header variables that change on every save (dates, handseed, author) or
# only describe the current view/settings: re-saving a plan without touching
# it, or just zooming, must not look like a change to the views.
_VOLATILE_HEADER={b'$TDCREATE',b'$TDUPDATE',b'$TDUCREATE',b'$TDUUPDATE',
    b'$TDINDWG',b'$TDUSRTIMER',b'$HANDSEED',b'$LASTSAVEDBY',
    b'$FINGERPRINTGUID',b'$VERSIONGUID',b'$VIEWCTR',b'$VIEWSIZE',
    b'$VIEWDIR',b'$TARGET',b'$LENSLENGTH',b'$FRONTZ',b'$BACKZ',
    b'$VIEWMODE',b'$CLAYER',b'$CECOLOR',b'$CELTYPE',b'$CELWEIGHT',
    b'$CEPSNTYPE',b'$CMLSTYLE',b'$CMLJUST',b'$CMLSCALE',b'$TEXTSTYLE',
    b'$DIMSTYLE',b'$UCSNAME',b'$PUCSNAME',b'$UCSORG',b'$UCSXDIR',
    b'$UCSYDIR',b'$PUCSORG',b'$PUCSXDIR',b'$PUCSYDIR',b'$WORLDVIEW',
    b'$SNAPANG',b'$SNAPBASE',b'$SNAPISOPAIR',b'$GRIDMODE',b'$SNAPMODE',
    b'$ORTHOMODE',b'$REGENMODE',b'$FILLMODE',b'$QTEXTMODE',b'$MIRRTEXT',
    b'$DRAGMODE',b'$OSMODE',b'$ATTMODE',b'$BLIPMODE',b'$LIMCHECK'}
# Handle and handle-pointer group codes: a writer may renumber them on save
# without any real change. Names (layer, style, block) are kept, so real
# reassignments still show up.
_HANDLE_CODES={5,105,1005,*range(320,370),*range(390,400)}


def _content_fingerprint(path):
    """Hash of the drawing content, ignoring save dates, handles, the
    current view and the thumbnail. Two saves of the same drawing match
    even if size and mtime differ; any geometry/scene/layer edit differs."""
    raw=Path(path).read_bytes()
    if raw.startswith(b'AutoCAD Binary DXF'):
        return 'raw-v1:'+hashlib.sha256(raw).hexdigest()
    lines=[line.strip() for line in raw.splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    pairs=[]
    for i in range(0,len(lines)-1,2):
        try:
            pairs.append((int(lines[i]),lines[i+1]))
        except ValueError:
            return 'raw-v1:'+hashlib.sha256(raw).hexdigest()
    digest=hashlib.sha256()
    section=None
    header_var=None
    header_pairs=[]
    skip_table=False
    skip_record=False

    def flush_header():
        if header_var is not None and header_var not in _VOLATILE_HEADER:
            for code,value in header_pairs:
                digest.update(b'%d\n%s\n'%(code,value))

    i=0
    while i<len(pairs):
        code,value=pairs[i]
        if code==0 and value==b'SECTION':
            flush_header();header_var=None;header_pairs=[]
            section=pairs[i+1][1].upper() if i+1<len(pairs) else None
            skip_table=skip_record=False
            i+=2
            continue
        if code==0 and value==b'ENDSEC':
            flush_header();header_var=None;header_pairs=[]
            section=None;skip_table=skip_record=False
            i+=1
            continue
        if section in (None,b'THUMBNAILIMAGE'):
            i+=1
            continue
        if section==b'HEADER':
            if code==9:
                flush_header()
                header_var=value.upper();header_pairs=[(code,value)]
            elif header_var is not None:
                header_pairs.append((code,value))
            i+=1
            continue
        if code==0:
            # A new record starts: viewports and the VPORT table only hold
            # the current view, never plan content. DICTIONARYVAR records
            # carry writer stamps (ezdxf version + save time).
            skip_record=value.upper() in (b'VIEWPORT',b'DICTIONARYVAR')
            if section==b'TABLES' and value.upper()==b'TABLE':
                name=pairs[i+1][1].upper() if i+1<len(pairs) else b''
                skip_table=name==b'VPORT'
            if skip_table and value.upper()==b'ENDTAB':
                skip_table=False
                i+=1
                continue
        if skip_table or skip_record or code in _HANDLE_CODES or code==999:
            i+=1
            continue
        digest.update(b'%d\n%s\n'%(code,value))
        i+=1
    flush_header()
    return 'dxf-v1:'+digest.hexdigest()


def _sources_recipe(stamps,target):
    """Source stamps stored in the recipe to detect later changes.

    The content fingerprint is what decides: size/mtime are kept only so
    older plugin versions can still read the recipe."""
    sources=[]
    for path,stamp in stamps.items():
        source={'path':_project_ref(path,target),'size':stamp[2],
                'mtime_ns':stamp[3]}
        try:
            source['hash']=_content_fingerprint(path)
        except OSError:
            pass
        sources.append(source)
    return sources


def _sources_changed(sources,base):
    if not isinstance(sources,list) or not sources:
        return None
    for source in sources:
        try:
            candidate=(base/source['path']).resolve()
            stamp=_stamp(candidate)
        except Exception:
            return None
        expected=source.get('hash')
        if isinstance(expected,str) and expected:
            try:
                if _content_fingerprint(candidate)!=expected:
                    return True
            except OSError:
                return None
        elif stamp[2]!=source.get('size') or stamp[3]!=source.get('mtime_ns'):
            return True
    return False


def views_changed(path,drawing):
    """True if master/plans changed since generation, False if current,
    None when it cannot be told (old recipe without stamps, missing files).

    Recipes with a content fingerprint ignore size/mtime, so merely
    re-saving (or touching) a plan without real changes no longer warns.
    Old recipes fall back to size/mtime and warn once; updating rewrites
    the recipe with fingerprints."""
    try:
        _,_,data=_record_from_doc(path,drawing)
    except Exception:
        return None
    return _sources_changed(data.get('sources'),Path(path).resolve().parent)


def _options(data, trace_references):
    sections=tuple(SectionSpec(**s,reference_handle=trace_references.get(s['label'])) for s in data['sections'])
    return ViewOptions(tuple(data['elevations']),sections,tuple(data['isometrics']),data.get('graphic',True),data.get('levels',True))


def _record_from_doc(path,drawing):
    record=drawing.rootdict.get(RECORD)
    if record is None or record.dxftype()!='XRECORD':raise ValueError('El DXF no es un archivo de vistas automáticas.')
    try:
        if any(t.code!=1 or not isinstance(t.value,str) for t in record.tags):raise ValueError()
        raw=''.join(t.value for t in record.tags)
        if len(raw)>1000000:raise ValueError()
        data=json.loads(raw)
        if data['version'] not in (1,2) or not isinstance(data['master'],str) or not data['master']:raise ValueError()
        trace_references=data.get('trace_references',{})
        if not isinstance(trace_references,dict):raise ValueError()
        options=_options(data['options'],trace_references)
        expected=[*('Alzado '+o for o in options.elevations),*('Sección '+s.label for s in options.sections),*('Isométrica '+o for o in options.isometrics)]
        if [name for name,n in data['counts']]!=expected or any(type(n) is not int or n<1 for name,n in data['counts']):raise ValueError()
        if data['version']==2:
            origins=data['origins']
            if not isinstance(origins,dict) or set(origins)!=set(expected) or any(not isinstance(p,list) or len(p)!=2 or not all(type(v) in (float,int) and math.isfinite(v) for v in p) for p in origins.values()):raise ValueError()
            for key,size in (('boxes',4),('titles',2)):
                extra=data.get(key)
                if extra is not None and (not isinstance(extra,dict) or not set(extra)<=set(expected) or any(not isinstance(p,list) or len(p)!=size or not all(type(v) in (float,int) and math.isfinite(v) for v in p) for p in extra.values())):raise ValueError()
    except (ValueError,TypeError,KeyError,AttributeError) as exc:
        raise ValueError('Los datos de regeneración del DXF son inválidos.') from exc
    return (Path(path).resolve().parent/data['master']).resolve(),options,data


def read_record(path):
    import ezdxf
    return _record_from_doc(path,ezdxf.readfile(path))


PLAN_APPID='INGECAD_ARCH_SECTION_PLAN'


def _title_text(name):
    kind,_,rest=name.partition(' ')
    return {'Alzado':'ALZADO '+rest.upper(),'Sección':'SECCIÓN '+rest,
            'Isométrica':'ISOMÉTRICA '+rest.upper()}.get(kind)


def _title_point(entity):
    point=entity.dxf.align_point if entity.dxf.halign or entity.dxf.valign else entity.dxf.insert
    return point.x,point.y


def update_anchors(drawing,meta):
    """Anchors for regeneration that keep each view where the user put it.

    Returns (anchors, legacy_boxes, plan_positions).  The displacement of a
    moved view is measured from its title (exact even if the geometry grew)
    or, failing that, from the stored bounding box.  Recipes written before
    boxes/titles were stored report the current box minimum instead, so the
    builder can align the regenerated view's corner with it.  Section
    location plans keep their exact insert point.
    """
    from ezdxf import bbox
    origins=meta.get('origins') or {}
    boxes=meta.get('boxes') or {};titles=meta.get('titles') or {}
    tagged={};plans={}
    for entity in drawing.modelspace():
        if not entity.has_xdata(VIEW_APPID):
            continue
        tags=entity.get_xdata(VIEW_APPID)
        if len(tags)!=1 or tags[0].code!=1000:
            continue
        if entity.has_xdata(PLAN_APPID):
            plans[tags[0].value]=(entity.dxf.insert.x,entity.dxf.insert.y)
        else:
            tagged.setdefault(tags[0].value,[]).append(entity)
    anchors={};legacy={}
    for name,origin in origins.items():
        entities=tagged.get(name,[])
        delta=None
        if name in titles:
            wanted=_title_text(name)
            title=next((e for e in entities if e.dxftype()=='TEXT'
                        and e.dxf.text==wanted),None)
            if title is not None:
                point=_title_point(title)
                delta=(point[0]-titles[name][0],point[1]-titles[name][1])
        if delta is None and entities and (name in boxes or True):
            try:
                current=bbox.extents(entities,fast=True)
            except Exception:
                current=None
            if current is not None and current.has_data:
                if name in boxes:
                    delta=(current.extmin.x-boxes[name][0],
                           current.extmin.y-boxes[name][1])
                else:
                    legacy[name]=(current.extmin.x,current.extmin.y)
        if delta is not None and (abs(delta[0])>1e-9 or abs(delta[1])>1e-9):
            anchors[name]=(origin[0]+delta[0],origin[1]+delta[1])
        else:
            anchors[name]=tuple(origin)
    return anchors,legacy,plans


def _build(prepared,options,target,anchors=None,note_positions=None,progress=None,legacy_boxes=None,plan_positions=None):
    import ezdxf
    from ezdxf import bbox
    from core.document import Document
    from .annotations import working_scale,unit_factor,text_height
    from .independent_views import build_project_views,build_project_section,build_project_isometric
    from .automatic_elevations import AddAutomaticElevations
    from .sections import AddSection, NOTE_APPID
    from .isometric import AddIsometric
    from .planar_geometry import Cut
    from .view_graphics_2d import ACCESSORY_LAYERS,OUTLINE,CARPENTRY,GRADE,STYLES,add_levels,apply_styles
    master=prepared.document;setup=prepared.setup;building=prepared.building
    result=Document(ezdxf.new('R2018',units=master.doc.units),path=target)
    result.doc.header['$DIMSCALE']=working_scale(master)
    if options.graphic:result.doc.header['$LWDISPLAY']=True
    gap=max(2/unit_factor(master),8*text_height(master,text_type='heading'))
    counts=[];warnings=list(prepared.warnings)+list(building.warnings);all_boxes=[];origins={};boxes={};titles={}
    anchors=anchors or {}
    result.doc.appids.new(VIEW_APPID)
    levels=tuple((s.level.name,s.base_m) for s in building.sources)
    if options.graphic:
        for name in (OUTLINE,CARPENTRY,GRADE):
            color,weight=STYLES[name];result.doc.layers.new(name,dxfattribs={'color':color,'lineweight':weight})
    top=0.
    def emit_row(specs):
        nonlocal top
        left=0.;bottom=top
        for name,build_view,cls in specs:
            if progress is not None:progress(len(counts),f'Generando {name}…')
            view=build_view()
            cmd=cls(result,view,(0.,0.));cmd.do(result)
            positions=(note_positions or {}).get(name,{})
            if cls is AddAutomaticElevations:
                strokes=tuple(e for group in cmd.placement_lines for e in group)
                if len(strokes)!=len(view.graphic_styles):raise ValueError('Clasificación gráfica incoherente.')
                for e,kind in zip(strokes,view.graphic_styles):
                    layer=ACCESSORY_LAYERS.get(kind)
                    if layer is not None:
                        if layer not in result.doc.layers:
                            color,weight=STYLES[layer]
                            result.doc.layers.add(layer,color=color,lineweight=weight)
                        e.dxf.layer=layer
                    elif options.graphic and kind!='body':
                        e.dxf.layer={'outline':OUTLINE,'detail':CARPENTRY,'terrain':GRADE}[kind]
            if options.levels and cls in (AddSection,AddAutomaticElevations):
                lines=tuple((a,b) for a,b,*_ in view.lines) if cls is AddSection else tuple(ab for _,ls,_ in view for ab in ls)
                add_levels(result,cmd.entities,lines,levels,setup.terrain_m)
            if options.graphic:apply_styles(result.doc,cmd.entities)
            box=bbox.extents(cmd.entities,fast=False)
            if not box.has_data:raise ValueError(f'{name}: vista vacía.')
            dx=left-box.extmin.x;dy=top-box.extmax.y
            layout_bottom=top-box.size.y
            if name in anchors:
                anchor=anchors[name]
                if len(anchor)!=2 or not all(type(v) in (float,int) and math.isfinite(v) for v in anchor):raise ValueError('Origen de vista inválido.')
                dx,dy=anchor
                if legacy_boxes and name in legacy_boxes:
                    # Old recipe without stored box/title: align the corner
                    # with where the view currently sits in the drawing.
                    dx+=legacy_boxes[name][0]-(box.extmin.x+dx)
                    dy+=legacy_boxes[name][1]-(box.extmin.y+dy)
            origins[name]=(dx,dy)
            for e in cmd.entities:
                e.translate(dx,dy,0.)
                e.set_xdata(VIEW_APPID,[(1000,name)])
                if e.has_xdata(NOTE_APPID):
                    tags=list(e.get_xdata(NOTE_APPID)); coords=[i for i,t in enumerate(tags) if t.code==1040]
                    if len(coords)==2:
                        for i,shift in zip(coords,(dx,dy)):tags[i]=(1040,tags[i].value+shift)
                        e.set_xdata(NOTE_APPID,tags)
                        key=tuple(tag.value for tag in tags[:2])
                        if key in positions:e.dxf.insert=(*positions[key],0.)
            placed=bbox.extents(cmd.entities,fast=False)
            if not all(math.isfinite(v) for v in (*placed.extmin,*placed.extmax)):
                raise ValueError(f'{name}: geometría no finita.')
            if any(abs(v)>1e-8 for v in (placed.extmin.z,placed.extmax.z)):
                raise ValueError(f'{name}: la proyección no es plana.')
            counts.append((name,len(cmd.entities)))
            warnings.extend(f'{name}: '+(' · '.join(map(str,w)) if isinstance(w,tuple) else str(w)) for w in getattr(view,'warnings',()))
            if any(placed.extmin.x<b.extmax.x-1e-8 and placed.extmax.x>b.extmin.x+1e-8 and placed.extmin.y<b.extmax.y-1e-8 and placed.extmax.y>b.extmin.y+1e-8 for b in all_boxes):
                warnings.append(f'{name}: la vista crecida se solapa con otra; revisa su emplazamiento.')
            boxes[name]=[placed.extmin.x,placed.extmin.y,placed.extmax.x,placed.extmax.y]
            for title in getattr(cmd,'placement_titles',()) or ():
                titles[name]=list(_title_point(title))
            all_boxes.append(placed);left+=box.size.x+gap;bottom=min(bottom,layout_bottom)
        top=bottom-gap
    if options.elevations:
        emit_row((('Alzado '+o,partial(build_project_views,master,building,(o,),setup.north_angle,terrain_m=setup.terrain_m,minimum_z=0.,graphic=options.graphic),AddAutomaticElevations) for o in options.elevations))
    if options.sections:
        emit_row((('Sección '+s.label,partial(build_project_section,master,building,Cut(s.a,s.b,s.side),s.label,s.background,terrain_m=setup.terrain_m,mass_color=s.mass),AddSection) for s in options.sections))
    if options.isometrics:
        emit_row((('Isométrica '+o,partial(build_project_isometric,master,building,o,setup.north_angle,terrain_m=setup.terrain_m,minimum_z=0.,graphic=options.graphic),AddIsometric) for o in options.isometrics))
    if options.sections:
        from .section_plans import add_section_plans
        plan_views = set()
        for name, plan, box in add_section_plans(prepared, options.sections, result.doc, target, top=top, gap=gap):
            if plan_positions and name in plan_positions:
                plan.translate(plan_positions[name][0]-plan.dxf.insert.x,
                               plan_positions[name][1]-plan.dxf.insert.y,0.)
                box=bbox.extents([plan])
            plan.set_xdata(VIEW_APPID, [(1000, name)])
            plan_views.add(name)
            all_boxes.append(box)
        counts = [(name, count + (name in plan_views)) for name, count in counts]
    loX=min(b.extmin.x for b in all_boxes);hiX=max(b.extmax.x for b in all_boxes)
    loY=min(b.extmin.y for b in all_boxes);hiY=max(b.extmax.y for b in all_boxes)
    result.doc.set_modelspace_vport(max(hiY-loY,(hiX-loX)*.65)*1.15,center=((loX+hiX)/2,(loY+hiY)/2))
    warnings=tuple(dict.fromkeys(warnings))
    recipe=asdict(options)
    trace_references={}
    for section in recipe['sections']:
        reference=section.pop('reference_handle')
        if reference is not None:trace_references[section['label']]=reference
    data={'version':2,'origins':origins,'boxes':boxes,'titles':titles,'master':_project_ref(master.path,target),'options':recipe,
          'trace_references':trace_references,
          'levels':[{'name':s.name,'base_m':s.base_m,'top_m':s.top_m} for s in building.sources],
          'counts':counts,'warnings':warnings,'sources':_sources_recipe(prepared.stamps,target),'source_coordinates':'common original XY, metres for section cuts',
          'north_angle':setup.north_angle,'terrain_m':setup.terrain_m}
    raw=json.dumps(data,ensure_ascii=True,allow_nan=False,separators=(',',':'))
    result.doc.rootdict.add_xrecord(RECORD).reset([(1,raw[i:i+200]) for i in range(0,len(raw),200)])
    audit=result.doc.audit()
    if audit.errors:raise ValueError('El DXF generado contiene errores de auditoría.')
    return result,tuple(counts),warnings


def export(prepared,options,destination,*,replace_existing=False,preserve_manual=True,progress=None):
    """Stage all views and validate before replacing anything; back up updates."""
    import ezdxf
    destination=Path(destination)
    if destination.suffix.casefold()!='.dxf':raise ValueError('Selecciona un archivo DXF.')
    if destination.is_symlink():raise ValueError('No se admite un enlace simbólico como destino.')
    destination=destination.resolve()
    if not destination.parent.is_dir():raise ValueError('La carpeta de destino no existe.')
    if any(_same_path(destination,p) for p in prepared.stamps):
        raise ValueError('El destino no puede ser el dibujo maestro ni ninguna referencia de origen.')
    before=None;old_doc=None;anchors=None;meta=None;note_positions=None;legacy_boxes=None;plan_positions=None
    if destination.exists():
        if not replace_existing:raise ValueError('El destino ya existe. Usa Actualizar vistas o selecciona otro nombre.')
        before=_stamp(destination);previous=ezdxf.readfile(destination)
        master,existing_options,meta=_record_from_doc(destination,previous)
        if _stamp(destination)!=before:raise ValueError('El DXF de vistas cambió durante la lectura.')
        if not _same_path(master,prepared.document.path):raise ValueError('El archivo de vistas pertenece a otro proyecto.')
        if preserve_manual:
            old_doc=previous
            audit=old_doc.audit()
            # audit() already repairs orphaned placeholders/DIMASSOC left
            # by inserted format blocks; only unfixable errors block.
            if audit.errors:raise ValueError('El DXF anterior requiere reparación. Repara una copia antes de actualizar.')
            if old_doc.units!=prepared.document.doc.units:raise ValueError('Las unidades del maestro cambiaron. Genera un nuevo DXF para evitar mover anotaciones.')
            if meta['version']==2:
                if not isinstance(meta.get('origins'),dict):raise ValueError('Orígenes de vistas inválidos.')
                anchors,legacy_boxes,plan_positions=update_anchors(old_doc,meta)
                from .view_update_2d import section_note_positions
                note_positions=section_note_positions(old_doc)
        # Adding views to an existing file keeps the ones already there:
        # anchors/manual above then preserve their places and additions.
        options=merge_options(existing_options,options)
    elif replace_existing:raise ValueError('El archivo de vistas a actualizar ya no existe.')
    _check_stamps(prepared.stamps)
    output,counts,warnings=_build(prepared,options,destination,anchors,note_positions,progress,legacy_boxes,plan_positions)
    if progress is not None:progress(len(counts),'Verificando y guardando el DXF…')
    manual_count=0;expected_groups=0
    temp=None;backup=None;image_folder=None;committed=False
    try:
        if options.sections:
            from .xref_export import _copy_images
            image_folder=_copy_images(output.doc,destination,set(prepared.stamps))
        if old_doc is not None:
            from .view_update_2d import merge_manual
            output,manual_count,expected_groups,notes=merge_manual(old_doc,output,meta,counts)
            warnings=tuple(dict.fromkeys((*warnings,*notes)))
            # Preserve the new recipe, including warnings, in the existing drawing.
            record=output.doc.rootdict.get(RECORD);data=json.loads(''.join(t.value for t in record.tags))
            data['warnings']=warnings;data['manual_entities']=manual_count
            raw=json.dumps(data,ensure_ascii=True,allow_nan=False,separators=(',',':'))
            record.reset([(1,raw[i:i+200]) for i in range(0,len(raw),200)])
        with NamedTemporaryFile(suffix='.dxf',prefix='.arq-vistas-',dir=destination.parent,delete=False) as f:temp=Path(f.name)
        output.doc.saveas(temp)
        reopened=ezdxf.readfile(temp)
        if reopened.audit().errors or RECORD not in reopened.rootdict or len(reopened.groups)!=expected_groups or len(reopened.modelspace())!=sum(n for _,n in counts)+manual_count:
            raise ValueError('No se pudo verificar el DXF generado.')
        _check_stamps(prepared.stamps)
        if before is None:
            # Hard link atomically creates a new file without overwriting an
            # intervening creation. Windows NTFS and regular POSIX filesystems.
            try:os.link(temp,destination)
            except FileExistsError:raise ValueError('El destino se creó durante la generación. Elige otro nombre.')
            except OSError:
                # Some removable/network filesystems do not support hard links.
                # Exclusive create still refuses an existing file.
                with destination.open('xb') as f:
                    try:
                        with temp.open('rb') as src:shutil.copyfileobj(src,f)
                    except Exception:
                        f.close();destination.unlink(missing_ok=True);raise
        else:
            if not destination.is_file() or _stamp(destination)!=before:
                raise ValueError('El DXF de vistas ha cambiado. No se ha sustituido.')
            with NamedTemporaryFile(suffix='.dxf',prefix=destination.stem+'_copia_',dir=destination.parent,delete=False) as f:
                backup=Path(f.name)
            try:shutil.copy2(destination,backup)
            except Exception:
                backup.unlink(missing_ok=True);raise
            if _stamp(destination)!=before:
                raise ValueError('El DXF de vistas ha cambiado. No se ha sustituido.')
            os.replace(temp,destination)
        committed=True
    finally:
        if temp is not None:temp.unlink(missing_ok=True)
        if not committed and image_folder is not None:shutil.rmtree(image_folder,ignore_errors=True)
    return Result(destination,counts,warnings,backup,manual_count)


MASTER_RECORD = 'INGECAD_ARCH_AUTOVIEWS_MASTER_V1'


def _master_record(drawing):
    record = drawing.rootdict.get(MASTER_RECORD)
    if record is None or record.dxftype() != 'XRECORD':
        return None
    try:
        data = json.loads(''.join(t.value for t in record.tags if t.code == 1))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def generate_in_master(document, prepared, options, progress=None):
    """Draw elevations/sections/isometrics in the master drawing itself.

    Views are built with the same engine as the DXF export, placed to the
    right of the existing drawing, and tagged with VIEW_APPID.  Running it
    again removes the previously generated views (manual drawing, which
    carries no tag, is kept) and redraws them where they were, so nothing
    duplicates.  The options are stored in the master so the next run can
    offer them again.
    """
    import ezdxf
    from ezdxf import bbox
    from ezdxf.addons import Importer
    drawing = document.doc
    old = [e for e in drawing.modelspace() if e.has_xdata(VIEW_APPID)]
    anchors = None
    meta = _master_record(drawing)
    if old and meta and meta.get('origins'):
        try:
            anchors, _legacy, _plans = update_anchors(drawing, meta)
        except Exception:
            anchors = None
    # Nominal target only (nothing is written): section location plans
    # refuse the master itself as destination.
    nominal = prepared.document.path.with_name(
        prepared.document.path.stem + '_VISTAS.dxf')
    output, counts, warnings = _build(
        prepared, options, nominal, anchors=anchors, progress=progress)
    # Place the fresh views clear of the master content on first run;
    # on later runs anchors already keep them where they were.
    dx = dy = 0.0
    if not anchors:
        existing = [e for e in drawing.modelspace() if e not in old]
        try:
            box = bbox.extents(existing, fast=True) if existing else None
        except Exception:
            box = None
        view_box = bbox.extents(output.doc.modelspace(), fast=True)
        if box is not None and box.has_data and view_box.has_data:
            gap = max(2.0, 0.05 * max(box.size.x, box.size.y))
            dx = box.extmax.x + gap - view_box.extmin.x
            dy = box.extmax.y - view_box.extmax.y
    for entity in old:
        drawing.modelspace().delete_entity(entity)
    if VIEW_APPID not in drawing.appids:
        drawing.appids.new(VIEW_APPID)
    before = {e.dxf.handle for e in drawing.modelspace()}
    importer = Importer(output.doc, drawing)
    entities = list(output.doc.modelspace())
    importer.import_entities(entities, target_layout=drawing.modelspace())
    importer.finalize()
    # The importer drops XDATA: re-tag the new entities in order, matching
    # the source view each one came from, and shift them into place.
    imported = [e for e in drawing.modelspace()
                if e.dxf.handle not in before]
    for source, entity in zip(entities, imported):
        if source.has_xdata(VIEW_APPID):
            entity.set_xdata(VIEW_APPID, list(source.get_xdata(VIEW_APPID)))
        if dx or dy:
            entity.translate(dx, dy, 0.0)
    recipe = asdict(options)
    trace_references = {}
    for section in recipe['sections']:
        reference = section.pop('reference_handle')
        if reference is not None:
            trace_references[section['label']] = reference
    origins = {}
    if meta and meta.get('origins'):
        origins.update(meta['origins'])
    built_meta = _record_from_doc(nominal, output.doc)[2]
    for name, origin in (built_meta.get('origins') or {}).items():
        origins[name] = [origin[0] + dx, origin[1] + dy]
    boxes = {name: [b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy]
             for name, b in (built_meta.get('boxes') or {}).items()}
    titles = {name: [t[0] + dx, t[1] + dy]
              for name, t in (built_meta.get('titles') or {}).items()}
    # Fingerprints of the plan files (not the master itself, whose saved
    # content includes these very views) so opening the master later can
    # tell whether the plans changed since this generation.
    master_path = prepared.document.path
    plan_stamps = {path: stamp for path, stamp in prepared.stamps.items()
                   if not _same_path(path, master_path)}
    data = {'version': 2, 'origins': origins,
            'boxes': boxes, 'titles': titles,
            'options': recipe, 'trace_references': trace_references,
            'counts': [list(c) for c in counts],
            'sources': _sources_recipe(plan_stamps, master_path)}
    raw = json.dumps(data, ensure_ascii=True, allow_nan=False,
                     separators=(',', ':'))
    record = drawing.rootdict.get(MASTER_RECORD)
    if record is None:
        record = drawing.rootdict.add_xrecord(MASTER_RECORD)
    record.reset([(1, raw[i:i + 200]) for i in range(0, len(raw), 200)])
    document.dirty = True
    return counts, warnings


class GenerateInMasterCommand:
    """Generate in the master as one undoable, host-visible step.

    ``generate_in_master`` alone mutates the ezdxf drawing behind
    IngeCAD's back: the pick/snap indexes and the scene are only
    refreshed for commands run through the history, so the freshly
    drawn views could be seen (after any later regen) but not selected
    or moved until the drawing was closed and reopened.  Running it
    through ``ctx.execute`` with ``needs_regen`` makes the host
    invalidate its geometry caches and regenerate, exactly as
    Actualizar vistas does for a views DXF, so the generated views are
    selectable and movable straight away.  Undo restores the views
    that were there before (and the stored options); redo generates
    again from the same prepared plans.
    """

    name = 'Generar vistas en el maestro'
    needs_regen = True
    touches_blocks = True

    def __init__(self, document, prepared, options, progress=None):
        self.document = document
        self.prepared = prepared
        self.options = options
        self.progress = progress
        self.counts = ()
        self.warnings = ()
        self.removed_handles = []
        self._snapshot = None
        self._record = None
        self._snapshot_taken = False

    def _take_snapshot(self, drawing):
        import ezdxf
        from ezdxf import xref
        old = [e for e in drawing.modelspace() if e.has_xdata(VIEW_APPID)]
        record = drawing.rootdict.get(MASTER_RECORD)
        self._record = (''.join(t.value for t in record.tags if t.code == 1)
                        if record is not None else None)
        staging = ezdxf.new('R2018', units=drawing.units)
        if old:
            loader = xref.Loader(
                drawing, staging,
                conflict_policy=xref.ConflictPolicy.XREF_PREFIX)
            handles = {e.dxf.handle for e in old}
            loader.load_modelspace(
                filter_fn=lambda e: e.dxf.handle in handles)
            loader.execute(xref_prefix='ARQ_ANTERIOR')
        self._snapshot = staging
        self._snapshot_taken = True

    def do(self, document):
        if document.doc is not self.document.doc:
            raise ValueError('Las vistas pertenecen a otro dibujo.')
        if not self._snapshot_taken:
            self._take_snapshot(document.doc)
        self.removed_handles = [
            e.dxf.handle for e in document.doc.modelspace()
            if e.has_xdata(VIEW_APPID)]
        self.counts, self.warnings = generate_in_master(
            document, self.prepared, self.options, progress=self.progress)

    def undo(self, document):
        from ezdxf import xref
        drawing = document.doc
        space = drawing.modelspace()
        current = [e for e in space if e.has_xdata(VIEW_APPID)]
        self.removed_handles = [e.dxf.handle for e in current]
        for entity in current:
            space.delete_entity(entity)
        if self._snapshot is not None and len(self._snapshot.modelspace()):
            if VIEW_APPID not in drawing.appids:
                drawing.appids.new(VIEW_APPID)
            sources = list(self._snapshot.modelspace())
            before = {e.dxf.handle for e in space}
            loader = xref.Loader(
                self._snapshot, drawing,
                conflict_policy=xref.ConflictPolicy.XREF_PREFIX)
            loader.load_modelspace()
            loader.execute(xref_prefix='ARQ_VISTAS')
            # The loader may drop XDATA: re-tag in order, as
            # generate_in_master does for the importer.
            imported = [e for e in space if e.dxf.handle not in before]
            for source, entity in zip(sources, imported):
                if source.has_xdata(VIEW_APPID):
                    entity.set_xdata(
                        VIEW_APPID, list(source.get_xdata(VIEW_APPID)))
        record = drawing.rootdict.get(MASTER_RECORD)
        if self._record is None:
            if record is not None:
                del drawing.rootdict[MASTER_RECORD]
        else:
            raw = self._record
            tags = [(1, raw[i:i + 200]) for i in range(0, len(raw), 200)]
            if record is None:
                drawing.rootdict.add_xrecord(MASTER_RECORD).reset(tags)
            else:
                record.reset(tags)
        document.dirty = True


def master_options(drawing):
    """Options stored by the last in-master generation, if any."""
    meta = _master_record(drawing)
    if not meta or 'options' not in meta:
        return None
    try:
        return _options(meta['options'], meta.get('trace_references') or {})
    except Exception:
        return None


def master_views_changed(path, drawing):
    """True/False/None: plans changed since the in-master generation.

    None when there are no views generated in this master, or no
    fingerprint baseline to compare against.  Masters generated before
    fingerprints were stored fall back to the sources recorded in a
    neighbouring views DXF belonging to this master.
    """
    meta = _master_record(drawing)
    if not meta or not meta.get('options'):
        return None
    if not any(e.has_xdata(VIEW_APPID) for e in drawing.modelspace()):
        return None
    base = Path(path).resolve().parent
    sources = meta.get('sources')
    if isinstance(sources, list) and sources:
        return _sources_changed(sources, base)
    # Legacy master (generated before dev.127): borrow the baseline from
    # the newest neighbouring views DXF of this master, if any.
    master_path = Path(path).resolve()
    try:
        candidates = [p for p in master_path.parent.iterdir()
                      if p.is_file() and p.suffix.casefold() == '.dxf'
                      and not _same_path(p, master_path)]
    except OSError:
        return None
    def order(candidate):
        try:
            mtime = candidate.stat().st_mtime
        except OSError:
            mtime = 0.0
        return ('_copia_' in candidate.stem.casefold(), -mtime,
                candidate.name.casefold())
    for candidate in sorted(candidates, key=order)[:40]:
        try:
            owner, _options_found, data = read_record(candidate)
        except Exception:
            continue
        if not _same_path(owner, master_path):
            continue
        borrowed = [source for source in data.get('sources') or ()
                    if isinstance(source, dict)
                    and not _same_path(base / str(source.get('path', '')),
                                       master_path)]
        if borrowed:
            return _sources_changed(borrowed, base)
    return None


def _options_recipe(options):
    recipe = asdict(options)
    trace_references = {}
    for section in recipe['sections']:
        reference = section.pop('reference_handle')
        if reference is not None:
            trace_references[section['label']] = reference
    return recipe, trace_references


def remember_view_options(document, options):
    """Store the cuts just generated to a DXF in the master itself.

    The section traces drawn in the master only carry a signature, so
    without this the exact cut coordinates would live only inside the
    views DXF.  Keeping them in the master record lets «Generar» in the
    master offer the same cuts next time even if that DXF is moved or
    deleted.  Existing in-master view anchors are preserved; options are
    unioned with the ones already remembered, like generating over an
    existing views DXF does.
    """
    drawing = document.doc
    meta = _master_record(drawing) or {}
    stored = master_options(drawing)
    merged = merge_options(stored, options) if stored is not None else options
    recipe, trace_references = _options_recipe(merged)
    data = dict(meta)
    data.update({'version': 2, 'options': recipe,
                 'trace_references': trace_references})
    data.setdefault('origins', {})
    data.setdefault('counts', [])
    raw = json.dumps(data, ensure_ascii=True, allow_nan=False,
                     separators=(',', ':'))
    record = drawing.rootdict.get(MASTER_RECORD)
    if record is None:
        record = drawing.rootdict.add_xrecord(MASTER_RECORD)
    record.reset([(1, raw[i:i + 200]) for i in range(0, len(raw), 200)])
    document.dirty = True
    return merged


def previous_view_options(master_path, drawing):
    """Cuts/views already generated for this master, wherever they live.

    Sources, in priority order: the options remembered in the master
    (last in-master generation or last DXF generation), then the views
    DXF files sitting next to the master whose stored recipe belongs to
    this master (newest first, backup copies last).  Sections are
    deduplicated by name, keeping the highest-priority definition, so
    «Generar» in the master can start from the cuts Alfonso already
    defined for the DXF instead of asking him to mark them again.

    Returns ``(options, sources)`` or ``(None, ())``.
    """
    master_path = Path(master_path).resolve()
    found = []
    stored = master_options(drawing)
    if stored is not None:
        found.append(('el plano maestro', stored))
    try:
        candidates = [p for p in master_path.parent.iterdir()
                      if p.is_file() and p.suffix.casefold() == '.dxf'
                      and not _same_path(p, master_path)]
    except OSError:
        candidates = []

    def order(path):
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        backup = '_copia_' in path.stem.casefold()
        return (backup, -mtime, path.name.casefold())

    for path in sorted(candidates, key=order)[:40]:
        try:
            owner, options, _meta = read_record(path)
        except Exception:
            continue  # not a views DXF, or unreadable: not our business
        if _same_path(owner, master_path):
            found.append((path.name, options))
    if not found:
        return None, ()
    elevations = tuple(o for o in ELEVATIONS
                       if any(o in options.elevations for _n, options in found))
    isometrics = tuple(o for o in ISOMETRICS
                       if any(o in options.isometrics for _n, options in found))
    sections, seen = [], set()
    for _name, options in found:
        for spec in options.sections:
            key = spec.label.strip().casefold()
            if key not in seen and len(sections) < 20:
                seen.add(key)
                sections.append(spec)
    first = found[0][1]
    try:
        merged = ViewOptions(elevations, tuple(sections), isometrics,
                             first.graphic, first.levels)
    except ValueError:
        return None, ()
    sources = tuple(dict.fromkeys(name for name, _o in found))
    return merged, sources
