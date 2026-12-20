# SPDX-License-Identifier: GPL-3.0-or-later
"""Browse a DWG/DXF library drawing and place it as an embedded block."""
from __future__ import annotations
from .textos import _t

import math
from pathlib import Path

from ezdxf import bbox
from ezdxf.addons import Importer
from ezdxf.math import Matrix44

from core import xrefs
from core.commands import Command
from core.i18n import tr
from tools.base import Tool

from .actions import _check_modelspace
from .geometry import point2
from .tools import _document, _report
from .tools_pillars import _control_pressed, _shift_pressed, _pillar_reference_line
from .tools_helplines import _project_to_line


def _choose_library_file():
    try:
        from PySide6.QtWidgets import QApplication, QFileDialog
    except ImportError as exc:
        raise ValueError("Library block placement requires the Qt user interface.") from exc
    owner = QApplication.activeWindow()
    filename, _ = QFileDialog.getOpenFileName(
        owner,
        tr("Place file from library"),
        "",
        tr("Drawing files (*.dwg *.dxf);;All files (*)"),
    )
    return Path(filename) if filename else None


def _choose_scale():
    try:
        from PySide6.QtWidgets import QApplication, QInputDialog
    except ImportError as exc:
        raise ValueError("Library block placement requires the Qt user interface.") from exc
    owner = QApplication.activeWindow()
    value, ok = QInputDialog.getDouble(
        owner, tr("Place file from library"), tr("Scale:"), 1.0, 0.000001, 1000000.0, 6
    )
    return float(value) if ok else None


def _unique_block_name(doc, stem: str) -> str:
    base = "LIB_" + (stem.strip() or "BLOCK")
    if base not in doc.blocks:
        return base
    index = 1
    while f"{base}_{index}" in doc.blocks:
        index += 1
    return f"{base}_{index}"


def _insbase(source_doc):
    try:
        p = source_doc.header.get("$INSBASE", (0.0, 0.0, 0.0))
        return (float(p.x), float(p.y))
    except Exception:
        try:
            return (float(p[0]), float(p[1]))
        except Exception:
            return (0.0, 0.0)


