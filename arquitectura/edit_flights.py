# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit an individual native catalogue stair or ramp INSERT."""
from dataclasses import dataclass, replace
import math

from core.commands import Command

from .actions import _check_modelspace
from .textos import _t
from .annotations import unit_factor
from .intelligent_stairs import APPID as STAIR_APPID, PLAN_MARK, add, dot, mul, read_stairs, sub, unit
from .rampcurved import AddCurvedRamp, CurvedRampRoute, MIN_INNER_RADIUS_M
from .ramprun import APPID as RAMP_APPID, MARK as LEGACY_RAMP_MARK, AddRampRoute, AddRampRun, SectionRampRoute, read_ramps
from .stair_plan import (
    APPID as PLAN_STAIR_APPID, DISPLAY_APPID, LAYER as PLAN_STAIR_LAYER, START_CUT_APPID, LOWER_PLAN_APPID,
    MODEL_VARIANTS, VARIANTS, StairPlan, add_stair_plan, plan_stair_data,
    projected_stair_style,
)
from .stairrun import LAYER as STAIR_LAYER, AddStairRun, stair_geometry
from .stairtwo import DEFAULT_TWO_EYE_CM, EYE_LABEL, AddStairTwo, eye_spin, two_geometry
from .stairthree import AddStairThree, three_geometry, return_three_geometry
from .stair_terminal_turn import terminal_geometry
from .stair_railings import railing_kind_combo
from .stair_winders import pattern_combo, quarter_combo, three_landing_patterns


@dataclass(frozen=True)
class FlightValues:
    width: float
    thickness: float
    rise: float
    railing: str
    height: float
    handrail: str
    tread: float = 0.
    linked: bool = False
    grades: tuple = ()
    radius_m: float | None = None
    lengths_m: tuple = ()
    curve_percent: float | None = None
    railing_kind: str = 'tipo'
    landing_pattern: str | None = None
    exit_landing_pattern: str | None = None
    eye_m: float | None = None
    local_rise: bool = False
    slab_start: bool = False
    flight_widths: tuple = ()
    outline: tuple = ()


def _lengths(stair):
    return tuple(math.dist(a,b) for a,b,_,_ in stair.flights)


def _settings(model,factor,stair):
    grades=()
    rise=model.rise_m
    curved=isinstance(model,CurvedRampRoute)
    radius_m=model.radius_m if curved else None
    width_m=model.width_m if curved else None
    curve_percent=model.curve_percent if curved else None
    lengths=()
    if isinstance(model,SectionRampRoute):
        factor=model.factor
        lengths=model.inclined_lengths_m
        grades=tuple(100.*piece.rise_m/length
                     for length,piece in zip(lengths,model.straight_pieces))
        model=model.pieces[0]
    elif not stair:
        factor=model.factor or factor
        lengths=(math.dist(model.corners[0],model.corners[1])*factor,)
    if stair:
        width=model.width
        tread=_lengths(model)[0]/model.flights[0][2]*factor
    else:
        width=math.dist(model.corners[0],model.corners[3])
        tread=0.
    eye = model.eye if stair else None
    return FlightValues(width*factor if width_m is None else width_m,model.thickness_m,rise,model.railing_side,
                        model.railing_height_m,model.handrail_side,tread,not stair and model.linked,
                        grades,radius_m,lengths,curve_percent,model.railing_kind,
                        model.landing_pattern if stair else None,
                        model.exit_landing_pattern if stair else None,
                        eye*factor if eye is not None else None,
                        model.local_rise if stair else False,
                        model.slab_start if stair else False,
                        tuple(model.width_for(i)*factor for i in range(len(model.flights))) if stair else (),
                        () if stair or isinstance(model,SectionRampRoute) else model.outline)


