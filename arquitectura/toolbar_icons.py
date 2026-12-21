# SPDX-License-Identifier: GPL-3.0-or-later
"""Visibility, order and grouped buttons for the Arquitectura toolbars."""
from .textos import _t
from .lugares import start_path
import json
from pathlib import Path


SETTING = "plugins/arquitectura/hidden_toolbar_icons"
ORDER_SETTING = "plugins/arquitectura/toolbar_icon_order"
CONFIG_FORMAT = "arquitectura-toolbar-icons"
CONFIG_VERSION = 1
GROUPS = (
    ("arquitectura_text_sizes", "Architecture text", "text.svg", (
        "ARCHTEXTMINI", "ARCHTEXT", "ARCHTEXTTITLE", "ARCHTEXT8",
        "ARCHMATCHTEXT", "ARCHEDITTEXT", "ARCHTEXTTOLINE", "ARCHTEXTHORIZONTAL",
    )),
    ("arquitectura_dimensions", "Architectural dimension", "dim.svg", (
        "ARCHDIMENSION", "ARCHMATCHDIMENSION", "ARCHDIMENSIONTITLE",
        "ARCHANGLEDIMENSION", "ARCHSLOPEDIMENSION", "ARCHDIMCHAIN", "ARCHDIMSWEEP",
    )),
)
ICONS = Path(__file__).parent / "icons"
# Retain the old group identities and choices; make the main click useful.
GROUP_PRIMARY = {"arquitectura_text_sizes": "ARCHTEXT",
                 "arquitectura_dimensions": "ARCHDIMENSION"}


def _bars():
    from . import PLUGIN

    yield PLUGIN.id, PLUGIN.name, PLUGIN.toolbar
    for bar in PLUGIN.toolbars:
        yield bar.id, bar.title, bar.items


def _hidden_icons(settings):
    value = settings.value(SETTING, [])
    if isinstance(value, str):
        value = [value] if value else []
    return set(value)


def _saved_order(settings):
    try:
        order = json.loads(settings.value(ORDER_SETTING, "{}"))
    except (TypeError, ValueError):
        return {}
    if not isinstance(order, dict):
        return {}
    return {bar: keys for bar, keys in order.items()
            if isinstance(keys, list) and all(isinstance(key, str) for key in keys)}


def _ordered_keys(default, saved):
    remaining = dict.fromkeys(default)
    ordered = []
    for key in saved:
        if key in remaining:
            ordered.append(key)
            del remaining[key]
    return ordered + list(remaining)


def _read_config(path):
    from .interface_theme import _ICON_SIZES

    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if (not isinstance(data, dict) or data.get("format") != CONFIG_FORMAT
            or type(data.get("version")) is not int or data["version"] != CONFIG_VERSION):
        raise ValueError("El archivo no contiene una configuración compatible del gestor de iconos.")
    hidden = data.get("hidden")
    order = data.get("order")
    size = data.get("size")
    style = data.get("style")
    if (not isinstance(hidden, list) or not all(isinstance(key, str) for key in hidden)
            or not isinstance(order, dict) or any(not isinstance(keys, list)
                or not all(isinstance(key, str) for key in keys) for keys in order.values())
            or type(size) is not int or size not in _ICON_SIZES
            or style not in ("original", "monocromo")):
        raise ValueError("La configuración de barras de herramientas no es válida.")
    return set(hidden), order, size, style


def _write_config(path, hidden, order, size, style):
    from PySide6.QtCore import QIODevice, QSaveFile

    data = {"format": CONFIG_FORMAT, "version": CONFIG_VERSION, "hidden": sorted(hidden),
            "order": order, "size": size, "style": style}
    content = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    file = QSaveFile(str(path))
    if not file.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(file.errorString())
    if file.write(content) != len(content):
        file.cancelWriting()
        raise OSError(file.errorString())
    if not file.commit():
        raise OSError(file.errorString())


