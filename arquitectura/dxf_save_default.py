# SPDX-License-Identifier: GPL-3.0-or-later
"""Prefer DXF in IngeCAD's Save As dialog without changing existing-file saves.

The host's native Save As order is DWG then DXF.  This instance-local
adapter changes the proposed extension and the filter order for drawing
Save As only.  Ctrl+S retains its normal semantics for an existing path.
"""
from __future__ import annotations

from pathlib import Path
from types import MethodType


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

    def _plugin_active(self) -> bool:
        plugins = getattr(self, 'plugins', None)
        return plugins is None or plugins.is_active('arquitectura')

    def _save_filters(self):
        if not _plugin_active(self):
            return native_save_filters()
        return ';;'.join([tr('DXF (*.dxf)'), tr('DWG (*.dwg)')])

    def _save_as_dialog(self) -> bool:
        if not _plugin_active(self):
            return native_save_as_dialog()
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
            path = path.with_suffix('.dwg' if 'dwg' in selected.lower() else '.dxf')
        return self._write_document(path, 'r2000')

    host._save_filters = MethodType(_save_filters, host)
    host._save_as_dialog = MethodType(_save_as_dialog, host)
    host._arquitectura_dxf_save_default = True
