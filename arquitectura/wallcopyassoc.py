# SPDX-License-Identifier: GPL-3.0-or-later
"""Give native COPY wall faces independent logical identities.

COPY preserves Architecture XDATA, including wall_id.  A fresh physical wall
must not share that identity with its source.  Only an unambiguous complete
pair of copied LINE faces is rebound; partial copies remain untouched.
"""
from __future__ import annotations

from dataclasses import dataclass
import uuid

from . import actions, linework as lw


@dataclass(frozen=True)
class WallCopyChange:
    faces: tuple
    old_tags: tuple
    new_tags: tuple


@dataclass(frozen=True)
class WallCopyPlan:
    changes: tuple
    warnings: tuple = ()


def wall_copy_plan(document, copy_groups=()):
    drawing = document.doc
    space = drawing.modelspace()
    changes = []
    for copies in copy_groups:
        candidates = []
        for entity in copies:
            if (not getattr(entity, "is_alive", False) or entity.doc is not drawing
                    or entity.dxf.get("owner") != space.block_record_handle
                    or entity.dxftype() != "LINE"):
                continue
            data = lw._data(entity)
            source = getattr(entity, "source_of_copy", None)
            original = lw._data(source) if source is not None else None
            if (not data or data.get("type") != "parallel_face"
                    or data.get("face") not in (0, 1)
                    or not isinstance(data.get("wall_id"), str)
                    or not original or original.get("type") != "parallel_face"
                    or data != original):
                continue
            layer = entity.dxf.get("layer", "0")
            if layer in drawing.layers and drawing.layers.get(layer).is_locked():
                continue
            candidates.append((entity, data))

        # One-to-one physical pairing is essential: equal copied UUIDs are
        # not evidence that spatially separated or overlapping faces belong
        # to the same wall.  Never modify just one face.
        used = set()
        for face, data in candidates:
            if id(face) in used or data["face"] != 0:
                continue
            mates = []
            for other, meta in candidates:
                if (meta["face"] != 1 or meta["wall_id"] != data["wall_id"]
                        or id(other) in used):
                    continue
                try:
                    lw._pair_geometry(face, other)
                except (ValueError, ArithmeticError):
                    continue
                mates.append(other)
            if len(mates) != 1:
                continue
            partner = mates[0]
            # Reverse uniqueness prevents a stray copied face from attaching
            # itself to another already valid copied wall.
            reverse = []
            for other, meta in candidates:
                if meta["face"] != 0 or meta["wall_id"] != data["wall_id"] or id(other) in used:
                    continue
                try:
                    lw._pair_geometry(other, partner)
                except (ValueError, ArithmeticError):
                    continue
                reverse.append(other)
            if len(reverse) != 1 or reverse[0] is not face:
                continue
            fresh = uuid.uuid4().hex
            old_tags = tuple(tuple(face.get_xdata(actions.APPID)) for face in (face, partner))
            new_tags = tuple(tuple(actions._tags({**lw._data(item), "wall_id": fresh}))
                             for item in (face, partner))
            changes.append(WallCopyChange((face, partner), old_tags, new_tags))
            used.update((id(face), id(partner)))
    return WallCopyPlan(tuple(changes))


def apply_wall_copy_plan(document, plan):
    changed = []
    for change in plan.changes:
        for entity, old, new in zip(change.faces, change.old_tags, change.new_tags):
            if (not entity.is_alive or entity.doc is not document.doc
                    or tuple(tuple(tag) for tag in entity.get_xdata(actions.APPID)) != old):
                continue
            entity.set_xdata(actions.APPID, list(new))
            changed.append(entity)
    return changed
