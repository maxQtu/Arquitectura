# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable model-space schedule from placed Architecture plans (XREFs)."""
from .textos import _t
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
import json
import math
from uuid import uuid4

from ezdxf.enums import TextEntityAlignment
from ezdxf.math import Vec2

from core import xrefs
from core.actions import EraseCommand
from core.commands import Command

from . import actions
from .annotations import unit_factor, text_height
from .axis_scene_dxf import read_scene
from .carpentry_catalog import INFO
from .carpentry_doubleclick import command_for_opening
from .dimensions import add_arch_dimension
from .elevation_carpentry import HINGED_SINGLE, Library, override_key
from .facade_elevations import _wall_openings
from .geometry import point2
from .handrails import WIDTH_M
from .intelligent_stairs import unit
from .linework import is_line_opening, line_opening_info
from .opening_levels import resolved_levels
from .plan_blocks import AddPlanBlock
from .railing_curves import Edge
from .railings import PREFIX, APPID as RAILING_APPID, railing_data
from .ramprun import read_ramps
from .roomdetect import _visible
from .stair_railings import POST_WIDTH_M, paths, sides
from .textactions import AddArchitectureTextCommand
from .tools_text import ArchitectureTextTool, ArchitectureTitleTextTool
from .window_shutters import HEIGHT_M as SHUTTER_HEIGHT_M

APPID = 'INGECAD_ARQ_CARPENTRY_MEMORY'
TITLE = 'MEMORIA DE CARPINTERÍA'
SUMMARY_TITLE = 'TABLA RESUMEN'
SUMMARY_MARK = 'summary-v1'
PLAN_LABEL_MARK = 'plan-label-v1'
PLAN_MARK = 'reduced-plan-v1'
PLAN_CAPTION_MARK = 'reduced-plan-caption-v1'
PLAN_SCALE = .4
FAMILIES = {
    'P': 'PUERTAS', 'A': 'ARMARIOS', 'V': 'VENTANAS', 'VT': 'VENTANALES',
    'B': 'BARANDILLAS', 'PM': 'PASAMANOS',
}
BODY = ArchitectureTextTool.text_type
HEADING = ArchitectureTitleTextTool.text_type


def metric(value):
    return round(value, 3)


def decimal(value):
    return f'{value:.2f}'.replace('.', ',')


@dataclass
class Item:
    key: tuple
    label: str
    quantities: Counter = field(default_factory=Counter)
    hands: Counter = field(default_factory=Counter)
    locations: list = field(default_factory=list)
    custom_model: str = ""
    location_signatures: dict = field(default_factory=dict)
    type_name: str = ""

    @property
    def family(self):
        return self.key[0]

    @property
    def linear(self):
        return self.family in ('B','PM')

    @property
    def shutter(self):
        return 'persiana' in self.key[6:]

    @property
    def units(self):
        return sum(self.quantities.values()) if not self.linear else 0

    @property
    def metres(self):
        return math.fsum(self.quantities.values()) if self.linear else 0.


def _remember_location(item,xy,handle,source):
    item.locations.append(xy)
    signature=sha256(repr(source).encode()).hexdigest()
    item.location_signatures.setdefault((handle,xy),set()).add(signature)


def opening_item(items, factor, info, xy, handle, placement=()):
    command = info.get('catalog_command') or command_for_opening(info)
    style = info.get('door_style') if info['kind']=='door' else info.get('window_style')
    factory = INFO.get(command)
    family = {'door':'P', 'window':'V', 'floor':'VT'}.get(factory[4] if factory else info['kind'], 'V')
    if command=='ARCHDOORWARDROBE':
        family = 'A'
    sill,height = resolved_levels(info.get('sill_m'),info.get('height_m'),
                                   command=command,style=style or '',kind=info['kind'])
    key = (family,command or '',style or '',metric(info['width']*factor),metric(height),metric(sill))
    label = factory[1] if factory else FAMILIES[family].capitalize()
    if style=='hinged_wardrobe':
        label='Puerta de armario abatible'
    payload=info.get('custom_model','')
    if payload:
        from .custom_carpentry import model
        import hashlib
        custom=model(payload)
        label=custom['name']
        family={'door':'P','window':'V','floor':'VT'}[custom['group']]
        key=(family,'CUSTOM_'+hashlib.sha256(payload.encode('utf-8')).hexdigest(),style or '',metric(info['width']*factor),metric(height),metric(sill))
    if info['kind']=='window' and info.get('shutter', False):
        key+=('persiana',)
    name=info.get('type_name','')
    if name:
        label=name
        key+=('nombre:'+name.casefold(),)
    item = items.setdefault(key,Item(key,label,custom_model=payload,type_name=name))
    item.quantities[handle] += 1
    _remember_location(item,xy,handle,(handle,tuple(sorted((k,v) for k,v in info.items() if k!='entity')),key,xy,placement))
    if style in HINGED_SINGLE or style=='simple' and family=='P':
        item.hands[info.get('handing',info.get('hinge','left'))] += 1


def linear_item(items, family, style, height, length, xy, handle, source):
    if length<=1e-9 or (family=='B' and style=='peto'):
        return
    key = (family,style,metric(height))
    label = {'cristal':'Cristal','listones':'LISTONES SEPARADORES','torsion':'Vallado simple torsión'}.get(style,'Barrotes') if family=='B' else 'Pasamanos'
    item = items.setdefault(key,Item(key,label))
    item.quantities[handle] += length
    _remember_location(item,xy,handle,(handle,key,xy,length,source))


def developed_paths(runs):
    for points,levels,_ in runs:
        for a,b,(z,top) in zip(points,points[1:],levels):
            yield math.hypot(math.dist(a,b),top-z)


