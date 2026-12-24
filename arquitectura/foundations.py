# SPDX-License-Identifier: GPL-3.0-or-later
"""Architectural foundation footprints; dimensions are supplied by the user.
The upper surface is at a specified depth below the finished floor datum.
No reinforcement, bearing-capacity or structural design calculations.
"""
from .textos import _t
from dataclasses import dataclass
import math
from .slabs import AddSlab,polygon
from .roofs import roof_polyline_points
from .annotations import unit_factor

LAYER='ARQ-CIMENTACIONES'
APPID='INGECAD_ARCH_FOUNDATION'
MARK='foundation-v1'
TYPES=('LOSA','ZAPATA CORRIDA','ZAPATA AISLADA')
DEFAULTS=((.30,.00,.60),(.50,.30,.60),(.50,.30,1.00)) # illustrative dimensions, not design

@dataclass(frozen=True)
class Foundation:
    points: tuple
    kind: str
    depth_m: float
    offset_m: float
    def checked(self):
        d,o=float(self.depth_m),float(self.offset_m)
        if self.kind not in TYPES or not all(map(math.isfinite,(d,o))) or not .01<=d<=10. or not 0<=o<=30.:
            raise ValueError('Dimensiones de cimentacion no validas.')
        return Foundation(polygon(self.points),self.kind,d,o)


def from_entity(document,e):
    ts=e.get_xdata(APPID); names=[str(t.value) for t in ts if t.code==1000];values=[float(t.value) for t in ts if t.code==1040]
    if len(names)!=2 or names[0]!=MARK or len(values)!=2:raise ValueError('Datos de cimentacion no validos.')
    return Foundation(roof_polyline_points(document,e),names[1],*values).checked()


def read_foundations(document):
    from .roomdetect import _visible
    for e in document.doc.modelspace().query('LWPOLYLINE POLYLINE'):
        if e.has_xdata(APPID) and _visible(document.doc,e):yield from_entity(document,e)


def strip(a,b,width):
    a,b=tuple(a[:2]),tuple(b[:2]);length=math.dist(a,b)
    if length<=1e-9 or not math.isfinite(width) or width<=0:raise ValueError('Indica un tramo y ancho validos.')
    n=(-(b[1]-a[1])*width/(2*length),(b[0]-a[0])*width/(2*length))
    return polygon(((a[0]+n[0],a[1]+n[1]),(b[0]+n[0],b[1]+n[1]),(b[0]-n[0],b[1]-n[1]),(a[0]-n[0],a[1]-n[1])))


class AddFoundation(AddSlab):
    name='Crear cimentacion inteligente'
    # Reuse the verified command lifecycle without changing slab metadata.
    layer=LAYER; appid=APPID
    def __init__(self,document,foundation):
        from .slabs import Slab
        self.foundation=foundation.checked()
        super().__init__(document,Slab(self.foundation.points,'Cimentacion',min(self.foundation.depth_m,2.)))
        from .slabs import APPID as SLAB_APPID
        self.entity.discard_xdata(SLAB_APPID)
        self.entity.set_xdata(APPID,[(1000,MARK),(1000,self.foundation.kind),(1040,self.foundation.depth_m),(1040,self.foundation.offset_m)])


def show_catalog(ctx,*args):
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QFormLayout,QComboBox,QDoubleSpinBox,QDialogButtonBox,QMessageBox
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap,QPainter,QPen,QColor
    dlg=QDialog(ctx.host);dlg.setWindowTitle(_t('Catálogo de cimentaciones — Arquitectura'));dlg.resize(475,350)
    layout=QVBoxLayout(dlg);diagram=QLabel(dlg);diagram.setAlignment(Qt.AlignCenter);layout.addWidget(diagram)
    form=QFormLayout();kind=QComboBox(dlg);kind.addItems(TYPES);form.addRow(_t('Tipo'),kind)
    fields=[]
    for name,lo,hi in (('Canto (m)',.01,10.),('Profundidad de cara superior (m)',0.,30.),('Ancho de zapata corrida (m)',.01,30.)):
        field=QDoubleSpinBox(dlg);field.setDecimals(3);field.setRange(lo,hi);field.setSingleStep(.05);form.addRow(name,field);fields.append(field)
    layout.addLayout(form);hint=QLabel(_t('Dimensiones de dibujo, no cálculo estructural. Dibuja la cimentación en el DXF de planta baja. Profundidad medida desde su suelo terminado.'));hint.setWordWrap(True);layout.addWidget(hint)
    def update(*_):
        i=kind.currentIndex()
        for field,value in zip(fields,DEFAULTS[i]):field.setValue(value)
        fields[2].setVisible(i==1);form.labelForField(fields[2]).setVisible(i==1)
        pm=QPixmap(340,110);pm.fill(QColor('#ffffff'));p=QPainter(pm);p.setPen(QPen(QColor('#456eaf'),1.3));p.setBrush(QColor('#e0e8ee'))
        if i==0:p.drawRect(25,15,145,78)
        elif i==1:p.drawRect(25,40,145,30);p.drawLine(25,55,170,55)
        else:p.drawRect(55,15,85,78);p.drawRect(85,41,25,26)
        p.drawRect(205,67,110,23);p.drawLine(195,25,325,25);p.drawLine(245,25,245,67);p.drawLine(275,25,275,67);p.end();diagram.setPixmap(pm)
    kind.currentIndexChanged.connect(update);update()
    footer=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,dlg);footer.button(QDialogButtonBox.Ok).setText(_t('Dibujar'));footer.accepted.connect(dlg.accept);footer.rejected.connect(dlg.reject);layout.addWidget(footer)
    if dlg.exec()!=QDialog.Accepted:return
    doc=ctx.document
    if doc is None:QMessageBox.warning(dlg,_t('Cimentaciones'),_t('Abre primero un dibujo.'));return
    ctx.host._arquitectura_structure_dimensions=('ARCHFOUNDATION',doc,(kind.currentText(),*[f.value() for f in fields]))
    try:ctx.start_tool('ARCHFOUNDATION')
    finally:ctx.host._arquitectura_structure_dimensions=None


def section_rectangles(source,cut,f,base):
    from .planar_geometry import intervals
    for foundation in source.foundations:
        top=base-foundation.offset_m
        for a,b in intervals(cut,foundation.points,f):yield (a,b,top-foundation.depth_m,top)