class PlaceLibraryBlockCommand(Command):
    name = "Place file from library"
    needs_regen = True
    touches_blocks = True

    def __init__(self, document, source_document, source_path: Path, destination, scale, angle=0.0, mirror=False):
        _check_modelspace(document)
        self._drawing = document.doc
        self._space = document.current_space()
        self.source_document = source_document
        self.source_path = Path(source_path)
        self.destination = point2(destination)
        self.scale = float(scale)
        self.angle = float(angle) % 360.0
        self.mirror = bool(mirror)
        if not math.isfinite(self.scale) or self.scale <= 0.0:
            raise ValueError("Block scale must be a positive finite value.")
        self.block_name = _unique_block_name(document.doc, self.source_path.stem)
        self.base = _insbase(source_document.doc)
        self.entity = None
        self._created_block = False

    def _create_block(self, document):
        block = document.doc.blocks.new(self.block_name, base_point=(self.base[0], self.base[1], 0.0))
        importer = Importer(self.source_document.doc, document.doc)
        importer.import_entities(self.source_document.doc.modelspace(), target_layout=block)
        importer.finalize()
        self._created_block = True

    def do(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Place the library block in its original drawing.")
        _check_modelspace(document)
        if self.block_name not in document.doc.blocks:
            self._create_block(document)
        self.entity = self._space.add_blockref(
            self.block_name,
            self.destination,
            dxfattribs={
                "xscale": self.scale,
                "yscale": -self.scale if self.mirror else self.scale,
                "zscale": self.scale,
                "rotation": self.angle,
            },
        )
        try:
            self.entity.add_auto_attribs({})
        except Exception:
            pass
        document.dirty = True

    def undo(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Undo the library block placement in its original drawing.")
        if self.entity is not None and getattr(self.entity, "is_alive", False):
            self._space.delete_entity(self.entity)
        self.entity = None
        if self._created_block and self.block_name in document.doc.blocks:
            try:
                document.doc.blocks.delete_block(self.block_name, safe=False)
            except Exception:
                pass
        document.dirty = True


class PlaceLibraryBlockTool(Tool):
    """Browse a drawing file, choose scale, then place it as an embedded block."""

    def start(self):
        self.name = "ARCHPLACELIBRARYFILE"
        self._stage = "choose"
        self._angle = 0.0
        self._reference = None
        self.entity_picker = False
        self._mirror = False
        self._doc = _document(self.ctx)
        try:
            path = _choose_library_file()
            if not path:
                self.ctx.finish()
                return
            self._source = xrefs.read_drawing(path)
            self._path = Path(path)
            self._scale = _choose_scale()
            if self._scale is None:
                self.ctx.finish()
                return
        except Exception as exc:
            _report(self.ctx, ValueError(_t('Cannot open library drawing: {a0}', a0=exc)))
            self.ctx.finish()
            return
        self._base = _insbase(self._source.doc)
        self._bounds = self._source_bounds()
        self._stage = "point"
        self._prompt()

    def _source_bounds(self):
        try:
            ext = bbox.extents(list(self._source.doc.modelspace()), fast=True)
            if ext.has_data:
                lo, hi = ext.extmin, ext.extmax
                if math.isfinite(lo.x + lo.y + hi.x + hi.y):
                    return ((lo.x, lo.y), (hi.x, lo.y), (hi.x, hi.y), (lo.x, hi.y))
        except Exception:
            pass
        return ((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5))

    def _prompt(self):
        self.prompt("Specify insertion point [Align/Free] (Ctrl+click rotates 90 degrees; Shift+click mirrors):")

    def _placement_point(self, point):
        if self._reference is None:
            return point2(point)
        anchor, direction = self._reference
        projected, _direction = _project_to_line(point, anchor, direction)
        return projected

    def on_option(self, text):
        choice = self.option(text)
        if self._stage == 'point' and choice == 'A':
            self._stage = 'reference'
            self.entity_picker = True
            self.prompt('Select a straight line, wall face or polyline edge [Free]:')
            return True
        if self._stage in ('point', 'reference') and choice == 'F':
            self._reference = None
            self._angle = 0.0
            self._stage = 'point'
            self.entity_picker = False
            self._prompt()
            return True
        return False

    def on_enter(self):
        if self._stage == 'reference':
            self._stage = 'point'
            self.entity_picker = False
            self._prompt()
        else:
            self.ctx.finish()

    def ortho_applies(self):
        return False

    def on_cancel(self):
        self.ctx.finish()

    def on_point(self, point):
        if self._stage == 'reference':
            try:
                picker = getattr(self.ctx.services, 'pick_entity', None)
                entity = picker(point) if callable(picker) else None
                self._reference = _pillar_reference_line(entity, point)
                _anchor, direction = self._reference
                self._angle = math.degrees(math.atan2(direction[1], direction[0])) % 360.0
            except (ValueError, TypeError, AttributeError) as exc:
                _report(self.ctx, ValueError(str(exc)))
                return
            self._stage = 'point'
            self.entity_picker = False
            self.ctx.echo(_t('Bloque alineado con la referencia.'))
            self._prompt()
            return
        if self._stage != "point":
            return
        if _shift_pressed():
            self._mirror = not self._mirror
            self.ctx.echo(tr("Block placement mirror enabled.") if self._mirror else tr("Block placement mirror disabled."))
            self._prompt()
            return
        if _control_pressed():
            self._angle = (self._angle + 90.0) % 360.0
            self.ctx.echo(tr("Block placement rotation: {angle:g} degrees.", angle=self._angle))
            self._prompt()
            return
        try:
            point = self._placement_point(point)
            command = PlaceLibraryBlockCommand(
                self._doc, self._source, self._path, point, self._scale, self._angle, self._mirror
            )
            self.ctx.execute(command)
            self.ctx.echo(tr("Library file placed as block: {name}.", name=self._path.name))
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.finish()

    def preview_segments(self, cursor):
        if self._stage != "point" or not self._bounds:
            return []
        try:
            destination = self._placement_point(cursor)
            transforms = [Matrix44.translate(-self._base[0], -self._base[1], 0.0)]
            transforms.append(Matrix44.scale(self._scale, -self._scale if self._mirror else self._scale, self._scale))
            transforms.extend((
                Matrix44.z_rotate(math.radians(self._angle)),
                Matrix44.translate(destination[0], destination[1], 0.0),
            ))
            matrix = Matrix44.chain(*transforms)
            points = [matrix.transform((x, y, 0.0)) for x, y in self._bounds]
            points = [(p.x, p.y) for p in points]
            return list(zip(points, points[1:] + points[:1]))
        except (TypeError, ValueError, OverflowError):
            return []
