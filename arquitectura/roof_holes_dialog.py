# SPDX-License-Identifier: GPL-3.0-or-later
"""Staged roof-opening editor. No CAD command or DXF write while modal."""
from .textos import _t
from dataclasses import replace
import math
from .selected_roof_holes import Opening, checked, polyline_candidates
from .roofs import _edges, _contains, _point_segment_distance
from .slab_openings import rectangle, opening_diagonals


def parse_vertices(text):
    """One exact WCS X;Y coordinate per line; accepts decimal comma."""
    points=[]
    for line in text.splitlines():
        if not line.strip():
            continue
        columns=line.split(';')
        if len(columns)!=2:
            raise ValueError('Escribe un vértice X; Y por línea, en unidades del dibujo.')
        try: points.append(tuple(float(v.strip().replace(',','.')) for v in columns))
        except ValueError as exc: raise ValueError('Coordenadas de vértice no válidas.') from exc
    return tuple(points)


def edit_courtyard(parent, opening, default_pitch):
    """Edit one finite inner boundary; cancellation never mutates the opening."""
    from PySide6.QtCore import Qt, QPointF
    from PySide6.QtGui import QPainter,QPen,QColor,QPolygonF
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QWidget,
        QScrollArea,QCheckBox,QDoubleSpinBox,QPushButton,QDialogButtonBox)
    dialog=QDialog(parent);dialog.setWindowTitle(_t('Aleros y pendientes del patio'));dialog.resize(720,460)
    layout=QVBoxLayout(dialog)
    info=QLabel(_t('Marca los lados que desaguan al patio. La pendiente se mide hacia su interior. '
                'Todos los aleros exteriores e interiores parten de la misma cota. '
                'Los lados no marcados son estacionarios; el cálculo rechazará encuentros incompatibles.'))
    info.setWordWrap(True);layout.addWidget(info)
    body=QHBoxLayout();layout.addLayout(body,1)
    ring=opening.ring;slopes=opening.eave_slopes or (default_pitch,)*len(ring)
    checks=[];spins=[];result=[None]
    class Plan(QWidget):
        def __init__(self):super().__init__(dialog);self.setMinimumSize(300,280);self.screen_edges=()
        def paintEvent(self,event):
            painter=QPainter(self);painter.setRenderHint(QPainter.Antialiasing);painter.fillRect(self.rect(),QColor('#ffffff'))
            xs,ys=zip(*ring);cx=(min(xs)+max(xs))/2;cy=(min(ys)+max(ys))/2
            scale=min(max(1.,self.width()-70)/max(max(xs)-min(xs),1e-12),max(1.,self.height()-70)/max(max(ys)-min(ys),1e-12))
            def pt(p):return QPointF(self.width()/2+(p[0]-cx)*scale,self.height()/2-(p[1]-cy)*scale)
            painter.setBrush(QColor('#edf3f7'));painter.setPen(Qt.NoPen);painter.drawPolygon(QPolygonF([pt(p) for p in ring]))
            self.screen_edges=tuple((pt(a),pt(b)) for a,b in _edges(ring))
            for i,(a,b) in enumerate(self.screen_edges):
                active=checks[i].isChecked();painter.setPen(QPen(QColor('#008c79' if active else '#777777'),3. if active else 1.5))
                painter.drawLine(a,b);mid=(a+b)*.5
                dx,dy=b.x()-a.x(),b.y()-a.y();length=max(math.hypot(dx,dy),1.)
                # CCW courtyard ring in world coordinates: outward from void is to its right.
                label=mid+QPointF(-dy/length*16,dx/length*16)
                text=f'{i+1}: {spins[i].value():g}%' if active else f'{i+1}: hastial'
                painter.drawText(label+QPointF(-12,4),text)
            painter.end()
        def mousePressEvent(self,event):
            if event.button()!=Qt.LeftButton or not self.screen_edges:return
            pos=event.position();p=(pos.x(),pos.y())
            ds=sorted((_point_segment_distance(p,(a.x(),a.y()),(b.x(),b.y())),i) for i,(a,b) in enumerate(self.screen_edges))
            if ds[0][0]<=12 and (len(ds)==1 or ds[1][0]-ds[0][0]>1):
                check=checks[ds[0][1]];check.setChecked(not check.isChecked())
    plan=Plan();body.addWidget(plan,1)
    scroll=QScrollArea(dialog);scroll.setWidgetResizable(True);panel=QWidget(scroll);form=QGridLayout(panel)
    for i,pitch in enumerate(slopes):
        check=QCheckBox(_t('Alero {a0}', a0=i + 1),panel);check.setChecked(pitch>0)
        spin=QDoubleSpinBox(panel);spin.setRange(.1,300.);spin.setDecimals(2);spin.setSingleStep(1.);spin.setSuffix(' %');spin.setValue(pitch or default_pitch)
        checks.append(check);spins.append(spin);form.addWidget(check,i,0);form.addWidget(spin,i,1)
    form.setRowStretch(len(ring),1);scroll.setWidget(panel);body.addWidget(scroll,1)
    tools=QHBoxLayout();layout.addLayout(tools)
    all_eaves=QPushButton(_t('Marcar todos'));uniform=QPushButton(_t('Igualar pendientes'));ordinary=QPushButton(_t('Convertir en hueco normal'))
    for button in (all_eaves,uniform,ordinary):button.setAutoDefault(False);tools.addWidget(button)
    footer=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);layout.addWidget(footer)
    ok=footer.button(QDialogButtonBox.Ok);ok.setText(_t('Aplicar aleros'))
    def refresh(*_):
        for check,spin in zip(checks,spins):spin.setEnabled(check.isChecked())
        ok.setEnabled(any(c.isChecked() for c in checks));plan.update()
    def mark_all():
        for c in checks:c.setChecked(True)
    def equalize():
        pitch=next((s.value() for c,s in zip(checks,spins) if c.isChecked()),default_pitch)
        for s in spins:s.setValue(pitch)
    def accept():
        result[0]=tuple(s.value() if c.isChecked() else 0. for c,s in zip(checks,spins))
        if any(result[0]):dialog.accept()
    def reset():result[0]=();dialog.accept()
    for c,s in zip(checks,spins):c.toggled.connect(refresh);s.valueChanged.connect(refresh)
    all_eaves.clicked.connect(mark_all);uniform.clicked.connect(equalize);ordinary.clicked.connect(reset)
    footer.accepted.connect(accept);footer.rejected.connect(dialog.reject);refresh()
    return result[0] if dialog.exec()==QDialog.Accepted else None


