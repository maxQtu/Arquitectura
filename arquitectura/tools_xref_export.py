# SPDX-License-Identifier: GPL-3.0-or-later
"""Export a DXF or DWG copy with embedded drawing references."""
from .textos import _t
from pathlib import Path

import ezdxf
from PySide6.QtWidgets import QFileDialog, QMessageBox
from tools.base import Tool

from .tools import _document, _report
from formats.dwg_bridge import DwgBridgeError
from .xref_export import export_dxf, export_dwg

DXF_FILTER = "Dibujo DXF (*.dxf)"
DWG_FILTER = "Dibujo DWG AutoCAD 2000 (*.dwg)"


class ExportXrefDxfTool(Tool):
    modifies_selection = False

    def start(self):
        self.name = 'ARCHEXPORTDXF'
        title = 'Exportar DXF/DWG con planos incrustados'
        owner = getattr(self.ctx.services, 'window', None)
        destination = None
        try:
            document = _document(self.ctx)
            original = Path(document.path) if document.path else Path('Proyecto.dxf')
            suggested = original.with_name(original.stem + '_entrega')
            # DXF is the preferred exchange format even with a DWG converter.
            filters = f'{DXF_FILTER};;{DWG_FILTER}'
            chosen, selected_filter = QFileDialog.getSaveFileName(owner, _t(title), str(suggested), filters, DXF_FILTER)
            if not chosen:
                return
            destination = Path(chosen)
            # Respect an explicitly supplied supported extension; use the
            # filter for a bare name. Keep the existing DXF fallback for
            # callers not returning a selected filter.
            if destination.suffix.lower() not in ('.dxf', '.dwg'):
                extension = '.dwg' if selected_filter == DWG_FILTER else '.dxf'
                destination = destination.with_name(destination.name + extension)
                if destination.exists() and QMessageBox.question(
                    owner, _t(title), _t('¿Reemplazar {a0}?', a0=destination.name)
                ) != QMessageBox.StandardButton.Yes:
                    return
            is_dwg = destination.suffix.lower() == '.dwg'
            images = []
            exporter = export_dwg if is_dwg else export_dxf
            path, count = exporter(document, destination, image_delivery=images)
            kind = 'DWG AutoCAD 2000' if is_dwg else 'DXF'
            self.ctx.echo(_t('{a0} exportado: {a1} · {a2} archivos de referencia incrustados.', a0=kind, a1=path, a2=count))
            if is_dwg:
                self.ctx.echo(_t('DWG: copia de intercambio; algunos ajustes de presentación y funciones DXF modernas pueden simplificarse. Conserva el DXF maestro.'))
            if images:
                self.ctx.echo(_t('Imágenes copiadas en {a0}. Conserva esta carpeta junto al dibujo.', a0=images[0].name))
                QMessageBox.information(owner, _t(title),
                    _t('Planos incrustados e imágenes copiadas.\n\nPara entregar el dibujo, conserva el archivo {a0} y la carpeta «{a1}» juntos. Las imágenes raster mantienen sus referencias relativas.', a0=kind, a1=images[0].name))
        except (OSError, ValueError, ezdxf.DXFError, DwgBridgeError, RuntimeError) as exc:
            _report(self.ctx, exc)
            if destination is not None and destination.suffix.lower() == '.dwg':
                QMessageBox.warning(owner, _t(title), _t('No se ha completado la entrega DWG. El plano maestro y cualquier entrega anterior se conservan.\n\n{a0}\n\nPuedes volver a exportar en DXF.', a0=exc))
        finally:
            self.ctx.finish()