def railing_length(rail, transform, factor):
    length = []
    edges = zip(rail.points,rail.points[1:],rail.bulges or (0.,)*(len(rail.points)-1))
    for a,b,bulge in edges:
        edge = Edge(Vec2(a),Vec2(b),bulge)
        if not bulge:
            length.append(math.dist(transform(a),transform(b)))
            continue
        # Native circular geometry is exact under the usual uniform INSERT.
        x,y = transform((1.,0.)),transform((0.,1.))
        center = transform((0.,0.))
        u,v = tuple(a-b for a,b in zip(x,center)),tuple(a-b for a,b in zip(y,center))
        scale = math.hypot(*u)
        if math.isclose(scale,math.hypot(*v),rel_tol=1e-9) and abs(u[0]*v[0]+u[1]*v[1])<=1e-9*scale**2:
            length.append(edge.length*scale)
        else:
            points = tuple(map(transform,edge.points(max(16,math.ceil(abs(edge.sweep)*128)))))
            length.extend(math.dist(a,b) for a,b in zip(points,points[1:]))
    return math.fsum(length)*factor


def ramp_length(piece, polygon, *, handrail=False, axis=None):
    if getattr(piece,'outline',()):
        from .ramprun import _inset_chain,_station,outline_side_chains
        axis=axis or piece.axis
        rect_width=math.dist(piece.corners[0],piece.corners[3])
        factor=math.dist(*axis)/math.dist(*piece.axis)
        offset=(1.5*WIDTH_M if handrail else min(rect_width*factor*.25,POST_WIDTH_M)/2.)
        side=piece.handrail_side if handrail else piece.railing_side
        chains=outline_side_chains(polygon,*axis)
        total=0.
        for sign in sides(side):
            if sign not in chains:continue
            chain=_inset_chain(chains[sign],sign,offset)
            for a,b in zip(chain,chain[1:]):
                dz=piece.rise_m*(_station(b,*axis)[0]-_station(a,*axis)[0])/math.dist(*axis)
                total+=math.hypot(math.dist(a,b),dz)
        return total
    a,b,c,d = polygon
    width = math.dist(a,d)
    u,v = unit(a,d),unit(b,c)
    offset = min(width/2.,1.5*WIDTH_M) if handrail else min(width*.25,POST_WIDTH_M)/2.
    side = piece.handrail_side if handrail else piece.railing_side
    ratio = 1.
    if piece.grade_percent is not None:
        angle = abs(math.atan2(u[0]*v[1]-u[1]*v[0],u[0]*v[0]+u[1]*v[1]))
        if angle>1e-9:
            ratio = angle/(2*math.sin(angle/2))
    lengths=[]
    for sign in sides(side):
        start,end = (a,b) if sign==-1 else (d,c)
        p = tuple(x-sign*offset*n for x,n in zip(start,u))
        q = tuple(x-sign*offset*n for x,n in zip(end,v))
        lengths.append(math.hypot(math.dist(p,q)*ratio,piece.rise_m))
    return math.fsum(lengths)


def schedule_stairs(document, issues):
    """Include plan-only stairs in addition to old model stair blocks."""
    from .stair_plan import APPID as PLAN, plan_stair_data
    from .intelligent_stairs import APPID as MODEL, stair_from_tags
    for entity in document.doc.modelspace().query('INSERT'):
        if not _visible(document.doc,entity): continue
        block=entity.block()
        if block is None: continue
        rec=block.block_record
        try:
            if rec.has_xdata(PLAN):
                stair,variant,_=plan_stair_data(entity,rec)
                if variant!='arrival':yield stair
            elif rec.has_xdata(MODEL):
                yield stair_from_tags(entity,rec.get_xdata(MODEL))
        except (ValueError,TypeError,ArithmeticError,IndexError,KeyError) as exc:
            issues.append(f'Escalera {entity.dxf.handle}: {exc}')


def spiral_railing_length(stair, factor, rise):
    """Developed length along the same helical centreline used by the stair rail."""
    from .spiral_stairs import landing_sides, landing_rail_normals
    settings=stair.settings
    radius=settings.radius_m+POST_WIDTH_M/2
    ratio=radius/settings.walking_radius_m
    h=rise/settings.steps
    length=math.fsum(math.hypot(step*ratio,h) for step in stair.walking_treads_m(factor))
    if stair.landing:
        for i, side in enumerate(landing_sides(settings,stair.bearing,stair.landing,stair.angles,stair.factor)):
            normals=landing_rail_normals(side,settings.direction,i==0)
            a,b=(stair.point(tuple(x+y*POST_WIDTH_M/(2*stair.factor) for x,y in zip(p,n))) for p,n in zip(side,normals))
            length+=math.dist(a,b)*factor
    return length


