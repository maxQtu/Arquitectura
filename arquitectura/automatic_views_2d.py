# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit, read-only projection of saved architectural plans to a separate DXF.

No reactors, timers, viewport hooks or model-space changes.  The historical
projection engines are imported only from commands that request a view.
"""
from dataclasses import dataclass, asdict
from functools import partial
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


def _sources_recipe(stamps,target):
    """Source file stamps stored in the recipe to detect later changes."""
    return [{'path':_project_ref(path,target),'size':stamp[2],'mtime_ns':stamp[3]}
            for path,stamp in stamps.items()]


def views_changed(path,drawing):
    """True if master/plans changed since generation, False if current,
    None when it cannot be told (old recipe without stamps, missing files)."""
    try:
        _,_,data=_record_from_doc(path,drawing)
    except Exception:
        return None
    sources=data.get('sources')
    if not isinstance(sources,list) or not sources:
        return None
    base=Path(path).resolve().parent
    for source in sources:
        try:
            candidate=(base/source['path']).resolve()
            stamp=_stamp(candidate)
        except Exception:
            return None
        if stamp[2]!=source.get('size') or stamp[3]!=source.get('mtime_ns'):
            return True
    return False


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
    except (ValueError,TypeError,KeyError,AttributeError) as exc:
        raise ValueError('Los datos de regeneración del DXF son inválidos.') from exc
    return (Path(path).resolve().parent/data['master']).resolve(),options,data


def read_record(path):
    import ezdxf
    return _record_from_doc(path,ezdxf.readfile(path))


def _build(prepared,options,target,anchors=None,note_positions=None,progress=None):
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
    counts=[];warnings=list(prepared.warnings)+list(building.warnings);all_boxes=[];origins={}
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
            if name in anchors:
                anchor=anchors[name]
                if len(anchor)!=2 or not all(type(v) in (float,int) and math.isfinite(v) for v in anchor):raise ValueError('Origen de vista inválido.')
                dx,dy=anchor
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
            all_boxes.append(placed);left=placed.extmax.x+gap;bottom=min(bottom,placed.extmin.y)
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
    data={'version':2,'origins':origins,'master':_project_ref(master.path,target),'options':recipe,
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
    before=None;old_doc=None;anchors=None;meta=None;note_positions=None
    if destination.exists():
        if not replace_existing:raise ValueError('El destino ya existe. Usa Actualizar vistas o selecciona otro nombre.')
        before=_stamp(destination);previous=ezdxf.readfile(destination)
        master,_,meta=_record_from_doc(destination,previous)
        if _stamp(destination)!=before:raise ValueError('El DXF de vistas cambió durante la lectura.')
        if not _same_path(master,prepared.document.path):raise ValueError('El archivo de vistas pertenece a otro proyecto.')
        if preserve_manual:
            old_doc=previous
            audit=old_doc.audit()
            # audit() already repairs orphaned placeholders/DIMASSOC left
            # by inserted format blocks; only unfixable errors block.
            if audit.errors:raise ValueError('El DXF anterior requiere reparación. Repara una copia antes de actualizar.')
            if old_doc.units!=prepared.document.doc.units:raise ValueError('Las unidades del maestro cambiaron. Genera un nuevo DXF para evitar mover anotaciones.')
            anchors=meta.get('origins') if meta['version']==2 else None
            if not isinstance(anchors,dict) and meta['version']==2:raise ValueError('Orígenes de vistas inválidos.')
            if anchors:
                from .view_update_2d import section_note_positions
                note_positions=section_note_positions(old_doc)
    elif replace_existing:raise ValueError('El archivo de vistas a actualizar ya no existe.')
    _check_stamps(prepared.stamps)
    output,counts,warnings=_build(prepared,options,destination,anchors,note_positions,progress)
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
