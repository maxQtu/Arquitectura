# SPDX-License-Identifier: GPL-3.0-or-later
"""Profile preferences layered over IngeCAD's PGP and keyboard bindings."""
from .textos import _t

import json
import re
from collections import defaultdict

from core import aliases, i18n
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from shiboken6 import isValid

_PREFIX = "arquitectura/interface/"
_PORTABLE = QKeySequence.SequenceFormat.PortableText
_ALIAS = re.compile(r"[^\W_][\w-]*|-+[\w-]+", re.UNICODE)
_REMOVED = "; IngeCAD: alias retirado "

_NATIVE = {
    "F2": ("TEXTSCR", "Historial de comandos"),
    "Ctrl+1": ("PROPERTIES", "Panel de propiedades"),
    "Ctrl+9": ("COMMANDLINE", "Mostrar u ocultar la línea de comandos"),
    "Ctrl+W": ("SELECTIONCYCLING", "Ciclo de selección"),
    "Ctrl+I": ("COORDS", "Mostrar u ocultar las coordenadas"),
    "Ctrl+J": ("REPETIR", "Repetir el último comando"),
    "Ctrl+M": ("REPETIR", "Repetir el último comando"),
    "Ctrl+PgUp": ("LAYOUTANTERIOR", "Presentación anterior"),
    "Ctrl+PgDown": ("LAYOUTSIGUIENTE", "Presentación siguiente"),
    "Ctrl+Tab": ("DIBUJOSIGUIENTE", "Dibujo siguiente"),
    "Ctrl+Shift+Tab": ("DIBUJOANTERIOR", "Dibujo anterior"),
    "Ctrl+F4": ("CLOSE", "Cerrar dibujo"),
}
_MODE_LABELS = {
    "SNAP": "Forzar cursor", "GRID": "Rejilla", "ORTHO": "Ortogonal",
    "POLAR": "Rastreo polar", "OSNAP": "Referencias a objetos",
    "OTRACK": "Rastreo de referencia a objetos", "DYN": "Entrada dinámica",
}
_RESERVED = {
    "Esc": "Cancelar", "Return": "Aceptar o repetir comando",
    "Enter": "Aceptar o repetir comando", "Space": "Aceptar o repetir comando",
    "Backspace": "Borrar el carácter anterior", "Tab": "Cambiar el foco",
    "Ctrl+Shift+Z": "Rehacer", "Ctrl+C": "Copiar", "Ctrl+V": "Pegar",
    "Ctrl+X": "Cortar", "Ctrl+A": "Seleccionar todo", "Ctrl+Z": "Deshacer",
}


def _key(sequence):
    return sequence.toString(_PORTABLE)


def _read_setting(name):
    try:
        values = json.loads(QSettings().value(_PREFIX + name, "{}", type=str))
        if isinstance(values, dict):
            return {k: v for k, v in values.items() if v is None or isinstance(v, str)}
    except (ValueError, TypeError):
        pass
    return {}


def _write_setting(name, values):
    settings = QSettings()
    settings.setValue(_PREFIX + name, json.dumps(values, ensure_ascii=False))
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        raise OSError("No se pudieron guardar los cambios en el perfil de IngeCAD.")


def _overrides(defaults, rows):
    return {key: rows.get(key) for key in defaults.keys() | rows.keys()
            if defaults.get(key) != rows.get(key)}


