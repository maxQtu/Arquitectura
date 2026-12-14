# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive placement of an existing block definition."""
from __future__ import annotations

import math

from ezdxf import bbox
from ezdxf.math import Matrix44

from core.i18n import tr
from core import xrefs
from tools.base import Tool

from .geometry import point2
from .placeblock import place_block
from .tools import _document, _report
from .tools_pillars import _control_pressed, _shift_pressed


def available_block_names(document):
    """Visible non-XREF block definitions suitable for manual insertion."""
    names = []
    for block in document.doc.blocks:
        try:
            name = str(block.name)
        except Exception:
            continue
        if not name or name.startswith("*") or xrefs.is_xref_block(block):
            continue
        names.append(name)
    return sorted(set(names), key=str.casefold)


def _choose_block(document):
    try:
        from PySide6.QtWidgets import QApplication, QInputDialog
    except ImportError as exc:
        raise ValueError("Place block requires the Qt user interface.") from exc
    names = available_block_names(document)
    if not names:
        raise ValueError("The drawing has no blocks available to place.")
    owner = QApplication.activeWindow()
    value, ok = QInputDialog.getItem(
        owner, tr("Place block"), tr("Block to place:"), names, 0, False
    )
    return str(value) if ok and value else None


def _choose_scale():
    try:
        from PySide6.QtWidgets import QApplication, QInputDialog
    except ImportError as exc:
        raise ValueError("Place block requires the Qt user interface.") from exc
    owner = QApplication.activeWindow()
    value, ok = QInputDialog.getDouble(
        owner, tr("Place block"), tr("Scale:"), 1.0, 0.000001, 1000000.0, 6
    )
    return float(value) if ok else None


class PlaceBlockTool(Tool):
    """Select one block definition, then place it with Ctrl/Shift modifiers."""

    def start(self):
        self.name = "ARCHPLACEBLOCK"
        self._stage = "choose"
        self._angle = 0.0
        self._mirror = False
        self._doc = _document(self.ctx)
        try:
            self._block_name = _choose_block(self._doc)
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return
        if not self._block_name:
            self._finish()
            return
        try:
            self._scale = _choose_scale()
        except ValueError as exc:
            _report(self.ctx, exc)
            self._finish()
            return
        if self._scale is None:
            self._finish()
            return
        self._bounds, self._base = self._block_bounds()
        self._stage = "point"
        self._prompt()

    def _finish(self):
        self._stage = "done"
        self.ctx.finish()

    def on_cancel(self):
        self._finish()

    def ortho_applies(self):
        return False

    def _prompt(self):
        self.prompt("Specify block insertion point (Ctrl+click rotates 90 degrees; Shift+click mirrors):")

    def _block_bounds(self):
        try:
            block = self._doc.doc.blocks.get(self._block_name)
            base = block.block.dxf.base_point
            base_xy = (float(base.x), float(base.y))
            ext = bbox.extents(list(block), fast=True)
            if ext.has_data:
                lo, hi = ext.extmin, ext.extmax
                if math.isfinite(lo.x + lo.y + hi.x + hi.y):
                    return ((lo.x, lo.y), (hi.x, lo.y), (hi.x, hi.y), (lo.x, hi.y)), base_xy
        except Exception:
            pass
        return ((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)), (0.0, 0.0)

    def on_point(self, point):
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
            self.ctx.execute(place_block(
                self._doc, self._block_name, point, self._angle, mirror=self._mirror, scale=self._scale
            ))
        except ValueError as exc:
            _report(self.ctx, exc)
            return
        self.ctx.echo(tr("Block placed."))
        self._finish()

    def preview_segments(self, cursor):
        if self._stage != "point" or not self._bounds:
            return []
        try:
            destination = point2(cursor)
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
