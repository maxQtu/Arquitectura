# SPDX-License-Identifier: GPL-3.0-or-later
"""Pick or draw a support outline, mark eaves and edit pitches in a live plan."""
from .textos import _t
from dataclasses import dataclass
import math
from core.plugins import ESCAPE, CONSUMED
from tools.base import Tool
from . import actions, rectanglewalls
from .tools import _document, _default_scale, _report
from .roofs import roof_polyline_points, _edges, _point_segment_distance, _area2, _point
from .selected_roof_geometry import normalized_outline, geometry
from .building_defaults import DEFAULT_SLAB_M
from .roof_openings import document_holes
from .roofactions import AddSlopedRoofCommand

COMMAND='ARCHROOFSELECTED'

@dataclass(frozen=True)
class Settings:
    slopes: tuple
    depth: float=0.
    annotations: bool=True
    hatch: bool=False
    level_mode: str="floor"
    level_offset_m: float=0.
    overhang_m: float=0.
    edge_profiles: tuple=()
    inclined_edge_profiles: tuple=()
    openings: tuple | None=None
    mixed: object=None
    straight_gable: bool=False
    tile_pattern: bool=False


def settings_dialog(parent,points,settings,factor,holes,*,editing=False,repairing=False,document=None):
    """All parameters are staged; no DXF change until the OK button."""
    from PySide6.QtCore import Qt, QPointF, QTimer
    from PySide6.QtGui import QPainter,QPen,QColor,QPolygonF
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,
        QScrollArea,QWidget,QCheckBox,QDoubleSpinBox,QDialogButtonBox,QPushButton,QGridLayout,QComboBox,QSpinBox,QStackedWidget)

    dialog=QDialog(parent)
    dialog.setWindowTitle(_t('Modificar cubierta por aleros') if editing else _t('Cubierta por aleros seleccionados'))
    screen=dialog.screen().availableGeometry()
    dialog.resize(min(980,screen.width()-48),min(850,screen.height()-72))
    outer=QVBoxLayout(dialog)
    # Keep the diagnostic and commit buttons on screen, even on a laptop.
    # The form scrolls vertically instead of expanding beyond the display.
    contents=QScrollArea(dialog);contents.setWidgetResizable(True)
    content=QWidget();layout=QVBoxLayout(content);layout.setContentsMargins(2,2,2,2)
    contents.setWidget(content);outer.addWidget(contents,1)
    ordinary_help=('Los aleros marcados tienen cota de arranque común. Los demás lados son bordes de hastial. '
                   'La pendiente es un porcentaje (30 % = 30 cm por metro). '
                   'Se admiten entrantes y pendientes distintas si los faldones pueden cerrar sin saltos de altura.')
    instructions=QLabel(ordinary_help)
    instructions.setWordWrap(True); layout.addWidget(instructions)
    if repairing:
        warning=QLabel(_t('Se han encontrado pequeños huecos entre extremos de los lados. La vista previa muestra el cierre por intersección de las líneas existentes. Confirma para reparar el contorno y recalcular; Cancelar conserva el DXF original.'))
        warning.setWordWrap(True); layout.addWidget(warning)
    from .selected_roof_holes import records, checked as checked_openings, cutout_rings, courtyards, slab_rings
    from .slab_openings import opening_diagonals
    owned=list(records(settings.openings,holes)); managed=[settings.openings is not None]
    flat_profiles=list(settings.edge_profiles or (None,)*len(points))
    inclined_profiles=list(settings.inclined_edge_profiles or (None,)*len(points))
    profiles=inclined_profiles if settings.depth else flat_profiles
    body=QHBoxLayout(); layout.addLayout(body,1)
    class Plan(QWidget):
        def __init__(self):
            super().__init__(dialog); self.setMinimumSize(300,250); self.g=None; self.is_mixed=False; self.slopes=settings.slopes; self.screen_edges=(); self.edge_index=0; self.show_profiles=True; self.inclined=bool(settings.depth); self.tile_strokes=()
        def paintEvent(self,event):
            painter=QPainter(self); painter.setRenderHint(QPainter.Antialiasing)
            painter.fillRect(self.rect(),QColor('#ffffff'))
            perimeter=self.g.eaves if self.g else points
            xs,ys=zip(*perimeter,*points); w=max(xs)-min(xs); h=max(ys)-min(ys)
            scale=min(max(1.,self.width()-68)/max(w,1e-12),max(1.,self.height()-68)/max(h,1e-12))
            cx=min(xs)+w/2; cy=min(ys)+h/2
            def pt(p): return QPointF(self.width()/2+(p[0]-cx)*scale,self.height()/2-(p[1]-cy)*scale)
            if self.g:
                colors=('#e2eef5','#f1e8d9','#e4eee0','#eee5f2')
                painter.setPen(Qt.NoPen)
                for i,face in enumerate(self.g.faces):
                    color=('#e7dbc3' if self.g.face_slope(face)==0 else '#d9e8f1') if self.g.mixed is not None else colors[i%len(colors)]
                    painter.setBrush(QColor(color)); painter.drawPolygon(QPolygonF([pt(p) for p in face.points]))
                painter.setPen(QPen(QColor('#37566b'),1.4)); painter.setBrush(Qt.NoBrush)
                for a,b in self.g.inner_segments: painter.drawLine(pt(a),pt(b))
                painter.setPen(QPen(QColor('#8a8a8a'),.6))
                for a,b in self.tile_strokes:painter.drawLine(pt(a),pt(b))
                painter.setPen(QPen(QColor('#526675'),1.0))
                for face in self.g.faces:
                    for a,b in face.arrow_segments: painter.drawLine(pt(a),pt(b))
                    if self.g.mixed is not None and self.g.face_slope(face)==0:continue
                    p=pt(face.label_point); painter.drawText(p+QPointF(3,-3),f'{self.g.face_slope(face):g}%')
                painter.setPen(QPen(QColor('#888888'),1.0,Qt.DashLine))
                for ring in self.g.holes:
                    painter.setBrush(QColor('#ffffff')); painter.drawPolygon(QPolygonF([pt(p) for p in ring]))
            for o in owned:
                if o.eave_slopes:
                    for (a,b),pitch in zip(_edges(o.ring),o.eave_slopes):
                        painter.setPen(QPen(QColor('#008c79' if pitch else '#777777'),2.4 if pitch else 1.4));painter.drawLine(pt(a),pt(b))
                if o.scope=='slab':
                    painter.setBrush(Qt.NoBrush);painter.setPen(QPen(QColor('#888888'),1.,Qt.DashLine))
                    painter.drawPolygon(QPolygonF([pt(p) for p in o.ring]))
                if o.crosses:
                    painter.setPen(QPen(QColor('#888888'),1.,Qt.DashLine))
                    for a,b in opening_diagonals(o.ring):painter.drawLine(pt(a),pt(b))
            if self.g and self.g.overhang:
                painter.setPen(QPen(QColor('#777777'),1.0,Qt.DashLine)); painter.setBrush(Qt.NoBrush)
                for a,b in _edges(points): painter.drawLine(pt(a),pt(b))
            for i,(a,b) in enumerate(_edges(perimeter)):
                eave=self.slopes[i]>0
                painter.setPen(QPen(QColor('#008c79' if eave else '#686b70'),3.2 if eave else 1.4))
                pa,pb=pt(a),pt(b); painter.drawLine(pa,pb)
                mid=(pa+pb)*.5
                dx,dy=pb.x()-pa.x(),pb.y()-pa.y(); length=max(math.hypot(dx,dy),1.)
                # CCW in world maps to clockwise in the numerical screen coordinates.
                outward=QPointF(-dy/length,dx/length)
                if eave:
                    # Arrow pointing up-slope, into the roof.
                    tip=mid-outward*16; base=mid+outward*2
                    painter.setPen(QPen(QColor('#008c79'),2.))
                    painter.drawLine(base,tip)
                    side=QPointF(dx/length,dy/length)
                    painter.drawLine(tip,tip+outward*7-side*5)
                    painter.drawLine(tip,tip+outward*7+side*5)
                    text=f'ALERO {i+1} · {self.slopes[i]:g}%'
                    metrics=painter.fontMetrics(); width=metrics.horizontalAdvance(text)+14
                    center=mid+outward*17
                    rect=center+QPointF(-width/2,-10)
                    painter.setPen(Qt.NoPen); painter.setBrush(QColor('#008c79'))
                    painter.drawRoundedRect(rect.x(),rect.y(),width,20,9,9)
                    painter.setPen(QColor('#ffffff'))
                    painter.drawText(rect+QPointF(7,14),text)
                else:
                    label=mid+outward*15
                    painter.setPen(QColor('#686b70'))
                    painter.drawText(label+QPointF(-6,4),str(i+1))
            # Select support sides, not the projected external tile edge.
            self.screen_edges=tuple((pt(a),pt(b)) for a,b in _edges(perimeter if self.inclined else points))
            if self.show_profiles:
                for i,(pa,pb) in enumerate(self.screen_edges):
                    if profiles[i] is not None:
                        painter.setPen(QPen(QColor('#b06437'),3.0,Qt.DashLine))
                        painter.drawLine(pa,pb)
                    if i==self.edge_index:
                        painter.setPen(QPen(QColor('#3583bb'),2.0,Qt.DotLine))
                        painter.drawLine(pa,pb)
            if self.is_mixed and self.screen_edges:
                pa,pb=self.screen_edges[self.edge_index]
                painter.setPen(QPen(QColor('#3583bb'),2.0,Qt.DotLine));painter.drawLine(pa,pb)
            painter.end()
        def mousePressEvent(self,event):
            if not (self.show_profiles or self.is_mixed) or not self.screen_edges: return
            pos=event.position(); p=(pos.x(),pos.y())
            ds=sorted((_point_segment_distance(p,(a.x(),a.y()),(b.x(),b.y())),i)
                      for i,(a,b) in enumerate(self.screen_edges))
            if ds[0][0]<=12. and (len(ds)==1 or ds[1][0]-ds[0][0]>1.):
                self.edge_index=ds[0][1]; self.update()
                if self.is_mixed: side_choice.setCurrentIndex(self.edge_index)
                else: open_profiles()
    plan=Plan(); body.addWidget(plan,1)
    controls=QWidget(dialog); right=QVBoxLayout(controls); right.setContentsMargins(0,0,0,0)
    scroll=QScrollArea(dialog); scroll.setWidgetResizable(True); rows=QWidget(); grid=QGridLayout(rows)
    for i,title in enumerate(('Lado','Alero','Pendiente (%)')): grid.addWidget(QLabel(_t(title)),0,i)
    from .mixed_roof import Mixed,default as mixed_default,geometry as mixed_geometry,soffit
    legacy_structure = editing and bool(settings.depth or settings.mixed is not None)
    mixed_settings=settings.mixed or mixed_default(len(points))
    mixed_profiles=list(settings.inclined_edge_profiles or (None,)*len(points)) if settings.mixed is not None else [None]*len(points)
    for i,drop in enumerate(mixed_settings.returns or (0.,)*len(points)):
        if drop:mixed_profiles[i]=(0,drop)
    checks=[]; spins=[]; mixed_rows=[]
    # A side selector and one four-field page replace the wide seven-column
    # table. All parameters for the selected side are visible at once.
    mixed_panel=QWidget(controls); mixed_panel_layout=QVBoxLayout(mixed_panel)
    mixed_panel_layout.setContentsMargins(0,0,0,0)
    side_choice=QComboBox(mixed_panel)
    mixed_panel_layout.addWidget(QLabel(_t('Parámetros mixtos del lado seleccionado')))
    mixed_panel_layout.addWidget(side_choice)
    mixed_stack=QStackedWidget(mixed_panel); mixed_panel_layout.addWidget(mixed_stack)
    band_info=QLabel();band_info.setWordWrap(True);mixed_panel_layout.addWidget(band_info)
    mixed_titles=('Distancia a cumbrera (m)','Pendiente de retorno (%)','Desfase de arranque (m)')
    default=next(s for s in settings.slopes if s>0)
    for i,slope in enumerate(settings.slopes):
        check=QCheckBox(); check.setChecked(slope>0)
        spin=QDoubleSpinBox(); spin.setDecimals(3); spin.setRange(.1,300.); spin.setSingleStep(5.); spin.setValue(slope or default); spin.setEnabled(slope>0)
        grid.addWidget(QLabel(str(i+1)),i+1,0); grid.addWidget(check,i+1,1); grid.addWidget(spin,i+1,2)
        checks.append(check); spins.append(spin)
        if legacy_structure:
            controls_mixed=[];page=QWidget();page_form=QFormLayout(page);page_form.setContentsMargins(0,0,0,0)
            side_choice.addItem(_t('Lado {a0}', a0=i + 1),i)
            for title,value,lo,hi in zip(mixed_titles,mixed_settings.edges[i],(.001,.1,0.),(1000.,300.,20.)):
                ctrl=QDoubleSpinBox();ctrl.setDecimals(3);ctrl.setRange(lo,hi);ctrl.setValue(value)
                page_form.addRow(_t(title),ctrl);controls_mixed.append(ctrl)
            mixed_stack.addWidget(page);mixed_rows.append(tuple(controls_mixed))
    scroll.setWidget(rows);scroll.setMinimumHeight(100);right.addWidget(scroll,1)
    all_same=QPushButton(_t('Igualar pendientes de aleros'));all_same.setToolTip(_t('Aplica la primera pendiente activa a los demás aleros seleccionados.')); right.addWidget(all_same)
    right.addWidget(mixed_panel)
    body.addWidget(controls,1)
    form=QFormLayout(); layout.addLayout(form)
    construction=QComboBox(dialog)
    construction.setObjectName('roofConstruction')
    construction.addItem(_t('Cubierta apoyada sobre forjado plano'),'flat')
    construction.addItem(_t('Cubierta con forjado inclinado'),'inclined')
    if legacy_structure:
        construction.addItem(_t('Cubierta con forjado inclinado y plano'),'mixed')
    construction.setCurrentIndex(2 if legacy_structure and settings.mixed is not None else 1 if settings.depth>0 else 0)
    form.addRow(_t('Tipo de forjado'),construction)
    gable=QCheckBox(_t('Dos faldones rectos'),dialog)
    gable.setChecked(settings.straight_gable)
    gable.setToolTip(_t('Marca dos aleros paralelos y opuestos. Los faldones se recortan al contorno completo y la cota de apoyo se mide desde su borde más bajo.'))
    form.addRow(gable)
    depth=QDoubleSpinBox(); depth.setDecimals(3); depth.setRange(.001,2.); depth.setSingleStep(.05); depth.setValue(settings.depth or DEFAULT_SLAB_M)
    depth.setObjectName('roofSlabDepth')
    shown_depth=depth.value()
    form.addRow(_t('Espesor vertical del forjado (m)'),depth)
    mixed_widgets=[]
    for title,value,lo,hi in (('Desnivel cara superior plana / alero nominal (m)',mixed_settings.deck_rise,0.,20.),('Espesor vertical forjado plano (m)',mixed_settings.deck_depth,.001,2.),('Espesor pavimento (m)',mixed_settings.pavement,.001,.5),('Espesor vertical teja (m)',mixed_settings.tile_depth,.001,.5)):
        ctrl=QDoubleSpinBox();ctrl.setDecimals(3);ctrl.setRange(lo,hi);ctrl.setValue(value);form.addRow(_t(title),ctrl);mixed_widgets.append(ctrl)
    mixed_help=QLabel(_t('Mixta: selecciona las fachadas con teja. Se admiten perímetros con entrantes si los perfiles pueden cerrar sin saltos. El plano de pavimento tiene una cota común. Huecos pasantes sin aleros interiores. El desnivel se mide desde la cara superior del alero nominal, sin teja. Configura canto recto, escalonado o retorno horizontal en Tipo de borde. Escalonado: contorno convexo sin huecos.'))
    mixed_help.setWordWrap(True);form.addRow(mixed_help)
    flight=QDoubleSpinBox(); flight.setDecimals(3); flight.setRange(0.,max(10.,settings.overhang_m)); flight.setSingleStep(.05); flight.setValue(settings.overhang_m)
    shown_flight=flight.value()
    form.addRow(_t('Vuelo perimetral (m)'),flight)
    edge_button=QPushButton(_t('Tipo de borde de forjado por tramo…'),dialog)
    edge_button.setToolTip(_t('Pulsa un lado en la vista previa o selecciona su número. El borde del forjado inclinado corresponde al perímetro exterior.'))
    form.addRow(edge_button)
    edge_status=QLabel(); edge_status.setWordWrap(True); form.addRow(edge_status)
    hole_button=QPushButton(_t('Huecos de cubierta…'),dialog);form.addRow(hole_button)

    flight.setToolTip(_t('Desplazamiento exterior de todos los lados, incluidos los hastiales. El contorno de apoyo se conserva en línea discontinua.'))
    notes=QCheckBox(); notes.setChecked(settings.annotations); form.addRow(_t('Rotular pendientes y flechas'),notes)
    hatch=QComboBox()
    hatch.setObjectName('roofTileFinish')
    hatch.addItem(_t('Sin representación de tejas'),'none')
    hatch.addItem(_t('Rayado de tejas'),'lines')
    hatch.addItem(_t('Sombreado con patrón de teja'),'pattern')
    hatch.setCurrentIndex(hatch.findData('pattern' if settings.tile_pattern else 'lines' if settings.hatch else 'none'))
    form.addRow(_t('Representación de tejas'),hatch)
    status=QLabel(); status.setWordWrap(True);status.setTextInteractionFlags(Qt.TextSelectableByMouse);outer.addWidget(status)
    footer=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
    ok=footer.button(QDialogButtonBox.Ok); ok.setText(_t('Reparar y recalcular') if repairing else _t('Recalcular cubierta') if editing else _t('Crear cubierta')); outer.addWidget(footer)
    result=[None]
    def read():
        thickness=0. if construction.currentData()=='flat' else (settings.depth if settings.depth and depth.value()==shown_depth else depth.value())
        overhang=settings.overhang_m if flight.value()==shown_flight else flight.value()
        drops=tuple(p[1] if p and p[0]==0 else 0. for p in mixed_profiles)
        mixed=(Mixed(*(w.value() for w in mixed_widgets[:3]),tuple(tuple(w.value() for w in row[:3]) for row in mixed_rows),mixed_widgets[3].value(),drops if any(drops) else ()) if construction.currentData()=='mixed' else None)
        ip=[p if p and 2<=p[0]<=6 else None for p in mixed_profiles] if mixed is not None else inclined_profiles
        return Settings(tuple(spin.value() if check.isChecked() else 0. for check,spin in zip(checks,spins)),thickness,notes.isChecked(),hatch.currentData()!='none',settings.level_mode,settings.level_offset_m,overhang,tuple(flat_profiles) if any(flat_profiles) else (),tuple(ip) if any(ip) else (),tuple(owned) if managed[0] else None,mixed,gable.isChecked() and mixed is None,hatch.currentData()=='pattern')
    def update_mix_info():
        i=side_choice.currentIndex()
        if i<0:return
        if not checks[i].isChecked():band_info.setText(_t('Lado sin alero seleccionado.'));return
        run,ret,offset=(w.value() for w in mixed_rows[i]);rise=mixed_widgets[0].value()
        crest=offset+spins[i].value()*run/100.
        if crest<=rise:band_info.setText(_t('La cumbrera debe quedar por encima del pavimento.'));return
        width=run+(crest-rise)*100./ret
        band_info.setText(_t('Banda de teja hasta el pavimento: {a0:.3f} m (sin encuentros con otros aleros).', a0=width))
    def select_mixed_side(i):
        if i<0:return
        plan.edge_index=i;mixed_stack.setCurrentIndex(i);update_mix_info();plan.update()
    side_choice.currentIndexChanged.connect(select_mixed_side)
    def refresh():
        value=read(); plan.slopes=value.slopes
        for check,spin in zip(checks,spins):
            spin.setEnabled(check.isChecked())
        for check,row in zip(checks,mixed_rows):
            for ctrl in row:ctrl.setEnabled(check.isChecked())
        try:
            openings=checked_openings(points,value.openings,value.depth)
            kwargs=dict(holes=holes if openings is None else cutout_rings(openings),overhang=value.overhang_m/factor,courtyards=courtyards(openings))
            if value.mixed is None:plan.g=geometry(points,value.slopes,straight_gable=value.straight_gable,**kwargs)
            else:
                plan.g=mixed_geometry(points,value.slopes,value.mixed,factor,value.depth,**kwargs)
                if any(p and p[0]==0 and not slope for p,slope in zip(mixed_profiles,value.slopes)):
                    raise ValueError('El retorno horizontal requiere un alero seleccionado con pendiente.')
                soffit(plan.g)
            from .roof_slab_edges import checked as checked_edges
            checked_edges(plan.g,value.edge_profiles,factor,holes=None if openings is None else slab_rings(openings))
            from .inclined_slab_edges import checked as checked_inclined
            checked_inclined(plan.g,value.inclined_edge_profiles,factor,value.depth)
            from .roof_hole_edges import checked as checked_hole_edges
            checked_hole_edges(plan.g,openings,factor,value.depth,value.inclined_edge_profiles)
            from .roof_plan_detail import plan_detail
            from .annotations import text_height
            height=text_height(document,factor,text_type='body') if document is not None else .12/factor
            _,plan.tile_strokes=plan_detail(plan.g,factor,hatch=value.hatch,annotations=value.annotations,
                                            label_height=height,tile_pattern=value.tile_pattern)
            datum='borde más bajo' if value.straight_gable else 'alero nominal'
            message=f'{len(plan.g.faces)} superficies · Altura máxima sobre {datum}: {plan.g.max_height*factor:.3f} m'
            if value.mixed is not None:
                deck_area=math.fsum(_area2(f.points)*.5*factor**2 for f in plan.g.faces if plan.g.face_slope(f)==0)
                message+=f' · Pavimento en planta (sin descontar huecos): {deck_area:.2f} m²'
            status.setText(_t(message));status.setToolTip(_t(message))
            ok.setEnabled(True);ok.setToolTip(''); result[0]=value
        except (ValueError,ArithmeticError) as exc:
            plan.g=None; plan.tile_strokes=(); message=f'No se puede recalcular: {exc}';status.setText(_t(message));status.setToolTip(_t(message));ok.setEnabled(False);ok.setToolTip(_t(message)); result[0]=None
        update_mix_info()
        hole_button.setText(_t('Huecos de cubierta… ({a0})', a0=len(owned)))
        plan.update()
    timer=QTimer(dialog); timer.setSingleShot(True); timer.setInterval(80); timer.timeout.connect(refresh)
    def schedule(*_):
        ok.setEnabled(False);status.setText(_t('Comprobando geometría…'));timer.start()
    for i,(check,spin) in enumerate(zip(checks,spins)):
        check.toggled.connect(schedule); spin.valueChanged.connect(schedule)
        check.toggled.connect(lambda enabled,i=i: side_choice.setCurrentIndex(i) if enabled and construction.currentData()=='mixed' else None)
    for row in mixed_rows:
        for ctrl in row:ctrl.valueChanged.connect(schedule)
    for ctrl in mixed_widgets:ctrl.valueChanged.connect(schedule)
    def profile_status():
        nonlocal profiles
        inclined=construction.currentData()!='flat'
        profiles=inclined_profiles if inclined else flat_profiles
        plan.inclined=inclined
        is_mixed=construction.currentData()=='mixed';plan.is_mixed=is_mixed
        if is_mixed:profiles=mixed_profiles
        edge_button.setEnabled(True)
        plan.show_profiles=True
        edge_button.setVisible(plan.show_profiles); edge_status.setVisible(plan.show_profiles)
        n=sum(p is not None and 2<=p[0]<=6 for p in profiles)
        r=sum(p is not None and p[0]==0 for p in profiles)
        c=sum(p is not None and p[0]==7 for p in profiles)
        d=sum(p is not None and p[0]==8 for p in profiles)
        summary=f'{n} tramo(s) escalonados' + (f' · {r} con retorno horizontal' if r else '') + (f' · {c} con chaflán' if c else '') + (f' · {d} con goterón' if d else '')
        edge_status.setText(summary + _t(' · Resto: canto original. ') +
                            (_t('Retorno horizontal en aleros; distancia vertical desde el borde superior del forjado (sin teja). Contornos convexos sin huecos.') if inclined else
                             _t('Si hay un forjado inteligente independiente, prevalece su borde.')))
        if is_mixed:edge_status.setText(summary+_t(' · Resto: canto recto. Retorno horizontal en aleros seleccionados; escalonado en contornos convexos sin huecos.'))
        plan.update()
    def open_profiles():
        panel=QDialog(dialog); panel.setWindowTitle(_t('Tipo de borde de forjado por tramo'))
        frm=QFormLayout(panel)
        which=QComboBox(panel)
        for i in range(len(points)): which.addItem(_t('Tramo {a0}', a0=i + 1),i)
        which.setCurrentIndex(plan.edge_index); frm.addRow(_t('Lado de la cubierta') if construction.currentData()!='flat' else _t('Lado del apoyo'),which)
        kind=QComboBox(panel);kind.addItem(_t('Canto recto'),1);kind.addItem(_t('Escalonado'),2)
        is_inclined=construction.currentData()!='flat'
        kind.addItem(_t('Retorno horizontal inferior'),0)
        if not is_inclined:
            kind.addItem(_t('Chaflán'),7);kind.addItem(_t('Goterón'),8)
        frm.addRow(_t('Tipo'),kind)
        steps=QSpinBox(panel); steps.setRange(2,6); frm.addRow(_t('Escalones'),steps)
        setback=QDoubleSpinBox(panel);setback.setDecimals(3);setback.setRange(.005,1.);setback.setSingleStep(.01);frm.addRow(_t('Retranqueo por escalón (m)'),setback)
        from .inclined_slab_edges import DEFAULT_RETURN_M, RETURN
        drop=QDoubleSpinBox(panel);drop.setDecimals(3);drop.setRange(.001,2.);drop.setSingleStep(.01);drop.setValue(DEFAULT_RETURN_M)
        frm.addRow(_t('Descuelgue vertical del retorno (m)'),drop)
        drop.setToolTip(_t('Desde el borde superior del forjado, sin contar la teja. Retorno horizontal hacia el intradós.') if is_inclined else
                        _t('Canto a plomo hasta el descuelgue; bajo él la cara inferior retorna retranqueada esa misma distancia. Debe ser menor que el espesor del forjado.'))
        chamfer=QDoubleSpinBox(panel);chamfer.setDecimals(3);chamfer.setRange(.005,1.);chamfer.setSingleStep(.01);chamfer.setValue(.15)
        drip=QDoubleSpinBox(panel);drip.setDecimals(3);drip.setRange(.005,.5);drip.setSingleStep(.005);drip.setValue(.05)
        if not is_inclined:
            frm.addRow(_t('Retranqueo inferior del chaflán (m)'),chamfer)
            chamfer.setToolTip(_t('Cara inclinada en todo el espesor: el borde inferior queda retranqueado esta distancia.'))
            frm.addRow(_t('Distancia del goterón al borde (m)'),drip)
            drip.setToolTip(_t('Retranqueo de 2 cm de alto en la cara inferior, a esta distancia del borde exterior.'))
        working=list(profiles); current=[plan.edge_index]
        def enable(*_):
            stepped=kind.currentData()==2;steps.setEnabled(stepped);setback.setEnabled(stepped)
            drop.setEnabled(kind.currentData()==RETURN)
            chamfer.setEnabled(kind.currentData()==7);drip.setEnabled(kind.currentData()==8)
        def save():
            t=kind.currentData()
            working[current[0]]=(steps.value(),setback.value()) if t==2 else (RETURN,drop.value()) if t==RETURN else (7,chamfer.value()) if t==7 else (8,drip.value()) if t==8 else None
        def load(i):
            p=working[i];is_return=p is not None and p[0]==RETURN
            code=RETURN if is_return else p[0] if p and p[0] in (7,8) else 2 if p else 1
            if kind.findData(code)<0: code=1
            kind.setCurrentIndex(kind.findData(code))
            steps.setValue(p[0] if p and 2<=p[0]<=6 else 3);setback.setValue(p[1] if p and 2<=p[0]<=6 else .10)
            drop.setValue(p[1] if is_return else DEFAULT_RETURN_M)
            chamfer.setValue(p[1] if p and p[0]==7 else .15)
            drip.setValue(p[1] if p and p[0]==8 else .05)
            enable()
        def choose(i):
            save();current[0]=i;plan.edge_index=i;plan.update();load(i)
        load(current[0]);kind.currentIndexChanged.connect(enable);which.currentIndexChanged.connect(choose)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,panel);frm.addRow(buttons)
        buttons.accepted.connect(panel.accept);buttons.rejected.connect(panel.reject)
        if panel.exec()==QDialog.Accepted:
            save();profiles[:]=working
            if construction.currentData()=='mixed':side_choice.setCurrentIndex(current[0])
            profile_status();refresh()
    edge_button.clicked.connect(open_profiles)
    def open_holes():
        from .roof_holes_dialog import edit_openings
        current=read()
        try:
            # Uncut reference graph: editing/removing a hole must reveal the
            # original ridge in the nested preview before committing.
            reference=(geometry(points,current.slopes,overhang=current.overhang_m/factor,straight_gable=current.straight_gable) if current.mixed is None else mixed_geometry(points,current.slopes,current.mixed,factor,current.depth,overhang=current.overhang_m/factor))
        except (ValueError,ArithmeticError):reference=None
        def solve_preview(rows):
            kwargs=dict(holes=cutout_rings(rows),overhang=current.overhang_m/factor,courtyards=courtyards(rows))
            g=geometry(points,current.slopes,straight_gable=current.straight_gable,**kwargs) if current.mixed is None else mixed_geometry(points,current.slopes,current.mixed,factor,current.depth,**kwargs)
            from .roof_hole_edges import checked as checked_hole_edges
            checked_hole_edges(g,rows,factor,current.depth,current.inclined_edge_profiles)
            return g
        changed=edit_openings(dialog,points,reference,tuple(owned),current.depth,document,
                              default_pitch=next((s for s in current.slopes if s),30.),solve_preview=solve_preview)
        if changed is not None:
            owned[:]=changed;managed[0]=True;refresh()
    hole_button.clicked.connect(open_holes)
    def show_depth(*_):
        visible=construction.currentData()!='flat'
        is_mixed=construction.currentData()=='mixed'
        depth.setVisible(visible); form.labelForField(depth).setVisible(visible)
        for ctrl in mixed_widgets:ctrl.setVisible(is_mixed);form.labelForField(ctrl).setVisible(is_mixed)
        mixed_panel.setVisible(is_mixed)
        gable.setVisible(not is_mixed)
        if is_mixed:
            side_choice.setCurrentIndex(plan.edge_index)
            instructions.setText(_t('Marca los aleros de fachada que tendrán teja. Pulsa un lado del dibujo o elige su número para editar sus parámetros. Se muestran las zonas inclinadas en azul y el pavimento en beige.'))
        else: instructions.setText(ordinary_help)
        mixed_help.setVisible(is_mixed)
        profile_status()
        if _: schedule()
    construction.currentIndexChanged.connect(show_depth)
    gable.toggled.connect(schedule)
    plan.edge_index=next((i for i,slope in enumerate(settings.slopes) if slope>0),0)
    show_depth()
    depth.valueChanged.connect(schedule); flight.valueChanged.connect(schedule); notes.toggled.connect(schedule); hatch.currentIndexChanged.connect(schedule)
    def uniform():
        first=next((spin.value() for check,spin in zip(checks,spins) if check.isChecked()),None)
        if first is not None:
            for check,spin in zip(checks,spins):
                if check.isChecked(): spin.setValue(first)
        refresh()
    all_same.clicked.connect(uniform)
    def accept():
        timer.stop(); refresh()
        if result[0] is not None: dialog.accept()
    footer.accepted.connect(accept); footer.rejected.connect(dialog.reject)
    refresh()
    return result[0] if dialog.exec()==QDialog.Accepted else None