class InterfaceBindings:
    def __init__(self, host):
        self.host = host
        self.alias_changes = _read_setting("aliases")
        self.shortcut_changes = _read_setting("shortcuts")
        self.labels = {"ARCHZOOMEXTENTS": "Zoom extensión"}
        self.original_shortcuts = {}
        self.custom_shortcuts = {}
        legacy = host._arquitectura_help_line_shortcuts
        self.shadowed_actions = dict(legacy[1])
        self.shadowed_shortcuts = legacy[2]
        self._collect_shortcuts()

    @property
    def active(self):
        return self.host.plugins.is_active("arquitectura")

    def _collect_shortcuts(self):
        host = self.host
        native = dict(_NATIVE)
        modes = {}
        for mode, keys, command, _tip in host._MODES:
            modes[mode] = command
            if keys:
                native[keys] = (command, _MODE_LABELS.get(command, command))
        for keys, mode in host._ACAD_SHORTCUTS:
            command = modes[mode]
            native[keys] = (command, _MODE_LABELS.get(command, command))
        for shortcut in host.findChildren(QShortcut):
            keys = _key(shortcut.key())
            command = shortcut.property("architecture_command")
            if command is None and keys in native and shortcut.isEnabled():
                command, label = native[keys]
                self.labels[command] = label
            if command:
                self.original_shortcuts[shortcut] = (keys, command)

    def alias_defaults(self):
        rows = aliases.load_aliases()
        for spec in self.host.plugins.active_specs():
            for key, command in spec.aliases.items():
                if key.upper() not in self.host.dispatcher._commands:
                    rows.setdefault(key.upper(), command.upper())
        return rows

    def apply_aliases(self):
        self.alias_base = self.alias_defaults()
        rows = dict(self.alias_base)
        if self.active:
            for key, command in self.alias_changes.items():
                if command is None:
                    rows.pop(key, None)
                elif key not in self.host.dispatcher._commands:
                    rows[key] = command
        self.host.dispatcher.aliases = rows

    def save_aliases(self, rows):
        changes = _overrides(self.alias_base, rows)
        _write_setting("aliases", changes)
        self.alias_changes = changes
        self.apply_aliases()

    def alias_pair(self, key, command):
        key = key.strip().upper()
        if not _ALIAS.fullmatch(key) or not any(c.isalnum() for c in key):
            raise ValueError("Escribe un alias sin espacios, como MU o -MU.")
        if key in self.host.dispatcher._commands or key in i18n.every_command_name():
            raise ValueError(_t('{a0} ya es el nombre de un comando.', a0=key))
        return key, self.command_name(command)

    def import_aliases(self, source):
        data = aliases.read_pgp(source)
        rows = dict(self.host.dispatcher.aliases)
        skipped = 0
        imported = aliases.parse_pgp(data)
        removed = [line[len(_REMOVED):].strip().upper() for line in data.splitlines()
                   if line.startswith(_REMOVED)]
        if not imported and not removed:
            raise ValueError("El archivo PGP no contiene alias.")
        for key in removed:
            rows.pop(key, None)
        for key, command in imported.items():
            if rows.get(key) == command:
                continue
            try:
                key, command = self.alias_pair(key, command)
            except ValueError:
                skipped += 1
            else:
                rows[key] = command
        self.save_aliases(rows)
        return skipped

    def export_aliases(self, target):
        rows = self.host.dispatcher.aliases
        lines = ["; Alias de IngeCAD", *(f"{key}, *{value}" for key, value in sorted(rows.items()))]
        lines.extend(_REMOVED + key for key in sorted(self.alias_changes)
                     if self.alias_changes[key] is None)
        target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def command_name(self, command, shortcut=False):
        command = command.strip().upper()
        if shortcut and command in self.shortcut_defaults().values():
            return command
        name = self.host.dispatcher._alias_target(command)
        entry = self.host.dispatcher._commands.get(name)
        if entry is None or entry.handler is None:
            raise ValueError(_t('El comando «{a0}» no está disponible.', a0=command))
        return name

    def command_labels(self):
        def walk(items):
            for item in items:
                command = getattr(item, "command", None)
                if command:
                    labels.setdefault(command, i18n.tr(item.label))
                walk(getattr(item, "items", ()))

        labels = dict(self.labels)
        for spec in self.host.plugins.active_specs():
            walk(spec.menu)
        return labels

    def commands(self, shortcut=False):
        commands = {key for key, entry in self.host.dispatcher._commands.items()
                    if entry.handler is not None}
        if shortcut:
            commands.update(self.shortcut_defaults().values())
        return sorted(commands)

    def shortcut_defaults(self):
        return {key: command for key, command in self.original_shortcuts.values()
                if self.active or not command.startswith("ARCH")}

    def reserved_shortcuts(self):
        reserved = dict(_RESERVED)
        excluded = self.original_shortcuts.keys() | self.custom_shortcuts.values()
        for shortcut in self.host.findChildren(QShortcut):
            if shortcut not in excluded and shortcut.isEnabled():
                for key in shortcut.keys():
                    reserved.setdefault(_key(key), "Función de IngeCAD")
        for action in self.menu_actions(self.host._menu_bar):
            for key in self.shadowed_actions.get(action, action.shortcuts()):
                reserved[_key(key)] = action.text().replace("&", "")
        for action in self.host._menu_bar.actions():
            mnemonic = _key(QKeySequence.mnemonic(action.text()))
            if mnemonic:
                reserved.setdefault(mnemonic, action.text().replace("&", ""))
        return reserved

    def menu_actions(self, widget):
        for action in widget.actions():
            yield action
            if action.menu() is not None:
                yield from self.menu_actions(action.menu())

    def sync_native_conflicts(self, rows):
        for shortcut in self.shadowed_shortcuts:
            if isValid(shortcut):
                shortcut.setEnabled(not any(_key(key) in rows for key in shortcut.keys()))
        live_actions = set(self.menu_actions(self.host._menu_bar))
        self.shadowed_actions = {action: keys for action, keys in self.shadowed_actions.items()
                                 if action in live_actions}
        for action in live_actions:
            original = self.shadowed_actions.get(action, tuple(action.shortcuts()))
            kept = [key for key in original if _key(key) not in rows]
            if tuple(kept) != original:
                self.shadowed_actions[action] = original
            if action.shortcuts() != kept:
                action.setShortcuts(kept)

    def shortcut_pair(self, raw_key, command, reserved, defaults):
        sequence = QKeySequence.fromString(raw_key, _PORTABLE)
        key = _key(sequence)
        if sequence.count() != 1 or not key or key == "Unknown":
            raise ValueError("Pulsa una combinación de teclas.")
        combination = sequence[0]
        function = Qt.Key.Key_F1 <= combination.key() <= Qt.Key.Key_F35
        modifier = (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier)
        if key not in defaults and (key in reserved or
                not (function or combination.keyboardModifiers() & modifier) or
                combination.key() in (Qt.Key.Key_unknown, Qt.Key.Key_Escape,
                                      Qt.Key.Key_Backtab)):
            raise ValueError(_t('«{a0}» está reservado para {a1}.', a0=key, a1=reserved.get(key, 'la entrada de teclado')))
        return key, self.command_name(command, shortcut=True)

    def apply_shortcuts(self):
        defaults = self.shortcut_defaults()
        rows = dict(defaults)
        if self.active:
            reserved = self.reserved_shortcuts()
            for key, command in self.shortcut_changes.items():
                if command is None:
                    rows.pop(key, None)
                    continue
                try:
                    key, command = self.shortcut_pair(key, command, reserved, defaults)
                except ValueError:
                    continue
                rows[key] = command
        self.shortcut_rows = rows
        self.sync_native_conflicts(rows)
        targets = defaultdict(list)
        for key, command in rows.items():
            targets[command].append(key)
        used = set()
        for shortcut, (default_key, command) in self.original_shortcuts.items():
            # Keep each native callback and shortcut context. Identical commands
            # can have two defaults (for example Rejilla has F7 and Ctrl+G).
            keys = []
            if rows.get(default_key) == command:
                keys.append(default_key)
            if command not in used:
                keys.extend(key for key in targets[command] if defaults.get(key) != command)
                used.add(command)
            shortcut.setKeys([QKeySequence.fromString(key, _PORTABLE) for key in keys])
        for command, shortcut in list(self.custom_shortcuts.items()):
            if command not in targets or command in used:
                shortcut.setEnabled(False)
                shortcut.setParent(None)
                shortcut.deleteLater()
                del self.custom_shortcuts[command]
        for command in targets.keys() - used:
            shortcut = self.custom_shortcuts.get(command)
            if shortcut is None:
                shortcut = self.custom_shortcuts[command] = QShortcut(self.host)
                shortcut.setAutoRepeat(False)
                shortcut.activated.connect(lambda c=command: self.host._invoke_command(c))
            shortcut.setKeys([QKeySequence.fromString(key, _PORTABLE) for key in targets[command]])

    def save_shortcuts(self, rows, *, replace=False):
        defaults = self.shortcut_defaults()
        changes = _overrides(defaults, rows)
        if not replace:
            for key, command in self.shortcut_changes.items():
                if rows.get(key) == self.shortcut_rows.get(key) and key not in changes:
                    changes[key] = command
        _write_setting("shortcuts", changes)
        self.shortcut_changes = changes
        self.apply_shortcuts()

    def import_shortcuts(self, source):
        data = json.loads(source.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or data.get("format") != "IngeCAD.shortcuts/1":
            raise ValueError("Selecciona un archivo de atajos de IngeCAD.")
        changes = data.get("changes")
        if not isinstance(changes, dict):
            raise ValueError("El archivo de atajos no es válido.")
        rows = dict(self.shortcut_defaults())
        reserved = self.reserved_shortcuts()
        for key, command in changes.items():
            if command is None:
                rows.pop(key, None)
            elif isinstance(command, str):
                key, command = self.shortcut_pair(key, command, reserved, self.shortcut_defaults())
                rows[key] = command
            else:
                raise ValueError(_t('El comando para «{a0}» no es válido.', a0=key))
        self.save_shortcuts(rows, replace=True)

    def export_shortcuts(self, target):
        data = {"format": "IngeCAD.shortcuts/1", "changes": self.shortcut_changes}
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                          encoding="utf-8")

    def refresh(self):
        self.apply_aliases()
        self.apply_shortcuts()


def install_interface_bindings(host):
    existing = getattr(host, "_arquitectura_interface_bindings", None)
    if existing is not None:
        return existing
    from .tools_helplines import install_help_line_shortcuts
    from .tools_zoomextents import install_zoom_extents_shortcut

    install_help_line_shortcuts(host)
    install_zoom_extents_shortcut(host)
    bindings = host._arquitectura_interface_bindings = InterfaceBindings(host)
    reload_pgp = host._reload_pgp
    menus_changed = host.menus_changed

    def reload_with_preferences():
        reload_pgp()
        bindings.apply_aliases()

    def refresh_after_menus():
        menus_changed()
        bindings.refresh()

    host._reload_pgp = reload_with_preferences
    host.menus_changed = refresh_after_menus
    bindings.refresh()
    return bindings
