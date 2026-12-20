# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable lists of command aliases and keyboard shortcuts."""
from .textos import _t
from .lugares import start_path

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QKeySequenceEdit, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)

from .interface_bindings import install_interface_bindings


class BindingDialog(QDialog):
    def __init__(self, host, parent, *, shortcuts):
        super().__init__(parent)
        self.bindings = install_interface_bindings(host)
        self.shortcuts = shortcuts
        self.labels = self.bindings.command_labels()
        self.setWindowTitle(_t("Atajos de teclado") if shortcuts else _t("Alias de comandos"))
        self.resize(690, 480)

        self.search = QLineEdit(self)
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(_t("Buscar por tecla, comando o descripción") if shortcuts
                                       else _t("Buscar por alias, comando o descripción"))
        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(
            [_t("Tecla") if shortcuts else _t("Alias"), _t("Comando"), _t("Descripción")])
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setWordWrap(False)

        self.status = QLabel(self)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(_t("Pulsa una combinación para ejecutar un comando.") if shortcuts
                                else _t("Escribe un alias en la línea de comandos y pulsa Intro."), self))
        layout.addWidget(self.search)
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self._button(actions, "Nuevo…", self.edit_binding)
        self.edit = self._button(actions, "Editar…", self.edit_selected)
        self.remove = self._button(actions, "Quitar", self.remove_selected)
        actions.addStretch()
        self._button(actions, "Restablecer valores", self.restore_defaults)
        files = QHBoxLayout()
        layout.addLayout(files)
        suffix = "JSON" if shortcuts else "PGP"
        self._button(files, f"Importar {suffix}…", lambda: self.transfer(importing=True))
        self._button(files, f"Exportar {suffix}…", lambda: self.transfer(importing=False))
        files.addStretch()
        files.addWidget(self.status)
        self._button(files, "Cerrar", self.accept)

        self.search.textChanged.connect(self.render_rows)
        self.table.itemSelectionChanged.connect(self.update_buttons)
        self.table.cellDoubleClicked.connect(lambda _row, _column: self.edit_selected())
        self.render_rows()
        self.search.setFocus()

    def _button(self, layout, label, slot):
        button = QPushButton(_t(label), self)
        button.setAutoDefault(False)
        button.clicked.connect(slot)
        layout.addWidget(button)
        return button

    def rows(self):
        if self.shortcuts:
            return dict(self.bindings.shortcut_rows)
        return dict(self.bindings.host.dispatcher.aliases)

    def render_rows(self, _query=None, *, select=None):
        rows = self.rows()
        data = [(key, command, self.labels.get(command, ""), True)
                for key, command in rows.items()]
        if self.shortcuts:
            data.extend((key, "", f"{label} · Reservado", False)
                        for key, label in self.bindings.reserved_shortcuts().items()
                        if key not in rows)
        query = self.search.text().strip().casefold()
        data = [row for row in sorted(data) if query in " ".join(row[:3]).casefold()]
        self.table.setRowCount(len(data))
        self.table.clearSelection()
        for index, (key, command, description, editable) in enumerate(data):
            display = (QKeySequence(key, QKeySequence.SequenceFormat.PortableText).toString(
                QKeySequence.SequenceFormat.NativeText) if self.shortcuts else key)
            for column, value in enumerate((display, command, description)):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, key if editable else None)
                self.table.setItem(index, column, item)
            if key == select:
                self.table.selectRow(index)
        noun = "atajos" if self.shortcuts else "alias"
        self.status.setText(_t('{a0} visibles', a0=len(data)) if query else f"{len(rows)} {noun}")
        self.update_buttons()

    def selected(self):
        row = self.table.currentRow()
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item and item.isSelected() else None

    def update_buttons(self):
        editable = self.selected() is not None
        self.edit.setEnabled(editable)
        self.remove.setEnabled(editable)

    def save(self, rows):
        if self.shortcuts:
            self.bindings.save_shortcuts(rows)
        else:
            self.bindings.save_aliases(rows)

    def error(self, exc):
        QMessageBox.warning(self, self.windowTitle(), _t(str(exc)))

    def edit_selected(self):
        key = self.selected()
        if key is not None:
            self.edit_binding(key)

    def edit_binding(self, old_key=None):
        rows = self.rows()
        dialog = QDialog(self)
        dialog.setWindowTitle((_t("Editar") if old_key else _t("Nuevo")) +
                              (_t(" atajo") if self.shortcuts else _t(" alias")))
        dialog.setMinimumWidth(390)
        form = QFormLayout(dialog)
        if self.shortcuts:
            key_field = QKeySequenceEdit(dialog)
            key_field.setMaximumSequenceLength(1)
            key_field.setClearButtonEnabled(True)
            key_field.setKeySequence(QKeySequence(old_key or "", QKeySequence.SequenceFormat.PortableText))
        else:
            key_field = QLineEdit(old_key or "", dialog)
        form.addRow(_t("Tecla") if self.shortcuts else _t("Alias"), key_field)
        commands = QComboBox(dialog)
        commands.setEditable(True)
        commands.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        commands.addItems(self.bindings.commands(self.shortcuts))
        commands.setEditText(rows.get(old_key, ""))
        commands.lineEdit().setPlaceholderText(_t("Escribe o elige un comando"))
        form.addRow(_t("Comando"), commands)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel, parent=dialog)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText(_t("Guardar"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_t("Cancelar"))
        form.addRow(buttons)

        def commit():
            try:
                if self.shortcuts:
                    raw_key = key_field.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
                    key, command = self.bindings.shortcut_pair(
                        raw_key, commands.currentText(), self.bindings.reserved_shortcuts(),
                        self.bindings.shortcut_defaults())
                else:
                    key, command = self.bindings.alias_pair(key_field.text(), commands.currentText())
                if key != old_key and key in rows:
                    raise ValueError(_t('«{a0}» ya está asignado a {a1}.', a0=key, a1=rows[key]))
                updated = dict(rows)
                updated.pop(old_key, None)
                updated[key] = command
                self.save(updated)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(dialog, dialog.windowTitle(), _t(str(exc)))
                return
            self.render_rows(select=key)
            dialog.accept()

        buttons.accepted.connect(commit)
        buttons.rejected.connect(dialog.reject)
        key_field.setFocus()
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def remove_selected(self):
        key = self.selected()
        if key is None:
            return
        rows = self.rows()
        rows.pop(key)
        try:
            self.save(rows)
        except OSError as exc:
            self.error(exc)
            return
        self.render_rows()

    def restore_defaults(self):
        try:
            if self.shortcuts:
                self.bindings.save_shortcuts(self.bindings.shortcut_defaults(), replace=True)
            else:
                self.bindings.save_aliases(self.bindings.alias_base)
        except OSError as exc:
            self.error(exc)
            return
        self.render_rows()

    def transfer(self, *, importing):
        title = "Importar" if importing else "Exportar"
        extension = "json" if self.shortcuts else "pgp"
        name_filter = f"Configuración (*.{extension})"
        if importing:
            path, _ = QFileDialog.getOpenFileName(self, _t(title), start_path(self.parent()), name_filter)
        else:
            filename = "atajos.json" if self.shortcuts else "alias.pgp"
            path, _ = QFileDialog.getSaveFileName(self, _t(title), start_path(self.parent(), filename), name_filter)
        if not path:
            return
        path = Path(path)
        if not importing and not path.suffix:
            path = path.with_suffix("." + extension)
        try:
            if importing and self.shortcuts:
                self.bindings.import_shortcuts(path)
            elif importing:
                skipped = self.bindings.import_aliases(path)
                if skipped:
                    QMessageBox.information(self, _t(title), _t('Alias omitidos por conflicto o comando no disponible: {a0}.', a0=skipped))
            elif self.shortcuts:
                self.bindings.export_shortcuts(path)
            else:
                self.bindings.export_aliases(path)
        except (OSError, ValueError) as exc:
            self.error(exc)
            return
        if importing:
            self.render_rows()


def show_bindings(ctx, parent, *, shortcuts):
    dialog = BindingDialog(ctx.host, parent, shortcuts=shortcuts)
    try:
        dialog.exec()
    finally:
        dialog.deleteLater()
