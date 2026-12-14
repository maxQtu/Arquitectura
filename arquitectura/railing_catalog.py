# SPDX-License-Identifier: GPL-3.0-or-later
"""Visual catalogue and editor of the fixed railing types."""
from .catalog_appearance import style_catalog_list
from .railings import DEFAULT_HEIGHT, DEFAULT_WIDTH, DEFAULT_SPACING, DEFAULT_PETO_WIDTH, DEFAULT_GLASS_WIDTH, DEFAULT_GLASS_SPACING, EditRailing, SLAT_DEPTH_M, SLAT_PITCH_M

ENTRIES=(('Barrotes','ARCHRAILING'),('Cristal','ARCHRAILINGGLASS'),('Peto','ARCHRAILINGPETO'),('LISTONES SEPARADORES','ARCHRAILINGSLATS'))


def _dimension_fields(form,dialog,values):
    from PySide6.QtWidgets import QDoubleSpinBox
    fields=[]
    limits=(('Altura (m)',.20,5.),('Ancho en planta (m)',.01,.30),('Separación máxima de postes (m)',.10,2.),('Cota de arranque respecto a planta (m)',-1000.,1000.))
    for (label,low,high),value in zip(limits,values):
        spin=QDoubleSpinBox(dialog)
        spin.setDecimals(3);spin.setRange(low,high);spin.setSingleStep(.05 if high>1 else .01)
        spin.setValue(value);form.addRow(label,spin);fields.append(spin)
    return fields


def _coping_field(form,dialog,value='none'):
    from PySide6.QtWidgets import QComboBox
    combo=QComboBox(dialog)
    for label,key in (('Sin albardilla','none'),('Albardilla plana','flat'),('Caída a la izquierda','left'),('Caída a la derecha','right')):
        combo.addItem(label,key)
    combo.setCurrentIndex(combo.findData(value))
    form.addRow('Albardilla (sentido del trazado)',combo)
    return combo


def _show_kind(form,fields,coping,is_peto):
    # setRowVisible is available on current Qt; use widgets for older Qt6.
    for field,shown in ((fields[2],not is_peto),(coping,is_peto)):
        field.setVisible(shown)
        label=form.labelForField(field)
        if label is not None:label.setVisible(shown)


def edit_railing_dialog(ctx,document,entity,railing):
    from dataclasses import replace
    from math import dist
    from PySide6.QtWidgets import QCheckBox,QComboBox,QDialog,QDialogButtonBox,QFormLayout,QMessageBox
    dialog=QDialog(ctx.host);dialog.setWindowTitle('Modificar barandilla / peto')
    form=QFormLayout(dialog);kind=QComboBox(dialog)
    for name,value in (('Barrotes','tipo'),('Cristal','cristal'),('Peto','peto'),('LISTONES SEPARADORES','listones')):kind.addItem(name,value)
    kind.setCurrentIndex(kind.findData(railing.kind));form.addRow('Tipo',kind)
    names=('height_m','width_m','spacing_m','base_m')
    fields=_dimension_fields(form,dialog,(getattr(railing,name) for name in names))
    shown=tuple(field.value() for field in fields)
    coping=_coping_field(form,dialog,railing.coping)
    adjust=QCheckBox('Ajustar remates a muros, líneas y petos',dialog)
    form.addRow(adjust)
    def kind_changed(*_):
        is_peto=kind.currentData()=='peto'
        _show_kind(form,fields,coping,is_peto)
        slats=kind.currentData()=='listones'
        if slats:
            fields[1].setValue(SLAT_DEPTH_M); fields[2].setValue(SLAT_PITCH_M)
        for field in fields[1:3]: field.setEnabled(not slats)
        fields[2].setToolTip('Listones: 3 cm + 7 cm libres = 10 cm de paso.' if slats else '')
        label=form.labelForField(fields[2])
        if label is not None:label.setText('Paso: 3 cm + 7 cm libres (m)' if slats else 'Separación máxima de postes (m)')
        adjust.setVisible(is_peto and dist(railing.points[0],railing.points[-1])>1e-9)
    kind.currentIndexChanged.connect(kind_changed);kind_changed()
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,dialog)
    buttons.button(QDialogButtonBox.Ok).setText('Aceptar');buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
    form.addRow(buttons);original=entity.dxf.name
    def accept():
        if ctx.document is not document or not entity.is_alive or entity.dxf.name!=original:
            dialog.reject();return
        values={name:field.value() for name,field,before in zip(names,fields,shown) if field.value()!=before}
        is_peto=kind.currentData()=='peto'
        selected_coping=coping.currentData() if is_peto else 'none'
        updated=replace(railing,kind=kind.currentData(),coping=selected_coping,
                        end_slopes=railing.end_slopes if is_peto else (0.,0.),
                        coping_end_offsets=railing.coping_end_offsets if selected_coping!='none' else (0.,0.),**values)
        try:
            if adjust.isVisible() and adjust.isChecked():
                from core.select import GeometryIndex
                from .annotations import unit_factor
                from .peto_ends import refit_insert
                updated=refit_insert(updated,entity,document,GeometryIndex(document),unit_factor(document))
            if updated!=railing:
                ctx.execute(EditRailing(document,entity,updated))
        except (ValueError,TypeError,ArithmeticError) as exc:
            QMessageBox.warning(dialog,'Modificar barandilla / peto',str(exc));return
        dialog.accept()
    buttons.accepted.connect(accept);buttons.rejected.connect(dialog.reject);dialog.exec()