def edit_edges(parent,opening,depth):
    """The selected side is highlighted in plan; changes remain staged."""
    from PySide6.QtCore import Qt,QPointF
    from PySide6.QtGui import QPainter,QPen,QColor,QPolygonF
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QWidget,
        QComboBox,QSpinBox,QDoubleSpinBox,QPushButton,QDialogButtonBox)
    from .inclined_slab_edges import RETURN,DEFAULT_RETURN_M
    panel=QDialog(parent);panel.setWindowTitle(_t('Tipo de borde de forjado del hueco'));panel.resize(720,440)
    layout=QVBoxLayout(panel)
    info=QLabel(_t('El hueco superior y las pendientes no cambian. Los escalones amplían el hueco hacia el intradós. '
                'El retorno horizontal inferior requiere pendiente que suba hacia el material. '
                'Las medidas se expresan en metros, sin incluir teja o pavimento.'))
    info.setWordWrap(True);layout.addWidget(info)
    body=QHBoxLayout();layout.addLayout(body,1);form=QFormLayout()
    ring=opening.ring;working=list(opening.edge_profiles or (None,)*len(ring));current=[0]
    class Plan(QWidget):
        def __init__(self):super().__init__(panel);self.setMinimumSize(270,250);self.screen_edges=()
        def paintEvent(self,event):
            painter=QPainter(self);painter.setRenderHint(QPainter.Antialiasing);painter.fillRect(self.rect(),QColor('#e5edf2'))
            xs,ys=zip(*ring);cx=(min(xs)+max(xs))/2;cy=(min(ys)+max(ys))/2
            scale=min(max(1.,self.width()-80)/max(max(xs)-min(xs),1e-12),max(1.,self.height()-80)/max(max(ys)-min(ys),1e-12))
            def pt(p):return QPointF(self.width()/2+(p[0]-cx)*scale,self.height()/2-(p[1]-cy)*scale)
            painter.setBrush(QColor('#ffffff'));painter.setPen(Qt.NoPen);painter.drawPolygon(QPolygonF([pt(p) for p in ring]))
            self.screen_edges=tuple((pt(a),pt(b)) for a,b in _edges(ring))
            for i,(a,b) in enumerate(self.screen_edges):
                painter.setPen(QPen(QColor('#b06437' if i==current[0] else '#008c79' if working[i] else '#526675'),3.2 if i==current[0] else 1.8))
                painter.drawLine(a,b);v=b-a;L=max(math.hypot(v.x(),v.y()),1.)
                painter.drawText((a+b)*.5+QPointF(-v.y()/L*20,v.x()/L*20),str(i+1))
            painter.end()
        def mousePressEvent(self,event):
            if event.button()!=Qt.LeftButton:return
            p=event.position();point=p.x(),p.y()
            hits=sorted((_point_segment_distance(point,(a.x(),a.y()),(b.x(),b.y())),i) for i,(a,b) in enumerate(self.screen_edges))
            if hits and hits[0][0]<24:which.setCurrentIndex(hits[0][1])
    plan=Plan();body.addWidget(plan,1);body.addLayout(form,1)
    which=QComboBox(panel)
    for i in range(len(ring)):which.addItem(_t('Tramo {a0}', a0=i + 1),i)
    form.addRow(_t('Lado del hueco'),which)
    kind=QComboBox(panel);kind.addItem(_t('Canto recto'),1);kind.addItem(_t('Escalonado'),2);kind.addItem(_t('Retorno horizontal inferior'),RETURN)
    form.addRow(_t('Tipo'),kind)
    steps=QSpinBox(panel);steps.setRange(2,6);form.addRow(_t('Escalones'),steps)
    setback=QDoubleSpinBox(panel);setback.setDecimals(3);setback.setRange(.001,1.);setback.setSingleStep(.01);form.addRow(_t('Retranqueo por escalón (m)'),setback)
    drop=QDoubleSpinBox(panel);drop.setDecimals(3);drop.setRange(.001,2.);drop.setSingleStep(.01);form.addRow(_t('Descuelgue vertical (m)'),drop)
    if not depth:
        info.setText(_t('Esta construcción no admite remates de hueco. Puedes restablecer todos los cantos rectos.'))
    clear=QPushButton(_t('Restablecer todos los cantos rectos'));form.addRow(clear)
    def enable(*_):
        steps.setEnabled(kind.currentData()==2);setback.setEnabled(kind.currentData()==2);drop.setEnabled(kind.currentData()==RETURN)
    def save():
        t=kind.currentData();working[current[0]]=(steps.value(),setback.value()) if t==2 else (RETURN,drop.value()) if t==RETURN else None
    def load(i):
        p=working[i];ret=p is not None and p[0]==RETURN
        kind.setCurrentIndex(kind.findData(RETURN if ret else 2 if p else 1))
        steps.setValue(p[0] if p and not ret else 3);setback.setValue(p[1] if p and not ret else .10)
        drop.setValue(p[1] if ret else DEFAULT_RETURN_M);enable();plan.update()
    def choose(i):
        if i<0:return
        save();current[0]=i;load(i)
    def reset():
        working[:]=[None]*len(ring);load(current[0])
    load(0);which.currentIndexChanged.connect(choose);kind.currentIndexChanged.connect(enable);clear.clicked.connect(reset)
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,panel);layout.addWidget(buttons)
    buttons.accepted.connect(panel.accept);buttons.rejected.connect(panel.reject)
    if panel.exec()!=QDialog.Accepted:return None
    save();return tuple(working) if any(working) else ()