def _stair_plan(document,stair,values,factor,plan_style=None,*,projected=False):
    widths=tuple(w/factor for w in values.flight_widths)
    tread_now=_lengths(stair)[0]/stair.flights[0][2]*factor if stair.flights[0][2] else values.tread
    if widths and len(widths)==len(stair.flights) and any(abs(w-values.width/factor)>1e-12 for w in widths) and abs(values.tread-tread_now)<1e-9:
        # Preserve centre lines, tread, risers and counts exactly; extra
        # width grows outwards from the fixed inner face.
        from .stair_plan import segments_for_widths
        counts=tuple(n for _,_,n,_ in stair.flights)
        segments=segments_for_widths(stair.flights,stair.route,widths,values.tread/factor,base_width=values.width/factor)
        options = dict(thickness_m=values.thickness, rise_m=values.rise,
                       railing_side=values.railing, railing_height_m=values.height,
                       handrail_side=values.handrail, railing_kind=values.railing_kind)
        pattern = values.landing_pattern or stair.landing_pattern
        exit_pattern = values.exit_landing_pattern or stair.exit_landing_pattern
        variant,cut = plan_style if plan_style is not None else ('complete',None)
        plan=StairPlan(segments,counts,values.width/factor,values.tread/factor,
                       landing_pattern=pattern,exit_landing_pattern=exit_pattern,flight_widths=widths)
        return add_stair_plan(document,plan,variant,cut,factor=factor,projected=projected,
                              local_rise=values.local_rise,slab_start=values.slab_start,**options)
    a,b=stair.route[0]
    u=unit(a,b)
    v=(-u[1],u[0])
    lengths=_lengths(stair)
    width,tread=values.width/factor,values.tread/factor
    count=len(lengths)
    regular_three = count==3 and len(stair.route)==3
    # Keep the picked start and each flight's reach across edits. The same
    # tread quantisation as creation applies to a changed tread size.
    turn=add(a,mul(u,lengths[0]))
    first=math.floor(lengths[0]/tread+1e-9)*tread
    h=width/2.
    current_eye=stair.eye
    gap=(values.eye_m/factor if values.eye_m is not None else
         current_eye if current_eye is not None else DEFAULT_TWO_EYE_CM/100./factor)
    def p(x,y):
        return add(a,add(mul(u,x),mul(v,y)))
    if count==1:
        cmd,geometry,args=AddStairRun,stair_geometry,(a,turn,width,tread)
    else:
        last=sub(stair.route[-1][1],a)
        side=1. if dot(last,v)>=0. else -1.
        if stair.terminal_quarter:
            geometry=terminal_geometry
            args=(a,turn,p(first+h,side*h),width,tread)
        elif count==3 and not regular_three:
            geometry = return_three_geometry
            q = first-lengths[1]
            args = (a,turn,p(q,side*(width+gap)),p(q-h,side*(3*h+gap+lengths[2])),width,tread)
        elif count==2 and len(stair.route)==2:
            cmd,geometry,args=AddStairTwo,two_geometry,(a,turn,p(first+h,side*(h+lengths[1])),width,tread,gap)
        elif count==2:
            cmd,geometry,args=AddStairTwo,two_geometry,(a,turn,p(first-lengths[1],side*(width+gap)),width,tread,gap)
        else:
            middle=math.floor(lengths[1]/tread+1e-9)*tread
            second=p(first+h,side*(h+lengths[1]))
            end=p(first-lengths[2],side*(width+middle))
            cmd,geometry,args=AddStairThree,three_geometry,(a,turn,second,end,width,tread,.20/factor)
    options = dict(thickness_m=values.thickness, rise_m=values.rise,
                   railing_side=values.railing, railing_height_m=values.height,
                   handrail_side=values.handrail, railing_kind=values.railing_kind)
    pattern = values.landing_pattern or stair.landing_pattern
    exit_pattern = values.exit_landing_pattern or stair.exit_landing_pattern
    if regular_three:
        pattern,exit_pattern = three_landing_patterns(pattern,exit_pattern)
    if count==2 and not stair.terminal_quarter and pattern=='one' and stair.landing_pattern!='one':
        pattern = None
    if pattern is not None:
        options_geometry = {'exit_landing_pattern':exit_pattern} if exit_pattern is not None else {}
        if geometry is return_three_geometry:
            options_geometry['gap'] = gap
        result = geometry(*args,landing_pattern=pattern,**options_geometry)
        counts,segments = result[:count],result[-1]
    elif plan_style is None and not (values.local_rise or values.slab_start):
        change = cmd(document, *args, as_block=True, **options)
        return change._block_command
    else:
        result = geometry(*args)
        counts,segments = result[:count],result[-1]

    variant,cut = plan_style if plan_style is not None else ('complete',None)
    if cut is not None:
        flight, index = cut
        old_tread = lengths[flight] / stair.flights[flight][2]
        station = (index + .5) * old_tread
        cut = (flight, min(counts[flight]-1,math.floor(station/tread))) if counts[flight] else None
    return add_stair_plan(document, StairPlan(segments,counts,width,tread,landing_pattern=pattern,exit_landing_pattern=exit_pattern), variant, cut,
                          factor=factor, projected=projected, local_rise=values.local_rise, slab_start=values.slab_start, **options)



