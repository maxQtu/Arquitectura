# SPDX-License-Identifier: GPL-3.0-or-later
"""Visual catalogue and editor: Protecciones y vallados."""
from .textos import _t
from .catalog_appearance import style_catalog_list
from .railings import DEFAULT_HEIGHT, DEFAULT_WIDTH, DEFAULT_SPACING, DEFAULT_PETO_WIDTH, DEFAULT_GLASS_WIDTH, DEFAULT_GLASS_SPACING, DEFAULT_TORSION_HEIGHT, DEFAULT_HANDRAIL_DISTANCE, DEFAULT_HANDRAIL_SPACING, EditRailing, SLAT_DEPTH_M, SLAT_PITCH_M, aligned_centerline, handrail_wall_points

TABS=(('Barandilla',(('Barrotes','ARCHRAILING'),('Cristal','ARCHRAILINGGLASS'),('LISTONES SEPARADORES','ARCHRAILINGSLATS'))),
      ('Vallado',(('Peto','ARCHRAILINGPETO'),('Simple torsión','ARCHRAILINGTORSION'))),
      ('Pasamanos',(('Pasamanos de pared','ARCHHANDRAIL'),)))
ENTRIES=tuple(entry for _,entries in TABS for entry in entries)


def _dimension_fields(form,dialog,values):
    from PySide6.QtWidgets import QDoubleSpinBox
    fields=[]
    limits=(('Altura (m)',.20,5.),('Ancho en planta (m)',.01,.30),('Separación máxima de postes (m)',.10,2.),('Cota de arranque respecto a planta (m)',-1000.,1000.))
    for (label,low,high),value in zip(limits,values):
        spin=QDoubleSpinBox(dialog)
        spin.setDecimals(3);spin.setRange(low,high);spin.setSingleStep(.05 if high>1 else .01)
        spin.setValue(value);form.addRow(_t(label),spin);fields.append(spin)
    return fields


