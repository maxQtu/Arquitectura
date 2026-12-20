# SPDX-License-Identifier: GPL-3.0-or-later
"""Metric slab types, stored locally; inserted entities own their dimensions."""
from .textos import _t
import json
from .slabs import DEFAULT_TYPES,checked_type,checked_pavement,DEFAULT_PAVEMENT_M

LEGACY_KEY = 'arquitectura/slab_types_v1'
PREVIOUS_KEY = 'arquitectura/slab_types_v2'
KEY = 'arquitectura/slab_types_v3'
FOUNDATION_TYPE = ('Losa de cimentación', .30, 0.)


def structure_types(settings):
    types=load_types(settings)
    if len(types)<200 and not any(n.casefold()==FOUNDATION_TYPE[0].casefold() for n,_,_ in types):
        return (*types,FOUNDATION_TYPE)
    return types


def decode_types(value):
    try:
        raw=json.loads(value); result=[]; seen=set()
        for row in raw:
            if len(row) not in (2,3):raise ValueError('Tipo inválido.')
            name,depth=checked_type(*row[:2]); pavement=checked_pavement(row[2] if len(row)==3 else 0.)
            if name.casefold() in seen: continue
            result.append((name,depth,pavement)); seen.add(name.casefold())
        return tuple(result) if 1<=len(result)<=200 else DEFAULT_TYPES
    except (ValueError,TypeError,ArithmeticError): return DEFAULT_TYPES


def load_types(settings):
    if settings.contains(KEY):
        return decode_types(settings.value(KEY, '', type=str))
    previous = settings.contains(PREVIOUS_KEY)
    if not previous and not settings.contains(LEGACY_KEY):
        return DEFAULT_TYPES

    source_key = PREVIOUS_KEY if previous else LEGACY_KEY
    factory = ((.30,.10),) if previous else ((.30,0.),(.40,0.))
    default_name, default_depth, default_pavement = DEFAULT_TYPES[0]
    types = tuple(
        (name, default_depth, default_pavement)
        if name.casefold() == default_name.casefold() and (depth,pavement) in factory
        else (name, depth, pavement)
        for name, depth, pavement in decode_types(settings.value(source_key, '', type=str))
    )
    settings.setValue(KEY, json.dumps(types, ensure_ascii=False))
    return types


