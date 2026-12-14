# SPDX-License-Identifier: GPL-3.0-or-later
"""Replace one placed XREF while preserving the selected INSERT properties."""
from __future__ import annotations

from pathlib import Path

from core import xrefs
from core.commands import Command
from core.i18n import tr
from tools.base import Tool

from .tools import _document, _report
from .tools_placefile import find_project_drawing

COMMAND = "ARCHREPLACEPLACEDFILE"
_CLICK_TARGET = "_arquitectura_replace_xref_target"


def handle_double_click(ctx, entity):
    if not xrefs.is_xref_insert(entity):
        return False
    host = ctx.host
    setattr(host, _CLICK_TARGET, entity)
    try:
        ctx.start_tool(COMMAND)
    finally:
        if hasattr(host, _CLICK_TARGET):
            delattr(host, _CLICK_TARGET)
    return True


def _drawing_path(host_path, value):
    text = str(value).strip().strip('"').replace("\\", "/")
    if not text:
        raise ValueError("Enter a drawing file name.")
    path = Path(text)
    if not path.is_absolute():
        if host_path is None:
            raise ValueError("Save the current drawing or enter an absolute path.")
        if path.name == text:
            path = find_project_drawing(host_path, text)
        else:
            path = Path(host_path).resolve().parent / path
    path = path.resolve()
    if path.suffix.casefold() not in (".dxf", ".dwg") or not path.is_file():
        raise ValueError("Select an existing DXF or DWG drawing.")
    if host_path is not None and path == Path(host_path).resolve():
        raise ValueError("The current drawing cannot be placed as its own external reference.")
    return path


def _validate_target(document, entity):
    if (entity is None or not entity.is_alive or entity.doc is not document.doc
            or document.doc.entitydb.get(entity.dxf.handle) is not entity
            or entity.dxf.owner != document.current_space().block_record_handle
            or not xrefs.is_xref_insert(entity)):
        raise ValueError("Select a placed external reference.")
    from .locking import is_locked_by_architecture
    from .plant_references import protected
    if (document.doc.layers.get(entity.dxf.layer).is_locked()
            or is_locked_by_architecture(entity) or protected(entity)):
        raise ValueError("The selected external reference is locked.")


class ReplacePlacedFileCommand(Command):
    name = "Replace placed file"
    needs_regen = True

    def __init__(self, insert, block_name: str, saved_path: str, *, overlay=False) -> None:
        self.insert_handle = insert.dxf.handle
        self.old_block_name = str(insert.dxf.name)
        self.new_block_name = str(block_name)
        self.saved_path = str(saved_path)
        self.overlay = overlay
        self._defined = False

    def do(self, document) -> None:
        from ezdxf import xref as ezxref

        doc = document.doc
        insert = doc.entitydb.get(self.insert_handle)
        if insert is None or not insert.is_alive:
            raise ValueError("The selected external reference is no longer available.")
        if self.new_block_name not in doc.blocks:
            ezxref.define(doc, self.new_block_name, self.saved_path, overlay=self.overlay)
            self._defined = True
        insert.dxf.name = self.new_block_name
        document.dirty = True

    def undo(self, document) -> None:
        doc = document.doc
        insert = doc.entitydb.get(self.insert_handle)
        if insert is not None and insert.is_alive:
            insert.dxf.name = self.old_block_name
        if self._defined and self.new_block_name in doc.blocks:
            try:
                doc.blocks.delete_block(self.new_block_name, safe=False)
            except Exception:
                pass
            self._defined = False
        document.dirty = True


def replace_placed_file_command(document, insert, path: Path):
    doc = document.doc
    _validate_target(document, insert)
    host_path = getattr(document, "path", None)
    path = _drawing_path(host_path, path)
    block_name = xrefs.unique_name(doc, path.stem)
    path_type = "No path" if host_path and path.parent == Path(host_path).resolve().parent else "Relative"
    saved_path = xrefs.saved_path_for(host_path, path, path_type)
    overlay = xrefs.is_overlay(doc.blocks.get(insert.dxf.name))
    return ReplacePlacedFileCommand(insert, block_name, saved_path, overlay=overlay)


class ReplacePlacedFileTool(Tool):
    entity_picker = True
    wants_selection = False

    def start(self):
        self.name = COMMAND
        self._stage = "xref"
        self._selected = None
        self._host = getattr(self.ctx.services, "window", None)
        try:
            self._doc = _document(self.ctx)
            self._drawing = self._doc.doc
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        target = getattr(self._host, _CLICK_TARGET, None)
        if target is not None:
            delattr(self._host, _CLICK_TARGET)
            self._select(target)
        else:
            self.prompt("Select placed file to replace:")

    def ortho_applies(self):
        return False

    def on_point(self, point):
        if self._stage != "xref":
            return
        picker = getattr(self.ctx.services, "pick_entity", None)
        self._select(picker(point) if picker else None)

    def _select(self, entity):
        try:
            _validate_target(self._doc, entity)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.prompt("Select placed file to replace:")
            return
        self._selected = entity
        self._stage = "name"
        self.entity_picker = False
        self._ask_path()
        self._browse()

    def _ask_path(self):
        self.prompt("Enter the replacement drawing path [Browse]:")

    def _browse(self):
        from PySide6.QtWidgets import QFileDialog, QWidget
        if not isinstance(self._host, QWidget):
            return
        host_path = getattr(self._doc, "path", None)
        block = self._doc.doc.blocks.get(self._selected.dxf.name)
        existing = xrefs.resolve_path(host_path, xrefs.xref_path_of(block))
        folder = Path(host_path).resolve().parent if host_path else Path.home()
        path, _ = QFileDialog.getOpenFileName(
            self._host, tr("Select the replacement drawing"),
            str(existing.parent if existing is not None else folder),
            tr("Drawings (*.dxf *.dwg *.DXF *.DWG)"),
        )
        if path:
            self._replace(path)

    def on_option(self, text):
        if self._stage != "name":
            return False
        if self.option(text) == "B" or text.strip().casefold() in ("browse", "buscar"):
            self._browse()
        else:
            self._replace(text)
        return True

    def _replace(self, value):
        try:
            if _document(self.ctx) is not self._doc or self._doc.doc is not self._drawing:
                raise ValueError("Continue in the original drawing and space.")
            path = _drawing_path(getattr(self._doc, "path", None), value)
            if xrefs.load(path) is None:
                raise ValueError(tr("The drawing cannot be read: {name}", name=path.name))
            command = replace_placed_file_command(self._doc, self._selected, path)
            self.ctx.execute(command)
            self.ctx.echo(tr("Placed file replaced: {name}. Position, scale, rotation and layer preserved.", name=path.name))
            self.ctx.finish()
        except (ValueError, OSError) as exc:
            _report(self.ctx, exc)
            self._ask_path()

    def on_enter(self):
        self.ctx.finish()

    def on_cancel(self):
        self.ctx.finish()
