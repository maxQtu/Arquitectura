# SPDX-License-Identifier: GPL-3.0-or-later
"""Export a DXF or DWG copy with embedded drawing references."""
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
            chosen, selected_filter = QFileDialog.getSaveFileName(owner, title, str(suggested), filters, DXF_FILTER)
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
                    owner, title, f'¿Reemplazar {destination.name}?'
                ) != QMessageBox.StandardButton.Yes:
                    return
            is_dwg = destination.suffix.lower() == '.dwg'
            images = []
            exporter = export_dwg if is_dwg else export_dxf
            path, count = exporter(document, destination, image_delivery=images)
            kind = 'DWG AutoCAD 2000' if is_dwg else 'DXF'
            self.ctx.echo(f'{kind} exportado: {path} · {count} archivos de referencia incrustados.')
            if is_dwg:
                self.ctx.echo('DWG: copia de intercambio; algunos ajustes de presentación y funciones DXF modernas pueden simplificarse. Conserva el DXF maestro.')
            if images:
                self.ctx.echo(f'Imágenes copiadas en {images[0].name}. Conserva esta carpeta junto al dibujo.')
                QMessageBox.information(owner, title,
                    f'Planos incrustados e imágenes copiadas.\n\n'
                    f'Para entregar el dibujo, conserva el archivo {kind} y la carpeta «{images[0].name}» juntos. '
                    'Las imágenes raster mantienen sus referencias relativas.')
        except (OSError, ValueError, ezdxf.DXFError, DwgBridgeError, RuntimeError) as exc:
            _report(self.ctx, exc)
            if destination is not None and destination.suffix.lower() == '.dwg':
                QMessageBox.warning(owner, title, f'No se ha completado la entrega DWG. El plano maestro y cualquier entrega anterior se conservan.\n\n{exc}\n\nPuedes volver a exportar en DXF.')
        finally:
            self.ctx.finish()