def collect(document, handles):
    """Measure source geometry once per selected placement, in physical metres."""
    items,issues = {},[]
    config = {}
    from .facade_setup import assigned_sources, read_level_setup
    from .section_ramps import section_runs
    setup = read_level_setup(document)
    if setup is not None:
        try:
            levels=assigned_sources(document,setup)
            depths=[source.slab_depth_m for source in levels]
            config={source.key:index for index,source in enumerate(levels)}
        except (ValueError,TypeError,ArithmeticError,KeyError,OSError):
            pass
    for handle in handles:
        insert = document.doc.entitydb.get(handle)
        if insert is None or not insert.is_alive or not xrefs.is_xref_insert(insert):
            raise ValueError(_t('La planta {a0} ya no está emplazada.', a0=handle))
        child = xrefs.referenced_for_insert(document,insert)
        if child is None:
            raise ValueError(_t('No se puede leer la planta {a0}.', a0=insert.dxf.name))
        factor = unit_factor(child)
        matrix = insert.matrix44()
        model = child.doc.modelspace()
        def world(p):
            point = matrix.transform((*p[:2],0.))
            return float(point.x),float(point.y)
        scene = read_scene(child.doc)
        for wall in scene.walls:
            layer = child.doc.layers.get(wall.layer) if wall.layer in child.doc.layers else None
            if layer is not None and (layer.is_off() or layer.is_frozen()):
                continue
            for station,info in _wall_openings(scene,wall.wall_id,identify=True):
                xy = tuple(a+(b-a)*station for a,b in zip(wall.start,wall.end))
                opening_item(items,factor,info,world(xy),handle,(wall.wall_id,wall.start,wall.end,tuple(matrix)))
        if scene.corner_openings:
            issues.append(f'{insert.dxf.name}: {len(scene.corner_openings)} carpintería(s) de esquina por revisar.')
        for entity in model.query('INSERT'):
            if not _visible(child.doc,entity):
                continue
            if is_line_opening(entity):
                try:
                    info = line_opening_info(child,entity)
                    opening_item(items,factor,info,world(info['center']),handle,
                                 (entity.dxf.handle,tuple(entity.matrix44()),tuple(matrix)))
                except ValueError:
                    issues.append(f'{insert.dxf.name}: revisar la carpintería {entity.dxf.handle}.')
            if entity.has_xdata(RAILING_APPID) or entity.dxf.name.startswith(PREFIX):
                block = child.doc.blocks.get(entity.dxf.name)
                try:
                    rail = railing_data(entity,block,factor)
                    if rail is not None and rail.kind=='pasamanos':
                        from .railings import read_railings
                        found=tuple(read_railings(model,entity=entity))
                        if found and found[0].profile_m: rail=found[0]
                    if rail is not None:
                        mx = entity.matrix44()
                        def transform(p):
                            v = mx.transform((*p,0.))
                            return v.x,v.y
                        length=(math.fsum(math.hypot(math.dist(a,b)*factor,zb-za)
                                          for (a,b),(za,zb) in zip(
                                              zip(rail.points,rail.points[1:]),
                                              zip(rail.profile_m or (0.,)*len(rail.points),
                                                  (rail.profile_m or (0.,)*len(rail.points))[1:])))
                                if rail.kind=='pasamanos' and rail.profile_m
                                else railing_length(rail,transform,factor))
                        linear_item(items,'PM' if rail.kind=='pasamanos' else 'B',
                                    '' if rail.kind=='pasamanos' else rail.kind,
                                    rail.height_m,length,
                                    world(rail.points[0] if rail.profile_m else transform(rail.points[0])),handle,
                                    (entity.dxf.handle,rail,tuple(mx),tuple(matrix)))
                except (ValueError,TypeError,KeyError,IndexError,ArithmeticError):
                    issues.append(f'{insert.dxf.name}: revisar la barandilla {entity.dxf.handle}.')
        support_source=None
        from .building_defaults import STOREY_HEIGHT_M, DEFAULT_SLAB_M
        index = config.get(handle)
        floor_rise = (levels[index].height_m+depths[index+1] if index is not None and index+1<len(levels)
                      else STOREY_HEIGHT_M+DEFAULT_SLAB_M)
        for stair in schedule_stairs(child, issues):
            if stair.railing_side == stair.handrail_side == 'none':
                continue
            rise = stair.rise_m
            if not (rise or stair.local_rise):
                rise = floor_rise
                if index is None or index+1>=len(levels):
                    issues.append(f'{insert.dxf.name}: longitud de escalera estimada con desnivel {decimal(rise)} m (sin nivel superior).')
            if stair.uses_slab_levels:
                from types import SimpleNamespace
                from .slab_openings import read_openings
                from .slabs import read_slabs
                from .stair_slab_levels import resolve
                if support_source is None:
                    support_source=SimpleNamespace(name=insert.dxf.name,slabs=tuple(read_slabs(child)),
                                                   slab_openings=tuple(read_openings(child)))
                try:
                    stair,_=resolve(support_source,stair,factor,0.,floor_rise=rise)
                except ValueError as exc:
                    issues.append(str(exc))
                    continue
                rise=stair.rise_m
            xy = world(stair.point(stair.route[0][0]))
            signature=(stair.handle,stair.route,stair.flights,tuple(stair.matrix),tuple(matrix),
                       stair.railing_side,stair.handrail_side,stair.landing_pattern,stair.exit_landing_pattern)
            linear_item(items,'B',stair.railing_kind,stair.railing_height_m,
                        math.fsum(developed_paths(paths(stair,factor,0.,rise))),xy,handle,signature)
            linear_item(items,'PM','',stair.railing_height_m,
                        math.fsum(developed_paths(paths(stair,factor,0.,rise,side=stair.handrail_side,
                                                       inset_m=1.5*WIDTH_M))),xy,handle,signature)
        from .spiral_stairs import APPID as SPIRAL, PLAN_APPID as PLAN_SPIRAL, spiral_data
        for entity in model.query('INSERT'):
            if not _visible(child.doc,entity):continue
            block=entity.block()
            if block is None or not any(block.block_record.has_xdata(a) for a in (SPIRAL,PLAN_SPIRAL)):continue
            try:
                stair=spiral_data(child.doc,entity)
                if stair.settings.variant!='arrival' and stair.settings.railing_kind!='none':
                    if index is None or index+1>=len(levels):
                        issues.append(f'{insert.dxf.name}: longitud de caracol estimada con desnivel {decimal(floor_rise)} m (sin nivel superior).')
                    linear_item(items,'B',stair.settings.railing_kind,stair.settings.railing_height_m,
                                spiral_railing_length(stair,factor,floor_rise),world(stair.point((0.,0.))),handle,
                                (entity.dxf.handle,stair.settings,stair.landing,tuple(entity.matrix44()),tuple(matrix)))
            except (ValueError,TypeError,ArithmeticError,KeyError,IndexError) as exc:
                issues.append(f'Escalera de caracol {entity.dxf.handle}: {exc}')
        for ramp in read_ramps(child,exclude_arrival=True):
            pieces = (tuple(piece for piece,*_ in section_runs((ramp,),levels,depths,config[handle],0.))
                      if handle in config else getattr(ramp,'pieces',(ramp,)))
            totals = [[],[]]
            for piece in pieces:
                poly = tuple(tuple(v*factor for v in p) for p in piece.footprint)
                axis = tuple(tuple(v*factor for v in p) for p in piece.axis)
                totals[0].append(ramp_length(piece,poly,axis=axis))
                totals[1].append(ramp_length(piece,poly,handrail=True,axis=axis))
            first = pieces[0]
            xy = world(first.corners[0])
            signature=(pieces,tuple(matrix))
            linear_item(items,'B',first.railing_kind,first.railing_height_m,math.fsum(totals[0]),xy,handle,signature)
            linear_item(items,'PM','',first.railing_height_m,math.fsum(totals[1]),xy,handle,signature)
    return items,issues


