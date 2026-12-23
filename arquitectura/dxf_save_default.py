# SPDX-License-Identifier: GPL-3.0-or-later
"""Prefer DWG in Save As, and back up the target before every save.

Marco fixed the DWG save problems that made DXF the safer default, so
Save As now proposes DWG first again (DXF stays available in the filter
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


def _dwg_suggestion(document) -> str:
    """Propose the same filename with a DWG extension, even for opened DXFs."""
    return str(Path(document.name).with_suffix('.dwg'))


def install_dwg_save_default(host) -> None:
    """Install on the active window once; never patch the IngeCAD class."""
    if host is None or getattr(host, '_arquitectura_dwg_save_default', False):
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

    def _save_filters(self):
        if not _plugin_active(self):
            return native_save_filters()
        return ';;'.join([tr('DWG (*.dwg)'), tr('DXF (*.dxf)')])

    def _save_as_dialog(self) -> bool:
        if not _plugin_active(self):
            return native_save_as_dialog()
        if self.document is None:
            self.command_line.echo(tr('Nothing to save yet'))
            return False
        filename, selected = file_dialogs.get_save_file(
            self,
            tr('Save Drawing As'),
            _dwg_suggestion(self.document),
            self._save_filters(),
            preferred=self.document.path,
        )
        if not filename:
            return False
        path = Path(filename)
        if path.suffix.lower() not in ('.dwg', '.dxf'):
            path = path.with_suffix('.dwg' if 'dwg' in selected.lower() else '.dxf')
        return self._write_document(path, 'r2000')

    def _write_document(self, path, version='r2000') -> bool:
        if _plugin_active(self):
            try:
                make_backup(path)
            except OSError as error:
                self.command_line.echo(
                    tr('No se guarda: no se pudo hacer la copia .bak ({error})',
                       error=str(error)))
                return False
        return native_write_document(path, version)

    host._save_filters = MethodType(_save_filters, host)
    host._save_as_dialog = MethodType(_save_as_dialog, host)
    if callable(native_write_document):
        host._write_document = MethodType(_write_document, host)
    host._arquitectura_dwg_save_default = True


# Nombre anterior, conservado por compatibilidad.
install_dxf_save_default = install_dwg_save_default