def _coping_field(form,dialog,value='none'):
    from PySide6.QtWidgets import QComboBox
    combo=QComboBox(dialog)
    for label,key in (('Sin albardilla','none'),('Albardilla plana','flat'),('Caída a la izquierda','left'),('Caída a la derecha','right')):
        combo.addItem(label,key)
    combo.setCurrentIndex(combo.findData(value))
    form.addRow(_t('Albardilla (sentido del trazado)'),combo)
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
    dialog=QDialog(ctx.host);dialog.setWindowTitle(_t('Modificar protección / vallado'))
    form=QFormLayout(dialog);kind=QComboBox(dialog)
    for name,value in (('Barrotes','tipo'),('Cristal','cristal'),('LISTONES SEPARADORES','listones'),('Peto','peto'),('Simple torsión','torsion'),('Pasamanos de pared','pasamanos')):kind.addItem(name,value)
    kind.setCurrentIndex(kind.findData(railing.kind));form.addRow(_t('Tipo'),kind)
    names=('height_m','width_m','spacing_m','base_m')
    fields=_dimension_fields(form,dialog,(getattr(railing,name) for name in names))
    shown=tuple(field.value() for field in fields)
    coping=_coping_field(form,dialog,railing.coping)
    side=QComboBox(dialog)
    for label,key in (('Izquierda del sentido de dibujo',1),('Derecha del sentido de dibujo',-1)):
        side.addItem(_t(label),key)
    side.setCurrentIndex(side.findData(railing.side))
    form.addRow(_t('Lado del pasamanos'),side)
    adjust=QCheckBox(_t('Ajustar remates a muros, líneas y petos'),dialog)
    form.addRow(adjust)
    def kind_changed(*_):
        is_peto=kind.currentData()=='peto'
        _show_kind(form,fields,coping,is_peto)
        slats=kind.currentData()=='listones'
        if slats:
            fields[1].setValue(SLAT_DEPTH_M); fields[2].setValue(SLAT_PITCH_M)
        for field in fields[1:3]: field.setEnabled(not slats)
        fields[2].setToolTip(_t('Listones: 3 cm + 7 cm libres = 10 cm de paso.') if slats else '')
        label=form.labelForField(fields[2])
        handrail=kind.currentData()=='pasamanos'
        if label is not None:label.setText(_t('Paso: 3 cm + 7 cm libres (m)') if slats else _t('Separación máxima de soportes (m)') if handrail else _t('Separación máxima de postes (m)'))
        width_label=form.labelForField(fields[1])
        if width_label is not None:width_label.setText(_t('Distancia a la pared (m)') if handrail else _t('Ancho en planta (m)'))
        side.setVisible(handrail)
        side_label=form.labelForField(side)
        if side_label is not None:side_label.setVisible(handrail)
        adjust.setVisible(is_peto and dist(railing.points[0],railing.points[-1])>1e-9)
    kind.currentIndexChanged.connect(kind_changed);kind_changed()
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,dialog)
    buttons.button(QDialogButtonBox.Ok).setText(_t('Aceptar'));buttons.button(QDialogButtonBox.Cancel).setText(_t('Cancelar'))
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
        if updated.kind=='pasamanos':
            new_side=side.currentData()
            if railing.kind=='pasamanos' and new_side!=railing.side:
                # Mirror the axis across the wall line it was drawn on.
                from .annotations import unit_factor
                factor=unit_factor(document)
                wall=handrail_wall_points(railing,factor)
                axis=aligned_centerline(wall,2*updated.width_m/factor,
                                        [new_side]*(len(wall)-1))
                updated=replace(updated,points=axis,side=new_side)
            else:
                updated=replace(updated,side=new_side)
        try:
            if adjust.isVisible() and adjust.isChecked():
                from core.select import GeometryIndex
                from .annotations import unit_factor
                from .peto_ends import refit_insert
                updated=refit_insert(updated,entity,document,GeometryIndex(document),unit_factor(document))
            if updated!=railing:
                ctx.execute(EditRailing(document,entity,updated))
        except (ValueError,TypeError,ArithmeticError) as exc:
            QMessageBox.warning(dialog,_t('Modificar protección / vallado'),_t(str(exc)));return
        dialog.accept()
    buttons.accepted.connect(accept);buttons.rejected.connect(dialog.reject);dialog.exec()