def codes_for(items, previous):
    codes = dict(previous)
    for family in FAMILIES:
        used = {code for key,code in codes.items() if key[0]==family}
        number = 1
        for key in sorted(key for key in items if key[0]==family and key not in codes):
            while f'{family}{number:02}' in used:
                number += 1
            code = f'{family}{number:02}'
            codes[key] = code
            used.add(code)
    return codes


def plan_codes(items,codes,*,handle=None):
    labels=defaultdict(set)
    signatures=defaultdict(set)
    for item in items.values():
        code=codes[item.key]
        if handle is None:
            for point in item.locations:
                labels[point].add(code)
        for (reference,point),keys in item.location_signatures.items():
            if handle is None or reference==handle:
                labels[point].add(code)
                signatures[point].update(keys)
    for point,values in labels.items():
        caption=' / '.join(sorted(values))
        keys=sorted(signatures[point])
        yield point,caption,sha256(repr((caption,keys)).encode()).hexdigest() if keys else None


def moved_plan_code_positions(members):
    positions={}
    for entity in members:
        tags=read_member(entity)
        if (entity.dxftype()=='MTEXT' and tags and tags[2:3]==[(1000,PLAN_LABEL_MARK)]
                and tuple(tag.code for tag in tags[2:])==(1000,1000,1040,1040)):
            position=point2(entity.dxf.insert)
            default=(tags[4].value,tags[5].value)
            if math.dist(position,default)>1e-8:positions[tags[3].value]=position
    return positions


def plan_display_names(document, handles, custom=None):
    """Nombre visible de cada planta en tabla y rótulo reducido.

    Por defecto manda el nombre del nivel si hay configuración de
    niveles; si no, el de la referencia emplazada. El nombre que
    Alfonso escriba (P. baja, Sótano…) manda sobre ambos y viaja
    guardado en los datos de la memoria.
    """
    from .facade_setup import read_level_setup, reference_choices
    names = {handle:name for name,handle in reference_choices(document)}
    setup = read_level_setup(document)
    if setup:
        for i,handle in enumerate(setup.reference_handles):
            if handle in names:
                names[handle]=setup.level_name(i)
    for handle,name in (custom or {}).items():
        if isinstance(name,str) and name.strip():
            names[handle]=name.strip()
    return {handle:names.get(handle) or handle for handle in handles}


def summary_rows(document, handles, items, codes, plan_names=None):
    from .facade_setup import read_level_setup

    names = plan_display_names(document, handles, plan_names)
    setup = read_level_setup(document)
    floor_order = setup.reference_handles if setup else ()
    ordered = tuple(dict.fromkeys(handle for handle in (*floor_order,*handles) if handle in handles))
    headings = [names[handle] for handle in ordered]
    rows = [('TIPO',*headings,'TOTAL')]
    for family in FAMILIES:
        group = sorted((item for item in items.values() if item.family==family),
                       key=lambda item: int(codes[item.key][len(family):]))
        for item in group:
            values = [item.quantities[handle] for handle in ordered]
            if item.linear:
                cells = [f'{decimal(value)} m' for value in (*values,item.metres)]
            else:
                cells = [str(value) for value in (*values,item.units)]
            rows.append((codes[item.key],*cells))
    return rows


def draw_summary(rows, x, y, body, heading, text, lines):
    widths = [max(8., 2.+.85*max(map(len,column)))*body for column in zip(*rows)]
    columns = [x]
    for width in widths:
        columns.append(columns[-1]+width)
    right = columns[-1]
    top = y
    y -= heading+1.2*body
    text(((x+right)/2.,(top+y)/2.),SUMMARY_TITLE,HEADING,centered=True)
    lines.extend((((x,top),(right,top)),((x,y),(right,y))))
    grid_top = y
    for row in rows:
        for left,right_edge,caption in zip(columns,columns[1:],row):
            text(((left+right_edge)/2.,y-1.05*body),caption,centered=True)
        y -= 2.1*body
        lines.append(((x,y),(right,y)))
    lines.extend((((x,top),(x,y)),((right,top),(right,y))))
    lines.extend(((edge,grid_top),(edge,y)) for edge in columns[1:-1])
    return y


def outline(width,height):
    points=((0.,0.),(width,0.),(width,height),(0.,height))
    return tuple(zip(points,points[1:]+points[:1]))


