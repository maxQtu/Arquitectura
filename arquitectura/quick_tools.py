# SPDX-License-Identifier: GPL-3.0-or-later
"""On-demand command palette for Arquitectura. No drawing or cursor hooks."""
from __future__ import annotations
from .textos import _t

from dataclasses import dataclass
import json
import unicodedata

COMMAND = "ARCHQUICK"
RECENT_SETTING = "plugins/arquitectura/quick_tools_recent"
RECENT_LIMIT = 12
# Used only to order the initial list, never to change the user's toolbars.
POPULAR = (
    "ARCHWALLCATALOG", "ARCHCHAIN", "ARCHDOORCATALOG",
    "ARCHPILLARCATALOG", "ARCHROOMAUTO", "ARCHTEXT", "ARCHDIMENSION",
    "ARCHAUTODIMENSION", "ARCHDIMSWEEP", "ARCHDIMCHAIN", "ARCHHELPPARALLEL", "ARCHROOMTABLE", "ARCHBLOCKLIB",
    "ARCHPLACEFILE", "IMPRIMIRPLUS",
)


def normalize(text):
    """Search accents, case and whitespace without changing command tokens."""
    value = unicodedata.normalize("NFKD", str(text)).casefold()
    return " ".join("".join(c for c in value if not unicodedata.combining(c))
                    .replace("&", "").split())


@dataclass(frozen=True)
class Entry:
    command: str
    label: str
    category: str
    icon: object
    aliases: tuple[str, ...]
    search_text: str


def collect_entries(spec, translate, aliases, localized, registered=None):
    """Read the actual plugin spec, not a second hand-maintained menu.

    Include menu/toolbar commands and drawing tools, excluding the launcher
    itself and unpublished internal switches. Only active commands are shown.
    """
    from core.plugins import MenuItem, Submenu, SEPARATOR

    valid = (set(spec.commands) | set(spec.tools)) - {COMMAND}
    if registered is not None:
        valid &= set(registered)
    rows = {}
    names = {cmd: [] for cmd in valid}
    for mapping in (aliases, localized):
        for name, cmd in mapping.items():
            if isinstance(cmd, str) and cmd.upper() in names:
                names[cmd.upper()].append(str(name).upper())

    def add(item, category):
        if item.command not in valid:
            return
        label = translate(item.label).replace("&", "")
        current = rows.setdefault(item.command, [label, category, item.icon, []])
        if current[2] is None and item.icon is not None:
            current[2] = item.icon
        current[3].extend((label, item.label, category))

    def walk(items, category=""):
        for item in items:
            if isinstance(item, Submenu):
                path = " / ".join(x for x in (category, translate(item.label)) if x)
                walk(item.items, path)
            elif isinstance(item, MenuItem):
                add(item, category)

    walk(spec.menu)
    for title, items in ((spec.name, spec.toolbar), *((bar.title, bar.items) for bar in spec.toolbars)):
        for item in items:
            if item != SEPARATOR:
                add(item, translate(title))
    # Catalog-only drawing tools remain callable by their command or alias.
    for cmd in spec.tools:
        if cmd in valid and cmd not in rows:
            rows[cmd] = [cmd, "Herramientas de dibujo", None, []]
    if "ARCHDOORCATALOG" in rows:
        rows["ARCHDOORCATALOG"][3].extend(("Puerta", "Ventana", "ARCHWINDOWCATALOG"))
    result = []
    for cmd, (label, category, icon, terms) in rows.items():
        keys = tuple(sorted(set(names[cmd])))
        result.append(Entry(cmd, label, category, icon, keys,
                            normalize(" ".join([cmd, label, category, *terms, *keys]))))
    return tuple(result)


def clean_recent(value, valid):
    if not isinstance(value, (tuple, list)):
        return []
    seen = set()
    result = []
    for cmd in value:
        if isinstance(cmd, str) and cmd in valid and cmd not in seen:
            seen.add(cmd)
            result.append(cmd)
            if len(result) == RECENT_LIMIT:
                break
    return result


def read_recent(settings, valid):
    try:
        value = json.loads(settings.value(RECENT_SETTING, "[]"))
    except (ValueError, TypeError):
        value = []
    return clean_recent(value, valid)


def record_recent(settings, command, valid):
    if command not in valid:
        return
    recent = clean_recent([command, *read_recent(settings, valid)], valid)
    settings.setValue(RECENT_SETTING, json.dumps(recent))


def ranked_entries(entries, query="", recent=()):
    text = normalize(query)
    tokens = text.split()
    preferred = dict.fromkeys((*recent, *POPULAR))
    priority = {cmd: i for i, cmd in enumerate(preferred)}

    def order(entry):
        label = normalize(entry.label)
        exact = (normalize(entry.command), *(normalize(a) for a in entry.aliases))
        if not text:
            rank = 0
        elif text in exact or text == label:
            rank = 0
        elif label.startswith(text):
            rank = 1
        elif any(k.startswith(text) for k in exact):
            rank = 2
        elif text in label:
            rank = 3
        else:
            rank = 4
        return rank, priority.get(entry.command, len(priority)), label, entry.command

    return sorted((entry for entry in entries if all(t in entry.search_text for t in tokens)), key=order)


