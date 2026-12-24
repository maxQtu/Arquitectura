# SPDX-License-Identifier: GPL-3.0-or-later
"""Draw and edit offset zones from the level manager."""
from .textos import _t
from .facade_setup import read_managed_setup
from .level_zones import APPID, COLORS, ChangeZone, Zone, level_for, read_zone, scope_for, validate_zone
from .managed_zones import managed_zones
from .project_levels import project_from_managed_setup
from .tools import _report
from .tools_level_zones import LevelZoneTool


def _edit(parent,document,level_id,ring,before=None):
    from PySide6.QtWidgets import (QDialog,QDialogButtonBox,QDoubleSpinBox,QFormLayout,
                                   QLabel,QLineEdit,QMessageBox)

    setup=read_managed_setup(document)
    project=project_from_managed_setup(document,setup) if setup else None
    level=level_for(project,level_id)
    if level is None or level.reference is None or level.kind=='roof':
        raise ValueError('Selecciona una planta con un DXF asignado en el Gestor de niveles.')
    scope=scope_for(document,level.reference.handle)
    if before is not None and before.scope!=scope:
        from ezdxf.math import Matrix44
        old=Matrix44(before.scope.placement)
        old.inverse()
        new=Matrix44(scope.placement)
        ring=tuple(tuple(new.transform(old.transform((*p,0.))))[:2] for p in ring)
    zones=managed_zones(document)
    dialog=QDialog(parent)
    dialog.setWindowTitle(_t('Zona a otra cota · {a0}', a0=level.name))
    form=QFormLayout(dialog)
    name=QLineEdit(before.name if before else f'Zona {len(zones)+1}',dialog)
    name.setMaxLength(36)
    form.addRow(_t('Nombre'),name)
    offset=QDoubleSpinBox(dialog)
    offset.setDecimals(3);offset.setSingleStep(.05);offset.setRange(-50.,50.)
    offset.setValue(before.offset_m if before else .30)
    form.addRow(_t('Desnivel respecto a la planta (m)'),offset)
    note=QLabel(_t('Un valor positivo sube el suelo de la zona. Un valor negativo lo baja. '
                'La zona comparte la cota de techo de la planta.'),dialog)
    note.setWordWrap(True);form.addRow(note)
    buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel,dialog)
    buttons.button(QDialogButtonBox.Ok).setText(_t('Guardar zona'))
    buttons.button(QDialogButtonBox.Cancel).setText(_t('Cancelar'))
    form.addRow(buttons)
    result=[]

    def apply():
        try:
            zone=Zone(name.text(),level_id,scope,ring,before.color if before else COLORS[len(zones)%len(COLORS)],
                      before.handle if before else '',offset.value())
            validate_zone(document,zone,tuple(z for z in zones if z.handle!=zone.handle))
        except ValueError as exc:
            QMessageBox.warning(dialog,_t('Zona a otra cota'),_t(str(exc)))
            return
        result.append(zone)
        dialog.accept()

    buttons.accepted.connect(apply)
    buttons.rejected.connect(dialog.reject)
    dialog.exec()
    return result[0] if result else None


class ManagedZoneTool(LevelZoneTool):
    def start(self):
        host=getattr(self.ctx.services,'window',None)
        pending=getattr(host,'_arq_managed_zone',None)
        if pending is None:
            self.ctx.echo(_t('Dibuja la zona desde el Gestor de niveles.'))
            self.ctx.finish()
            return
        host._arq_managed_zone=None
        document,self.level_id=pending
        if document is not host.document:
            self.ctx.finish()
            return
        super().start()
        self.name='ARCHMANAGEDZONE'

    def _commit(self,ring):
        from .slabs import polygon
        self._check()
        result=_edit(self.ctx.services.window,self.document,self.level_id,polygon(ring))
        if result is not None:
            self._check()
            self.ctx.execute(ChangeZone(self.document,result))
            self.ctx.echo(_t('Zona guardada. Actualiza las vistas vinculadas para aplicar la nueva cota.'))
        self.ctx.finish()