def symbol(item,library,width,height,factor):
    if item.family in ('B','PM'):
        lo = .06/factor
        cap = .04/factor
        if item.family=='PM':
            # Square-profile strip with simple anchor ticks below it.
            result=list(((a,b+height-cap),(c,d+height-cap))
                         for (a,b),(c,d) in outline(width,cap))
            for i in range(1,6):
                x=i*width/6
                result.append(((x,height-cap),(x,height-cap-.12/factor)))
            return tuple(result)
        if item.key[1]=="listones":
            return tuple(((a+x,b),(c+x,d)) for x in (i*.10/factor for i in range(20))
                         for (a,b),(c,d) in outline(.03/factor,height))
        result=list(outline(width,height))
        if item.key[1]=='torsion':
            from .railings import mesh_segments,TORSION_MESH_M
            result.extend(mesh_segments(0.,width,lo,height-cap,TORSION_MESH_M/factor))
        else:
            result.extend((((0.,lo),(width,lo)),((0.,height-cap),(width,height-cap))))
        if item.key[1]=='tipo':
            result.extend(((i*width/20,lo),(i*width/20,height-cap)) for i in range(1,20))
        return result
    if item.custom_model:
        from .custom_carpentry import placement
        return placement(item.custom_model,0.,0.,width,height).segments()
    _,command,style,*_ = item.key
    from .carpentry_models import VANO_COMMAND, VANO_STYLE
    if command == VANO_COMMAND or style == VANO_STYLE:
        return outline(width,height)
    if style == 'swing_glass':
        result=list(outline(width,height))
        x=width-.10/factor;y=0.;dash=height/28
        while y < height-1e-9:
            result.append(((x,y),(x,min(height,y+dash))));y+=2*dash
        hx=.08/factor;hw=.015/factor;hz0=height*.42;hz1=height*.54
        result.extend((((hx-hw,hz0),(hx+hw,hz0)),((hx+hw,hz0),(hx+hw,hz1)),
                       ((hx+hw,hz1),(hx-hw,hz1)),((hx-hw,hz1),(hx-hw,hz0))))
        return result
    placement = library.place(command,0.,0.,width,height,1/factor,type_name=item.type_name)
    if placement is not None:
        return placement.segments()
    inset = min(.05/factor,width/6,height/6)
    result=list(outline(width,height))
    result.extend(((a+inset,b+inset),(c+inset,d+inset))
                  for (a,b),(c,d) in outline(width-2*inset,height-2*inset))
    if 'triple' in style:
        divisions=(1/3,2/3)
    elif 'double' in style or 'wardrobe' in style:
        divisions=(.5,)
    else:
        divisions=()
    for fraction in divisions:
        x=width*fraction
        result.append(((x,inset),(x,height-inset)))
    if style in HINGED_SINGLE:
        result.extend((((inset,inset),(width-inset,height/2)),
                       ((width-inset,height/2),(inset,height-inset))))
    return result


def leaf_fractions(item):
    """Leaf width fractions for the schedule dimension chain (doors)."""
    if item.family not in ('P','A') or item.custom_model:
        return ()
    style=str(item.key[2])
    if 'triple' in style:
        return (0.,1/3,2/3,1.)
    if style=='entrance_fixed':
        return (0.,.65,1.)
    if 'double' in style or 'wardrobe' in style or 'sliding' in style:
        return (0.,.5,1.)
    return (0.,1.)

