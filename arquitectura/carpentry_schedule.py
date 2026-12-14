# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable model-space schedule from placed Architecture plans (XREFs)."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import json
import math
from uuid import uuid4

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
from .elevation_carpentry import HINGED_SINGLE, Library
from .facade_elevations import _wall_openings
from .geometry import point2
from .handrails import WIDTH_M
from .intelligent_stairs import unit
from .linework import is_line_opening, line_opening_info
from .opening_levels import resolved_levels
from .railing_curves import Edge
from .railings import PREFIX, APPID as RAILING_APPID, railing_data
from .ramprun import read_ramps
from .roomdetect import _visible
from .stair_railings import POST_WIDTH_M, paths, sides
from .textactions import AddArchitectureTextCommand
from .tools_text import ArchitectureTextTool, ArchitectureTitleTextTool

APPID = 'INGECAD_ARQ_CARPENTRY_MEMORY'
TITLE = 'MEMORIA DE CARPINTERÍA'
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

    @property
    def family(self):
        return self.key[0]

    @property
    def linear(self):
        return self.family in ('B','PM')

    @property
    def units(self):
        return sum(self.quantities.values()) if not self.linear else 0

    @property
    def metres(self):
        return math.fsum(self.quantities.values()) if self.linear else 0.


def opening_item(items, factor, info, xy, handle):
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
    item = items.setdefault(key,Item(key,label,custom_model=payload))
    item.quantities[handle] += 1
    item.locations.append(xy)
    if style in HINGED_SINGLE or style=='simple' and family=='P':
        item.hands[info.get('handing',info.get('hinge','left'))] += 1


def linear_item(items, family, style, height, length, xy, handle):
    if length<=1e-9 or (family=='B' and style=='peto'):
        return
    key = (family,style,metric(height))
    label = {'cristal':'Cristal','listones':'LISTONES SEPARADORES'}.get(style,'Barrotes') if family=='B' else 'Pasamanos'
    item = items.setdefault(key,Item(key,label))
    item.quantities[handle] += length
    item.locations.append(xy)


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


def ramp_length(piece, polygon, *, handrail=False):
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
            raise ValueError(f'La planta {handle} ya no está emplazada.')
        child = xrefs.referenced_for_insert(document,insert)
        if child is None:
            raise ValueError(f'No se puede leer la planta {insert.dxf.name}.')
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
            for station,info in _wall_openings(scene,wall.wall_id):
                xy = tuple(a+(b-a)*station for a,b in zip(wall.start,wall.end))
                opening_item(items,factor,info,world(xy),handle)
        if scene.corner_openings:
            issues.append(f'{insert.dxf.name}: {len(scene.corner_openings)} carpintería(s) de esquina por revisar.')
        for entity in model.query('INSERT'):
            if not _visible(child.doc,entity):
                continue
            if is_line_opening(entity):
                try:
                    info = line_opening_info(child,entity)
                    opening_item(items,factor,info,world(info['center']),handle)
                except ValueError:
                    issues.append(f'{insert.dxf.name}: revisar la carpintería {entity.dxf.handle}.')
            if entity.has_xdata(RAILING_APPID) or entity.dxf.name.startswith(PREFIX):
                block = child.doc.blocks.get(entity.dxf.name)
                try:
                    rail = railing_data(entity,block,factor)
                    if rail is not None:
                        mx = entity.matrix44()
                        def transform(p):
                            v = mx.transform((*p,0.))
                            return v.x,v.y
                        linear_item(items,'B',rail.kind,rail.height_m,railing_length(rail,transform,factor),
                                    world(transform(rail.points[0])),handle)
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
            linear_item(items,'B',stair.railing_kind,stair.railing_height_m,
                        math.fsum(developed_paths(paths(stair,factor,0.,rise))),xy,handle)
            linear_item(items,'PM','',stair.railing_height_m,
                        math.fsum(developed_paths(paths(stair,factor,0.,rise,side=stair.handrail_side,
                                                       inset_m=1.5*WIDTH_M))),xy,handle)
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
                                spiral_railing_length(stair,factor,floor_rise),world(stair.point((0.,0.))),handle)
            except (ValueError,TypeError,ArithmeticError,KeyError,IndexError) as exc:
                issues.append(f'Escalera de caracol {entity.dxf.handle}: {exc}')
        for ramp in read_ramps(child,exclude_arrival=True):
            pieces = (tuple(piece for piece,*_ in section_runs((ramp,),levels,depths,config[handle],0.))
                      if handle in config else getattr(ramp,'pieces',(ramp,)))
            totals = [[],[]]
            for piece in pieces:
                poly = tuple(tuple(v*factor for v in p) for p in piece.corners)
                totals[0].append(ramp_length(piece,poly))
                totals[1].append(ramp_length(piece,poly,handrail=True))
            first = pieces[0]
            xy = world(first.corners[0])
            linear_item(items,'B',first.railing_kind,first.railing_height_m,math.fsum(totals[0]),xy,handle)
            linear_item(items,'PM','',first.railing_height_m,math.fsum(totals[1]),xy,handle)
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


