# SPDX-License-Identifier: GPL-3.0-or-later
"""Catalogs for existing pillar, stair and roof tools."""
from .textos import _t
from .catalog_appearance import style_catalog_list
from .building_defaults import DEFAULT_SLAB_M, DEFAULT_STAIR_THICKNESS_M
from .rampcurved import MIN_INNER_RADIUS_M, curved_plan
from .ramprun import DEFAULT_RISE_M, DEFAULT_THICKNESS_M, DEFAULT_WIDTH_M, ramp_geometry, route_geometry
from .stair_railings import railing_kind_combo
from .stair_winders import pattern_combo, quarter_combo, three_landing_patterns
from .stair_plan import MODEL_VARIANTS, VARIANTS, StairPlan
from .stairtwo import DEFAULT_RETURN_EYE_CM, DEFAULT_TWO_EYE_CM, EYE_LABEL, eye_spin
from .spiral_stairs import COMMAND as SPIRAL, PLAN_COMMAND as SPIRAL_2D, SpiralSettings, preview_strokes
from .stair_terminal_turn import COMMAND as TERMINAL, PLAN_COMMAND as TERMINAL_2D, DEFAULT_PATTERN, terminal_geometry

SPIRAL_COMMANDS = (SPIRAL, SPIRAL_2D)
WINDER = 'ARCHSTAIRWINDER'
WINDER_2D = 'ARCHSTAIR2DWINDER'
WINDER_THREE = 'ARCHSTAIRWINDERTHREE'
WINDER_THREE_2D = 'ARCHSTAIR2DWINDERTHREE'
WINDER_THREE_COMMANDS = (WINDER_THREE,WINDER_THREE_2D)
TWO_COMMANDS = ('ARCHSTAIRTWO','ARCHSTAIR2DTWO')
RETURN_COMMANDS = (WINDER,WINDER_2D,*WINDER_THREE_COMMANDS)
SINGLE_LANDING_COMMANDS = (WINDER,WINDER_2D,*TWO_COMMANDS)
THREE_COMMANDS = ('ARCHSTAIRTHREE','ARCHSTAIR2DTHREE')
TERMINAL_COMMANDS = (TERMINAL, TERMINAL_2D)

STAIRS=(('Escalera tramo','ARCHSTAIRRUN'),('Escalera dos tramos','ARCHSTAIRTWO'),('Escalera tres tramos','ARCHSTAIRTHREE'))
STAIRS_3D = (*STAIRS, ('Ida y vuelta con descanso dividido', WINDER),
             ('Ida y vuelta en tres tramos', WINDER_THREE), ('Tramo recto con giro final de 90°', TERMINAL),
             ('Caracol', SPIRAL))
STAIRS_2D = (('Recto', 'ARCHSTAIR2DRUN'),
             ('Dos tramos', 'ARCHSTAIR2DTWO'),
             ('Tres tramos', 'ARCHSTAIR2DTHREE'),
             ('Ida y vuelta', WINDER_2D),
             ('Ida y vuelta en tres tramos', WINDER_THREE_2D),
             ('Tramo recto con giro final de 90°', TERMINAL_2D),
             ('Caracol', SPIRAL_2D))
RAMPS=(('Tramo recto','ARCHRAMPRUN'),('Rampa con descanso','ARCHRAMPROUTE'),
       ('Rampa con tramo curvo','ARCHRAMPCURVED'))
PILLARS=(('Pilar rectangular','ARCHPILLARRECT'),('Pilar circular','ARCHPILLARCIRCLE'))

SELECTED_ROOF=('Cubierta por aleros seleccionados','ARCHROOFSELECTED')
ROOFS=(('Cubierta plana con peto','ARCHFLATROOF'),SELECTED_ROOF)


def pillar_dimensions(width_cm,depth_cm,diameter_cm,*,circular=False,independent_depth=False):
    """Catalog dimensions in cm; unchecked depth means a square."""
    return (diameter_cm,) if circular else (width_cm,depth_cm if independent_depth else width_cm)