class Schedule(Command):
    name = 'Memoria de Carpintería'
    needs_regen = True
    touches_blocks = True

    def __init__(self,document,handles,origin,items,issues,*,labels=True,previous=None,ident=None,
                 mode='manual',source_signature=None,summary_position=None,source_document=None,
                 reduced_plans=False,plan_names=None):
        actions._check_modelspace(document)
        self.drawing = document.doc
        self.origin = point2(origin)
        self.ident = ident or uuid4().hex
        self.verify_sources = source_signature is not None
        self.old = EraseCommand(previous[0]) if previous else None
        self.items = items
        self.codes = codes_for(items,previous[1] if previous else {})
        self.plan_names={handle:name.strip() for handle,name in (plan_names or {}).items()
                         if handle in handles and isinstance(name,str) and name.strip()}
        self.data = {'sources':list(handles),'labels':labels,'labels_explicit':True,
                     'codes':list(self.codes.items()),'mode':mode,'signature':source_signature,
                     'plan_names':self.plan_names}
        self.steps = []
        self.lines = []
        self.shutter_labels = []
        self.summary = None
        self.created=[]
        self.applied=False
        factor=unit_factor(document)
        body=text_height(document,text_type=BODY)
        heading=text_height(document,text_type=HEADING)
        x,y=self.origin
        gap=3*body
        pitch=max(5./factor,30*body)
        library=Library()
        self.plan_label_keys={}
        self.handles=tuple(handles)
        self.reduced_plans=reduced_plans
        self._body,self._heading,self._factor=body,heading,factor
        self.plan_entity_tags={}
        self.previous_plan_positions={}
        if previous:
            for entity in previous[0]:
                tags=read_member(entity)
                if tags and len(tags)>=4 and tags[2].value in (PLAN_MARK,PLAN_CAPTION_MARK):
                    self.previous_plan_positions[(tags[2].value,tags[3].value)]=point2(entity.dxf.insert)
        positions=moved_plan_code_positions(previous[0]) if previous else {}
        self._plan_code_positions=positions
        def text(point,caption,role=BODY):
            command = AddArchitectureTextCommand(document,point,caption,text_type=role)
            self.steps.append(command)
            return command
        def dim(a,b,location,mode):
            self.steps.append(add_arch_dimension(document,a,b,location,mode=mode))
        text((x,y),TITLE,HEADING)
        y-=heading+gap
        for family,caption in FAMILIES.items():
            group=sorted((item for item in items.values() if item.family==family),key=lambda i:self.codes[i.key])
            if not group:
                continue
            text((x,y),caption,HEADING)
            y-=heading+gap
            for start in range(0,len(group),4):
                row=group[start:start+4]
                heights=[(item.key[2] if item.linear else
                          item.key[4]+item.key[5]+(SHUTTER_HEIGHT_M if item.shutter else 0.))/factor
                          for item in row]
                floor=y-max(heights)-gap
                left=x
                for item in row:
                    code=self.codes[item.key]
                    if family in ('B','PM'):
                        width,height,sill=2./factor,item.key[2]/factor,0.
                    else:
                        width,height,sill=(v/factor for v in item.key[3:6])
                    bottom=floor+sill
                    top=bottom+height
                    strokes=tuple(symbol(item,library,width,height,factor))
                    head=top
                    if item.shutter:
                        box_height=SHUTTER_HEIGHT_M/factor
                        head+=box_height
                        frame_edges={frozenset((a,b)) for a,b in strokes}
                        box=(((ax,ay+height),(bx,by+height))
                             for (ax,ay),(bx,by) in outline(width,box_height))
                        strokes+=tuple((a,b) for a,b in box if frozenset((a,b)) not in frame_edges)
                        self.shutter_labels.append(((left+width/2,top+box_height/2),
                                                    min(body,.60*box_height,width/6)))
                    self.lines.extend(((a[0]+left,a[1]+bottom),(b[0]+left,b[1]+bottom))
                                      for a,b in strokes)
                    if family not in ('B','PM'):
                        dim((left,head),(left+width,head),(left,head+1.5*body),'horizontal')
                    dim((left+width,bottom),(left+width,top),(left+width+1.6*body,top),'vertical')
                    if sill:
                        self.lines.append(((left,floor),(left+width,floor)))
                        dim((left+width,floor),(left+width,bottom),(left+width+1.6*body,floor),'vertical')
                    total=f'{item.units} ud.' if item.units==1 else f'{item.units} uds.'
                    if family in ('B','PM'):
                        total=f'{decimal(item.metres)} m lineales'
                    text((left,floor-2*body),f'{code} · {total}')
                    text((left,floor-3.5*body),item.label)
                    if item.hands and (len(item.hands)>1 or 'right' in item.hands):
                        description=' + '.join(f'{item.hands[side]} {label}' for side,label in
                                               (('left','izq.'),('right','der.')) if item.hands[side])
                        text((left,floor-5*body),description)
                    left+=max(pitch,width+6*body)
                y=floor-8*body
        if items:
            rows = summary_rows(source_document or document,handles,items,self.codes,self.plan_names)
            summary_lines=[]
            summary_texts=[]
            def summary_text(point,caption,role=BODY,*,centered=True):
                summary_texts.append((caption,point,heading if role==HEADING else body))
            bottom=draw_summary(rows,0.,0.,body,heading,summary_text,summary_lines)
            self.summary_offset=(x-self.origin[0],y-self.origin[1])
            layer,color=actions.LAYERS['door']
            self.summary=AddPlanBlock(
                document,name=SUMMARY_TITLE,prefix='ARQ_RESUMEN_CARPINTERIA_',layer=layer,color=color,
                origin=summary_position if summary_position is not None else (x,y),
                lines=((a,b,{'layer':'0','color':0}) for a,b in summary_lines),texts=summary_texts,
            )
            y+=bottom-gap
        elevation_labels={override_key(item.key[1],item.type_name):item.label
                          for item in items.values() if not item.linear and not item.custom_model}
        issues=(*issues,*(f'Alzado de {elevation_labels.get(key,INFO[key][1] if key in INFO else key)}: {message}'
                          for key,message in library.warnings.items()))
        if issues:
            text((x,y),'ELEMENTOS POR REVISAR',HEADING)
            for issue in issues:
                y-=2.5*body
                text((x,y),issue)
        # Con plantas reducidas (memoria en el maestro) los códigos van
        # solo dentro de las reducidas, nunca sobre las plantas
        # emplazadas; los ya puestos se retiran al actualizar porque
        # son miembros de la memoria anterior.
        for (px,py),caption,key in plan_codes(items,self.codes) if labels and not reduced_plans else ():
            default=(px+body,py+body)
            command=text(positions.get(key,default),caption,BODY)
            if key is not None:self.plan_label_keys[command]=(key,default)
        actions._check_layers(document,('door','label'))

    def _reduced_plan_rect(self,source,source_insert,outer):
        """Caja real de la planta reducida, en coordenadas del bloque.

        La caja de la referencia externa no vale: sin cargar, ezdxf no
        ve su contenido y solo mide los códigos, así que la siguiente
        planta se montaba sobre esta. Se mide la planta de origen, se
        pasa por la matriz de su emplazamiento y por la escala 0,4, y
        se une con lo que sí se ve del bloque (códigos y guías).
        """
        from ezdxf import bbox
        rects=[]
        outer_bounds=bbox.extents((outer,))
        if outer_bounds.has_data:
            rects.append((outer_bounds.extmin.x,outer_bounds.extmin.y,
                          outer_bounds.extmax.x,outer_bounds.extmax.y))
        visible=[e for e in source.doc.modelspace() if _visible(source.doc,e)]
        source_bounds=bbox.extents(visible,fast=True) if visible else None
        if source_bounds is not None and source_bounds.has_data:
            matrix=source_insert.matrix44()
            corners=[(source_bounds.extmin.x,source_bounds.extmin.y),
                     (source_bounds.extmax.x,source_bounds.extmin.y),
                     (source_bounds.extmax.x,source_bounds.extmax.y),
                     (source_bounds.extmin.x,source_bounds.extmax.y)]
            points=[tuple(matrix.transform((*point,0.)))[:2] for point in corners]
            rects.append((PLAN_SCALE*min(x for x,y in points),
                          PLAN_SCALE*min(y for x,y in points),
                          PLAN_SCALE*max(x for x,y in points),
                          PLAN_SCALE*max(y for x,y in points)))
        if not rects:
            return None
        return (min(r[0] for r in rects),min(r[1] for r in rects),
                max(r[2] for r in rects),max(r[3] for r in rects))

    def _add_reduced_plans(self,document,space):
        """Plantas reducidas junto a la memoria, como en el DXF aparte.

        Cada planta emplazada se copia como bloque a escala 0,4 a la
        derecha de la tabla, con su rótulo y los códigos de carpintería
        dentro —solo dentro, no sobre las emplazadas—, igual que en la
        memoria exportada. Van marcadas como miembros de la memoria:
        al actualizar se regeneran sin duplicar, conservan la posición
        si Alfonso las movió y ninguna se monta sobre la anterior,
        tampoco las que ya venían montadas de una generación anterior.
        """
        from ezdxf import bbox
        from .carpentry_sheet_labels import add_plan_codes
        names=plan_display_names(document,self.handles,self.plan_names)
        label_entities={id(command.entity) for command in self.plan_label_keys}
        table=[e for e in self.created if id(e) not in label_entities]
        bounds=bbox.extents(table)
        body,heading,factor=self._body,self._heading,self._factor
        gap=max(1./factor,5*heading)
        left=bounds.extmax.x+gap if bounds.has_data else self.origin[0]
        top=bounds.extmax.y if bounds.has_data else self.origin[1]
        style=self.created[0].dxf.style
        label_layer=actions.LAYERS['label'][0]
        added=[]
        placed=[]  # cajas ya ocupadas (rótulo + planta), sin solapar
        def overlaps(rect):
            return any(rect[0]<other[2] and other[0]<rect[2]
                       and rect[1]<other[3] and other[1]<rect[3]
                       for other in placed)
        try:
            for index,handle in enumerate(self.handles,1):
                source_insert=self.drawing.entitydb.get(handle)
                if source_insert is None:
                    raise ValueError('La planta ya no está emplazada en el maestro.')
                source=xrefs.referenced_for_insert(document,source_insert)
                if source is None:
                    raise ValueError(f"No se pudo leer la planta {names.get(handle,handle)}.")
                block_name=f'ARQ_PLANTA_{self.ident[:8]}_{index:02d}'
                if block_name in self.drawing.blocks:
                    block=self.drawing.blocks.get(block_name)
                    for entity in list(block):
                        block.delete_entity(entity)
                else:
                    block=self.drawing.blocks.new(block_name)
                block.add_blockref(source_insert.dxf.name,source_insert.dxf.insert,dxfattribs={
                    'xscale':source_insert.dxf.xscale,'yscale':source_insert.dxf.yscale,
                    'zscale':source_insert.dxf.zscale,'rotation':source_insert.dxf.rotation})
                if self.data['labels']:
                    add_plan_codes(block,source,source_insert.matrix44(),
                                   plan_codes(self.items,self.codes,handle=handle),
                                   self._plan_code_positions,
                                   height=2*body,style=style,layer=label_layer)
                outer=space.add_blockref(block_name,(0.,0.),dxfattribs={
                    'xscale':PLAN_SCALE,'yscale':PLAN_SCALE,'zscale':PLAN_SCALE})
                added.append(outer)
                rect=self._reduced_plan_rect(source,source_insert,outer)
                if rect is None:
                    raise ValueError(f"No se pudo encuadrar la planta {names.get(handle,handle)}.")
                add_reduced_plan_frame(block,rect,label_layer)
                width,height=rect[2]-rect[0],rect[3]-rect[1]
                caption=space.add_text(f"{names.get(handle,source_insert.dxf.name)}",
                                       dxfattribs={'height':heading,'style':style,'layer':label_layer})
                added.append(caption)
                previous_plan=self.previous_plan_positions.get((PLAN_MARK,index))
                previous_caption=self.previous_plan_positions.get((PLAN_CAPTION_MARK,index))
                # Posición anterior solo si la pareja entera cabe sin
                # montarse sobre lo ya colocado; si venía montada, se
                # recoloca en la columna como una generación nueva.
                if previous_plan is not None and previous_caption is not None:
                    moved=(previous_plan[0]+rect[0],
                           min(previous_plan[1]+rect[1],previous_caption[1]),
                           previous_plan[0]+rect[2],
                           max(previous_plan[1]+rect[3],previous_caption[1]+heading))
                    if not overlaps(moved):
                        caption.set_placement(previous_caption)
                        outer.translate(previous_plan[0],previous_plan[1],0.)
                        placed.append(moved)
                        top=min(top,moved[1]-gap)
                        self.plan_entity_tags[outer]=((1000,PLAN_MARK),(1070,index))
                        self.plan_entity_tags[caption]=((1000,PLAN_CAPTION_MARK),(1070,index))
                        continue
                while True:
                    candidate=(left,top-2*heading-height,left+width,top)
                    if not overlaps(candidate):
                        break
                    top=min(other[1] for other in placed
                            if candidate[0]<other[2] and other[0]<candidate[2]
                            and candidate[1]<other[3] and other[1]<candidate[3])-gap
                caption.set_placement((left,top-heading))
                outer.translate(left-rect[0],top-2*heading-rect[3],0.)
                placed.append(candidate)
                top=candidate[1]-gap
                self.plan_entity_tags[outer]=((1000,PLAN_MARK),(1070,index))
                self.plan_entity_tags[caption]=((1000,PLAN_CAPTION_MARK),(1070,index))
        except Exception:
            for entity in added:
                if entity.dxf.get('owner')==space.block_record_handle:
                    space.delete_entity(entity)
            raise
        self.created.extend(added)

    def do(self,document):
        if document.doc is not self.drawing or self.applied:
            raise ValueError('La memoria pertenece a otro dibujo o ya está insertada.')
        if self.verify_sources:
            from .linked_schedules import signature
            if signature(document,self.data['sources'])!=self.data['signature']:
                raise ValueError('Las plantas cambiaron durante la preparación de la memoria. Vuelve a actualizar.')
        space=self.space(document)
        dirty,revision=document.dirty,document.revision
        layer,color=actions.LAYERS['door']
        new_layer=layer not in self.drawing.layers
        new_appid=APPID not in self.drawing.appids
        done=[]
        plan_tags={}
        try:
            if new_layer:
                self.drawing.layers.new(layer,dxfattribs={
                    'color':color,'lineweight':actions.LAYER_LINEWEIGHTS[layer]})
            if new_appid:
                self.drawing.appids.new(APPID)
            for command in self.steps:
                command.do(document)
                done.append(command)
                entity=command.entity if isinstance(command,AddArchitectureTextCommand) else command.dim
                self.created.append(entity)
                if command in self.plan_label_keys:
                    key,base=self.plan_label_keys[command]
                    plan_tags[entity]=((1000,PLAN_LABEL_MARK),(1000,key),(1040,base[0]),(1040,base[1]))
            for a,b in self.lines:
                if math.dist(a,b)>1e-10:
                    self.created.append(space.add_line(a,b,dxfattribs={'layer':layer}))
            for point,height in self.shutter_labels:
                label=space.add_text('Persiana',dxfattribs={
                    'layer':layer,'style':self.created[0].dxf.style,'height':height})
                self.created.append(label)
                label.set_placement(point,align=TextEntityAlignment.MIDDLE_CENTER)
            if self.summary is not None:
                self.summary.do(document)
                self.created.append(self.summary.entity)
            if self.reduced_plans:
                self._add_reduced_plans(document,space)
            for index,entity in enumerate(self.created):
                tags=[(1000,self.ident),(1005,entity.dxf.handle)]
                if index==0:
                    data=json.dumps(self.data,ensure_ascii=True,separators=(',',':'))
                    tags.extend((1000,data[i:i+240]) for i in range(0,len(data),240))
                elif self.summary is not None and entity is self.summary.entity:
                    tags.extend(((1000,SUMMARY_MARK),*((1040,value) for value in self.summary_offset)))
                elif entity in plan_tags:
                    tags.extend(plan_tags[entity])
                elif entity in self.plan_entity_tags:
                    tags.extend(self.plan_entity_tags[entity])
                entity.set_xdata(APPID,tags)
            if self.old:
                self.old.do(document)
        except Exception:
            if self.summary is not None and self.summary.applied:
                self.summary.undo(document)
                self.created.pop()
            for entity in reversed(self.created[len(done):]):
                space.delete_entity(entity)
            for command in reversed(done):
                command.undo(document)
            self.created.clear()
            if new_layer:
                self.drawing.layers.remove(layer)
            if new_appid:
                self.drawing.appids.remove(APPID)
            document.dirty,document.revision=dirty,revision
            raise
        self.applied=True
        self.verify_sources=False
        document.dirty=True

    def undo(self,document):
        space=self.space(document)
        if self.summary is not None:
            self.summary.undo(document)
            self.created.pop()
        for entity in reversed(self.created[len(self.steps):]):
            space.delete_entity(entity)
        for command in reversed(self.steps):
            command.undo(document)
        if self.old:
            self.old.undo(document)
        self.created.clear()
        self.applied=False
        document.dirty=True


