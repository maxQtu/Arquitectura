# SPDX-License-Identifier: GPL-3.0-or-later
"""Place a drawing by filename or file dialog as a native external reference."""
from __future__ import annotations
from .textos import _t

from pathlib import Path
import math

from core.i18n import tr
from core import xrefs
from core.commands import Command
from tools.base import Tool

from .tools import _document, _report


PLACED_LAYER_PREFIX = "E-"
PLACED_LAYER_COLOR = 153


def find_project_drawing(host_path, typed_name: str) -> Path:
    """Resolve *typed_name* beside the current drawing.

    A missing extension means DWG first, then DXF.  The returned path is
    absolute so validation/loading is deterministic, while the XREF itself is
    stored with a portable no-path filename.
    """
    if host_path is None:
        raise ValueError("Save the current drawing before placing a project file.")
    text = str(typed_name or "").strip().strip('"')
    if not text:
        raise ValueError("Enter a drawing file name.")
    if Path(text.replace("\\", "/")).name != text.replace("\\", "/"):
        raise ValueError("Enter only a file name from the current drawing folder.")

    host = Path(host_path).resolve()
    folder = host.parent
    supplied = Path(text)
    candidates = [folder / supplied] if supplied.suffix else [
        folder / f"{text}.dwg",
        folder / f"{text}.dxf",
    ]
    files = {}
    try:
        files = {p.name.casefold(): p for p in folder.iterdir() if p.is_file()}
    except OSError:
        pass
    for candidate in candidates:
        if candidate.is_file():
            resolved = candidate.resolve()
            if resolved == host:
                raise ValueError("The current drawing cannot be placed as its own external reference.")
            return resolved
        matched = files.get(candidate.name.casefold())
        if matched is not None:
            resolved = matched.resolve()
            if resolved == host:
                raise ValueError("The current drawing cannot be placed as its own external reference.")
            return resolved
    raise ValueError(_t('Drawing file not found in current folder: {a0}', a0=text))


def placed_layer_name(path: Path) -> str:
    """Return the host layer used for a placed drawing: ``E-<file stem>``.

    DXF layer names cannot contain a small set of reserved characters.  Keep
    the user's file name readable while replacing only those characters, so
    ``P.Baja.dwg`` becomes ``E-P.Baja``.  Repeated placements of the same
    source intentionally share the same layer.
    """
    stem = str(Path(path).stem).strip() or "EMPLAZADO"
    reserved = '<>/\\":;?*|='
    safe = ''.join('_' if ch in reserved else ch for ch in stem).strip()
    safe = safe or "EMPLAZADO"
    return f"{PLACED_LAYER_PREFIX}{safe}"


def source_layer0_properties(source_document, host_doc) -> tuple[int, str]:
    """Best-effort layer properties for the host insertion layer.

    XREF entities keep their own source layers, colours and linetypes.  The
    INSERT layer only matters for source entities on layer 0 using BYLAYER, so
    mirror source layer 0 where the linetype is available in the host.
    """
    color = PLACED_LAYER_COLOR
    linetype = "Continuous"
    try:
        layer0 = source_document.doc.layers.get("0")
        source_linetype = str(layer0.dxf.get("linetype", "Continuous") or "Continuous")
        if source_linetype in host_doc.linetypes:
            linetype = source_linetype
    except Exception:  # noqa: BLE001 - appearance fallback must never block XREF
        pass
    return PLACED_LAYER_COLOR, linetype


class PlaceXrefOnLayerCommand(Command):
    """Attach one XREF and put its INSERT on a dedicated host layer."""

    name = "Place external reference"
    needs_regen = True

    def __init__(self, attach_command, layer_name: str, color=7,
                 linetype="Continuous") -> None:
        self.attach_command = attach_command
        self.layer_name = str(layer_name)
        self.color = int(color)
        self.linetype = str(linetype)
        self._created_layer = False

    @property
    def entity(self):
        return self.attach_command.entity

    def do(self, document) -> None:
        doc = document.doc
        self._created_layer = self.layer_name not in doc.layers
        if self._created_layer:
            doc.layers.add(
                self.layer_name,
                color=self.color,
                linetype=self.linetype,
            )
        self.attach_command.do(document)
        if self.attach_command.entity is not None:
            self.attach_command.entity.dxf.layer = self.layer_name
        document.dirty = True

    def undo(self, document) -> None:
        self.attach_command.undo(document)
        if self._created_layer and self.layer_name in document.doc.layers:
            try:
                document.doc.layers.remove(self.layer_name)
            except Exception:  # noqa: BLE001 - keep layer if something else uses it
                pass
        document.dirty = True


def place_file_command(document, path: Path, source_document=None, scale=1.0,
                       insertion=(0.0, 0.0), *, path_type="No path"):
    """Build the undoable native XREF attachment at a chosen WCS point.

    Every placed XREF uses a host layer named ``E-<file stem>``. Repeated
    placements of the same source share that layer. The referenced drawing
    itself remains a true XREF, so its source colours and linetypes are
    preserved. The host placement layer uses ACI 153.
    """
    path = Path(path)
    try:
        scale = float(scale)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Scale must be a finite number greater than zero.") from exc
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("Scale must be a finite number greater than zero.")
    doc = document.doc
    block_name = xrefs.unique_name(doc, path.stem)
    saved_path = xrefs.saved_path_for(getattr(document, "path", None), path, path_type)
    layer_name = placed_layer_name(path)
    color, linetype = source_layer0_properties(source_document, doc) if source_document is not None else (7, "Continuous")
    try:
        insertion = (float(insertion[0]), float(insertion[1]))
    except (TypeError, ValueError, IndexError, OverflowError) as exc:
        raise ValueError("Choose a valid insertion point.") from exc
    if not all(math.isfinite(value) for value in insertion):
        raise ValueError("Choose a valid insertion point.")
    attach = xrefs.AttachXrefCommand(
        block_name,
        saved_path,
        insertion,
        xscale=scale,
        yscale=scale,
        rotation=0.0,
        overlay=False,
    )
    return PlaceXrefOnLayerCommand(attach, layer_name, color=color, linetype=linetype)