def take_dimensions(ctx, command, document):
    host = getattr(ctx.services, 'window', None)
    pending = getattr(host, '_arquitectura_structure_dimensions', None)
    if pending is None:
        return None
    host._arquitectura_structure_dimensions = None
    if pending[0] == command and pending[1] is document:
        return pending[2]
    return None


def show_catalog(ctx, kind):
    from PySide6.QtCore import Qt,QSize,QPointF
    from PySide6.QtGui import QIcon,QPainter,QColor,QPen,QPixmap
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QListWidget,QListWidgetItem,QDialogButtonBox,QAbstractItemView,QFormLayout,QDoubleSpinBox,QMessageBox,QComboBox,QTabWidget,QCheckBox
    stairs=kind=='stairs'
    entries,title={'stairs':(STAIRS_2D,'Escalera y Rampa'),'pillars':(PILLARS,'Columna'),'roofs':(ROOFS,'Cubierta')}[kind]
    dlg=QDialog(getattr(ctx,'host',None)); dlg.setWindowTitle(_t(title)+_t(' — Arquitectura')); dlg.resize(520 if kind=='roofs' else 650 if stairs else 470, 365 if kind=='roofs' else 440)
    layout=QVBoxLayout(dlg); layout.addWidget(QLabel(_t('Selecciona el tipo que deseas dibujar.')))
    def make_listing():
        listing=QListWidget(dlg); style_catalog_list(listing); listing.setViewMode(QListWidget.IconMode)
        listing.setIconSize(QSize(166,150)); listing.setGridSize(QSize(195,185)); listing.setResizeMode(QListWidget.Adjust)
        listing.setMovement(QListWidget.Static); listing.setSelectionMode(QAbstractItemView.SingleSelection); listing.setWordWrap(True)
        return listing

    main_listing=make_listing()
    tabs=None
    ramp_listing=None
    plan_listing=None
    listings=[(main_listing,entries)]
    if stairs:
        tabs=QTabWidget(dlg)
        bar=tabs.tabBar()
        bar.setElideMode(Qt.ElideNone)
        bar.setStyleSheet('QTabBar::tab { min-width: 90px; min-height: 22px; padding: 4px 12px; }')
        ramp_listing=make_listing()
        plan_listing=main_listing
        plan_listing.setIconSize(QSize(166, 82))
        plan_listing.setGridSize(QSize(195, 101))
        tabs.addTab(plan_listing,_t('Escaleras 2D'))
        tabs.addTab(ramp_listing,_t('Rampas'))
        listings.append((ramp_listing, RAMPS))
    layout.addWidget(tabs if tabs is not None else main_listing,1)

    def active_list():
        return tabs.currentWidget() if tabs is not None else main_listing
    fields = []
    ramp_fields = []
    form = QFormLayout()
    def railing_options(direction):
        side=QComboBox(dlg)
        material=railing_kind_combo(dlg)
        handrail=QComboBox(dlg)
        for caption,value in (('Sin barandilla','none'),(f'Izquierda ({direction})','left'),
                              (f'Derecha ({direction})','right'),('Ambos lados','both')):
            side.addItem(caption,value)
            handrail.addItem('Sin pasamanos' if value=='none' else caption,value)
        height=QDoubleSpinBox(dlg)
        height.setDecimals(2); height.setRange(.2,2.); height.setSingleStep(.05)
        height.setValue(1.); height.setEnabled(False)
        def refresh_height(*_):
            height.setEnabled(side.currentIndex()!=0 or handrail.currentIndex()!=0)
            material.setEnabled(side.currentIndex()!=0)
        side.currentIndexChanged.connect(refresh_height)
        handrail.currentIndexChanged.connect(refresh_height)
        form.addRow(_t('Barandilla'),side)
        form.addRow(_t('Tipo de barandilla'),material)
        form.addRow(_t('Pasamanos'),handrail)
        form.addRow(_t('Altura de barandilla y pasamanos (m)'),height)
        refresh_height()
        return side,height,handrail,material

    if kind != 'roofs':
        for index, (label, default) in enumerate( ((('Ancho de escalera (m)',1.0),('Huella (cm)',30.0)) if stairs else (('Ancho (cm)',30.0),('Fondo (cm)',30.0),('Diámetro (cm)',30.0)))):
            metric = stairs and index == 0
            spin=QDoubleSpinBox(dlg); spin.setDecimals(3 if metric else 1); spin.setRange(.001 if metric else .1,100.0 if metric else 10000.0); spin.setSingleStep(.05 if metric else 5.0); spin.setValue(default)
            form.addRow(_t(label),spin); fields.append(spin)
        if kind=='pillars':
            independent_depth=QCheckBox(_t('Activar fondo independiente'),dlg)
            independent_depth.setChecked(False)
            independent_depth.setToolTip(_t('Desactivado: el fondo es igual al ancho (pilar cuadrado).'))
            form.insertRow(1,independent_depth)
            fields[1].setEnabled(False)
        if stairs:
            for label,default,lo,hi in (('Espesor de zanca/meseta (m)',DEFAULT_STAIR_THICKNESS_M,.01,1.),('Desnivel (m; 0 = entre plantas)',DEFAULT_RISE_M,0.,30.)):
                spin=QDoubleSpinBox(dlg); spin.setDecimals(3); spin.setRange(lo,hi); spin.setSingleStep(.05); spin.setValue(default); form.addRow(_t(label),spin); fields.append(spin)
        if stairs:
            display = QComboBox(dlg)
            for label, key in VARIANTS:
                display.addItem(label, key)
            form.addRow(_t('Representación en planta'), display)
            landing = pattern_combo(dlg)
            form.addRow(_t('División del descanso'),landing)
            return_eye = eye_spin(dlg,DEFAULT_RETURN_EYE_CM)
            two_eye = eye_spin(dlg,DEFAULT_TWO_EYE_CM)
            two_eye.setToolTip(_t('Distancia libre al dibujar el tramo de vuelta. Solo se aplica si el segundo tramo es paralelo.'))
            for eye in (return_eye,two_eye):
                form.addRow(EYE_LABEL,eye)
            first_landing = pattern_combo(dlg,'five')
            exit_landing = quarter_combo(dlg,'two')
            form.addRow(_t('Descanso de 180°'),first_landing)
            form.addRow(_t('Descanso de 90°'),exit_landing)
            three_first,three_second = pattern_combo(dlg),pattern_combo(dlg)
            form.addRow(_t('División del primer descanso'),three_first)
            form.addRow(_t('División del segundo descanso'),three_second)
            terminal = quarter_combo(dlg,DEFAULT_PATTERN)
            form.addRow(_t('Peldaños del giro final'),terminal)
            rail_side,rail_height,stair_hand,stair_kind=railing_options('subiendo')
            for caption,default,low,high in (
                    ('Ancho de rampa (m)',DEFAULT_WIDTH_M,.001,100.),
                    ('Desnivel de inicio a fin (m)',DEFAULT_RISE_M,-1000.,1000.),
                    ('Espesor vertical de rampa (m)',DEFAULT_THICKNESS_M,.01,2.)):
                spin=QDoubleSpinBox(dlg); spin.setDecimals(3); spin.setRange(low,high)
                spin.setSingleStep(.05); spin.setValue(default)
                form.addRow(_t(caption),spin); ramp_fields.append(spin)
            ramp_radius=QDoubleSpinBox(dlg)
            ramp_radius.setDecimals(3)
            ramp_radius.setRange(MIN_INNER_RADIUS_M,1000.)
            ramp_radius.setSingleStep(.10)
            ramp_radius.setValue(MIN_INNER_RADIUS_M)
            form.addRow(_t('Radio interior de la curva (m)'),ramp_radius)
            ramp_side,ramp_height,ramp_hand,ramp_kind=railing_options('hacia el final')
            ramp_link=QCheckBox(dlg)
            ramp_link.setChecked(True)
            ramp_link.setToolTip(_t('En sección, un desnivel positivo conecta con el nivel superior y uno negativo con el inferior.'))
            form.addRow(_t('Adaptar el desnivel a los niveles de la sección'),ramp_link)
            dlg.resize(650,650)
        layout.addLayout(form)
    if kind == 'roofs':
        peto=QDoubleSpinBox(dlg); peto.setDecimals(3); peto.setRange(0.,5.); peto.setValue(1.); peto.setSingleStep(.05)
        form.addRow(_t('Altura de peto (m)'),peto); fields.append(peto)
        roof_hint=QLabel(_t('Dibuja el perímetro por puntos, o elige Contorno o Rectángulo. Marca los aleros y pulsa Esc. '
                         'En el editor se configuran el vuelo, las pendientes y el tipo de forjado.'))
        roof_hint.setWordWrap(True)
        layout.addLayout(form); layout.addWidget(roof_hint)
    def preview(index, listing, command):
        is_ramp = listing is ramp_listing
        is_plan = listing is plan_listing
        selected_roof = command == 'ARCHROOFSELECTED'
        pm=QPixmap(166,82 if is_plan else 150); pm.fill(QColor('#ffffff')); painter=QPainter(pm); painter.setRenderHint(QPainter.Antialiasing)
        if is_ramp:
            from .ramp_plan_display import straight_strokes, route_strokes, curved_strokes, preview_strokes as ramp_preview
            from .stair_railings import sides
            width,rise=(field.value() for field in ramp_fields[:2])
            options=dict(railing_side=ramp_side.currentData(),handrail_side=ramp_hand.currentData())
            variant=display.currentData()
            rail_count=len(sides(options['railing_side']))
            if index==0:
                sample=ramp_geometry((0.,0.),(5.,0.),width,rise,1.,**options)
                strokes=straight_strokes(sample,1.,rail_count,variant)
                label=sample.label
            elif index==1:
                center,outline,arrow,samples,_=route_geometry(((0.,0.),(5.,0.),(7.,0.),(12.,0.)),
                                                          width,rise,1.,**options)
                strokes=route_strokes(center,outline,arrow,1.,width,rail_count,variant)
                label=samples[0].label
            else:
                radius=ramp_radius.value()+width/2.
                plan=curved_plan(((0.,0.),(5.,0.),(5.+radius,radius),(5.+radius,radius+5.)),
                                     width,rise,1.,radius_m=ramp_radius.value(),**options)
                strokes=ramp_preview(*curved_strokes(plan,1.,width,variant))
                label=plan.labels[0][0]
            xs,ys=zip(*(p for a,b,_,_ in strokes for p in (a,b)))
            scale=min(138/max(1e-10,max(xs)-min(xs)),95/max(1e-10,max(ys)-min(ys)))
            mid_x,mid_y=(min(xs)+max(xs))/2.,(min(ys)+max(ys))/2.
            def pt(p): return QPointF(83+(p[0]-mid_x)*scale,68-(p[1]-mid_y)*scale)
            for a,b,color,hidden in strokes:
                shade='#999999' if hidden else {1:'#e22222',7:'#222222'}.get(color,'#456eaf')
                painter.setPen(QPen(QColor(shade),1,Qt.DashLine if hidden else Qt.SolidLine))
                painter.drawLine(pt(a),pt(b))
            painter.setPen(QPen(QColor('#456eaf'),1))
            painter.drawText(8,140,f'A: {width:g} m · {label}')
        elif command in SPIRAL_COMMANDS:
            scale = 40 if is_plan else 72
            mid_y = 41 if is_plan else 75
            for a,b,color,_ in preview_strokes(SpiralSettings()):
                shade = {1:'#e22222', 7:'#222222', 9:'#999999'}.get(color, '#456eaf')
                painter.setPen(QPen(QColor(shade), 1))
                painter.drawLine(QPointF(83 + scale*a[0], mid_y - scale*a[1]),
                                 QPointF(83 + scale*b[0], mid_y - scale*b[1]))
        elif stairs:
            from .stairrun import stair_geometry
            from .stairtwo import two_geometry
            from .stairthree import return_three_geometry, three_geometry
            w,t = fields[0].value(), fields[1].value()/100.0
            # Sample runs contain a fixed number of treads; actual geometry uses clicked lengths.
            geometry = index
            pattern = landing.currentData() if command in SINGLE_LANDING_COMMANDS else None
            exit_pattern = None
            if command in TERMINAL_COMMANDS:
                pattern=terminal.currentData()
                n,m,lines=terminal_geometry((11*t,0),(0,0),(0,-w),w,t,landing_pattern=pattern)
                counts=(n,m)
            elif command in WINDER_THREE_COMMANDS:
                pattern,exit_pattern = first_landing.currentData(),exit_landing.currentData()
                gap=return_eye.value()/100.
                n,m,k,lines = return_three_geometry((0,0),(0,6*t),(-w-gap,3*t),(-1.5*w-gap,3*t-w/2),
                                  w,t,landing_pattern=pattern,exit_landing_pattern=exit_pattern,gap=gap)
                counts = (n,m,k)
            elif command in (WINDER,WINDER_2D):
                gap=return_eye.value()/100.
                n,m,_,lines = two_geometry((0,0),(0,7*t),(-w-gap,0),w,t,gap,landing_pattern=pattern,
                                            return_only=True)
                counts = (n,m)
            elif geometry == 0:
                n, lines = stair_geometry((0,0), (0,(16 if is_plan else 8)*t), w, t)
                counts = (n,)
            elif geometry == 1:
                end = (w/2+7*t,8*t+w/2) if is_plan else (w/2+6*t,6*t+w/2)
                n, m, _, lines = two_geometry((0,0), (0,(8 if is_plan else 6)*t), end, w,t,.2,
                                               landing_pattern=pattern)
                counts = (n,m)
            else:
                first, middle, last = (6,4,2) if is_plan else (4,5,-1)
                x = w/2 + max(middle*t,.2+t)
                pattern,exit_pattern = three_landing_patterns(three_first.currentData(),three_second.currentData())
                n, m, k, lines = three_geometry((0,0), (0,first*t), (x,first*t+w/2), (x,last*t), w,t,.2,
                                                 landing_pattern=pattern,exit_landing_pattern=exit_pattern)
                counts = (n,m,k)
            variant = display.currentData()
            if variant != 'complete':
                plan = StairPlan(lines,counts,w,t,landing_pattern=pattern,exit_landing_pattern=exit_pattern)
                strokes = plan.strokes(variant, railing_side=rail_side.currentData(),
                                       handrail_side=stair_hand.currentData())
            else:
                from .stair_railings import plan_accessories
                divided=command in TERMINAL_COMMANDS and pattern!='one'
                extras = plan_accessories(lines,w,1.,rail_side.currentData(),stair_hand.currentData(),divided=divided)
                strokes = tuple((*stroke, False) for stroke in tuple(lines) + extras)
            xs = [p[0] for a,b,_,_ in strokes for p in (a,b)]
            ys = [p[1] for a,b,_,_ in strokes for p in (a,b)]
            scale=min(144/(max(xs)-min(xs)),(72 if is_plan else 112)/(max(ys)-min(ys)))
            mx=(max(xs)+min(xs))/2; my=(max(ys)+min(ys))/2
            def pt(p): return QPointF(83+(p[0]-mx)*scale,(41 if is_plan else 66)-(p[1]-my)*scale)
            for a,b,color,hidden in strokes:
                shade = {1:'#e22222', 7:'#222222', 9:'#999999'}.get(color, '#456eaf')
                painter.setPen(QPen(QColor(shade), 1, Qt.DashLine if hidden else Qt.SolidLine))
                painter.drawLine(pt(a),pt(b))
            if not is_plan:
                painter.setPen(QPen(QColor('#456eaf'),1)); painter.drawText(8,145,f'A: {w:g} m · H: {fields[1].value():g} cm')
        elif kind=='roofs':
            painter.setPen(QPen(QColor('#456eaf'),1))
            painter.drawRect(15,31,136,88)
            if selected_roof:
                from .selected_roof_geometry import geometry as selected_geometry
                g=selected_geometry(((15.,31.),(151.,31.),(151.,119.),(15.,119.)),(25.,0.,45.,0.))
                def pt(p): return QPointF(p[0],150-p[1])
                for a,b in g.inner_segments+g.arrow_segments: painter.drawLine(pt(a),pt(b))
                painter.setPen(QPen(QColor('#008c79'),3))
                for face in g.faces: painter.drawLine(pt(face.edge[0]),pt(face.edge[1]))
            else:
                painter.drawRect(22,38,122,74)
        else:
            painter.setPen(QPen(QColor('#456eaf'),1)); painter.setBrush(QColor('#222222'))
            from PySide6.QtCore import QRectF
            w,d,diam=(f.value() for f in fields)
            if index==0:
                w,d=pillar_dimensions(w,d,diam,independent_depth=independent_depth.isChecked())
                scale=70/max(w,d); a,b=w*scale,d*scale
                painter.drawRect(QRectF(83-a/2,67-b/2,a,b))
            else:
                a=b=70; painter.drawEllipse(QRectF(48,32,70,70))
            painter.setPen(QPen(QColor('#777777'),1,Qt.DashLine)); painter.drawLine(32,67,134,67); painter.drawLine(83,22,83,112)
            painter.setPen(QPen(QColor('#456eaf'),1))
            if index==0:
                painter.drawLine(QPointF(83-a/2,116),QPointF(83+a/2,116))
                painter.drawLine(QPointF(130,67-b/2),QPointF(130,67+b/2))
                painter.drawText(8,137,f'{w:g} × {d:g} cm')
            else:
                painter.drawLine(48,116,118,116); painter.drawText(8,137,f'Ø {diam:g} cm')
        painter.end(); return QIcon(pm)
    for listing,items in listings:
        for i,(label,command) in enumerate(items):
            item=QListWidgetItem(preview(i, listing, command),label); item.setData(Qt.UserRole,command); listing.addItem(item)
        listing.setCurrentRow(0)

    def refresh(*args):
        listing=active_list()
        is_ramp=listing is ramp_listing
        if stairs:
            item = listing.currentItem()
            command = item.data(Qt.UserRole) if item is not None else None
            is_spiral = command in SPIRAL_COMMANDS
            show_display = not is_spiral
            display.setVisible(show_display)
            form.labelForField(display).setVisible(show_display)
            for controls,visible in (((*fields,rail_side,rail_height,stair_hand,stair_kind),not is_ramp and not is_spiral),
                                     ((*ramp_fields,ramp_side,ramp_height,ramp_hand,ramp_kind,ramp_link),is_ramp)):
                for field in controls:
                    field.setVisible(visible); form.labelForField(field).setVisible(visible)
            show_landing = item is not None and item.data(Qt.UserRole) in SINGLE_LANDING_COMMANDS
            landing.setVisible(show_landing); form.labelForField(landing).setVisible(show_landing)
            for field,visible in ((return_eye,command in RETURN_COMMANDS),(two_eye,command in TWO_COMMANDS)):
                field.setVisible(visible); form.labelForField(field).setVisible(visible)
            show_two_landings = item is not None and item.data(Qt.UserRole) in WINDER_THREE_COMMANDS
            for field in (first_landing,exit_landing):
                field.setVisible(show_two_landings); form.labelForField(field).setVisible(show_two_landings)
            show_three_landings = item is not None and item.data(Qt.UserRole) in THREE_COMMANDS
            for field in (three_first,three_second):
                field.setVisible(show_three_landings); form.labelForField(field).setVisible(show_three_landings)
            show_terminal = item is not None and item.data(Qt.UserRole) in TERMINAL_COMMANDS
            terminal.setVisible(show_terminal); form.labelForField(terminal).setVisible(show_terminal)
            show_radius=is_ramp and listing.currentRow()==2
            ramp_radius.setVisible(show_radius)
            form.labelForField(ramp_radius).setVisible(show_radius)
        if kind=='roofs':
            selected_roof=listing.currentItem() is not None and listing.currentItem().data(Qt.UserRole)=="ARCHROOFSELECTED"
            peto.setVisible(not selected_roof); form.labelForField(peto).setVisible(not selected_roof)
            roof_hint.setVisible(selected_roof)
        if kind=='pillars':
            circular=listing.currentRow()==1
            independent_depth.setVisible(not circular)
            fields[1].setEnabled(not circular and independent_depth.isChecked())
            if not independent_depth.isChecked():
                previous=fields[1].blockSignals(True)
                fields[1].setValue(fields[0].value())
                fields[1].blockSignals(previous)
            for i,field in enumerate(fields):
                visible=(i==2) if circular else (i!=2)
                field.setVisible(visible); form.labelForField(field).setVisible(visible)
        for i in range(listing.count()):
            item = listing.item(i)
            try: item.setIcon(preview(i, listing, item.data(Qt.UserRole)))
            except (ValueError,ArithmeticError): pass
    for listing,_ in listings:
        listing.currentRowChanged.connect(refresh)
    if tabs is not None:
        tabs.currentChanged.connect(refresh)
    for field in (*fields,*ramp_fields): field.valueChanged.connect(refresh)
    if kind=='pillars': independent_depth.toggled.connect(refresh)
    if stairs:
        display.currentIndexChanged.connect(refresh)
        return_eye.valueChanged.connect(refresh)
        for field in (landing,first_landing,exit_landing,three_first,three_second,terminal):
            field.currentIndexChanged.connect(refresh)
        ramp_radius.valueChanged.connect(refresh)
        rail_side.currentIndexChanged.connect(refresh)
        ramp_side.currentIndexChanged.connect(refresh)
        stair_hand.currentIndexChanged.connect(refresh)
        ramp_hand.currentIndexChanged.connect(refresh)
    refresh()
    footer=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel); footer.button(QDialogButtonBox.Ok).setText(_t('Dibujar')); layout.addWidget(footer)
    footer.accepted.connect(dlg.accept); footer.rejected.connect(dlg.reject)
    for listing,_ in listings:
        listing.itemDoubleClicked.connect(lambda item:dlg.accept())
    accepted=dlg.exec()==QDialog.Accepted
    listing=active_list()
    if accepted and listing.currentItem() is not None:
        command=listing.currentItem().data(Qt.UserRole)
        if not fields or command in SPIRAL_COMMANDS:
            ctx.start_tool(command); return
        from .tools import _default_scale
        from .annotations import unit_factor
        host=ctx.host
        doc=getattr(ctx,'document',None) or getattr(host,'document',None)
        if doc is None:
            QMessageBox.warning(dlg,_t(title),_t('Abre primero un dibujo.')); return
        try:
            is_ramp=listing is ramp_listing
            scale=unit_factor(doc) if stairs and not is_ramp else _default_scale(ctx,doc)
            if scale is None: return
            if kind=='roofs':
                values=(30.,scale,0.,False) if command=='ARCHROOFSELECTED' else (peto.value(),scale)
            elif is_ramp:
                values=(*tuple(field.value() for field in ramp_fields),ramp_side.currentData(),
                        ramp_height.value(),ramp_link.isChecked(),scale,ramp_hand.currentData())
                if command=='ARCHRAMPCURVED':
                    values+=ramp_radius.value(),
                values+=ramp_kind.currentData(),display.currentData()
            else:
                values=(fields[0].value()/scale,fields[1].value()/100.0/scale,fields[2].value(),fields[3].value(),rail_side.currentData(),rail_height.value(),stair_hand.currentData(),stair_kind.currentData()) if stairs else tuple(f.value()/100.0/scale for f in fields)
                if listing is plan_listing:
                    values += (display.currentData(),)
                elif stairs and (display.currentData() != 'complete' or command in (*SINGLE_LANDING_COMMANDS,WINDER_THREE,'ARCHSTAIRTHREE',TERMINAL)):
                    values += (display.currentData(),)
                if command in SINGLE_LANDING_COMMANDS:
                    values += (landing.currentData(),)
                elif command in WINDER_THREE_COMMANDS:
                    values += (first_landing.currentData(),exit_landing.currentData())
                elif command in THREE_COMMANDS:
                    values += (three_first.currentData(),three_second.currentData())
                elif command in TERMINAL_COMMANDS:
                    values += (terminal.currentData(),)
                if command in RETURN_COMMANDS:
                    values += (return_eye.value(),)
                elif command in TWO_COMMANDS:
                    values += (two_eye.value(),)
                if not stairs:
                    values=pillar_dimensions(*values,circular=listing.currentRow()==1,independent_depth=independent_depth.isChecked())
            host._arquitectura_structure_dimensions=(command,doc,values)
            try: ctx.start_tool(command)
            finally: host._arquitectura_structure_dimensions=None
        except ValueError as exc: QMessageBox.warning(dlg,_t(title),_t(str(exc)))