class SelectedRoofTool(Tool):
    wants_selection=False
    modifies_selection=False
    entity_picker=True
    suppress_selection_highlight=True

    def start(self):
        self.name=COMMAND; self.stage='select'; self.source=None; self.points=(); self.selected=set()
        self.entity_picker=True; self.last_point=None; self.first=None; self.vertices=[]
        try:
            self.doc=_document(self.ctx); actions._check_modelspace(self.doc)
            self.drawing=self.doc.doc; self.space_handle=self.doc.current_space().block_record_handle
            self.axis=tuple(self.ucs().vector_to_world(1.,0.))
            from .structure_catalog import take_dimensions
            values=take_dimensions(self.ctx,self.name,self.doc)
            if values is not None:
                self.default,self.factor,self.depth,self.hatch=values
            else:
                self.default,self.depth,self.hatch=30.,0.,False
                self.factor=_default_scale(self.ctx,self.doc)
            if self.factor is None: self.ctx.finish(); return
            self._begin_points()
        except (ValueError,ArithmeticError) as exc: _report(self.ctx,exc); self.ctx.finish()

    def _check(self):
        if _document(self.ctx) is not self.doc or self.doc.doc is not self.drawing or self.doc.current_space().block_record_handle!=self.space_handle:
            raise ValueError('Continúa en el dibujo Modelo original.')
        actions._check_modelspace(self.doc)
        if self.source is not None and roof_polyline_points(self.doc,self.source)!=self.raw:
            raise ValueError('La polilínea ha cambiado; vuelve a iniciar la herramienta.')

    def _prompt_outline(self):
        self.stage='select'; self.entity_picker=True; self.last_point=None
        self.prompt('Selecciona la polilínea cerrada del apoyo de cubierta [Puntos/Rectángulo] (Intro: Puntos):')

    def _prompt_eaves(self):
        self.entity_picker=True; self.last_point=None
        self.prompt(f'Marca/desmarca aleros ({len(self.selected)}). Esc o Intro para calcular [Todos/Ninguno]:')

    def _nearest(self,point):
        if not self.points: return None
        service=self.ctx.services
        tol=getattr(service,'pick_tolerance',None)
        tol=tol() if callable(tol) else getattr(service,'_pick_tolerance',.025/self.factor)
        if not isinstance(tol,(int,float)) or not math.isfinite(tol) or tol<=0: tol=.025/self.factor
        ds=sorted((_point_segment_distance(point,a,b),i) for i,(a,b) in enumerate(_edges(self.points)))
        if ds[0][0]>tol: return None
        if len(ds)>1 and ds[1][0]-ds[0][0]<=tol*.02: return None
        return ds[0][1]

    def _rectangle(self):
        self._check()
        self.source=None; self.points=(); self.selected.clear(); self.first=None; self.vertices.clear()
        self.stage='first'; self.entity_picker=False; self.last_point=None
        self.prompt('Indica la primera esquina del rectángulo de apoyo de cubierta:')

    def _prompt_points(self):
        self.stage='points'; self.entity_picker=False
        self.last_point=self.vertices[-1] if self.vertices else None
        if self.vertices:
            self.prompt(f'Siguiente vértice del apoyo ({len(self.vertices)}) [Quitar/Cerrar] (Intro cierra):')
        else:
            self.prompt('Primer vértice del apoyo de cubierta [Contorno/Rectángulo]:')

    def _begin_points(self):
        self._check()
        self.source=None; self.points=(); self.selected.clear(); self.first=None; self.vertices.clear()
        self._prompt_points()

    @staticmethod
    def _same_vertex(a,b):
        # A snapped first vertex also closes with a rotated UCS or large WCS
        # coordinates. Do not use the visual pick tolerance as a distance.
        return math.dist(a,b)<=8*max(math.ulp(v) for v in (*a,*b))

    def _close_points(self):
        self._check()
        if len(self.vertices)<3:
            raise ValueError('Indica al menos tres vértices para cerrar el apoyo de cubierta.')
        # The same validation and canonical edge order as an existing polyline.
        # If it fails, leave every provisional point available for Quitar.
        points=normalized_outline(self.vertices)
        self.points=points; self.vertices.clear(); self.selected.clear()
        self.stage='eaves'; self._prompt_eaves()

    def _add_vertex(self,point):
        p=_point(point)
        if self.vertices and self._same_vertex(p,self.vertices[0]):
            self._close_points(); return
        if any(self._same_vertex(p,q) for q in self.vertices):
            raise ValueError('Ese vértice ya pertenece al contorno. Indica otro punto o usa Quitar.')
        if len(self.vertices)>=512:
            raise ValueError('Máximo 512 vértices de trazado y 128 lados efectivos de cubierta.')
        self.vertices.append(p); self._prompt_points()

    def on_point(self,point):
        try:
            self._check()
            if self.stage=='select':
                source=self.ctx.services.pick_entity(point)
                raw=roof_polyline_points(self.doc,source)
                points=normalized_outline(raw)
                self.source,self.raw,self.points=source,raw,points
                self.stage='eaves'; self._prompt_eaves(); return
            if self.stage=='points':
                self._add_vertex(point); return
            if self.stage=='first':
                self.first=rectanglewalls._point(point); self.last_point=self.first
                self.stage='opposite'
                self.prompt('Indica la esquina opuesta del rectángulo de apoyo de cubierta:'); return
            if self.stage=='opposite':
                self.points=normalized_outline(rectanglewalls.rectangle_geometry(self.first,point,axis=self.axis).points)
                self.stage='eaves'; self._prompt_eaves(); return
            if self.stage!='eaves': return
            i=self._nearest(tuple(point[:2]))
            if i is None: raise ValueError('Pulsa cerca del centro del lado que deseas marcar como alero.')
            self.selected.symmetric_difference_update((i,)); self._prompt_eaves()
        except (ValueError,ArithmeticError) as exc: _report(self.ctx,exc)

    def on_option(self,text):
        key=str(text).strip().lower().lstrip('_')
        if (self.stage=='select' or (self.stage=='points' and not self.vertices)) and key in ('p','puntos','points','poligono','polígono','polygon'):
            try: self._begin_points()
            except (ValueError,ArithmeticError) as exc: _report(self.ctx,exc)
            return True
        if self.stage=='select' or (self.stage=='points' and not self.vertices):
            if key in ('r','rectangulo','rectángulo','rectangle'):
                try: self._rectangle()
                except (ValueError,ArithmeticError) as exc: _report(self.ctx,exc)
                return True
            if self.stage=='points' and key in ('c','contorno','contour'):
                self._prompt_outline(); return True
        if self.stage=='points':
            if key in ('q','quitar','d','deshacer','u','undo'):
                if self.vertices: self.vertices.pop()
                self._prompt_points(); return True
            if key in ('c','cerrar','close'):
                self.on_enter(); return True
            return False
        if self.stage!='eaves': return False
        if key in ('t','todos'): self.selected=set(range(len(self.points)))
        elif key in ('n','ninguno'): self.selected.clear()
        else: return False
        self._prompt_eaves(); return True

    def ortho_applies(self): return self.stage=='points'

    def drawn_segments(self):
        # Native OSNAP can find endpoints of the provisional open chain.
        if self.stage!='points': return []
        return [(*a,*b) for a,b in zip(self.vertices,self.vertices[1:])]

    def overlay(self,cursor):
        if self.stage=='points':
            fixed=list(zip(self.vertices,self.vertices[1:])); preview=[]; ghost=[]
            if self.vertices:
                try:
                    p=_point(cursor)
                    if not self._same_vertex(self.vertices[-1],p): preview.append((self.vertices[-1],p))
                    if len(self.vertices)>=2 and not self._same_vertex(self.vertices[0],p): ghost.append((p,self.vertices[0]))
                except (ValueError,ArithmeticError): pass
            return {'chosen':fixed,'preview':preview,'ghost':ghost,'points':list(self.vertices)}
        if self.stage=='opposite':
            try: return {'preview':list(_edges(rectanglewalls.rectangle_geometry(self.first,cursor,axis=self.axis).points))}
            except (ValueError,ArithmeticError): return {}
        if self.stage!='eaves': return {}
        edges=_edges(self.points); i=self._nearest(tuple(cursor[:2]))
        return {'chosen':[edges[j] for j in sorted(self.selected)],
                'ghost':[ab for j,ab in enumerate(edges) if j not in self.selected],
                'preview':[edges[i]] if i is not None else []}

    def on_enter(self):
        if self.stage=='select':
            try: self._begin_points()
            except (ValueError,ArithmeticError) as exc: _report(self.ctx,exc)
            return
        if self.stage=='points':
            try: self._close_points()
            except (ValueError,ArithmeticError) as exc: _report(self.ctx,exc)
            return
        if self.stage!='eaves': return
        if not self.selected: self.ctx.echo(_t('Marca al menos un alero.')); return
        try:
            self._check()
            holes=document_holes(self.doc,self.points)
            from .selected_roof_holes import records
            start=Settings(tuple(self.default if i in self.selected else 0. for i in range(len(self.points))),self.depth,True,self.hatch,openings=records(None,holes))
            parent=getattr(self.ctx.services,'window',None)
            self.stage='dialog'
            value=settings_dialog(parent,self.points,start,self.factor,holes,document=self.doc)
            self.stage='eaves'
            if value is None: self._prompt_eaves(); return
            self._check()
            command=AddSlopedRoofCommand(self.doc,self.points,eave_slopes=value.slopes,metres_per_unit=self.factor,
                inclined_slab_m=value.depth,annotations=value.annotations,hatch=value.hatch,holes=holes,tile_pattern=value.tile_pattern,
                level_mode=value.level_mode,level_offset_m=value.level_offset_m,overhang=value.overhang_m/self.factor,edge_profiles=value.edge_profiles,inclined_edge_profiles=value.inclined_edge_profiles,openings=value.openings,mixed=value.mixed,straight_gable=value.straight_gable)
            command.name='Crear cubierta por aleros'
            self.ctx.execute(command)
            self.ctx.echo(_t('Cubierta creada: {a0} faldones. Doble clic para recalcular las pendientes.', a0=len(command.geometry.faces)))
            self.stage='done'; self.ctx.finish()
        except (ValueError,TypeError,ArithmeticError,KeyError) as exc:
            self.stage='eaves'; _report(self.ctx,exc); self._prompt_eaves()

    def on_cancel(self):
        # Starting another command must never commit a partially picked roof.
        self.stage='done'; self.entity_picker=False; self.last_point=None; self.vertices.clear(); self.ctx.finish()


