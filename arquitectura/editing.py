# SPDX-License-Identifier: GPL-3.0-or-later
"""Parametric wall edits and transactional plan updates.

Public dimensions are in world drawing units. Wall metadata and cached outline
segments remain in the INSERT's local frame. Regeneration always creates a
private block, preserving native copies and the selected INSERT's identity.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass

from core.commands import Command

from . import actions
from .geometry import positive, validate_openings


validate_wall_geometry = actions.validate_wall_geometry


def _opening_index(data, index):
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(data["openings"]):
        raise ValueError("Select a valid opening in the wall.")
    return index


def opening_info(wall, index):
    """Opening width/center in WCS units; ``position`` is its projected WCS point."""
    data = actions._wall_data(wall)
    index = _opening_index(data, index)
    matrix, scale = actions._frame(wall)
    opening = copy.deepcopy(data["openings"][index])
    point = matrix.transform((opening["center"], 0, 0))
    opening["center"] *= scale
    opening["width"] *= scale
    opening["position"] = (point.x, point.y)
    opening["index"] = index
    return opening


def _kinds(data):
    return {"wall", *(opening["kind"] for opening in data["openings"])}


def _same_matrix(first, second):
    return len(first) == len(second) and all(
        math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-10)
        for a, b in zip(first, second)
    )


@dataclass
class _WallChange:
    entity: object
    old_name: str
    old_tags: list
    old_data: dict
    old_matrix: tuple
    old_layer: str
    data: dict
    tags: list
    block_name: str
    kinds: set


class ReplaceWallsCommand(Command):
    """Replace one or more wall representations atomically, preserving INSERTs."""

    needs_regen = True
    touches_blocks = True

    def __init__(self, document, changes, name="Edit architectural walls"):
        actions._check_modelspace(document)
        self.name = name
        self.changes = []
        self.resources = actions._Resources()
        space = self.space(document)
        seen = set()
        for entity, supplied_data in changes:
            old_data = actions._wall_data(entity)
            if entity.doc is not document.doc or entity.dxf.owner != space.block_record_handle:
                raise ValueError("Select a wall in the current Model space.")
            if entity.dxf.handle in seen:
                raise ValueError("A wall can only appear once in an editing operation.")
            seen.add(entity.dxf.handle)
            actions._frame(entity)
            data = copy.deepcopy(supplied_data)
            try:
                actions._validate_wall_payload(data)
            except (KeyError, TypeError, OverflowError) as exc:
                raise ValueError("The wall's architectural data is invalid.") from exc
            tags = actions._tags(data)
            kinds = _kinds(old_data) | _kinds(data)
            actions._check_layers(document, kinds, entity)
            validate_wall_geometry(entity)
            self.changes.append(_WallChange(
                entity=entity,
                old_name=entity.dxf.name,
                old_tags=list(entity.get_xdata(actions.APPID)),
                old_data=copy.deepcopy(old_data),
                old_matrix=tuple(entity.matrix44()),
                old_layer=entity.dxf.get("layer", "0"),
                data=data,
                tags=tags,
                block_name=actions._block_name(),
                kinds=kinds,
            ))

    @property
    def entities(self):
        return [change.entity for change in self.changes]

    @property
    def entity(self):
        return self.changes[0].entity if len(self.changes) == 1 else None

    @property
    def changed_count(self):
        return len(self.changes)

    def _resolve(self, document, change):
        space = self.space(document)
        entity = change.entity
        if not entity.is_alive or entity.dxf.get("owner") != space.block_record_handle:
            # The host's COPY deletes and recreates the copy on undo/redo.
            # Only a unique complete match is eligible; never guess between
            # overlapping native copies with identical original geometry.
            candidates = [candidate for candidate in space
                          if actions.is_wall(candidate)
                          and candidate.dxf.name == change.old_name
                          and candidate.dxf.get("layer", "0") == change.old_layer
                          and actions._data(candidate) == change.old_data
                          and _same_matrix(tuple(candidate.matrix44()), change.old_matrix)]
            if len(candidates) != 1:
                raise ValueError("The original wall is missing or cannot be identified unambiguously.")
            entity = candidates[0]
            change.entity = entity
        if (entity.doc is not document.doc or entity.dxf.name != change.old_name
                or actions._data(entity) != change.old_data
                or not _same_matrix(tuple(entity.matrix44()), change.old_matrix)):
            raise ValueError("The selected wall changed before the edit was applied.")
        actions._check_layers(document, change.kinds, entity)
        validate_wall_geometry(entity)
        return entity

    def do(self, document):
        if not self.changes:
            return
        # All targets and replacement geometry are checked before creating
        # resources or changing any block reference.
        for change in self.changes:
            self._resolve(document, change)
        dirty_before = document.dirty
        kinds = set().union(*(change.kinds for change in self.changes))
        self.resources.create(document, sorted(kinds))
        new_blocks = []
        applied = []
        try:
            for change in self.changes:
                if change.block_name in document.doc.blocks:
                    actions._validate_block_geometry(document.doc.blocks.get(change.block_name),
                                                     change.data, document.doc.dxfversion)
                else:
                    block = document.doc.blocks.new(change.block_name)
                    new_blocks.append(change.block_name)
                    actions._draw_wall(block, change.data)
            for change in self.changes:
                # Record first so even an unexpected set_xdata exception
                # restores the INSERT whose block name just changed.
                applied.append(change)
                change.entity.dxf.name = change.block_name
                change.entity.set_xdata(actions.APPID, change.tags)
        except Exception:
            for change in reversed(applied):
                change.entity.dxf.name = change.old_name
                change.entity.set_xdata(actions.APPID, change.old_tags)
            for name in reversed(new_blocks):
                actions._remove_unused_block(document, name)
            self.resources.undo(document)
            document.dirty = dirty_before
            raise
        document.dirty = True

    def undo(self, document):
        if not self.changes:
            return
        for change in reversed(self.changes):
            change.entity.dxf.name = change.old_name
            change.entity.set_xdata(actions.APPID, change.old_tags)
        for change in reversed(self.changes):
            actions._remove_unused_block(document, change.block_name)
        self.resources.undo(document)
        document.dirty = True


def edit_wall(document, wall, length=None, thickness=None):
    """Change length from the existing start, keeping every opening distance."""
    data = copy.deepcopy(actions._wall_data(wall))
    _matrix, scale = actions._frame(wall)
    if length is not None:
        data["length"] = positive(length, "Wall length") / scale
    if thickness is not None:
        data["thickness"] = positive(thickness, "Wall thickness") / scale
    data.pop("outline", None)
    validate_openings(data["length"], data["openings"])
    return ReplaceWallsCommand(document, [(wall, data)], name="Edit architectural wall")


def edit_opening(document, wall, index, center=None, width=None, hinge=None, side=None):
    data = copy.deepcopy(actions._wall_data(wall))
    index = _opening_index(data, index)
    _matrix, scale = actions._frame(wall)
    opening = data["openings"][index]
    if center is not None:
        opening["center"] = positive(center, "Opening position") / scale
    if width is not None:
        opening["width"] = positive(width, "Opening width") / scale
    if hinge is not None:
        if hinge not in ("left", "right"):
            raise ValueError("Door hinge must be left or right.")
        opening["hinge"] = hinge
    if side is not None:
        if isinstance(side, bool) or side not in (-1, 1):
            raise ValueError("Door side must be 1 or -1.")
        opening["side"] = side
    validate_openings(data["length"], data["openings"])
    data["openings"].sort(key=lambda item: item["center"])
    data.pop("outline", None)
    return ReplaceWallsCommand(document, [(wall, data)], name="Edit architectural opening")


def remove_opening(document, wall, index):
    data = copy.deepcopy(actions._wall_data(wall))
    index = _opening_index(data, index)
    del data["openings"][index]
    data.pop("outline", None)
    return ReplaceWallsCommand(document, [(wall, data)], name="Remove architectural opening")


class AtomicCommand(Command):
    """Commands and deferred factories, committed as one reversible operation.

    Each member must itself leave no partial changes if its ``do`` raises.
    Factories run after earlier members on the first successful execution;
    resolved commands are reused on redo so block identities and pinned spaces
    stay stable, including when the user has changed to a paper-space tab.
    """

    needs_regen = True
    touches_blocks = True

    def __init__(self, name, commands):
        self.name = name
        self.commands = list(commands)
        self._resolved = None

    def do(self, document):
        dirty_before = document.dirty
        applied = []
        resolved = []
        source = self._resolved if self._resolved is not None else self.commands
        try:
            for item in source:
                command = item(document) if not isinstance(item, Command) and callable(item) else item
                if command is None:
                    continue
                if not isinstance(command, Command):
                    raise TypeError("An atomic operation requires commands or command factories.")
                command.do(document)
                applied.append(command)
                resolved.append(command)
        except Exception:
            for command in reversed(applied):
                command.undo(document)
            document.dirty = dirty_before
            raise
        if self._resolved is None:
            self._resolved = resolved

    def undo(self, document):
        removed = []
        for command in reversed(self._resolved or []):
            command.undo(document)
            removed.extend(getattr(command, "removed_handles", ()) or ())
        self.removed_handles = removed