def edit_zone(ctx,entity):
    if not entity.has_xdata(APPID):return False
    try:
        document=ctx.document
        before=read_zone(document,entity)
        if before.offset_m is None:return False
        result=_edit(ctx.host,document,before.level_id,before.ring,before)
        if result is not None and ctx.document is document:
            ctx.execute(ChangeZone(document,result,entity))
    except (ValueError,KeyError,AttributeError,ArithmeticError) as exc:
        _report(ctx,exc)
    return True


def show_zones(ctx,document,selected_id=None):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QComboBox,QDialog,QDialogButtonBox,QFormLayout,QHBoxLayout,
                                   QListWidget,QListWidgetItem,QMessageBox,QPushButton,QVBoxLayout)
    project=project_from_managed_setup(document,read_managed_setup(document))
    dialog=QDialog(ctx.host)
    dialog.setWindowTitle(_t('Zonas a otra cota — Gestor de niveles'))
    layout=QVBoxLayout(dialog)
    floors=QComboBox(dialog)
    for level in project.levels:
        if level.kind!='roof' and level.reference is not None:
            floors.addItem(f'{level.name} · {level.reference.name}',level.id)
    if floors.count()==0:raise ValueError('Asigna un DXF a una planta antes de dibujar una zona.')
    floors.setCurrentIndex(max(0,floors.findData(selected_id)))
    form=QFormLayout();form.addRow(_t('Planta'),floors);layout.addLayout(form)
    listing=QListWidget(dialog);layout.addWidget(listing)
    actions=QHBoxLayout();layout.addLayout(actions)
    create=QPushButton(_t('Dibujar zona…'),dialog);edit=QPushButton(_t('Editar zona…'),dialog)
    remove=QPushButton(_t('Eliminar zona'),dialog)
    for button in (create,edit,remove):actions.addWidget(button)
    close=QDialogButtonBox(QDialogButtonBox.Close,dialog)
    close.button(QDialogButtonBox.Close).setText(_t('Cerrar'))
    close.rejected.connect(dialog.reject);layout.addWidget(close)
    start=[]

    def selected():
        item=listing.currentItem()
        return document.doc.entitydb.get(item.data(Qt.UserRole)) if item is not None else None

    def row_changed(*_):
        edit.setEnabled(selected() is not None);remove.setEnabled(selected() is not None)

    def refresh(*_):
        listing.clear()
        for zone in managed_zones(document):
            if zone.level_id!=floors.currentData():continue
            item=QListWidgetItem(f'{zone.name} · {zone.offset_m:+.3f} m')
            item.setData(Qt.UserRole,zone.handle);listing.addItem(item)
        if listing.count():listing.setCurrentRow(0)
        row_changed()

    def begin():
        start.append(floors.currentData());dialog.accept()

    def modify(*_):
        entity=selected()
        if entity is not None:edit_zone(ctx,entity);refresh()

    def delete():
        entity=selected()
        if entity is None:return
        if QMessageBox.question(dialog,_t('Eliminar zona'),_t('¿Eliminar la zona y devolver sus elementos a la cota de la planta?'))!=QMessageBox.Yes:return
        try:ctx.execute(ChangeZone(document,None,entity));refresh()
        except ValueError as exc:QMessageBox.warning(dialog,_t('Zonas a otra cota'),_t(str(exc)))

    floors.currentIndexChanged.connect(refresh);listing.currentRowChanged.connect(row_changed)
    listing.itemDoubleClicked.connect(modify)
    create.clicked.connect(begin);edit.clicked.connect(modify);remove.clicked.connect(delete)
    refresh()
    dialog.exec()
    if start and ctx.document is document:
        ctx.host._arq_managed_zone=(document,start[0])
        ctx.start_tool('ARCHMANAGEDZONE')
