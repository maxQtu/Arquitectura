# SPDX-License-Identifier: GPL-3.0-or-later
"""Prefer DXF in Save As, and back up the target before every save.

Save As proposes DXF first again (DWG stays available in the filter
list).  This instance-local adapter also copies an existing DXF/DWG target to ``<name>.bak``
before the host overwrites it: the host save is not atomic, so the backup
is the recovery path if a write fails or degrades the file.  A proper
atomic save (temporary + verify + replace) belongs in the host.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from types import MethodType

from .textos import _t

# Aviso de primera vez: DXF es el formato de trabajo recomendado.
DXF_NOTICE_SETTING = 'aviso_dxf_recomendado_v1'
DXF_NOTICE_TITLE = 'Trabaja en DXF — Arquitectura'
DXF_NOTICE_TEXT = (
    'Se recomienda trabajar y guardar en DXF: es un formato abierto y '
    'es el que usa el plano maestro para exportar los alzados y las '
    'secciones automáticas.\n\n'
    'Deja el DWG solo para cuando te lo pidan. Por eso «Guardar como» '
    'propone DXF por defecto.')


def _notice_settings():
    from PySide6.QtCore import QSettings
    return QSettings('IngeCAD', 'Arquitectura')


def dxf_notice_pending(settings) -> bool:
    """True until the DXF recommendation has been shown once."""
    try:
        return not bool(settings.value(DXF_NOTICE_SETTING, False, type=bool))
    except TypeError:
        return not bool(settings.value(DXF_NOTICE_SETTING, False))


def mark_dxf_notice_shown(settings) -> None:
    settings.setValue(DXF_NOTICE_SETTING, True)
    sync = getattr(settings, 'sync', None)
    if callable(sync):
        sync()


def show_dxf_notice_once(ctx=None, settings=None, show=None) -> bool:
    """Show the DXF recommendation once ever; True if it was shown."""
    if settings is None:
        settings = _notice_settings()
    if not dxf_notice_pending(settings):
        return False
    title, text = _t(DXF_NOTICE_TITLE), _t(DXF_NOTICE_TEXT)
    if show is not None:
        show(title, text)
    else:
        from PySide6.QtWidgets import QMessageBox
        from .progress_dialog import parent_window
        QMessageBox.information(parent_window(ctx), title, text)
    mark_dxf_notice_shown(settings)
    return True


def schedule_dxf_notice(ctx) -> None:
    """Queue the one-time notice for the first turn after opening."""
    try:
        from PySide6.QtCore import QTimer
    except Exception:
        return

    def run():
        try:
            show_dxf_notice_once(ctx)
        except Exception:
            pass  # sin aviso no se marca: se reintenta en otra apertura

    QTimer.singleShot(0, run)


def make_backup(path) -> Path | None:
    """Copy an existing drawing to ``<path>.bak`` atomically.

    Returns the backup path, or None when there is nothing to back up.
    Raises OSError when the backup cannot be made, so the caller can
    refuse to overwrite the only copy.
    """
    path = Path(path)
    if path.suffix.lower() not in ('.dxf', '.dwg') or not path.is_file():
        return None
    backup = path.with_name(path.name + '.bak')
    temporary = path.with_name(f'.{path.name}.bak-{os.getpid()}.tmp')
    try:
        shutil.copy2(path, temporary)
        with open(temporary, 'rb+') as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, backup)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return backup


def _dxf_suggestion(document) -> str:
    """Propose the same filename with a DXF extension, even for opened DWGs."""
    return str(Path(document.name).with_suffix('.dxf'))


def install_dxf_save_default(host) -> None:
    """Install on the active window once; never patch the IngeCAD class."""
    if host is None or getattr(host, '_arquitectura_dxf_save_default', False):
        return
    if not callable(getattr(host, '_save_as_dialog', None)):
        return
    from core.i18n import tr
    from views import file_dialogs

    native_save_filters = host._save_filters
    native_save_as_dialog = host._save_as_dialog
    native_write_document = getattr(host, '_write_document', None)

    def _plugin_active(self) -> bool:
        plugins = getattr(self, 'plugins', None)
        return plugins is None or plugins.is_active('arquitectura')

    def _save_filters(self, *args, **kwargs):
        if not _plugin_active(self):
            return native_save_filters(*args, **kwargs)
        return ';;'.join([tr('DXF (*.dxf)'), tr('DWG (*.dwg)')])

    def _save_as_dialog(self, *args, **kwargs) -> bool:
        if not _plugin_active(self):
            return native_save_as_dialog(*args, **kwargs)
        if self.document is None:
            self.command_line.echo(tr('Nothing to save yet'))
            return False
        filename, selected = file_dialogs.get_save_file(
            self,
            tr('Save Drawing As'),
            _dxf_suggestion(self.document),
            self._save_filters(),
            preferred=self.document.path,
        )
        if not filename:
            return False
        path = Path(filename)
        if path.suffix.lower() not in ('.dwg', '.dxf'):
            path = path.with_suffix('.dxf' if 'dxf' in selected.lower() else '.dwg')
        return self._write_document(path, 'r2000')

    # IngeCAD 0.8.3 guarda en segundo plano (background=True) y futuras
    # versiones pueden añadir más opciones: se aceptan y reenvían tal cual,
    # sin que el adaptador tenga que conocerlas.
    def _write_document(self, path, version='r2000', **kwargs) -> bool:
        if _plugin_active(self):
            try:
                make_backup(path)
            except OSError as error:
                self.command_line.echo(
                    tr('No se guarda: no se pudo hacer la copia .bak ({error})',
                       error=str(error)))
                return False
        return native_write_document(path, version, **kwargs)

    host._save_filters = MethodType(_save_filters, host)
    host._save_as_dialog = MethodType(_save_as_dialog, host)
    if callable(native_write_document):
        host._write_document = MethodType(_write_document, host)
    host._arquitectura_dxf_save_default = True


# Nombre anterior, conservado por compatibilidad.
install_dwg_save_default = install_dxf_save_default