def _group_buttons(toolbar):
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QMenu, QToolButton
    from core.i18n import tr

    for key, label, icon, commands in GROUPS:
        actions = toolbar.actions()
        by_key = {action.property("plugin_key"): action for action in actions}
        if not all(command in by_key for command in commands):
            continue
        children = [by_key[command] for command in commands]
        first = min(actions.index(child) for child in children)
        button = QToolButton(toolbar)
        button.setObjectName(key)
        button.setIconSize(toolbar.iconSize())
        primary = by_key[GROUP_PRIMARY[key]]
        button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        button.clicked.connect(lambda _checked=False, action=primary:
                               action.trigger() if action.isEnabled() else None)
        button.setIcon(QIcon(str(ICONS / icon)))
        button.setToolTip(_t('{a0} · Flecha: más opciones', a0=primary.toolTip()))
        button.setAccessibleName(tr(label))
        button.setAutoRaise(True)
        menu = QMenu(button)
        button.setMenu(menu)
        widget_action = toolbar.insertWidget(actions[first], button)
        widget_action.setProperty("plugin_key", key)
        for action in children:
            toolbar.removeAction(action)
            menu.addAction(action)


def _apply(host, hidden, order=None):
    from .hatch_visibility import sync_hatch_toggle
    from .interface_theme import refresh_toolbar_icons
    order = order or {}
    for bar_id, _, items in _bars():
        bar = host.plugin_toolbar("arquitectura", bar_id)
        if bar is None:
            continue
        if bar_id == "documentacion":
            _group_buttons(bar)
        actions = bar.actions()
        by_key = {action.property("plugin_key"): action for action in actions
                  if action.property("plugin_key")}
        default = (key for key, _, _ in _icon_entries(bar_id, items) if key in by_key)
        keys = _ordered_keys(default, order.get(bar_id, ()))
        ordered = iter(by_key[key] for key in keys)
        desired = [next(ordered) if action.property("plugin_key") in keys else action
                   for action in actions]
        # Keep the original QAction/QWidgetAction objects and the positions
        # of the separators while arranging the icons around them.
        if desired != actions:
            for index, action in enumerate(desired):
                before = bar.actions()[index]
                if before is not action:
                    bar.insertAction(before, action)
        for action in desired:
            key = action.property("plugin_key")
            if key:
                action.setVisible(f"{bar_id}/{key}" not in hidden)
        refresh_toolbar_icons(bar)
    sync_hatch_toggle(host)


def install_toolbar_icon_manager(host):
    """Apply the saved choices after the host creates or rebuilds its bars."""
    if host is None or not hasattr(host, "plugin_toolbar"):
        return
    from PySide6.QtCore import QEvent, QObject, QSettings, QTimer
    from .hatch_visibility import sync_hatch_toggle

    if not isinstance(host, QObject):
        return
    if getattr(host, "_arquitectura_icon_manager", None) is not None:
        return

    class ToolbarWatcher(QObject):
        def __init__(self, window):
            super().__init__(window)
            self.timer = QTimer(self)
            self.timer.setSingleShot(True)
            self.timer.timeout.connect(self.apply)
            self.file_tabs = getattr(window, "_file_tabs", None)
            self.hatch_timer = QTimer(self)
            self.hatch_timer.setSingleShot(True)
            self.hatch_timer.timeout.connect(lambda: sync_hatch_toggle(window))
            if self.file_tabs is not None:
                self.file_tabs.installEventFilter(self)

        def apply(self):
            settings = QSettings()
            _apply(self.parent(), _hidden_icons(settings), _saved_order(settings))

        def eventFilter(self, watched, event):
            if event.type() == QEvent.Type.ChildAdded:
                if watched is self.file_tabs:
                    self.hatch_timer.start(0)
                else:
                    self.timer.start(0)
            return False

    watcher = ToolbarWatcher(host)
    host._arquitectura_icon_manager = watcher
    host.installEventFilter(watcher)
    watcher.timer.start(0)


def _icon_entries(bar_id, items):
    from core.plugins import SEPARATOR

    groups = {command: (key, label, ICONS / icon)
              for key, label, icon, commands in GROUPS for command in commands}
    shown = set()
    for item in items:
        if item == SEPARATOR:
            continue
        entry = (item.key or item.command, item.label, item.icon)
        if bar_id == "documentacion":
            entry = groups.get(item.command, entry)
        key, _, _ = entry
        if key not in shown:
            shown.add(key)
            yield entry


