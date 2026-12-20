# SPDX-License-Identifier: GPL-3.0-or-later
"""Assign room groups when inserting or editing a surface table."""
from .textos import _t
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from . import quantities as q
from .roomassoc import boundary_geometry


class RoomTableHighlight(QWidget):
    def __init__(self, viewport, document):
        super().__init__(viewport)
        self.setObjectName("arquitectura_room_table_highlight")
        self.viewport = viewport
        self.document = document
        self.rings = ()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setGeometry(viewport.rect())
        self.hide()
        viewport.installEventFilter(self)

    def select(self, sources):
        rings = []
        for source in sources:
            if not q._on_model(self.document,source):
                continue
            try:
                rings.append(tuple(a for a,_ in boundary_geometry(source).preview_segments()))
            except (ValueError,TypeError,AttributeError,ArithmeticError):
                continue
        self.rings = tuple(rings)
        self.setVisible(bool(self.rings))
        if self.rings:
            self.raise_()
            self.update()

    def eventFilter(self, watched, event):
        if watched is self.viewport and event.type() == QEvent.Type.Resize:
            self.setGeometry(self.viewport.rect())
        return False

    def dispose(self):
        self.select(())
        self.viewport.removeEventFilter(self)
        self.deleteLater()

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor("#f58b20"),2.5))
            painter.setBrush(QColor(245,139,32,55))
            to_screen = self.viewport.view.world_to_screen
            for ring in self.rings:
                painter.drawPolygon(QPolygonF([QPointF(*to_screen(*point)) for point in ring]))
        finally:
            painter.end()

    def frame(self, dialog):
        if not self.rings:
            return
        xs,ys = zip(*(point for ring in self.rings for point in ring))
        x0,y0,x1,y1 = min(xs),min(ys),max(xs),max(ys)
        viewport = self.viewport
        canvas = viewport.rect()
        obscured = canvas.intersected(dialog.frameGeometry().translated(-viewport.mapToGlobal(QPoint())))
        regions = [canvas]
        if not obscured.isEmpty():
            regions = [
                QRect(0,0,obscured.left(),canvas.height()),
                QRect(obscured.right()+1,0,canvas.right()-obscured.right(),canvas.height()),
                QRect(0,0,canvas.width(),obscured.top()),
                QRect(0,obscured.bottom()+1,canvas.width(),canvas.bottom()-obscured.bottom()),
            ]
        width,height = max(x1-x0,1e-12),max(y1-y0,1e-12)
        def fit(area):
            return min(area.width()/width,area.height()/height)
        area = max((r for r in regions if min(r.width(),r.height()) >= 40),key=fit,default=canvas)
        view = viewport.view
        viewport.push_view()
        view.cx,view.cy = (x0+x1)/2,(y0+y1)/2
        view.scale = max(view.MIN_SCALE,min(view.MAX_SCALE,.83*fit(area)))
        view.pan_pixels(area.center().x()-view.width/2,area.center().y()-view.height/2)
        viewport.update()
        self.update()


