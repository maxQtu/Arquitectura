# SPDX-License-Identifier: GPL-3.0-or-later
"""Finished-floor offsets of slab panels and structural vertical returns."""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Grade:
    kind: str = 'flat'
    start: float = 0.
    end: float = 0.
    direction: tuple = (1.,0.)

    def checked(self):
        if self.kind not in ('flat','slope','step') or not all(
                math.isfinite(value) and abs(value)<=1000. for value in (self.start,self.end)):
            raise ValueError('Indica cotas de forjado entre −1000 y +1000 m.')
        if self.kind=='flat':
            return Grade('flat',self.start,self.start)
        if abs(self.start-self.end)<.001:
            raise ValueError('Las cotas del tramo deben diferir al menos 1 mm.')
        if self.kind=='step':
            return Grade('step',min(self.start,self.end),max(self.start,self.end))
        x,y=self.direction
        length=math.hypot(x,y)
        if not math.isfinite(length) or length<=1e-12:
            raise ValueError('Marca dos puntos distintos para indicar el sentido de la pendiente.')
        return Grade('slope',self.start,self.end,(x/length,y/length))


def plane(slab,factor=1.):
    """Interpolate between the extreme stations along the marked direction."""
    dx,dy=slab.grade.direction
    x,y=slab.footprint[0]
    def station(p):
        return (p[0]-x*factor)*dx+(p[1]-y*factor)*dy
    stations=[station((a*factor,b*factor)) for a,b in slab.footprint]
    first,last=min(stations),max(stations)
    if last-first<=1e-12:
        raise ValueError('El contorno no tiene longitud en el sentido de la pendiente.')
    grade=slab.grade
    slope=(grade.end-grade.start)/(last-first)
    return lambda p:grade.start+slope*(station(p)-first)


def heights(slab,factor,base,lower,upper):
    """Return ordinates in metric coordinates for a band's real surfaces."""
    if slab.grade.kind!='slope':
        return base-lower,base-upper
    top=plane(slab,factor)
    return lambda p:base-lower+top(p),lambda p:base-upper+top(p)


def draw(drawing,slab,factor,base,holes=(),*,flush=False,unified=False):
    from .isometric import _prism
    from .roofs import _contains
    from .slabs import layers, projection_layers

    def scaled(ring):
        return tuple((x*factor,y*factor) for x,y in ring)

    for top_ring,ring,lo,hi in (projection_layers if unified else layers)(slab,factor):
        voids=tuple(scaled(h) for h in holes if all(_contains(ring,p,1e-7/factor) for p in h))
        low,high=heights(slab,factor,base,lo,hi)
        if top_ring!=ring:
            # Chamfered edge: sloped face, not a straight prism.
            from .roof_slab_edges import _frustum
            _frustum(drawing,scaled(top_ring),scaled(ring),low,high,voids,
                     structural=True,flush=flush,masonry='slab')
        else:
            _prism(drawing,scaled(ring),low,high,voids,flush=flush,masonry='slab')


def grade_fields(form,parent,grade=Grade(),*,edit_direction=False):
    from PySide6.QtWidgets import QComboBox,QDoubleSpinBox,QLabel

    kind=QComboBox(parent)
    for label,key in (('Plano','flat'),('Inclinado','slope'),('Salto vertical','step')):
        kind.addItem(label,key)
    kind.setCurrentIndex(kind.findData(grade.kind))
    form.addRow('Tramo de forjado',kind)
    start,end=QDoubleSpinBox(parent),QDoubleSpinBox(parent)
    for label,field,value in (('Cota del tramo',start,grade.start),('Cota final',end,grade.end)):
        field.setDecimals(3)
        field.setRange(-1000.,1000.)
        field.setSingleStep(.01)
        field.setSuffix(' m')
        field.setValue(value)
        form.addRow(label,field)
    angle=None
    if edit_direction:
        angle=QDoubleSpinBox(parent)
        angle.setRange(0.,360.)
        angle.setDecimals(4)
        angle.setSuffix('°')
        angle.setValue(math.degrees(math.atan2(grade.direction[1],grade.direction[0]))%360.)
        form.addRow('Sentido en planta',angle)
    hint=QLabel(parent)
    hint.setWordWrap(True)
    form.addRow(hint)

    def show(*_):
        key=kind.currentData()
        start_label=form.labelForField(start)
        end_label=form.labelForField(end)
        start_label.setText({'flat':'Cota del tramo','slope':'Cota inicial','step':'Cota inferior'}[key])
        end_label.setText('Cota superior' if key=='step' else 'Cota final')
        end.setVisible(key!='flat')
        end_label.setVisible(key!='flat')
        if angle is not None:
            angle.setVisible(key=='slope')
            form.labelForField(angle).setVisible(key=='slope')
        hint.setText({'flat':'Cota relativa al nivel de planta.',
                      'slope':'Las cotas se aplican a los extremos del tramo en el sentido de la pendiente.',
                      'step':'Dibuja la franja que une los paños. Su ancho en planta da el espesor horizontal del salto.'}[key])

    kind.currentIndexChanged.connect(show)
    show()
    shown_angle=angle.value() if angle is not None else None
    shown_start,shown_end=start.value(),end.value()

    def read():
        direction=grade.direction
        if angle is not None and angle.value()!=shown_angle:
            radians=math.radians(angle.value())
            direction=math.cos(radians),math.sin(radians)
        return Grade(kind.currentData(),grade.start if start.value()==shown_start else start.value(),
                     grade.end if end.value()==shown_end else end.value(),direction).checked()
    return read