def show_catalog(ctx,*args):
    from PySide6.QtCore import Qt,QSize,QPointF,QRectF
    from PySide6.QtGui import QIcon,QPainter,QColor,QPen,QPixmap
    from PySide6.QtWidgets import (QDialog,QVBoxLayout,QLabel,QListWidget,QListWidgetItem,
        QDialogButtonBox,QAbstractItemView,QFormLayout,QMessageBox,QTabWidget)
    dlg=QDialog(ctx.host);dlg.setWindowTitle(_t('Protecciones y vallados — Arquitectura'));dlg.resize(705,500)
    layout=QVBoxLayout(dlg);layout.addWidget(QLabel(_t('Selecciona la protección o vallado que deseas dibujar.')))
    tabs=QTabWidget(dlg)
    bar=tabs.tabBar();bar.setElideMode(Qt.ElideNone)
    bar.setStyleSheet('QTabBar::tab { min-width: 90px; min-height: 22px; padding: 4px 12px; }')
    layout.addWidget(tabs,1)
    def preview(command):
        pm=QPixmap(190,115);pm.fill(QColor('#ffffff'));p=QPainter(pm);p.setRenderHint(QPainter.Antialiasing)
        blue=QPen(QColor('#456eaf'),1);p.setPen(blue)
        for a,b in (((8,12),(163,12)),((8,17),(168,17)),((163,12),(163,3)),((168,17),(168,3)),((8,12),(8,17))):
            p.drawLine(QPointF(*a),QPointF(*b))
        if command=='ARCHRAILINGSLATS':
            p.fillRect(QRectF(0,0,190,115),QColor('#ffffff'));p.setPen(blue)
            for x in range(10,180,18):
                p.drawRect(QRectF(x,13,5.4,18));p.drawRect(QRectF(x,46,5.4,56))
        elif command=='ARCHHANDRAIL':
            # Same scheme as the other cards: plan strip on top (wall,
            # bracket plates, tube clear of the wall), elevation below
            # (tube with its brackets, nothing reaching the floor).
            p.fillRect(QRectF(0,0,190,115),QColor('#ffffff'));p.setPen(blue)
            p.fillRect(QRectF(8,4,174,7),QColor('#e5e9ec'));p.drawRect(QRectF(8,4,174,7))
            for x in (24,95,166):p.drawRect(QRectF(x-3,11,6,7))
            p.drawRect(QRectF(8,18,174,5))
            p.drawRect(QRectF(8,48,174,7))
            for x in (24,95,166):
                # Frontal bracket: plate rectangle under the tube with
                # its arm in the middle, as drawn in the elevations.
                p.drawRect(QRectF(x-3,55,6,27));p.drawLine(QPointF(x,82),QPointF(x,55))
            p.setPen(QPen(QColor('#888888'),1));p.drawLine(QPointF(8,104),QPointF(182,104))
        elif command=='ARCHRAILINGPETO':
            p.fillRect(QRectF(10,45,170,59),QColor('#e5e9ec'));p.drawRect(QRectF(10,45,170,59))
            p.fillRect(QRectF(6,39,178,8),QColor('#c2cdd5'));p.drawRect(QRectF(6,39,178,8))
        elif command=='ARCHRAILINGTORSION':
            # Chain-link diamonds between posts, as in elevation.
            p.setPen(QPen(QColor('#888888'),1))
            for left,right in ((10,95),(95,180)):
                p.save();p.setClipRect(QRectF(left,44,right-left,60))
                for k in range(-8,24):
                    p.drawLine(QPointF(left+k*8,104),QPointF(left+k*8+60,44))
                    p.drawLine(QPointF(left+k*8,44),QPointF(left+k*8+60,104))
                p.restore()
            p.setPen(blue)
            for x in (8,95,182):p.drawRect(QRectF(x-1.5,40,3,67))
            p.drawLine(QPointF(6.5,40),QPointF(183.5,40));p.drawLine(QPointF(6.5,104),QPointF(183.5,104))
        else:
            for left,right in ((8,95),(95,182)):
                if command=='ARCHRAILINGGLASS':p.fillRect(QRectF(left+1.5,44,right-left-3,55),QColor('#80bff7'))
                else:
                    p.setPen(QPen(QColor('#aaaaaa'),1))
                    for x in range(left+7,right-3,5):p.drawLine(QPointF(x,44),QPointF(x,99))
                p.setPen(blue)
                p.drawLine(QPointF(left+1.5,99),QPointF(right-1.5,99));p.drawLine(QPointF(left+1.5,102),QPointF(right-1.5,102))
            for x in (8,95,182):p.drawRect(QRectF(x-1.5,44,3,63))
            p.drawRect(QRectF(6.5,40,177,4))
        p.end();return QIcon(pm)
    listings=[]
    for tab_name,entries in TABS:
        listing=QListWidget(tabs);style_catalog_list(listing);listing.setViewMode(QListWidget.IconMode)
        listing.setIconSize(QSize(190,115));listing.setGridSize(QSize(215,150));listing.setResizeMode(QListWidget.Adjust)
        listing.setMovement(QListWidget.Static);listing.setSelectionMode(QAbstractItemView.SingleSelection);listing.setWordWrap(True)
        for label,command in entries:
            item=QListWidgetItem(preview(command),label);item.setData(Qt.UserRole,command);listing.addItem(item)
        tabs.addTab(listing,tab_name);listings.append(listing)
    form=QFormLayout()
    fields=_dimension_fields(form,dlg,(DEFAULT_HEIGHT,DEFAULT_WIDTH,DEFAULT_SPACING,0.));coping=_coping_field(form,dlg)
    layout.addLayout(form)
    hint=QLabel(_t('Dibuja por puntos. Tab: centro, izquierda o derecha.\nIntro termina; Cerrar une el último con el primero.'))
    hint.setWordWrap(True);layout.addWidget(hint)
    # Preserve each family's chosen dimensions while switching the catalogue.
    defaults={'ARCHRAILING':(DEFAULT_HEIGHT,DEFAULT_WIDTH,DEFAULT_SPACING),
              'ARCHRAILINGGLASS':(DEFAULT_HEIGHT,DEFAULT_GLASS_WIDTH,DEFAULT_GLASS_SPACING),
              'ARCHRAILINGSLATS':(DEFAULT_HEIGHT,SLAT_DEPTH_M,SLAT_PITCH_M),
              'ARCHRAILINGPETO':(DEFAULT_HEIGHT,DEFAULT_PETO_WIDTH,DEFAULT_SPACING),
              'ARCHRAILINGTORSION':(DEFAULT_TORSION_HEIGHT,DEFAULT_WIDTH,DEFAULT_SPACING),
              'ARCHHANDRAIL':(DEFAULT_HEIGHT,DEFAULT_HANDRAIL_DISTANCE,DEFAULT_HANDRAIL_SPACING)}
    chosen=dict(defaults);current=['ARCHRAILING']
    def command_changed(command):
        if command is None:return
        chosen[current[0]]=tuple(field.value() for field in fields[:3]);current[0]=command
        for field,value in zip(fields,chosen[command]):field.setValue(value)
        _show_kind(form,fields,coping,command=='ARCHRAILINGPETO')
        slats=command=='ARCHRAILINGSLATS'
        for field in fields[1:3]:field.setEnabled(not slats)
        fields[2].setToolTip(_t('3 cm de listón + 7 cm libres.') if slats else '')
        label=form.labelForField(fields[2])
        handrail=command=='ARCHHANDRAIL'
        if label is not None:label.setText(_t('Paso: 3 cm + 7 cm libres (m)') if slats else _t('Separación máxima de soportes (m)') if handrail else _t('Separación máxima de postes (m)'))
        width_label=form.labelForField(fields[1])
        if width_label is not None:width_label.setText(_t('Distancia a la pared (m)') if handrail else _t('Ancho en planta (m)'))
    def listing_changed(listing):
        item=listing.currentItem()
        if item is not None:command_changed(item.data(Qt.UserRole))
    for listing in listings:
        listing.currentRowChanged.connect(lambda _row,listing=listing:listing_changed(listing))
        listing.itemDoubleClicked.connect(lambda item:dlg.accept())
        listing.setCurrentRow(0)
    tabs.currentChanged.connect(lambda index:listing_changed(listings[index]))
    command_changed('ARCHRAILING')
    footer=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);footer.button(QDialogButtonBox.Ok).setText(_t('Dibujar'));layout.addWidget(footer)
    footer.accepted.connect(dlg.accept);footer.rejected.connect(dlg.reject)
    if dlg.exec()!=QDialog.Accepted:return
    listing=listings[tabs.currentIndex()];item=listing.currentItem()
    if item is None:return
    doc=ctx.document
    if doc is None:QMessageBox.warning(dlg,_t('Protecciones y vallados'),_t('Abre primero un dibujo.'));return
    command=item.data(Qt.UserRole)
    values=tuple(f.value() for f in fields[:3])+(coping.currentData() if command=='ARCHRAILINGPETO' else 'none',fields[3].value())
    ctx.host._arquitectura_structure_dimensions=(command,doc,values)
    try:ctx.start_tool(command)
    finally:ctx.host._arquitectura_structure_dimensions=None
