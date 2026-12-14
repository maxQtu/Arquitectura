# SPDX-License-Identifier: GPL-3.0-or-later
"""Undoable copies of ordinary INSERT entities with an extra placement rotation."""
from __future__ import annotations

import math

from ezdxf.math import Matrix44

from core.actions import CopyEntitiesCommand

from .actions import _check_modelspace
from .geometry import point2


class CopyRotatedBlockCommand(CopyEntitiesCommand):
    """Copy one INSERT to a destination, optionally mirroring it at its insertion point."""

    name = "Copy block"
    touches_blocks = False

    def __init__(self, document, source, destination, angle_delta=0.0, mirror=False):
        _check_modelspace(document)
        if source is None or not getattr(source, "is_alive", False) or source.dxftype() != "INSERT":
            raise ValueError("Select a block reference to copy.")
        if source.doc is not document.doc:
            raise ValueError("The selected block does not belong to this drawing.")
        layer = source.dxf.get("layer", "0")
        if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
            raise ValueError("The selected block is on a locked layer.")

        self._drawing = document.doc
        self._space = document.current_space()
        if source.dxf.get("owner") != self._space.block_record_handle:
            raise ValueError("Copy blocks from the current Model space.")

        self.source = source
        self.destination = point2(destination)
        self.mirror = bool(mirror)
        try:
            self.angle_delta = float(angle_delta)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Block rotation must be a finite angle.") from exc
        if not math.isfinite(self.angle_delta):
            raise ValueError("Block rotation must be a finite angle.")

        insert = source.dxf.insert
        self.origin = (float(insert.x), float(insert.y))
        self.copy = source.copy()
        base_rotation_deg = float(source.dxf.get("rotation", 0.0))
        base_rotation = math.radians(base_rotation_deg)
        transforms = [Matrix44.translate(-self.origin[0], -self.origin[1], 0.0)]
        if self.mirror:
            # Reflect around the block's local X axis through its insertion
            # point.  The reference point remains anchored, matching the
            # rectangular-pillar Shift behavior.
            transforms.extend((
                Matrix44.z_rotate(-base_rotation),
                Matrix44.scale(1.0, -1.0, 1.0),
                Matrix44.z_rotate(base_rotation),
            ))
        transforms.extend((
            Matrix44.z_rotate(math.radians(self.angle_delta)),
            Matrix44.translate(self.destination[0], self.destination[1], 0.0),
        ))
        matrix = Matrix44.chain(*transforms)
        super().__init__((source,), matrix)
        if not self.mirror:
            self.copy.transform(matrix)
        else:
            # INSERT.transform() delegates reflection to attached ATTRIBs and
            # ezdxf can displace those text entities when a negative scale is
            # involved.  Set the 2D block reference directly and transform
            # attribute anchors ourselves.  Attribute text stays readable,
            # equivalent to CAD mirroring with MIRRTEXT disabled.
            self.copy.dxf.insert = (
                self.destination[0], self.destination[1], float(insert.z)
            )
            self.copy.dxf.rotation = (base_rotation_deg + self.angle_delta) % 360.0
            self.copy.dxf.yscale = -float(source.dxf.get("yscale", 1.0))
            final_axis = base_rotation_deg + self.angle_delta
            for attrib in self.copy.attribs:
                old_insert = attrib.dxf.insert
                new_insert = matrix.transform(old_insert)
                attrib.dxf.insert = new_insert
                if attrib.dxf.hasattr("align_point"):
                    align = attrib.dxf.get("align_point")
                    if align is not None:
                        attrib.dxf.align_point = matrix.transform(align)
                old_rotation = float(attrib.dxf.get("rotation", base_rotation_deg))
                attrib.dxf.rotation = (2.0 * final_axis - (old_rotation + self.angle_delta)) % 360.0
        self._applied = False

    def do(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Copy the block in its original drawing.")
        _check_modelspace(document)
        if self._applied:
            raise ValueError("This block copy is already applied.")
        if not self.source.is_alive:
            raise ValueError("The source block is no longer available.")
        layer = self.source.dxf.get("layer", "0")
        if layer in document.doc.layers and document.doc.layers.get(layer).is_locked():
            raise ValueError("The selected block is on a locked layer.")
        if not self.copy.is_alive:
            raise ValueError("The copied block is no longer available.")
        self._space.add_entity(self.copy)
        self.copies = [self.copy]
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        if document.doc is not self._drawing:
            raise ValueError("Undo the block copy in its original drawing.")
        if (not self.copy.is_alive or self.copy.doc is not self._drawing
                or self.copy.dxf.get("owner") != self._space.block_record_handle):
            raise ValueError("The copied block is unavailable for undo.")
        self.removed_handles = [self.copy.dxf.handle]
        self._space.unlink_entity(self.copy)
        self.copies = []
        self._applied = False
        document.dirty = True


def copy_rotated_block(document, source, destination, angle_delta=0.0, mirror=False):
    return CopyRotatedBlockCommand(document, source, destination, angle_delta, mirror)