def _browse_project_drawing(ctx, host_path):
    """Choose an existing DWG/DXF, initially beside the saved host."""
    if host_path is None:
        raise ValueError("Save the current drawing before placing a project file.")
    try:
        from PySide6.QtWidgets import QApplication, QFileDialog
    except ImportError as exc:
        raise ValueError("Place file requires the Qt user interface.") from exc
    owner = getattr(ctx.services, "window", None) or QApplication.activeWindow()
    name, _ = QFileDialog.getOpenFileName(
        owner, tr("Place file"), str(Path(host_path).resolve().parent),
        tr("CAD drawings (*.dwg *.dxf);;DWG drawings (*.dwg);;DXF drawings (*.dxf)"),
    )
    return Path(name) if name else None


def _validate_browsed_drawing(host_path, selected):
    if host_path is None:
        raise ValueError("Save the current drawing before placing a project file.")
    path = Path(selected).resolve()
    host = Path(host_path).resolve()
    if path == host or (path.is_file() and host.is_file() and path.samefile(host)):
        raise ValueError("The current drawing cannot be placed as its own external reference.")
    if not path.is_file() or path.suffix.casefold() not in (".dwg", ".dxf"):
        raise ValueError("Select an existing DWG or DXF drawing.")
    # Keep the existing portable bare filename for sibling files. A file in
    # another folder needs a real path; core handles cross-drive fallback.
    return path, "No path" if path.parent == host.parent else "Relative"


class PlaceFileTool(Tool):
    """Attach a DWG/DXF at its original world coordinates."""

    wants_selection = False
    file_prompt = "File name to place from current drawing folder (Enter to browse):"

    def start(self):
        self.name = "ARCHPLACEFILE"
        try:
            self._doc = _document(self.ctx)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        self.prompt(self.file_prompt)

    def _attach(self, path, path_type="No path"):
        source_document = xrefs.load(path)
        if source_document is None:
            raise ValueError(tr("The drawing cannot be read: {name}", name=path.name))
        command = place_file_command(self._doc, path, source_document, path_type=path_type)
        self.ctx.execute(command)
        self.ctx.echo(tr(
            "Placed file as external reference on layer {layer}: {name} (0,0; scale 1; rotation 0°).",
            layer=command.layer_name,
            name=path.name,
        ))
        self.ctx.finish()

    def on_option(self, text):
        try:
            path = find_project_drawing(getattr(self._doc, "path", None), text)
            self._attach(path)
        except ValueError as exc:
            _report(self.ctx, exc)
            self.prompt(self.file_prompt)
        return True

    def on_enter(self):
        try:
            host_path = getattr(self._doc, "path", None)
            selected = _browse_project_drawing(self.ctx, host_path)
            if selected is not None:
                path, path_type = _validate_browsed_drawing(host_path, selected)
                self._attach(path, path_type)
                return
        except (ValueError, OSError) as exc:
            _report(self.ctx, exc)
        # Cancelling the browser returns to the original filename prompt.
        self.prompt(self.file_prompt)

def _choose_file_scale():
    try:
        from PySide6.QtWidgets import QApplication, QInputDialog
    except ImportError as exc:
        raise ValueError("Place file with scale requires the Qt user interface.") from exc
    owner = QApplication.activeWindow()
    value, ok = QInputDialog.getDouble(
        owner, tr("Place file with scale"), tr("Scale:"),
        1.0, 0.000001, 1000000.0, 6
    )
    return float(value) if ok else None


class PlaceScaledFileTool(PlaceFileTool):
    """Attach a sibling DWG/DXF at a picked point using a user-entered uniform scale."""

    def start(self):
        self.name = "ARCHPLACEFILESCALE"
        try:
            self._doc = _document(self.ctx)
            self._scale = _choose_file_scale()
        except ValueError as exc:
            _report(self.ctx, exc)
            self.ctx.finish()
            return
        if self._scale is None:
            self.ctx.finish()
            return
        self.prompt("File name to place from current drawing folder:")

    def on_option(self, text):
        try:
            self._path = find_project_drawing(getattr(self._doc, "path", None), text)
            self._source_document = xrefs.load(self._path)
            if self._source_document is None:
                raise ValueError(_t('The drawing cannot be read: {a0}', a0=self._path.name))
            self._stage = "point"
            self.prompt("Specify insertion point for the placed file:")
        except ValueError as exc:
            _report(self.ctx, exc)
        return True

    def on_point(self, point):
        if getattr(self, "_stage", None) != "point":
            return
        try:
            insertion = (float(point[0]), float(point[1]))
            command = place_file_command(
                self._doc, self._path, self._source_document,
                scale=self._scale, insertion=insertion,
            )
            self.ctx.execute(command)
            self.ctx.echo(tr(
                "Placed file as external reference on layer {layer}: {name} ({x:g},{y:g}; scale {scale:g}; rotation 0°).",
                layer=command.layer_name,
                name=self._path.name,
                x=insertion[0],
                y=insertion[1],
                scale=self._scale,
            ))
            self.ctx.finish()
        except (TypeError, ValueError, IndexError, OverflowError) as exc:
            _report(self.ctx, exc)

    def on_enter(self):
        self.ctx.finish()