class EditFlight(Command):
    needs_regen=True
    touches_blocks=True

    def __init__(self,document,entity,model,values,*,stair,plan_style=None,representation=None,outline_exact=False):
        _check_modelspace(document)
        block = document.doc.blocks[entity.dxf.name]
        record = block.block_record
        plan_only = stair and record.has_xdata(PLAN_STAIR_APPID)
        supports_3d = stair and (not plan_only or record.has_xdata(DISPLAY_APPID))
        source_appid = PLAN_STAIR_APPID if plan_only else STAIR_APPID if stair else RAMP_APPID
        from .ramp_plan_display import representation as ramp_representation
        ramp_variant=representation or ramp_representation(record) if not stair else None
        self.name = 'Modificar escalera' if supports_3d else 'Modificar escalera 2D' if stair else 'Modificar rampa'
        factor=unit_factor(document)
        if stair:
            if plan_style is None:
                if plan_only:
                    _, variant, cut = plan_stair_data(entity, record)
                    plan_style = (variant, cut)
                else:
                    plan_style = projected_stair_style(record, model)
            if representation is not None:
                if representation == 'complete':
                    if not supports_3d:
                        raise ValueError('Esta escalera pertenece al catálogo 2D.')
                    plan_style = None
                else:
                    cut = plan_style[1] if plan_style and representation != 'arrival' else None
                    plan_style = (representation, cut)
            self.plan = _stair_plan(document, model, values, factor, plan_style, projected=supports_3d)
        elif isinstance(model,SectionRampRoute):
            curved=isinstance(model,CurvedRampRoute)
            command=AddCurvedRamp if curved else AddRampRoute
            curve_options=dict(alignment=model.alignment,radius_m=values.radius_m,
                               curve_percent=values.curve_percent) if curved else {}
            points=model.reference_for(values.width,values.radius_m,values.lengths_m)
            self.plan=command(document,points,values.width,values.rise,model.factor,
                              thickness_m=values.thickness,railing_side=values.railing,
                              railing_height_m=values.height,linked=values.linked,
                              handrail_side=values.handrail,grades=values.grades,
                              railing_kind=values.railing_kind,variant=ramp_variant,**curve_options)
        else:
            a,b,c,d=model.corners
            factor=model.factor or factor
            start,end=mul(add(a,d),.5),mul(add(b,c),.5)
            old_length=math.dist(start,end);old_width=math.dist(a,d)
            if values.lengths_m:
                end=add(start,mul(unit(start,end),values.lengths_m[0]/factor))
            outline=values.outline
            if outline and not outline_exact:
                # Keep the adapted shape in proportion when the general
                # width or the run length is edited afterwards.
                from .ramprun import _station
                u=unit(start,end);n=(-u[1],u[0])
                length_ratio=math.dist(start,end)/old_length if old_length else 1.
                width_ratio=(values.width/factor)/old_width if old_width else 1.
                outline=tuple(add(start,add(mul(u,t*length_ratio),mul(n,across*width_ratio)))
                              for t,across in (_station(point,start,add(start,mul(u,old_length))) for point in outline))
            self.plan=AddRampRun(document,start,end,values.width,values.rise,factor,
                                 thickness_m=values.thickness,railing_side=values.railing,
                                 railing_height_m=values.height,linked=values.linked,handrail_side=values.handrail,
                                 railing_kind=values.railing_kind,variant=ramp_variant,outline=outline)
        self._prepare_replacement(document, entity, source_appid,
                                  (PLAN_STAIR_LAYER if plan_only else STAIR_LAYER) if stair else None)

        # When refreshing just the arrow, preserve the old text and accessory
        # offsets, including drawings that never stored a unit factor.
        if (not stair and not values.grades and block.block_record.get_xdata(RAMP_APPID)[0].value==LEGACY_RAMP_MARK
                and ramp_variant=='legacy' and values==_settings(model,factor,False)):
            self._refresh_legacy_arrow(block)

    def _prepare_replacement(self, document, entity, source_appid, source_layer):
        self.drawing = document.doc
        self.entity = entity
        self.entities = [entity]
        self.original = entity.dxf.name
        block = self.drawing.blocks[self.original]
        self.original_layer = entity.dxf.layer
        self.new_layer = (self.plan.layer if source_layer is not None and self.original_layer.casefold() == source_layer.casefold()
                          else self.original_layer)
        self.old_xdata = {
            appid: tuple(entity.get_xdata(appid)) if entity.has_xdata(appid) else ()
            for appid in (source_appid, self.plan.appid)
        }
        self.new_xdata = dict.fromkeys(self.old_xdata, ())
        self.new_xdata[self.plan.appid] = self.plan.tags
        base=block.block.dxf.base_point
        self.base=(base.x-self.plan.entity.dxf.insert.x,base.y-self.plan.entity.dxf.insert.y,base.z)

    def _refresh_legacy_arrow(self,block):
        lines=tuple(block.query('LINE'))
        if len(lines)<7:
            return
        origin=self.plan.entity.dxf.insert
        def local(p):
            return p.x-origin.x,p.y-origin.y

        self.plan.lines=tuple(
            (local(line.dxf.start),local(line.dxf.end),
             {'layer':'0','color':1 if 4<=i<=6 else line.dxf.color,'linetype':'BYBLOCK'})
            for i,line in enumerate(lines))
        self.plan.lines+=((local(lines[5].dxf.start),local(lines[6].dxf.start),
                          {'layer':'0','color':1,'linetype':'BYBLOCK'}),)
        self.plan.texts=tuple(
            (text.dxf.text,local(text.dxf.align_point),text.dxf.height,text.dxf.rotation)
            for text in block.query('TEXT'))

    def _rewrite(self, name, layer, xdata):
        self.entity.dxf.name = name
        self.entity.dxf.layer = layer
        for appid, tags in xdata.items():
            if tags:
                self.entity.set_xdata(appid, tags)
            elif self.entity.has_xdata(appid):
                self.entity.discard_xdata(appid)

    def do(self,document):
        entity = self.entity
        if (document.doc is not self.drawing or not entity.is_alive or entity.dxf.name != self.original
                or entity.dxf.layer != self.original_layer
                or entity.dxf.owner != self.drawing.modelspace().block_record_handle):
            raise ValueError('La escalera o rampa ha cambiado.')
        layers = self.drawing.layers
        if layers.get(self.original_layer).is_locked() or (
                self.new_layer in layers and layers.get(self.new_layer).is_locked()):
            raise ValueError('La capa está bloqueada.')
        plan = self.plan
        created_block = created_layer = False
        try:
            if plan.block_name not in self.drawing.blocks:
                plan.define(base_point=self.base)
                created_block = True
            elif self.drawing.blocks[plan.block_name].block_record is not plan._block:
                raise ValueError('El nombre del bloque ya está ocupado.')
            if self.new_layer not in layers:
                layers.add(self.new_layer, color=plan.color)
                created_layer = True
            self._rewrite(plan.block_name, self.new_layer, self.new_xdata)
        except Exception:
            self._rewrite(self.original, self.original_layer, self.old_xdata)
            if created_block:
                self.drawing.blocks.delete_block(plan.block_name, safe=True)
            if created_layer:
                layers.remove(self.new_layer)
            raise
        document.dirty = True

    def undo(self,document):
        self._rewrite(self.original, self.original_layer, self.old_xdata)
        # Keep the new definition available for redo and any independent copy.
        document.dirty=True