def summary_rows(document, handles, items, codes):
    from .facade_setup import read_level_setup, reference_choices

    names = {handle:name for name,handle in reference_choices(document)}
    setup = read_level_setup(document)
    floor_order = setup.reference_handles if setup else ()
    ordered = tuple(dict.fromkeys(handle for handle in (*floor_order,*handles) if handle in handles))
    headings = [names.get(handle) or document.doc.entitydb[handle].dxf.name for handle in ordered]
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
    text(((x+right)/2.,(top+y)/2.),'TABLA RESUMEN',HEADING,centered=True)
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
            return tuple(((a,b+height-cap),(c,d+height-cap))
                         for (a,b),(c,d) in outline(width,cap))
        if item.key[1]=="listones":
            return tuple(((a+x,b),(c+x,d)) for x in (i*.10/factor for i in range(20))
                         for (a,b),(c,d) in outline(.03/factor,height))
        result=list(outline(width,height))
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
    placement = library.place(command,0.,0.,width,height,1/factor)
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


class Schedule(Command):
    name = 'Memoria de Carpintería'
    needs_regen = True
    touches_blocks = True

    def __init__(self,document,handles,origin,items,issues,*,labels=True,previous=None,ident=None,
                 mode='manual',source_signature=None):
        actions._check_modelspace(document)
        self.drawing = document.doc
        self.origin = point2(origin)
        self.ident = ident or uuid4().hex
        self.verify_sources = source_signature is not None
        self.old = EraseCommand(previous[0]) if previous else None
        self.items = items
        self.codes = codes_for(items,previous[1] if previous else {})
        self.data = {'sources':list(handles),'labels':labels,'labels_explicit':True,
                     'codes':list(self.codes.items()),'mode':mode,'signature':source_signature}
        self.steps = []
        self.centered_text = set()
        self.lines = []
        self.created=[]
        self.applied=False
        factor=unit_factor(document)
        body=text_height(document,text_type=BODY)
        heading=text_height(document,text_type=HEADING)
        x,y=self.origin
        gap=3*body
        pitch=max(5./factor,30*body)
        library=Library()
        plan_labels=defaultdict(set)
        def text(point,caption,role=BODY,*,centered=False):
            command = AddArchitectureTextCommand(document,point,caption,text_type=role)
            self.steps.append(command)
            if centered:
                self.centered_text.add(command)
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
                heights=[(item.key[2] if family in ('B','PM') else item.key[4]+item.key[5])/factor for item in row]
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
                    self.lines.extend(((a[0]+left,a[1]+bottom),(b[0]+left,b[1]+bottom))
                                      for a,b in symbol(item,library,width,height,factor))
                    if family not in ('B','PM'):
                        dim((left,top),(left+width,top),(left,top+1.5*body),'horizontal')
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
                    if labels:
                        for point in item.locations:
                            plan_labels[point].add(code)
                    left+=max(pitch,width+6*body)
                y=floor-8*body
        if items:
            rows = summary_rows(document,handles,items,self.codes)
            y = draw_summary(rows,x,y,body,heading,text,self.lines)-gap
        if issues:
            text((x,y),'ELEMENTOS POR REVISAR',HEADING)
            for issue in issues:
                y-=2.5*body
                text((x,y),issue)
        for (px,py),codes in plan_labels.items():
            text((px+body,py+body),' / '.join(sorted(codes)),BODY)
        actions._check_layers(document,('door','label'))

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
                if command in self.centered_text:
                    entity.dxf.attachment_point = 5
            for a,b in self.lines:
                if math.dist(a,b)>1e-10:
                    self.created.append(space.add_line(a,b,dxfattribs={'layer':layer}))
            for index,entity in enumerate(self.created):
                tags=[(1000,self.ident),(1005,entity.dxf.handle)]
                if index==0:
                    data=json.dumps(self.data,ensure_ascii=True,separators=(',',':'))
                    tags.extend((1000,data[i:i+240]) for i in range(0,len(data),240))
                entity.set_xdata(APPID,tags)
            if self.old:
                self.old.do(document)
        except Exception:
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
        for entity in reversed(self.created[len(self.steps):]):
            space.delete_entity(entity)
        for command in reversed(self.steps):
            command.undo(document)
        if self.old:
            self.old.undo(document)
        self.created.clear()
        self.applied=False
        document.dirty=True


def read_member(entity):
    if not entity.has_xdata(APPID):
        return None
    tags=entity.get_xdata(APPID)
    return tags if len(tags)>=2 and tags[1].value==entity.dxf.handle else None


def title_data(tags):
    return json.loads(''.join(tag.value for tag in tags[2:]))