def show_catalog(ctx,*args):
    from PySide6.QtCore import Qt,QSize,QPointF,QRectF
    from PySide6.QtGui import QIcon,QPainter,QColor,QPen,QPixmap
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QLabel,QListWidget,QListWidgetItem,
        QDialogButtonBox,QAbstractItemView,QFormLayout,QMessageBox)
    dlg=QDialog(ctx.host);dlg.setWindowTitle('Barandilla — Arquitectura');dlg.resize(705,455)
    layout=QVBoxLayout(dlg);layout.addWidget(QLabel('Selecciona la barandilla o peto que deseas dibujar.'))
    listing=QListWidget(dlg);style_catalog_list(listing);listing.setViewMode(QListWidget.IconMode)
    listing.setIconSize(QSize(190,115));listing.setGridSize(QSize(215,150));listing.setResizeMode(QListWidget.Adjust)
    listing.setMovement(QListWidget.Static);listing.setSelectionMode(QAbstractItemView.SingleSelection);listing.setWordWrap(True)
    layout.addWidget(listing,1);form=QFormLayout()
    fields=_dimension_fields(form,dlg,(DEFAULT_HEIGHT,DEFAULT_WIDTH,DEFAULT_SPACING,0.));coping=_coping_field(form,dlg)
    layout.addLayout(form)
    hint=QLabel('Dibuja por puntos. Tab: centro, izquierda o derecha.\nIntro termina; Cerrar une el último con el primero.')
    hint.setWordWrap(True);layout.addWidget(hint)
    def preview(i):
        pm=QPixmap(190,115);pm.fill(QColor('#ffffff'));p=QPainter(pm);p.setRenderHint(QPainter.Antialiasing)
        blue=QPen(QColor('#456eaf'),1);p.setPen(blue)
        for a,b in (((8,12),(163,12)),((8,17),(168,17)),((163,12),(163,3)),((168,17),(168,3)),((8,12),(8,17))):
            p.drawLine(QPointF(*a),QPointF(*b))
        if i==3:
            p.setPen(blue)
            p.fillRect(QRectF(0,0,190,115),QColor('#ffffff'))
            for x in range(10,180,18):
                p.drawRect(QRectF(x,13,5.4,18))
                p.drawRect(QRectF(x,46,5.4,56))
        elif i==2:
            p.fillRect(QRectF(10,45,170,59),QColor('#e5e9ec'));p.drawRect(QRectF(10,45,170,59))
            p.fillRect(QRectF(6,39,178,8),QColor('#c2cdd5'));p.drawRect(QRectF(6,39,178,8))
        else:
            for left,right in ((8,95),(95,182)):
                if i==1:p.fillRect(QRectF(left+1.5,44,right-left-3,55),QColor('#80bff7'))
                else:
                    p.setPen(QPen(QColor('#aaaaaa'),1))
                    for x in range(left+7,right-3,5):p.drawLine(QPointF(x,44),QPointF(x,99))
                p.setPen(blue)
                p.drawLine(QPointF(left+1.5,99),QPointF(right-1.5,99));p.drawLine(QPointF(left+1.5,102),QPointF(right-1.5,102))
            for x in (8,95,182):p.drawRect(QRectF(x-1.5,44,3,63))
            p.drawRect(QRectF(6.5,40,177,4))
        p.end();return QIcon(pm)
    for i,(label,command) in enumerate(ENTRIES):
        item=QListWidgetItem(preview(i),label);item.setData(Qt.UserRole,command);listing.addItem(item)
    # Preserve each family's chosen width while switching the catalogue.
    widths={0:DEFAULT_WIDTH,1:DEFAULT_GLASS_WIDTH,2:DEFAULT_PETO_WIDTH,3:SLAT_DEPTH_M};old=[0]
    spacings={i:DEFAULT_SPACING for i in widths};spacings[1]=DEFAULT_GLASS_SPACING;spacings[3]=SLAT_PITCH_M
    def row_changed(row):
        if row<0:return
        widths[old[0]]=fields[1].value();spacings[old[0]]=fields[2].value();old[0]=row
        fields[1].setValue(widths[row]);fields[2].setValue(spacings[row]);_show_kind(form,fields,coping,row==2)
        for field in fields[1:3]: field.setEnabled(row!=3)
        fields[2].setToolTip('3 cm de listón + 7 cm libres.' if row==3 else '')
        label=form.labelForField(fields[2])
        if label is not None:label.setText('Paso: 3 cm + 7 cm libres (m)' if row==3 else 'Separación máxima de postes (m)')
    listing.currentRowChanged.connect(row_changed);listing.setCurrentRow(0);row_changed(0)
    footer=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);footer.button(QDialogButtonBox.Ok).setText('Dibujar');layout.addWidget(footer)
    footer.accepted.connect(dlg.accept);footer.rejected.connect(dlg.reject);listing.itemDoubleClicked.connect(lambda item:dlg.accept())
    if dlg.exec()!=QDialog.Accepted or listing.currentItem() is None:return
    doc=ctx.document
    if doc is None:QMessageBox.warning(dlg,'Barandilla','Abre primero un dibujo.');return
    command=listing.currentItem().data(Qt.UserRole)
    values=tuple(f.value() for f in fields[:3])+(coping.currentData() if command=='ARCHRAILINGPETO' else 'none',fields[3].value())
    ctx.host._arquitectura_structure_dimensions=(command,doc,values)
    try:ctx.start_tool(command)
    finally:ctx.host._arquitectura_structure_dimensions=None