def edit_flight_dialog(ctx,document,entity):
    from PySide6.QtCore import QSignalBlocker
    from PySide6.QtWidgets import (
        QCheckBox,QComboBox,QDialog,QDialogButtonBox,QDoubleSpinBox,QFormLayout,QHBoxLayout,QLabel,QPushButton,QScrollArea,QVBoxLayout,QWidget,
    )

    record=document.doc.blocks[entity.dxf.name].block_record
    plan_style = None
    plan_only = record.has_xdata(PLAN_STAIR_APPID)
    stair = plan_only or record.has_xdata(STAIR_APPID)
    supports_3d = stair and (not plan_only or record.has_xdata(DISPLAY_APPID))
    if plan_only:
        model, variant, cut = plan_stair_data(entity, record)
        plan_style = (variant, cut)
    else:
        model = next(read_stairs(document,entity) if stair else read_ramps(document,entity,local=True), None)
    if model is None:
        return
    if stair and not plan_only:
        plan_style = projected_stair_style(record, model)
    route=isinstance(model,SectionRampRoute)
    curved=isinstance(model,CurvedRampRoute)
    old=_settings(model,unit_factor(document),stair)
    dlg=QDialog(ctx.host)
    if curved:
        title='Modificar rampa con tramo curvo'
    elif route:
        title='Modificar rampa con descanso'
    elif stair and not supports_3d:
        title = 'Modificar escalera 2D'
    else:
        title='Modificar escalera' if stair else 'Modificar rampa'
    dlg.setWindowTitle(title)
    layout=QVBoxLayout(dlg)
    form=QFormLayout()
    layout.addLayout(form)

    def number(label,value,minimum,maximum,decimals=3,*,target=form):
        widget=QDoubleSpinBox(dlg)
        widget.setDecimals(decimals)
        widget.setRange(min(minimum,value),max(maximum,value))
        widget.setSingleStep(.05)
        widget.setValue(value)
        target.addRow(label,widget)
        return widget

    width=number('Ancho general (m)' if stair and len(model.flights)>1 else 'Ancho (m)',old.width,.001,100.)
    shown_width=width.value()
    flight_fields=[]
    if stair and len(model.flights)>1:
        for i,w in enumerate(old.flight_widths,1):
            flight_fields.append(number(f'Ancho tramo {i} (m)',w,.001,100.))
    shown_flight_widths=tuple(f.value() for f in flight_fields)
    eye=None
    if old.eye_m is not None:
        eye=eye_spin(dlg,old.eye_m*100.)
        form.addRow(EYE_LABEL,eye)
    shown_eye=eye.value() if eye is not None else None
    radius=number('Radio interior de la curva (m)',old.radius_m,MIN_INNER_RADIUS_M,1000.) if old.radius_m is not None else None
    shown_radius=radius.value() if radius is not None else None
    curve_grade=number('Pendiente en curva (%)',old.curve_percent,-1000.,1000.) if curved else None
    shown_curve_grade=curve_grade.value() if curved else None
    tread=number('Huella (m)',old.tread,.001,10.) if stair else None
    thickness=number('Espesor de zanca/meseta (m)' if stair else 'Espesor vertical de rampa (m)',
                     old.thickness,.01,1. if stair else 2.)
    display = QComboBox(dlg)
    if stair:
        current_display = plan_style[0] if plan_style is not None else 'complete'
        options=MODEL_VARIANTS if supports_3d else VARIANTS
    else:
        from .ramp_plan_display import representation as ramp_representation
        current_display=ramp_representation(record)
        options=(*VARIANTS,('Completa (anterior)','legacy')) if current_display=='legacy' else VARIANTS
    for label,value in options:display.addItem(label,value)
    display.setCurrentIndex(display.findData(current_display))
    form.addRow('Representación en planta',display)
    landing = exit_landing = None
    regular_three = stair and len(model.flights)==3 and len(model.route)==3
    if stair and len(model.flights)>=2:
        landing = (quarter_combo if model.terminal_quarter else pattern_combo)(dlg,old.landing_pattern or 'one')
        caption = ('Peldaños del giro final' if model.terminal_quarter else
                   'División del primer descanso' if regular_three else
                   'Descanso de 180°' if old.exit_landing_pattern is not None else 'División del descanso')
        form.addRow(caption,landing)
    if regular_three:
        exit_landing = pattern_combo(dlg,old.exit_landing_pattern or 'one')
        form.addRow('División del segundo descanso',exit_landing)
    elif old.exit_landing_pattern is not None:
        exit_landing = quarter_combo(dlg,old.exit_landing_pattern)
        form.addRow('Descanso de 90°',exit_landing)
    route_grades=old.grades
    route_lengths=old.lengths_m
    rise_mode=slab_start=None
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,dlg)
    if route:
        message=('La pendiente del tramo recto compensa el desnivel de la curva.'
                 if len(old.grades)==1 else 'El desnivel total se conserva. Si editas todos los tramos, '
                 'se recalcula el primero que editaste.')
        grade_help=QLabel(message,dlg)
        grade_help.setWordWrap(True)
        form.addRow(grade_help)
        geometry_error=QLabel(dlg)
        geometry_error.setWordWrap(True)
        geometry_error.hide()
        form.addRow(geometry_error)
        scroll=QScrollArea(dlg)
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(min(240,64*len(old.grades)+10))
        content=QWidget(scroll)
        grade_form=QFormLayout(content)
        scroll.setWidget(content)
        form.addRow(scroll)
        lengths=[]
        grades=[]
        for i,(length,grade) in enumerate(zip(old.lengths_m,old.grades),1):
            lengths.append(number(f'Longitud del tramo {i} (m)',length,.001,10000.,target=grade_form))
            grades.append(number(f'Pendiente del tramo {i} (%)',grade,-1000.,1000.,target=grade_form))
        shown_lengths=tuple(widget.value() for widget in lengths)
        fixed={}

        def redistribute():
            nonlocal route_grades,route_lengths
            route_lengths=tuple(widget.value() if widget.value()!=shown else old_length
                                for widget,shown,old_length in zip(lengths,shown_lengths,old.lengths_m))
            measured_lengths=route_lengths
            curve_rise=model.fixed_rise_m
            changed_radius=radius is not None and radius.value()!=shown_radius
            changed_width=width.value()!=shown_width
            resized=changed_width or changed_radius or route_lengths!=old.lengths_m
            changed_curve_grade=curved and curve_grade.value()!=shown_curve_grade
            error=''
            try:
                if resized or changed_curve_grade:
                    curve_options={'curve_percent':curve_grade.value() if changed_curve_grade else old.curve_percent} if curved else {}
                    measured_lengths,curve_rise=model.measure(width.value() if changed_width else old.width,
                                                               radius.value() if changed_radius else old.radius_m,
                                                               route_lengths,**curve_options)
            except ValueError as exc:
                error=str(exc)
            geometry_error.setText(error)
            geometry_error.setVisible(bool(error))
            buttons.button(QDialogButtonBox.Ok).setEnabled(not error)
            if error:
                return
            unchanged_rise=math.isclose(curve_rise,model.fixed_rise_m,abs_tol=1e-9)
            if not fixed and route_lengths==old.lengths_m and unchanged_rise:
                route_grades=old.grades
                update_fields()
                return
            remaining_length=math.fsum(length for i,length in enumerate(measured_lengths) if i not in fixed)
            fixed_rise=math.fsum(measured_lengths[i]*grade/100. for i,grade in fixed.items())
            automatic=100.*(old.rise-curve_rise-fixed_rise)/remaining_length
            route_grades=tuple(fixed.get(i,automatic) for i in range(len(grades)))
            update_fields()

        def update_fields():
            for widget,grade in zip(grades,route_grades):
                with QSignalBlocker(widget):
                    widget.setRange(min(-1000.,grade),max(1000.,grade))
                    widget.setValue(grade)

        def fix_grade(index,value):
            # Keep at least one span free to absorb the remaining rise.
            fixed[index]=value
            if len(fixed)==len(grades):
                del fixed[next(iter(fixed))]
            redistribute()

        for index,widget in enumerate(grades):
            widget.setReadOnly(len(grades)==1)
            widget.setKeyboardTracking(False)
            if len(grades)>1:
                widget.valueChanged.connect(lambda value,i=index:fix_grade(i,value))
        for widget in [width,*lengths]+([radius] if radius is not None else []):
            widget.setKeyboardTracking(False)
            widget.valueChanged.connect(redistribute)
        if curved:
            curve_grade.setKeyboardTracking(False)
            curve_grade.valueChanged.connect(redistribute)
    else:
        if stair:
            rise_mode=QComboBox(dlg)
            for label,key in (('Entre plantas','floor'),('Entre desniveles','slab'),('Indicar desnivel','fixed')):
                rise_mode.addItem(label,key)
            rise_mode.setCurrentIndex(1 if old.local_rise else 2 if old.rise else 0)
            rise_mode.setToolTip('Entre desniveles usa las cotas de los forjados de esta planta.')
            form.addRow('Desnivel',rise_mode)
            slab_start=QCheckBox('Arrancar desde el forjado',dlg)
            slab_start.setChecked(old.slab_start)
            slab_start.setToolTip('Usa la cota del forjado en el arranque y conserva la llegada a la planta superior.')
            form.addRow(slab_start)
        rise=number('Desnivel indicado (m)' if stair else 'Desnivel de inicio a fin (m)',
                    old.rise,0. if stair else -1000.,30. if stair else 1000.)
        if rise_mode is not None:
            def show_rise(*_):
                visible=rise_mode.currentData()=='fixed'
                rise.setVisible(visible)
                slab_start.setVisible(rise_mode.currentData()=='floor')
                form.labelForField(rise).setVisible(visible)
            rise_mode.currentIndexChanged.connect(show_rise)
            show_rise()
        if not stair:
            length=number('Longitud del tramo (m)',old.lengths_m[0],.001,10000.)
            shown_length=length.value()
    linked=QCheckBox(dlg)
    if not stair:
        linked.setChecked(old.linked)
        form.addRow('Adaptar el desnivel a los niveles de la sección',linked)
        if curved:
            linked.setToolTip('Al cambiar los niveles se ajustan los tramos rectos y se conserva la pendiente elegida para las curvas.')
        elif route:
            linked.setToolTip('Al vincular la rampa, las pendientes se ajustan proporcionalmente al desnivel entre niveles.')

    def choice(label,value,none):
        widget=QComboBox(dlg)
        for title,side in ((none,'none'),('Izquierda','left'),('Derecha','right'),('Ambos lados','both')):
            widget.addItem(title,side)
        widget.setCurrentIndex(widget.findData(value))
        form.addRow(label,widget)
        return widget

    railing=choice('Barandilla',old.railing,'Sin barandilla')
    rail_kind=railing_kind_combo(dlg,old.railing_kind)
    form.addRow('Tipo de barandilla',rail_kind)
    handrail=choice('Pasamanos',old.handrail,'Sin pasamanos')
    height=number('Altura de barandilla y pasamanos (m)',old.height,.2,2.)
    def refresh_height(*_):
        height.setEnabled(railing.currentData()!='none' or handrail.currentData()!='none')
        rail_kind.setEnabled(railing.currentData()!='none')
    railing.currentIndexChanged.connect(refresh_height)
    handrail.currentIndexChanged.connect(refresh_height)
    refresh_height()
    adapt_requested=False
    remove_outline=False
    if not stair and not route:
        outline_status=QLabel(_t('Adaptado a una polilínea cerrada') if old.outline else _t('Rectangular'),dlg)
        form.addRow(_t('Contorno'),outline_status)
        outline_buttons=QHBoxLayout()
        adapt_button=QPushButton(_t('Adaptar a polilínea cerrada…'),dlg)
        remove_button=QPushButton(_t('Quitar adaptación'),dlg)
        remove_button.setEnabled(bool(old.outline))
        def request_adapt():
            nonlocal adapt_requested
            adapt_requested=True
            dlg.accept()
        def request_remove():
            nonlocal remove_outline
            remove_outline=True
            outline_status.setText(_t('Rectangular'))
            remove_button.setEnabled(False)
        adapt_button.clicked.connect(request_adapt)
        remove_button.clicked.connect(request_remove)
        outline_buttons.addWidget(adapt_button)
        outline_buttons.addWidget(remove_button)
        form.addRow(outline_buttons)
    buttons.button(QDialogButtonBox.Ok).setText('Aceptar')
    buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    layout.addWidget(buttons)
    fields={'width':width,'thickness':thickness,'height':height}
    if radius is not None:
        fields['radius_m']=radius
    if curved:
        fields['curve_percent']=curve_grade
    if not route:
        fields['rise']=rise
    if tread is not None:
        fields['tread']=tread
    shown={key:widget.value() for key,widget in fields.items()}
    if dlg.exec()!=QDialog.Accepted:
        return
    if ctx.document is not document or entity.dxf.name!=record.dxf.name:
        raise ValueError('El dibujo o el bloque ha cambiado.')
    if not stair and not route and length.value()!=shown_length:
        route_lengths=(length.value(),)
    chosen_landing = landing.currentData() if landing is not None else None
    chosen_exit = exit_landing.currentData() if exit_landing is not None else None
    if chosen_landing=='one' and old.landing_pattern is None:
        chosen_landing = None
    if chosen_exit=='one' and old.exit_landing_pattern is None:
        chosen_exit = None
    updates={key:widget.value() for key,widget in fields.items() if widget.value()!=shown[key]}
    if rise_mode is not None and rise_mode.currentData()!='fixed':
        updates['rise']=0.
    chosen_widths=old.flight_widths
    if flight_fields:
        edited=tuple(f.value() for f in flight_fields)
        if edited!=shown_flight_widths:
            chosen_widths=edited
        elif width.value()!=shown_width:
            chosen_widths=tuple(width.value() for _ in flight_fields)
    values=replace(old,**updates,flight_widths=chosen_widths,
                   outline=() if remove_outline else old.outline,
                   railing=railing.currentData(),handrail=handrail.currentData(),linked=linked.isChecked(),
                   grades=route_grades,lengths_m=route_lengths,railing_kind=rail_kind.currentData(),
                   landing_pattern=chosen_landing,
                   exit_landing_pattern=chosen_exit,
                   eye_m=eye.value()/100. if eye is not None and eye.value()!=shown_eye else old.eye_m,
                   local_rise=rise_mode is not None and rise_mode.currentData()=='slab',
                   slab_start=slab_start is not None and rise_mode.currentData()=='floor' and slab_start.isChecked())
    if plan_style is not None:
        refresh_plan = (plan_style[0]=='start' and not record.has_xdata(START_CUT_APPID)
                        or plan_style[0] in ('middle','arrival') and not record.has_xdata(LOWER_PLAN_APPID))
    elif stair:
        refresh_plan=not any(tag.code==1000 and tag.value==PLAN_MARK for tag in record.get_xdata(STAIR_APPID))
    else:
        refresh_plan=record.get_xdata(RAMP_APPID)[0].value==LEGACY_RAMP_MARK
    representation = display.currentData() if display is not None and display.currentData() != current_display else None
    if adapt_requested:
        ctx.host._arquitectura_ramp_outline={
            'document':document,'entity':entity,'model':model,'values':values,
            'representation':representation}
        ctx.start_tool('ARCHRAMPOUTLINE')
        return
    if values != old or refresh_plan or representation is not None:
        ctx.execute(EditFlight(document, entity, model, values, stair=stair, plan_style=plan_style,
                               representation=representation))