def add_reduced_plan_frame(block,rect,layer):
    """Marco real de la planta reducida, en coordenadas del bloque.

    Sin códigos (cubierta sin carpinterías) el bloque solo contiene la
    referencia externa, cuya definición está vacía en el maestro: sin
    geometría propia no tiene caja y no se puede seleccionar ni borrar.
    El marco en color 8 le da caja y borde donde clicar; rect viene en
    coordenadas de la reducida ya escalada (×0,4).
    """
    x0,y0,x1,y1=(value/PLAN_SCALE for value in rect)
    for a,b in outline(x1-x0,y1-y0):
        block.add_line((a[0]+x0,a[1]+y0),(b[0]+x0,b[1]+y0),
                       dxfattribs={'layer':layer,'color':8})


def clean_orphan_reduced_plans(document):
    """Retira reducidas cuya memoria ya no existe en el dibujo.

    Alfonso borró una memoria entera y la reducida de la cubierta se
    quedó sin poder seleccionarse (dev.134, sin marco ni códigos). Si
    el título de su memoria ya no está, la reducida y su rótulo son
    restos generados: se limpian al abrir. Lo manual no lleva marca.
    """
    space=document.doc.modelspace()
    members=[(entity,tags) for entity in space
             if (tags:=read_member(entity)) and len(tags)>=3] \
        if APPID in document.doc.appids else []
    titles=set()
    for entity,tags in members:
        if entity.dxftype()!='MTEXT':
            continue
        try:
            data=title_data(tags)
        except (ValueError,TypeError,AttributeError):
            continue
        if isinstance(data.get('sources'),list) and data['sources']:
            titles.add(tags[0].value)
    orphans=[entity for entity,tags in members
             if tags[0].value not in titles
             and tags[2].value in (PLAN_MARK,PLAN_CAPTION_MARK)]
    for entity in orphans:
        space.delete_entity(entity)
    # Rótulos de generaciones anteriores: «Nivel 1 · ×0,4» pasa a
    # «Nivel 1» al abrir (dev.136), en el maestro y en el DXF aparte
    # (marca SHEET_APPID de carpentry_sheet, literal para no importar).
    changed=0
    captions=[entity for entity,tags in members
              if entity.is_alive and tags[2].value==PLAN_CAPTION_MARK]
    for entity in space:
        if entity.has_xdata('INGECAD_ARCH_CARPENTRY_SHEET'):
            tags=entity.get_xdata('INGECAD_ARCH_CARPENTRY_SHEET')
            if len(tags)==2 and tags[0].value=='caption':
                captions.append(entity)
    for entity in captions:
        text=getattr(entity.dxf,'text','')
        if text.endswith(' · ×0,4'):
            entity.dxf.text=text[:-len(' · ×0,4')]
            changed+=1
    return len(orphans)+changed