def configure(parent, document, sources, useful_count, title, groups=None, order=None):
    from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFormLayout,
        QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
        QTableWidgetItem, QVBoxLayout)

    dlg = QDialog(parent)
    dlg.setWindowTitle(_t("Cuadro de superficies"))
    dlg.resize(680,430)
    layout = QVBoxLayout(dlg)
    form = QFormLayout()
    title_edit = QLineEdit(title,dlg)
    title_edit.setMaxLength(160)
    form.addRow(_t("Título"),title_edit)
    layout.addLayout(form)
    guide = QLabel(_t("Escribe el mismo grupo en los recintos que quieras subtotalizar. "
                   "Si dejas vacío el grupo de una superficie construida, se vincula al grupo "
                   "que tenga su mismo nombre."),dlg)
    viewport = getattr(parent,"viewport",None)
    preview = None
    if isinstance(viewport,QWidget) and hasattr(viewport,"view") and hasattr(viewport,"push_view"):
        preview = RoomTableHighlight(viewport,document)
        guide.setText(guide.text()+_t(" Las filas seleccionadas se resaltan en el plano."))
    guide.setWordWrap(True)
    layout.addWidget(guide)

    grid = QTableWidget(len(sources),4,dlg)
    grid.setHorizontalHeaderLabels([_t("Recinto"),_t("Superficie"),_t("Área (m²)"),_t("Grupo")])
    grid.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    row_header = grid.verticalHeader()
    row_header.hide()
    header = grid.horizontalHeader()
    for column in (0,3):
        header.setSectionResizeMode(column,QHeaderView.ResizeMode.Stretch)
    for column in (1,2):
        header.setSectionResizeMode(column,QHeaderView.ResizeMode.ResizeToContents)
    for index,source in enumerate(sources):
        fallback = f"Recinto {index+1}"
        name, area = fallback + " (sin origen)", None
        if source is not None:
            name = q.room_table_name(document,source,fallback)
            try:
                area = q._sum_area(document,(source,))
            except (ValueError,TypeError,ArithmeticError,KeyError,AttributeError):
                pass
        kind = "Útil" if index < useful_count else "Construida"
        for column,value in enumerate((name,kind,q._surface_number(area))):
            item = QTableWidgetItem(value)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            grid.setItem(index,column,item)
        grid.setItem(index,3,QTableWidgetItem(groups[index] if groups is not None else ""))
    if order is not None:
        for position,row in enumerate(order):
            row_header.moveSection(row_header.visualIndex(row),position)
    layout.addWidget(grid)

    order_controls = QHBoxLayout()
    up = QPushButton(_t("Subir"),dlg)
    down = QPushButton(_t("Bajar"),dlg)
    for button in (up,down):
        button.setAutoDefault(False)
        order_controls.addWidget(button)
    order_controls.addStretch()
    layout.addLayout(order_controls)

    batch = QHBoxLayout()
    group_edit = QLineEdit(dlg)
    group_edit.setMaxLength(60)
    group_edit.setPlaceholderText(_t("Nombre del grupo"))
    group_edit.setAccessibleName("Nombre del grupo")
    assign = QPushButton(_t("Asignar a la selección"),dlg)
    assign.setAutoDefault(False)
    assign.setEnabled(False)
    locate = QPushButton(_t("Encuadrar en plano"),dlg)
    locate.setAutoDefault(False)
    locate.setEnabled(False)
    if preview is not None:
        locate.clicked.connect(lambda: preview.frame(dlg))

    def selected_rows():
        return {index.row() for index in grid.selectionModel().selectedRows()}

    def can_move(row,step,selected):
        target = row_header.visualIndex(row)+step
        return 0 <= target < grid.rowCount() and row_header.logicalIndex(target) not in selected

    def update_order_controls(selected):
        up.setEnabled(any(can_move(row,-1,selected) for row in selected))
        down.setEnabled(any(can_move(row,1,selected) for row in selected))

    def move_selected(step):
        selected = selected_rows()
        for row in sorted(selected,key=row_header.visualIndex,reverse=step>0):
            if can_move(row,step,selected):
                position = row_header.visualIndex(row)
                row_header.moveSection(position,position+step)
        if selected:
            edge = min(selected,key=row_header.visualIndex) if step<0 else max(selected,key=row_header.visualIndex)
            grid.scrollToItem(grid.item(edge,0))
        update_order_controls(selected)

    def update_selection():
        rows = grid.selectionModel().selectedRows()
        assign.setEnabled(bool(rows))
        update_order_controls(selected_rows())
        if preview is not None:
            preview.select(sources[index.row()] for index in rows)
            locate.setEnabled(bool(preview.rings))

    grid.itemSelectionChanged.connect(update_selection)
    up.clicked.connect(lambda: move_selected(-1))
    down.clicked.connect(lambda: move_selected(1))
    update_order_controls(set())

    def assign_group():
        name = group_edit.text().strip()
        for index in grid.selectionModel().selectedRows():
            grid.item(index.row(),3).setText(name)

    assign.clicked.connect(assign_group)
    batch.addWidget(group_edit,1)
    batch.addWidget(assign)
    if preview is not None:
        batch.addWidget(locate)
    layout.addLayout(batch)

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,dlg)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_t("Aceptar"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_t("Cancelar"))
    buttons.rejected.connect(dlg.reject)
    layout.addWidget(buttons)
    result = []

    def accept():
        values = [grid.item(index,3).text() for index in range(len(sources))]
        ordering = tuple(row_header.logicalIndex(i) for i in range(len(sources)))
        try:
            options = q._room_table_options(title_edit.text(),useful_count,len(sources),values,ordering)
        except ValueError as exc:
            QMessageBox.warning(dlg,_t("Cuadro de superficies"),_t(str(exc)))
            return
        result[:] = [options["title"],q.room_table_groups(options,len(sources)),ordering]
        dlg.accept()

    buttons.accepted.connect(accept)
    try:
        return tuple(result) if dlg.exec() == QDialog.DialogCode.Accepted else None
    finally:
        if preview is not None:
            preview.dispose()


def handle_double_click(ctx, entity):
    document = ctx.document
    table = q.surface_table_from_entity(document,entity,"room-table")
    if table is None:
        return False
    try:
        if q._locked(document,table):
            raise ValueError("La capa del cuadro de superficies está bloqueada.")
        data = q.quantity_data(table)
        handles = q._refs(q._tags(table))[1:]
        sources = tuple(q._get(document,handle) for handle in handles)
        groups = q.room_table_groups(data,len(sources))
        order = q.room_table_order(data,len(sources))
        result = configure(ctx.host,document,sources,data["useful_count"],data["title"],groups,order)
        if result is not None and ctx.document is document:
            ctx.execute(q.EditRoomTable(document,table,*result))
    except (ValueError,TypeError,AttributeError,ArithmeticError,KeyError) as exc:
        ctx.echo(_t("Cuadro de superficies: ") + _t(str(exc)))
    return True