def show_catalog(ctx,*args):
    from PySide6.QtCore import QSettings,Qt
    from PySide6.QtGui import QPixmap,QPainter,QColor,QPen,QPolygonF
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QComboBox,QDoubleSpinBox,
        QLineEdit,QPushButton,QMessageBox,QDialogButtonBox,QCheckBox)
    dlg=QDialog(ctx.host); dlg.setWindowTitle(_t('Estructura — Arquitectura')); dlg.resize(480,420)
    layout=QVBoxLayout(dlg); info=QLabel(_t('Elige o crea un tipo. Forjados y losas de cimentación: contorno 2D, espesor y pavimento como información en el DXF. El canto es editable, no es un cálculo estructural.')); info.setWordWrap(True); layout.addWidget(info)
    settings=QSettings(); types=list(structure_types(settings))
    selector=QComboBox(dlg); name=QLineEdit(dlg); name.setMaxLength(80)
    depth=QDoubleSpinBox(dlg); depth.setDecimals(3); depth.setRange(.01,2.); depth.setSingleStep(.05); depth.setSuffix(' m')
    enabled=QCheckBox(_t('Activar pavimento'),dlg)
    finish=QDoubleSpinBox(dlg); finish.setDecimals(1); finish.setRange(.5,100.); finish.setSingleStep(1.); finish.setSuffix(' cm'); finish.setValue(DEFAULT_PAVEMENT_M*100); finish.setEnabled(False)
    diagram=QLabel(dlg); diagram.setAlignment(Qt.AlignmentFlag.AlignCenter); layout.addWidget(diagram)
    form=QFormLayout(); form.addRow(_t('Tipo'),selector); form.addRow(_t('Nombre'),name); form.addRow(_t('Espesor estructural'),depth); form.addRow(enabled); form.addRow(_t('Espesor de pavimento'),finish); layout.addLayout(form)
    from .slab_grades import Grade
    def draw(*_):
        pm=QPixmap(340,112); pm.fill(QColor('#ffffff')); p=QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor('#456eaf'),1.2)); p.setBrush(QColor('#e4edf6'))
        pts=[(20,8),(144,8),(144,24),(200,24),(200,65),(102,65),(102,50),(20,50)]
        p.drawPolygon(QPolygonF([QPointF(x,y) for x,y in pts])); p.setPen(QColor('#555555')); p.drawText(225,40,'Planta')
        h=8+min(25,depth.value()*36); p.setPen(QPen(QColor('#456eaf'),1.2)); p.drawRect(20,74,180,int(h)); p.drawLine(144,74,144,int(74+h))
        if enabled.isChecked():
            p.setBrush(QColor('#d2d2d2')); p.drawRect(20,66,180,8)
        p.setPen(QColor('#555555')); p.drawText(225,90,f'{depth.value():.3f} m'); p.end(); diagram.setPixmap(pm)
    def load(index):
        if 0<=index<len(types):
            n,d,p=types[index]; name.setText(n); depth.setValue(d); enabled.setChecked(bool(p)); finish.setValue((p or DEFAULT_PAVEMENT_M)*100); draw()
    def reload(index):
        selector.blockSignals(True); selector.clear(); selector.addItems([n for n,_,_ in types]); selector.setCurrentIndex(index); selector.blockSignals(False); load(index)
    def save_type(add=False):
        try:
            entry=(*checked_type(name.text(),depth.value()),checked_pavement(finish.value()/100 if enabled.isChecked() else 0.)); index=selector.currentIndex()
            if add and len(types)>=200: raise ValueError('Máximo 200 tipos de estructura.')
            if any(n.casefold()==entry[0].casefold() for i,(n,_,_) in enumerate(types) if add or i!=index):
                raise ValueError('Ya existe un tipo con ese nombre.')
            if add: types.append(entry); index=len(types)-1
            else: types[index]=entry
            settings.setValue(KEY,json.dumps(types,ensure_ascii=False)); reload(index)
        except (ValueError,TypeError) as exc: QMessageBox.warning(dlg,_t('Estructura'),_t(str(exc)))
    row=QHBoxLayout(); save=QPushButton(_t('Guardar tipo'),dlg); add=QPushButton(_t('Añadir tipo'),dlg); row.addWidget(save); row.addWidget(add); layout.addLayout(row)
    save.clicked.connect(lambda:save_type(False)); add.clicked.connect(lambda:save_type(True))
    selector.currentIndexChanged.connect(load); depth.valueChanged.connect(draw); enabled.toggled.connect(finish.setEnabled); enabled.toggled.connect(draw); finish.valueChanged.connect(draw); reload(0)
    hint=QLabel(_t('Dibuja el perímetro por puntos, o selecciona Contorno/Rectángulo. Los tipos guardados no modifican forjados ya insertados.')); hint.setWordWrap(True); layout.addWidget(hint)
    footer=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,dlg); footer.button(QDialogButtonBox.Ok).setText(_t('Dibujar')); footer.accepted.connect(dlg.accept); footer.rejected.connect(dlg.reject); layout.addWidget(footer)
    opening=footer.addButton(_t('Hueco en forjado'),QDialogButtonBox.ActionRole)
    opening.clicked.connect(lambda:dlg.done(2))
    edge=footer.addButton(_t('Borde de forjado'),QDialogButtonBox.ActionRole);edge.clicked.connect(lambda:dlg.done(3))
    result=dlg.exec()
    if result in (2,3):
        if ctx.document is None: QMessageBox.warning(dlg,_t('Estructura'),_t('Abre primero un dibujo.')); return
        ctx.start_tool('ARCHSLABOPENING' if result==2 else 'ARCHSLABEDGE'); return
    if result!=QDialog.Accepted: return
    doc=ctx.document
    if doc is None: QMessageBox.warning(dlg,_t('Estructura'),_t('Abre primero un dibujo.')); return
    try: dimensions=(*checked_type(name.text(),depth.value()),checked_pavement(finish.value()/100 if enabled.isChecked() else 0.),Grade())
    except ValueError as exc: QMessageBox.warning(dlg,_t('Estructura'),_t(str(exc))); return
    ctx.host._arquitectura_structure_dimensions=('ARCHSLAB',doc,dimensions)
    try: ctx.start_tool('ARCHSLAB')
    finally: ctx.host._arquitectura_structure_dimensions=None