def toolbar_icons_command(ctx, *args, parent=None):
    from PySide6.QtCore import QSettings, QSize, Qt
    from PySide6.QtGui import QDrag, QIcon
    from PySide6.QtWidgets import (
        QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox,
        QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    )
    from core.i18n import tr
    from .icon_styles import SETTING as STYLE_SETTING, active_icon_style, monochrome_icon
    from .interface_theme import active_interface_theme, active_toolbar_icon_size, set_toolbar_icon_size

    host = ctx.host
    if host is None or not hasattr(host, "plugin_toolbar"):
        return
    install_toolbar_icon_manager(host)
    settings = QSettings()
    hidden = _hidden_icons(settings)
    order = _saved_order(settings)
    style=active_icon_style()
    size=active_toolbar_icon_size()
    light=active_interface_theme()=='claro'

    class IconTree(QTreeWidget):
        def startDrag(self, supported_actions):
            item = self.currentItem()
            if item is None or item.parent() is None:
                return
            # dropEvent moves the existing item. Starting the drag ourselves
            # leaves Qt's default source-removal step out of that operation.
            drag = QDrag(self)
            drag.setMimeData(self.mimeData([item]))
            drag.exec(Qt.DropAction.MoveAction)
            drag.deleteLater()

        def drop_target(self, event):
            item = self.currentItem()
            target = self.itemAt(event.position().toPoint())
            if (event.source() is self and item is not None and item.parent() is not None
                    and target is not None and target is not item and target.parent() is item.parent()):
                return target
            return None

        def dragMoveEvent(self, event):
            if self.drop_target(event) is None:
                event.ignore()
                return
            super().dragMoveEvent(event)

        def dropEvent(self, event):
            target = self.drop_target(event)
            if target is None:
                event.ignore()
                return
            item = self.currentItem()
            group = item.parent()
            position = self.dropIndicatorPosition()
            if position not in (self.DropIndicatorPosition.AboveItem,
                                self.DropIndicatorPosition.BelowItem):
                event.ignore()
                return
            index = group.indexOfChild(target)
            if position == self.DropIndicatorPosition.BelowItem:
                index += 1
            old = group.indexOfChild(item)
            self.move_icon(item, index-int(old<index))
            event.acceptProposedAction()

        def move_icon(self, item, index):
            group = item.parent() if item is not None else None
            if group is None or not 0 <= index < group.childCount():
                return
            original = group.indexOfChild(item)
            if original != index:
                group.insertChild(index, group.takeChild(original))
                self.setCurrentItem(item)

        def move_selected(self, step):
            item = self.currentItem()
            if item is not None and item.parent() is not None:
                self.move_icon(item,item.parent().indexOfChild(item)+step)

    dialog = QDialog(parent if parent is not None else host)
    dialog.setWindowTitle(_t("Gestor de iconos — Arquitectura"))
    dialog.resize(525, 580)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(_t("Arrastra los iconos dentro de su barra o usa Subir y Bajar.")))
    tree = IconTree(dialog)
    tree.setHeaderLabel("Iconos por barra")
    tree.setUniformRowHeights(True)
    tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
    layout.addWidget(tree)
    checks = {}
    groups = {}
    artwork = {}

    def set_icon(item, icon_path):
        if icon_path:
            alternate=monochrome_icon(icon_path,QSize(18,18),light) if style=='monocromo' else None
            item.setIcon(0,alternate if alternate is not None else QIcon(str(icon_path)))

    for bar_id, title, items in _bars():
        group = QTreeWidgetItem(tree, [tr(title)])
        group.setFlags((group.flags() | Qt.ItemFlag.ItemIsAutoTristate) & ~Qt.ItemFlag.ItemIsDragEnabled)
        group.setCheckState(0, Qt.CheckState.Checked)
        entries = {key: (label,icon) for key,label,icon in _icon_entries(bar_id,items)}
        groups[bar_id] = (group,tuple(entries))
        for key in _ordered_keys(entries, order.get(bar_id, ())):
            label, icon = entries[key]
            identity = f"{bar_id}/{key}"
            item = QTreeWidgetItem(group, [tr(label).replace("&", "")])
            item.setData(0,Qt.ItemDataRole.UserRole,key)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
            set_icon(item, icon)
            item.setCheckState(0, Qt.CheckState.Unchecked if identity in hidden else Qt.CheckState.Checked)
            checks[identity] = item
            artwork[identity] = icon
        group.setExpanded(True)
    controls = QHBoxLayout()
    up = QPushButton(_t("Subir"),dialog)
    down = QPushButton(_t("Bajar"),dialog)
    restore_order = QPushButton(_t("Restablecer orden"),dialog)
    for button in (up,down,restore_order):
        controls.addWidget(button)
    controls.addStretch()
    layout.addLayout(controls)

    def update_arrows(current, *_):
        group = current.parent() if current is not None else None
        index = group.indexOfChild(current) if group is not None else -1
        up.setEnabled(index>0)
        down.setEnabled(group is not None and index<group.childCount()-1)

    def apply_order(saved):
        current = tree.currentItem()
        for bar, (group, keys) in groups.items():
            children = {item.data(0, Qt.ItemDataRole.UserRole): item for item in group.takeChildren()}
            group.addChildren([children[key] for key in _ordered_keys(keys, saved.get(bar, ()))])
        if current is not None:
            tree.setCurrentItem(current)
        update_arrows(tree.currentItem())

    def current_layout():
        hidden = {key for key, item in checks.items() if item.checkState(0) == Qt.CheckState.Unchecked}
        order = {bar: [group.child(i).data(0,Qt.ItemDataRole.UserRole) for i in range(group.childCount())]
                 for bar,(group,_) in groups.items()}
        return hidden, order

    def export_config():
        path, _ = QFileDialog.getSaveFileName(dialog, _t("Exportar configuración"), start_path(None, "barras-arquitectura.json"),
                                             "Configuración de barras (*.json)")
        if not path:
            return
        path = Path(path)
        if not path.suffix:
            path = path.with_suffix(".json")
        try:
            _write_config(path, *current_layout(), size, style)
        except OSError as exc:
            QMessageBox.warning(dialog, _t("Exportar configuración"), _t(str(exc)))
            return
        status.setText(_t("Configuración exportada."))

    def import_config():
        nonlocal size, style
        path, _ = QFileDialog.getOpenFileName(dialog, _t("Importar configuración"), start_path(None),
                                             "Configuración de barras (*.json)")
        if not path:
            return
        try:
            imported_hidden, imported_order, size, style = _read_config(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(dialog, _t("Importar configuración"), _t(str(exc)))
            return
        apply_order(imported_order)
        for key, item in checks.items():
            item.setCheckState(0, Qt.CheckState.Unchecked if key in imported_hidden else Qt.CheckState.Checked)
            set_icon(item, artwork[key])
        status.setText(_t('Configuración importada ({a0}, {a1} px). Pulsa Aceptar para aplicarla.', a0=style.capitalize(), a1=size))

    tree.currentItemChanged.connect(update_arrows)
    up.clicked.connect(lambda: tree.move_selected(-1))
    down.clicked.connect(lambda: tree.move_selected(1))
    restore_order.clicked.connect(lambda: apply_order({}))
    update_arrows(tree.currentItem())
    transfer = QHBoxLayout()
    export_button = QPushButton(_t("Exportar configuración…"), dialog)
    import_button = QPushButton(_t("Importar configuración…"), dialog)
    export_button.clicked.connect(export_config)
    import_button.clicked.connect(import_config)
    transfer.addWidget(export_button)
    transfer.addWidget(import_button)
    transfer.addStretch()
    layout.addLayout(transfer)
    status = QLabel(dialog)
    status.setWordWrap(True)
    layout.addWidget(status)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel |
        QDialogButtonBox.StandardButton.RestoreDefaults, parent=dialog,
    )
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_t("Aceptar"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_t("Cancelar"))
    reset = buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults)
    reset.setText(_t("Mostrar todos"))
    compact = buttons.addButton(_t("Vista compacta"), QDialogButtonBox.ButtonRole.ActionRole)
    compact.setAutoDefault(False)
    compact.setToolTip(_t("Propuesta de iconos habituales. Aceptar aplica; Cancelar conserva tus preferencias."))

    def show_compact():
        from .compact_toolbar import compact_hidden
        hide = compact_hidden(checks)
        for identity, item in checks.items():
            item.setCheckState(0, Qt.CheckState.Unchecked if identity in hide else Qt.CheckState.Checked)
        status.setText(_t('Vista compacta: {a0} de {a1} iconos. Ajusta la selección y pulsa Aceptar.', a0=len(checks) - len(hide), a1=len(checks)))

    compact.clicked.connect(show_compact)

    def show_all():
        for item in checks.values():
            item.setCheckState(0, Qt.CheckState.Checked)

    reset.clicked.connect(show_all)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        hidden, order = current_layout()
        settings.setValue(SETTING, sorted(hidden))
        settings.setValue(ORDER_SETTING,json.dumps(order))
        if style!=active_icon_style() or size!=active_toolbar_icon_size():
            settings.setValue(STYLE_SETTING,style)
            set_toolbar_icon_size(size)
        _apply(host, hidden, order)
    dialog.deleteLater()