def edit_openings(parent, points, geometry, openings, depth, document=None, *, default_pitch=30., solve_preview=None):
    from PySide6.QtCore import Qt, QPointF
    from PySide6.QtGui import QPainter, QPen, QColor, QPolygonF
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QWidget,
        QListWidget,QPushButton,QComboBox,QCheckBox,QDialogButtonBox,QPlainTextEdit,QInputDialog)

    dialog=QDialog(parent);dialog.setWindowTitle(_t('Huecos de cubierta'));dialog.resize(960,690)
    layout=QVBoxLayout(dialog)
    info=QLabel(_t('Dibuja los huecos en la planta o selecciona una polilínea cerrada existente. '
                'Un hueco normal recorta los faldones. Configura los aleros del patio para generar nuevos faldones y pendientes. '
                'El alcance de forjado se refiere al forjado generado por esta cubierta, no a otros forjados inteligentes independientes.'))
    info.setWordWrap(True);layout.addWidget(info)
    work=list(openings);pending=[];mode=[None];result=[None];selected=[-1]
    candidates=polyline_candidates(document,points)
    preview=[geometry];calculated=[None,None]
    body=QHBoxLayout();layout.addLayout(body,1)
    right=QWidget(dialog);controls=QVBoxLayout(right);controls.setContentsMargins(0,0,0,0)
    listing=QListWidget(right);controls.addWidget(listing,1)
    scope=QComboBox(right)
    scope.addItem(_t('Tejado y forjado generado'),'both')
    # Existing incompatible scopes must remain visible for repair when the
    # user switches construction. Adding new ones is rejected by checked().
    scope.addItem(_t('Solo tejado'),'roof');scope.addItem(_t('Solo forjado plano generado'),'slab')
    controls.addWidget(QLabel(_t('Alcance del hueco')));controls.addWidget(scope)
    cross=QCheckBox(_t('Dibujar cruces en planta'));controls.addWidget(cross)
    patio=QPushButton(_t('Configurar aleros del patio…'));controls.addWidget(patio)
    edge_button=QPushButton(_t('Configurar tipos de borde del hueco…'));controls.addWidget(edge_button)
    patio_hint=QLabel('');patio_hint.setWordWrap(True);controls.addWidget(patio_hint)
    coords=QPlainTextEdit(right);coords.setPlaceholderText('X; Y\nX; Y\nX; Y');coords.setMinimumHeight(90)
    controls.addWidget(QLabel(_t('Vértices exactos (unidades del dibujo)')));controls.addWidget(coords)
    apply=QPushButton(_t('Aplicar coordenadas / modificar hueco'));controls.addWidget(apply)
    remove=QPushButton(_t('Eliminar hueco seleccionado'));controls.addWidget(remove)
    buttons=QGridLayout();controls.addLayout(buttons)
    add_rect=QPushButton(_t('Añadir rectángulo'));add_poly=QPushButton(_t('Añadir polígono'))
    from_poly=QPushButton(_t('Seleccionar polilínea…'));finish=QPushButton(_t('Cerrar polígono'))
    cancel_draw=QPushButton(_t('Cancelar trazado'));undo_vertex=QPushButton(_t('Quitar último punto'))
    for i,b in enumerate((add_rect,add_poly,from_poly,finish,undo_vertex,cancel_draw)):
        buttons.addWidget(b,i//2,i%2)
    status=QLabel();status.setWordWrap(True);layout.addWidget(status)
    footer=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);layout.addWidget(footer)
    ok=footer.button(QDialogButtonBox.Ok);ok.setText(_t('Aplicar huecos'))
    for b in (add_rect,add_poly,from_poly,finish,cancel_draw,undo_vertex,apply,remove,patio,edge_button):
        b.setAutoDefault(False)
    body.addWidget(right,0)

    class Plan(QWidget):
        def __init__(self):
            super().__init__(dialog);self.setMinimumSize(420,340);self.setMouseTracking(True);self.cursor=None
        def transform(self):
            outer=geometry.eaves if geometry is not None else points
            xs,ys=zip(*outer,*points);w=max(xs)-min(xs);h=max(ys)-min(ys)
            scale=min(max(1.,self.width()-48)/max(w,1e-12),max(1.,self.height()-48)/max(h,1e-12))
            return min(xs)+w/2,min(ys)+h/2,scale
        def screen(self,p):
            x,y,s=self.transform();return QPointF(self.width()/2+(p[0]-x)*s,self.height()/2-(p[1]-y)*s)
        def world(self,p):
            x,y,s=self.transform();return (x+(p.x()-self.width()/2)/s,y-(p.y()-self.height()/2)/s)
        def paintEvent(self,event):
            painter=QPainter(self);painter.setRenderHint(QPainter.Antialiasing);painter.fillRect(self.rect(),QColor('#ffffff'))
            def poly(r): return QPolygonF([self.screen(p) for p in r])
            graph=preview[0]
            if graph is not None:
                painter.setPen(Qt.NoPen)
                for i,face in enumerate(graph.faces):
                    painter.setBrush(QColor(('#e2eef5','#f1e8d9','#e4eee0','#eee5f2')[i%4]));painter.drawPolygon(poly(face.points))
                painter.setBrush(Qt.NoBrush);painter.setPen(QPen(QColor('#7892a6'),1.))
                for a,b in graph.inner_segments:painter.drawLine(self.screen(a),self.screen(b))
            painter.setBrush(Qt.NoBrush);painter.setPen(QPen(QColor('#37566b'),1.6));painter.drawPolygon(poly(points))
            if geometry is not None and geometry.overhang:
                painter.setPen(QPen(QColor('#7892a6'),1.,Qt.DashLine));painter.drawPolygon(poly(geometry.eaves))
            for i,o in enumerate(work):
                color=QColor('#b06437' if i==selected[0] else '#426780')
                pen=QPen(color,2.4 if i==selected[0] else 1.4,Qt.DashLine if o.scope=='slab' else Qt.SolidLine)
                painter.setPen(pen);painter.setBrush(Qt.NoBrush if o.scope=='slab' else QColor('#ffffff'));painter.drawPolygon(poly(o.ring))
                if o.eave_slopes:
                    for (a,b),pitch in zip(_edges(o.ring),o.eave_slopes):
                        painter.setPen(QPen(QColor('#008c79' if pitch else '#777777'),2.6 if pitch else 1.2))
                        pa,pb=self.screen(a),self.screen(b);painter.drawLine(pa,pb)
                        if pitch:painter.drawText((pa+pb)*.5+QPointF(3,-4),f'{pitch:g}%')
                for (a,b),profile in zip(_edges(o.ring),o.edge_profiles):
                    if profile:
                        painter.setPen(QPen(QColor('#b06437'),3.,Qt.DashLine));painter.drawLine(self.screen(a),self.screen(b))
                if o.crosses:
                    painter.setPen(QPen(color,1.,Qt.DashLine))
                    for a,b in opening_diagonals(o.ring):painter.drawLine(self.screen(a),self.screen(b))
                painter.setPen(color);painter.drawText(self.screen(o.ring[0])+QPointF(5,-5),str(i+1))
            if mode[0]=='polyline':
                painter.setPen(QPen(QColor('#008c79'),1.3,Qt.DotLine));painter.setBrush(Qt.NoBrush)
                for _,ring in candidates:painter.drawPolygon(poly(ring))
            if pending:
                painter.setPen(QPen(QColor('#008c79'),1.8,Qt.DashLine));painter.setBrush(Qt.NoBrush)
                if mode[0]=='rectangle' and self.cursor is not None:
                    a,b=pending[0],self.cursor
                    painter.drawPolygon(poly((a,(b[0],a[1]),b,(a[0],b[1]))))
                else:
                    for a,b in zip(pending,pending[1:]):painter.drawLine(self.screen(a),self.screen(b))
                    if self.cursor is not None:painter.drawLine(self.screen(pending[-1]),self.screen(self.cursor))
                for p in pending:painter.drawEllipse(self.screen(p),3.,3.)
            painter.end()
        def mouseMoveEvent(self,event):
            self.cursor=self.world(event.position());self.update()
        def mousePressEvent(self,event):
            if event.button()!=Qt.LeftButton:return
            p=self.world(event.position())
            if mode[0]=='rectangle':
                if not pending:pending.append(p);status.setText(_t('Indica la esquina opuesta.'));self.update()
                else:
                    try:add_ring(rectangle(pending[0],p))
                    except ValueError as exc:status.setText(_t(str(exc)))
            elif mode[0]=='polygon':
                if len(pending)>=124:status.setText(_t('Máximo 124 vértices en total.'));return
                pending.append(p);self.update()
                finish.setEnabled(len(pending)>=3);undo_vertex.setEnabled(True)
            elif mode[0]=='polyline':
                hits=sorted((min(_point_segment_distance(p,a,b) for a,b in _edges(ring)),handle,ring) for handle,ring in candidates)
                if not hits or hits[0][0]*self.transform()[2]>12:
                    status.setText(_t('Pulsa sobre una polilínea verde de la planta.'));return
                try:add_ring(hits[0][2])
                except ValueError as exc:status.setText(_t(str(exc)))
            else:
                for i,o in enumerate(work):
                    if _contains(o.ring,p,1e-8):listing.setCurrentRow(i);break
    plan=Plan();body.insertWidget(0,plan,1)
    busy=[False]

    def check_all(rows):
        return checked(points,tuple(rows),depth)

    def validate():
        try:
            rows=check_all(work)
            if any(o.eave_slopes or o.edge_profiles for o in rows) and solve_preview is not None:
                if calculated[0]!=rows:
                    calculated[:]=[rows,None]
                    try:calculated[1]=solve_preview(rows)
                    except (ValueError,ArithmeticError) as exc:calculated[1]=str(exc)
                if isinstance(calculated[1],str):raise ValueError(calculated[1])
                preview[0]=calculated[1]
                status.setText(_t('{a0} superficies calculadas. Aleros en verde, remates especiales en naranja.', a0=len(preview[0].faces)))
            else:preview[0]=geometry
            result[0]=rows;ok.setEnabled(mode[0] is None);plan.update();return True
        except (ValueError,ArithmeticError) as exc:
            preview[0]=None;result[0]=None;ok.setEnabled(False);status.setText(_t(str(exc)));plan.update();return False

    def describe(o,i):
        name={'both':'Tejado + forjado','roof':'Solo tejado','slab':'Solo forjado'}[o.scope]
        return f'{i+1}. {name} · {len(o.ring)} vértices' + (f' · Patio: {sum(s>0 for s in o.eave_slopes)} aleros' if o.eave_slopes else '') + (f' · {sum(p is not None for p in o.edge_profiles)} remates' if o.edge_profiles else '') + (' · X' if o.crosses else '')

    def select(i):
        selected[0]=i
        busy[0]=True
        try:
            enabled=0<=i<len(work) and mode[0] is None
            for w in (scope,cross,coords,apply,remove):w.setEnabled(enabled)
            patio.setEnabled(enabled and work[i].scope!='slab') if enabled else patio.setEnabled(False)
            edge_button.setEnabled(enabled and (bool(work[i].edge_profiles) or bool(depth and work[i].scope=='both')))
            patio_hint.setText(_t('Patio con aleros propios.') if enabled and work[i].eave_slopes else _t('Hueco normal, sin nuevos faldones.') if enabled else '')
            if 0<=i<len(work):
                o=work[i];scope.setCurrentIndex(scope.findData(o.scope));cross.setChecked(o.crosses)
                coords.setPlainText('\n'.join(f'{x:.15g}; {y:.15g}' for x,y in o.ring))
            else:coords.clear();cross.setChecked(False)
        finally:busy[0]=False
        plan.update()

    def reload(i=-1):
        listing.blockSignals(True);listing.clear()
        for k,o in enumerate(work):listing.addItem(describe(o,k))
        listing.setCurrentRow(i if 0<=i<len(work) else -1);listing.blockSignals(False)
        select(listing.currentRow());validate()

    def end_mode():
        mode[0]=None;pending.clear();plan.cursor=None
        for w in (add_rect,add_poly,from_poly,listing):w.setEnabled(True)
        for w in (finish,cancel_draw,undo_vertex):w.setEnabled(False)
        status.setText('');select(listing.currentRow());validate();plan.update()

    def start_mode(kind):
        end_mode();mode[0]=kind
        for w in (add_rect,add_poly,from_poly,listing,scope,cross,coords,apply,remove,patio,edge_button):w.setEnabled(False)
        cancel_draw.setEnabled(True);ok.setEnabled(False)
        status.setText({'rectangle':'Indica la primera esquina del rectángulo.',
                        'polygon':'Marca los vértices y pulsa Cerrar polígono.',
                        'polyline':'Pulsa una polilínea verde, o Cancela el trazado.'}[kind]);plan.update()

    def add_ring(ring):
        # Default whole package. It can be changed independently afterwards.
        rows=check_all([*work,Opening(tuple(ring))])
        work[:]=rows;end_mode();reload(len(work)-1)

    def close_polygon():
        try:add_ring(tuple(pending))
        except ValueError as exc:status.setText(_t(str(exc)))

    def remove_vertex():
        if pending:pending.pop()
        finish.setEnabled(len(pending)>=3);undo_vertex.setEnabled(bool(pending));plan.update()

    def select_polyline():
        if not candidates:status.setText(_t('No hay polilíneas cerradas de lados rectos completamente interiores.'));return
        names=['Elegir gráficamente en la planta']+[f'{handle} · {len(ring)} vértices · X {ring[0][0]:.6g}, Y {ring[0][1]:.6g}' for handle,ring in candidates]
        choice,accepted=QInputDialog.getItem(dialog,_t('Polilíneas existentes'),_t('Contorno'),names,0,False)
        if not accepted:return
        if choice==names[0]:start_mode('polyline');return
        try:add_ring(candidates[names.index(choice)-1][1])
        except ValueError as exc:status.setText(_t(str(exc)))

    def modify(*_,vertices=False):
        i=selected[0]
        if busy[0] or not 0<=i<len(work):return
        previous=work[i]
        try:
            ring=parse_vertices(coords.toPlainText()) if vertices else previous.ring
            if vertices and (previous.eave_slopes or previous.edge_profiles) and ring!=previous.ring:
                raise ValueError('Para cambiar el contorno, restablece primero sus aleros y tipos de borde especiales.')
            scope_value=scope.currentData()
            if depth and scope_value!='both':raise ValueError('El forjado inclinado necesita un hueco pasante.')
            trial=replace(previous,ring=ring,scope=scope_value,crosses=cross.isChecked())
            # Permit repairing multiple incompatible old scopes after changing
            # to inclined construction. All must pass before OK is enabled.
            rows=list(work);rows[i]=trial
            rows=checked(points,rows,None)
            work[:]=rows;status.setText('');reload(i)
        except ValueError as exc:
            select(i);status.setText(_t(str(exc)))

    def configure_patio():
        i=selected[0]
        if not 0<=i<len(work) or work[i].scope=='slab':return
        slopes=edit_courtyard(dialog,work[i],default_pitch)
        if slopes is None:return
        try:
            rows=list(work);rows[i]=replace(work[i],eave_slopes=slopes)
            work[:]=checked(points,rows,None);status.setText('');reload(i)
        except ValueError as exc:status.setText(_t(str(exc)))

    def configure_edges():
        i=selected[0]
        if not 0<=i<len(work):return
        profiles=edit_edges(dialog,work[i],depth)
        if profiles is None:return
        try:
            rows=list(work);rows[i]=replace(work[i],edge_profiles=profiles)
            work[:]=checked(points,rows,None);status.setText('');reload(i)
        except ValueError as exc:status.setText(_t(str(exc)))

    def delete():
        i=selected[0]
        if 0<=i<len(work):work.pop(i);status.setText('');reload(min(i,len(work)-1))

    def accept():
        if mode[0] is not None:return
        if validate():dialog.accept()

    listing.currentRowChanged.connect(select);scope.currentIndexChanged.connect(modify);cross.toggled.connect(modify)
    apply.clicked.connect(lambda:modify(vertices=True));remove.clicked.connect(delete);patio.clicked.connect(configure_patio);edge_button.clicked.connect(configure_edges)
    add_rect.clicked.connect(lambda:start_mode('rectangle'));add_poly.clicked.connect(lambda:start_mode('polygon'))
    from_poly.clicked.connect(select_polyline);finish.clicked.connect(close_polygon);cancel_draw.clicked.connect(end_mode);undo_vertex.clicked.connect(remove_vertex)
    footer.accepted.connect(accept);footer.rejected.connect(dialog.reject)
    end_mode();reload(0)
    return result[0] if dialog.exec()==QDialog.Accepted else None
