# SPDX-License-Identifier: GPL-3.0-or-later
"""Undoable placement of an existing block definition at a uniform scale."""
from __future__ import annotations

import math

from core.commands import Command

from .actions import _check_modelspace
from .geometry import point2


class PlaceBlockCommand(Command):
    """Insert an existing block at a uniform scale, optional 90-degree rotation/mirror."""

    name = "Place block"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, block_name, destination, angle=0.0, mirror=False, scale=1.0):
        _check_modelspace(document)
        if not block_name or block_name not in document.doc.blocks:
            raise ValueError("The selected block definition is no longer available.")
        self._drawing = document.doc
        self._space = document.current_space()
        self.block_name = str(block_name)
        self.destination = point2(destination)
        self.angle = float(angle) % 360.0
        if not math.isfinite(self.angle):
            raise ValueError("Block rotation must be a finite angle.")
        self.mirror = bool(mirror)
        self.scale = float(scale)
        if not math.isfinite(self.scale) or self.scale <= 0.0:
            raise ValueError("Block scale must be a positive finite value.")
        self.entity = None

    def do(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Place the block in its original drawing.")
        _check_modelspace(document)
        if self.block_name not in document.doc.blocks:
            raise ValueError("The selected block definition is no longer available.")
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
        # Populate default attributes when the definition contains ATTDEFs.
        try:
            self.entity.add_auto_attribs({})
        except Exception:
            pass
        document.dirty = True

    def undo(self, document):
        if self.entity is None:
            return
        if document.doc is not self._drawing:
            raise ValueError("Undo the block placement in its original drawing.")
        if getattr(self.entity, "is_alive", False):
            self._space.delete_entity(self.entity)
        self.entity = None
        document.dirty = True


def place_block(document, block_name, destination, angle=0.0, mirror=False, scale=1.0):
    return PlaceBlockCommand(document, block_name, destination, angle, mirror, scale)