def escape_filter(ctx,text,state):
    if text!=ESCAPE or getattr(state,'tool','')!=COMMAND: return None
    if getattr(getattr(ctx.host,'viewport',None),'_pan_mode',False): return None
    controller=getattr(ctx.host,'tools',None); tool=getattr(controller,'tool',None)
    if isinstance(tool,SelectedRoofTool) and tool.stage=='eaves' and tool.selected:
        controller.repeat_name=None
        tool.on_enter()
        changed=getattr(controller,'changed',None)
        if changed is not None: changed.emit()
        return CONSUMED
    return None


def handle_double_click(ctx,document,entity):
    from .selected_roof_dxf import marker,groups,read_group,OpenRoofOutline
    from .roof_plan import FRAGMENT,line_role
    from .edit_roofs import EditRoof
    if entity.dxftype() not in ('LINE','MTEXT') or not marker(entity): return False
    try:
        actions._check_modelspace(document)
        if entity.dxftype()=='LINE' and line_role(entity)[:1]==(FRAGMENT,):
            entity=document.doc.entitydb.get(line_role(entity)[1])
            if entity is None or not marker(entity): raise ValueError('La cubierta ha cambiado.')
        items=tuple(groups(document.doc.modelspace()).get(marker(entity)[1],()))
        if entity not in items: raise ValueError('No se puede identificar la cubierta.')
        repairing=False
        try:
            source,annotations,factor,hatch=read_group(items,identify=True)
        except OpenRoofOutline:
            source,annotations,factor,hatch=read_group(items,identify=True,repair_outline=True)
            repairing=True
        from .locking import is_locked_by_architecture
        if any(is_locked_by_architecture(e) or document.doc.layers.get(e.dxf.layer).is_locked() for e in items):
            raise ValueError('Desbloquea las capas de la cubierta para editarla.')
        start=Settings(source.geometry.eave_slopes,source.inclined_slab_m,annotations,hatch,source.level_mode,source.level_offset_m,source.geometry.overhang*factor,source.edge_profiles,source.inclined_edge_profiles,source.openings,source.geometry.mixed,source.geometry.straight_gable,source.tile_pattern)
        value=settings_dialog(ctx.host,source.geometry.points,start,factor,source.geometry.holes,editing=True,repairing=repairing,document=document)
        if value is None or (value==start and not repairing): return True
        if ctx.document is not document: raise ValueError('El dibujo activo ha cambiado.')
        replacement=AddSlopedRoofCommand(document,source.geometry.points,eave_slopes=value.slopes,
            metres_per_unit=factor,inclined_slab_m=value.depth,annotations=value.annotations,hatch=value.hatch,holes=source.geometry.holes,tile_pattern=value.tile_pattern,
            level_mode=value.level_mode,level_offset_m=value.level_offset_m,overhang=value.overhang_m/factor,edge_profiles=value.edge_profiles,inclined_edge_profiles=value.inclined_edge_profiles,openings=value.openings if value.openings is not None else source.openings,mixed=value.mixed,straight_gable=value.straight_gable)
        ctx.execute(EditRoof(document,items,replacement))
        ctx.echo(_t('Cubierta en planta recalculada.'))
    except (ValueError,TypeError,ArithmeticError,KeyError) as exc: ctx.echo(_t(str(exc)))
    return True
