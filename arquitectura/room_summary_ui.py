# SPDX-License-Identifier: GPL-3.0-or-later
"""Configuration dialog, double-click edit and external reload integration."""
from .textos import _t
from . import quantities as q
from . import room_summary as rs


def _key(root, spec):
    return (root.dxf.handle if root is not None else "0", spec.get("group"), spec.get("xref"))


def configure(parent, document, available, *, existing=None, title=rs.DEFAULT_TITLE, total=rs.DEFAULT_TOTAL):
    """Pick, order and group rows before applying the quantity of each source."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QAbstractItemView, QDialog, QVBoxLayout, QHBoxLayout,
        QFormLayout, QLineEdit, QLabel, QTableWidget, QTableWidgetItem, QHeaderView,
        QDialogButtonBox, QMessageBox, QPushButton, QSpinBox)
    dlg = QDialog(parent)
    dlg.setWindowTitle(_t("Cuadro resumen de superficies"))
    dlg.resize(950, 430)
    layout = QVBoxLayout(dlg)
    form = QFormLayout()
    title_edit = QLineEdit(title, dlg); title_edit.setMaxLength(160)
    total_edit = QLineEdit(total, dlg); total_edit.setMaxLength(160)
    form.addRow(_t("Título"), title_edit); form.addRow(_t("Rótulo del total"), total_edit)
    layout.addLayout(form)
    message = QLabel(_t("Marca los cuadros que quieres incluir. Las superficies por unidad se multiplican "
                     "por las unidades indicadas. Escribe el mismo grupo en las filas que quieras subtotalizar."))
    message.setWordWrap(True); layout.addWidget(message)
    # Keep existing rows in their original order, including missing sources.
    selected = {_key(root, spec) for root, spec in (existing if existing is not None else available)}
    pairs = list(existing or ())
    keys = {_key(root, spec) for root, spec in pairs}
    for root, spec in available:
        if _key(root, spec) not in keys:
            pairs.append((root, spec)); keys.add(_key(root, spec))
    grid = QTableWidget(len(pairs), 6, dlg)
    grid.setHorizontalHeaderLabels([_t("Incluir"), _t("Cuadro / origen"), _t("Útil / construida por unidad"),
                                    _t("Nombre personalizado"), _t("Grupo"), _t("Unidades")])
    grid.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    grid.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    row_header = grid.verticalHeader()
    row_header.hide()
    header = grid.horizontalHeader()
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
    header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
    header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
    header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)

    class NameEdit(QLineEdit):
        def __init__(self, value, row):
            super().__init__(value, grid)
            self.row = row

        def focusInEvent(self, event):
            super().focusInEvent(event)
            grid.setCurrentCell(self.row, 1)

    class UnitsEdit(QSpinBox):
        def __init__(self, value, row):
            super().__init__(grid)
            self.row = row
            self.setRange(1, rs.MAX_UNITS)
            self.setValue(value)
            self.setAccessibleName("Unidades")

        def focusInEvent(self, event):
            super().focusInEvent(event)
            grid.setCurrentCell(self.row, 1)

    for i, (root, spec) in enumerate(pairs):
        choice = QTableWidgetItem()
        choice.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
        choice.setCheckState(Qt.CheckState.Checked if _key(root, spec) in selected else Qt.CheckState.Unchecked)
        grid.setItem(i, 0, choice)
        name, area = spec.get("fallback", "Cuadro"), "— / —"
        try:
            data, useful, built, _, _ = rs._resolve(document, root, spec)
            name = rs._name(data, i)
            area = q._surface_number(useful) + " / " + q._surface_number(built)
        except (ValueError, TypeError, KeyError, ArithmeticError, AttributeError, OSError):
            name += " (origen no disponible)"
        if spec.get("xref"):
            name += " · " + spec["xref"]
        for col, value in ((1, name), (2, area)):
            item = QTableWidgetItem(value); item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            grid.setItem(i, col, item)
        edit = NameEdit(spec.get("label", ""), i)
        edit.setMaxLength(160)
        edit.setPlaceholderText(_t("Automático"))
        grid.setCellWidget(i, 3, edit)
        group = NameEdit(spec.get("row_group", ""), i)
        group.setMaxLength(60)
        group.setPlaceholderText(_t("Sin grupo"))
        group.setAccessibleName("Grupo")
        grid.setCellWidget(i, 4, group)
        grid.setCellWidget(i, 5, UnitsEdit(rs._unit_count(spec.get("units",1)), i))
    layout.addWidget(grid)

    order_controls = QHBoxLayout()
    up = QPushButton(_t("Subir"), dlg)
    down = QPushButton(_t("Bajar"), dlg)
    for button in (up, down):
        button.setAutoDefault(False)
        order_controls.addWidget(button)
    order_controls.addStretch()
    layout.addLayout(order_controls)

    def update_order_controls():
        position = row_header.visualIndex(grid.currentRow())
        up.setEnabled(position > 0)
        down.setEnabled(0 <= position < grid.rowCount() - 1)

    def move_selected(step):
        row = grid.currentRow()
        position = row_header.visualIndex(row)
        target = position + step
        if position >= 0 and 0 <= target < grid.rowCount():
            row_header.moveSection(position, target)
            grid.scrollToItem(grid.item(row, 1))
            update_order_controls()

    grid.currentCellChanged.connect(update_order_controls)
    up.clicked.connect(lambda: move_selected(-1))
    down.clicked.connect(lambda: move_selected(1))
    if pairs:
        grid.setCurrentCell(0, 1)
    update_order_controls()

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dlg)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_t("Aceptar"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_t("Cancelar"))
    buttons.rejected.connect(dlg.reject); layout.addWidget(buttons)
    result = []
    def accept():
        try:
            chosen = []
            for position in range(grid.rowCount()):
                row = row_header.logicalIndex(position)
                if grid.item(row, 0).checkState() == Qt.CheckState.Checked:
                    root, spec = pairs[row]
                    chosen.append((root, {**spec, "label": grid.cellWidget(row, 3).text().strip(),
                                          "row_group": grid.cellWidget(row, 4).text().strip(),
                                          "units": grid.cellWidget(row, 5).value()}))
            options = rs._options(chosen, title_edit.text(), total_edit.text())
            if existing is None:
                rs.add_summary(document, chosen, (0, 0), title=options["title"], total_label=options["total_label"])
            result[:] = [chosen, options["title"], options["total_label"]]
            dlg.accept()
        except (ValueError, TypeError, ArithmeticError) as exc:
            QMessageBox.warning(dlg, _t("Cuadro resumen"), _t(str(exc)))
    buttons.accepted.connect(accept)
    return tuple(result) if dlg.exec() == QDialog.DialogCode.Accepted else None


def handle_double_click(ctx, entity):
    document = ctx.document
    table = rs.summary_from_entity(document, entity)
    if table is None:
        return False
    try:
        if q._locked(document, table):
            raise ValueError("La capa del cuadro resumen está bloqueada.")
        data = q.quantity_data(table)
        roots = [q._get(document, h) for h in q._refs(q._tags(table))[1:]]
        existing = list(zip(roots, data["summary_sources"]))
        available = rs.candidates(document, document.doc.modelspace())
        result = configure(ctx.host, document, available, existing=existing,
                           title=data["title"], total=data.get("total_label", rs.DEFAULT_TOTAL))
        if result is not None and ctx.document is document:
            pairs, title, total = result
            ctx.execute(rs.EditSummary(document, table, pairs, title, total))
    except Exception as exc:
        ctx.echo(_t("Cuadro resumen: ") + _t(str(exc)))
    return True


def queue_xref_refresh(ctx, layout):
    """A reload can leave document.revision unchanged; force the existing observer.

    Defer until REGEN and other commands have finished. Only a changed result
    asks the observer to redraw, so the extra callback is idempotent.
    """
    doc, host = ctx.document, ctx.host
    if doc is None or layout != "Model" or getattr(host, "_arch_summary_refresh_pending", None) is doc:
        return
    if not any(
            e.dxftype() == "MTEXT" and e.has_xdata(q.APPID)
            and (d := q.quantity_data(e)) and d.get("type") == rs.KIND
            and any(isinstance(s, dict) and s.get("xref") for s in d.get("summary_sources", ()))
            for e in doc.doc.modelspace()):
        return
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    host._arch_summary_refresh_pending = doc
    def run():
        if getattr(host, "_arch_summary_refresh_pending", None) is not doc:
            return
        manager = getattr(host, "plugins", None)
        if ctx.document is not doc or (manager is not None and not manager.is_active("arquitectura")):
            host._arch_summary_refresh_pending = None; return
        tools = getattr(host, "tools", None)
        if (getattr(tools, "tool", None) is not None or getattr(tools, "_grip_drag", None) is not None
                or getattr(host, "_save_worker", None) is not None or getattr(host, "_regen_worker", None) is not None
                or QApplication.activeModalWidget() is not None):
            QTimer.singleShot(350, run); return
        host._arch_summary_refresh_pending = None
        from .roomwatch import refresh_room_watch
        refresh_room_watch(host, force=True)
    QTimer.singleShot(0, run)