def read_member(entity):
    if not entity.has_xdata(APPID):
        return None
    tags=entity.get_xdata(APPID)
    return tags if len(tags)>=2 and tags[1].value==entity.dxf.handle else None


def summary_position(title,members):
    """Keep the offset of a moved summary, including pre-block tables."""
    origin=point2(title.dxf.insert)
    for entity in members:
        if entity.dxftype()!='INSERT':
            continue
        tags=read_member(entity)[2:]
        if len(tags)==3 and tags[0]==(1000,SUMMARY_MARK) and all(t.code==1040 for t in tags[1:]):
            position=point2(entity.dxf.insert)
            default=(origin[0]+tags[1].value,origin[1]+tags[2].value)
            return position if math.dist(position,default)>1e-8 else None

    caption=next((e for e in members if e.dxftype()=='MTEXT' and e.text==SUMMARY_TITLE),None)
    if caption is None:
        return None
    x,y=point2(caption.dxf.insert)
    candidates=[]
    for entity in members:
        if entity.dxftype()!='LINE':
            continue
        a,b=entity.dxf.start,entity.dxf.end
        if (abs(a.y-b.y)<1e-8 and abs((a.x+b.x)/2-x)<1e-8
                and 0.<a.y-y<=2.*caption.dxf.char_height):
            candidates.append((a.y-y,min(a.x,b.x),a.y))
    if candidates:
        _,left,top=min(candidates)
        return left,top


def title_data(tags):
    return json.loads(''.join(tag.value for tag in tags[2:]))