def _dispatch(host, command, settings, valid):
    """Use exactly the host's toolbar route, only for a still-active command."""
    if not host.plugins.is_active("arquitectura") or command not in valid:
        return False
    if command not in host.dispatcher._commands:
        return False
    if host.dispatcher.resolve_name(command) != command:
        # Never launch a different command if an external PGP shadows a name.
        host.echo(_t('El nombre {a0} está ocupado por otro comando.', a0=command))
        return False
    record_recent(settings, command, valid)
    host._invoke_command(command)
    return True


def quick_tools_command(ctx, *args):
    from PySide6.QtCore import QSettings, Qt, QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QLineEdit,
                                   QListWidget, QListWidgetItem, QVBoxLayout)
    from core import i18n
    from . import PLUGIN

    host = ctx.host
    if host is None or not host.plugins.is_active("arquitectura"):
        return
    settings = QSettings()
    # Resolve aliases through the real dispatcher, including localized PGP targets.
    aliases = {key: host.dispatcher.resolve_name(key) for key in host.dispatcher.aliases}
    entries = collect_entries(PLUGIN, i18n.tr, aliases, i18n.command_names(), host.dispatcher._commands)
    valid = {entry.command for entry in entries}
    recent = read_recent(settings, valid)
    dialog = QDialog(host)
    dialog.setWindowTitle(_t("Herramientas rápidas · Arquitectura"))
    dialog.resize(610, 460)
    layout = QVBoxLayout(dialog)
    class SearchLine(QLineEdit):
        def keyPressEvent(self, event):  # noqa: N802 - Qt API
            if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and listing.count():
                delta = 1 if event.key() == Qt.Key.Key_Down else -1
                row = max(0, min(listing.count() - 1, listing.currentRow() + delta))
                listing.setCurrentRow(row)
                listing.scrollToItem(listing.currentItem())
                event.accept()
                return
            super().keyPressEvent(event)

    search = SearchLine(dialog)
    search.setPlaceholderText(_t("Buscar por nombre, comando o alias… (p. ej. cota, AMU)"))
    search.setClearButtonEnabled(True)
    layout.addWidget(search)
    status = QLabel(dialog)
    layout.addWidget(status)
    listing = QListWidget(dialog)
    listing.setUniformItemSizes(True)
    layout.addWidget(listing, 1)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                               QDialogButtonBox.StandardButton.Cancel, parent=dialog)
    accept = buttons.button(QDialogButtonBox.StandardButton.Ok)
    accept.setText(_t("Ejecutar"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_t("Cancelar"))
    layout.addWidget(buttons)
    selected = None
    # Cache only the icons loaded by this dialog, never drawing geometry.
    icons = {}

    def refresh():
        query = search.text()
        ordered = ranked_entries(entries, query, recent)
        listing.clear()
        for entry in ordered:
            prefix = "Reciente · " if not query.strip() and entry.command in recent else ""
            caption = entry.label if entry.label == entry.command else f"{entry.label}  —  {entry.command}"
            item = QListWidgetItem(prefix + caption)
            item.setData(Qt.ItemDataRole.UserRole, entry.command)
            item.setToolTip(" · ".join(x for x in (entry.category, ", ".join(entry.aliases), entry.command) if x))
            if entry.icon:
                if entry.icon not in icons:
                    icons[entry.icon] = QIcon(str(entry.icon))
                item.setIcon(icons[entry.icon])
            listing.addItem(item)
        if ordered:
            listing.setCurrentRow(0)
        accept.setEnabled(bool(ordered))
        status.setText(_t('{a0} herramientas', a0=len(ordered)) + (_t(" · recientes y habituales primero") if not query.strip() else ""))

    def choose(*_):
        nonlocal selected
        item = listing.currentItem()
        if item is not None:
            command = item.data(Qt.ItemDataRole.UserRole)
            if command in valid:
                selected = command
                dialog.accept()

    search.textChanged.connect(refresh)
    search.returnPressed.connect(choose)
    listing.itemDoubleClicked.connect(choose)
    buttons.accepted.connect(choose)
    buttons.rejected.connect(dialog.reject)
    refresh()
    search.setFocus()
    try:
        result = dialog.exec()
    finally:
        dialog.deleteLater()
    if result == QDialog.DialogCode.Accepted and selected is not None:
        # Leave the current command-dispatch stack before starting another tool.
        QTimer.singleShot(0, host, lambda: _dispatch(host, selected, QSettings(), valid))
