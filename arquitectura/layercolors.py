# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit, reversible color maintenance for existing architecture drawings.

Legacy drainage has no ownership metadata. Only model-space LINEs with the
old color and an unmodified, specifically named plugin linetype qualify;
ordinary lines, block contents and explicit user color overrides stay intact.
"""
from __future__ import annotations

from copy import deepcopy
import re

from core.commands import Command
from .installations import DRAINAGE_LINETYPE, _matches_pattern


LAYER_COLORS = {
    "ARQ-CARPINTERIAS": 153,
    "ARQ-PUERTAS": 153,
    "ARQ-VENTANAS": 153,
    "ARQ-PILARES": 153,
    "ARQ-ROTULOS": 153,
    "ARQ-COTAS": 8,
    "ARQ-TABIQUES": 153,
    "ARQ-SHUNT": 153,
    "ARQ-SECCIONES": 7,
    "ARQ-FORJADOS": 9,
    "ARQ-SANEAMIENTO": 140,
}
_DRAINAGE_LAYER = "ARQ-SANEAMIENTO"
# _available_linetype generates the base name or canonical suffixes 1..999.
_DRAINAGE_NAME = re.compile(re.escape(DRAINAGE_LINETYPE) + r"(?:_[1-9][0-9]{0,2})?")


def _color_state(entity):
    return {name: deepcopy(entity.dxf.get(name)) for name in ("color", "true_color")
            if entity.dxf.hasattr(name)}


def _write_color_state(entity, state):
    for name in ("color", "true_color"):
        if name in state:
            entity.dxf.set(name, state[name])
        elif entity.dxf.hasattr(name):
            entity.dxf.discard(name)


def _restore_many(snapshots):
    """Attempt every restoration even if a failing binding raises again."""
    failure = None
    for entity, state in reversed(snapshots):
        try:
            _write_color_state(entity, state)
        except Exception as exc:
            if failure is None:
                failure = exc
    if failure is not None:
        raise failure


def _legacy_drainage_line(entity, drawing):
    if (entity.dxftype() != "LINE" or entity.dxf.get("layer") != _DRAINAGE_LAYER
            or entity.dxf.get("color") != 5 or entity.dxf.hasattr("true_color")):
        return False
    name = entity.dxf.get("linetype", "BYLAYER")
    if not isinstance(name, str) or _DRAINAGE_NAME.fullmatch(name) is None:
        return False
    if name not in drawing.linetypes:
        return False
    try:
        return _matches_pattern(drawing.linetypes.get(name))
    except (AttributeError, TypeError, ValueError):
        return False


class UpdateArchitectureLayerColorsCommand(Command):
    """Update architecture layer colors and recognized old drainage in one step."""

    name = "Update architecture layer colors"
    needs_regen = True
    touches_blocks = False

    def __init__(self, document):
        if document is None or getattr(document, "doc", None) is None:
            raise ValueError("Open a drawing first.")
        self._drawing = drawing = document.doc
        self._layers = tuple(
            (name, drawing.layers.get(name), color)
            for name, color in LAYER_COLORS.items()
            if name in drawing.layers and (
                abs(drawing.layers.get(name).dxf.color) != color
                or drawing.layers.get(name).dxf.hasattr("true_color")))
        self._model = drawing.modelspace()
        self._model_handle = self._model.block_record_handle
        self._drainage = tuple(
            (entity, entity.dxf.handle) for entity in self._model
            if _DRAINAGE_LAYER in drawing.layers and _legacy_drainage_line(entity, drawing))
        # The drainage layer must remain the same object even when its color
        # already equals 140 and only old explicit LINE colors need repair.
        self._targets = [(name, layer) for name, layer, _ in self._layers]
        if self._drainage and not any(name == _DRAINAGE_LAYER for name, _ in self._targets):
            self._targets.append((_DRAINAGE_LAYER, drawing.layers.get(_DRAINAGE_LAYER)))
        self._previous = None
        self._applied = False
        self._check_targets(document, check_locked=True)

    @property
    def layer_count(self):
        return len(self._layers)

    @property
    def drainage_count(self):
        return len(self._drainage)

    def _check_targets(self, document, *, check_locked=False):
        if document is None or getattr(document, "doc", None) is not self._drawing:
            raise ValueError("Update architecture layer colors in their original drawing.")
        for name, layer in self._targets:
            if (not layer.is_alive or layer.doc is not self._drawing
                    or name not in self._drawing.layers
                    or self._drawing.layers.get(name) is not layer
                    or self._drawing.entitydb.get(layer.dxf.handle) is not layer):
                raise ValueError("An architecture layer is missing or has been replaced.")
            if check_locked and layer.is_locked():
                raise ValueError("Unlock the architecture layers that need a color update.")
        for entity, handle in self._drainage:
            if (not entity.is_alive or entity.doc is not self._drawing
                    or self._drawing.modelspace() is not self._model
                    or entity.dxf.handle != handle
                    or self._drawing.entitydb.get(handle) is not entity
                    or entity.dxf.owner != self._model_handle):
                raise ValueError("A legacy drainage line is unavailable for this operation.")

    def do(self, document):
        self._check_targets(document, check_locked=True)
        if self._applied:
            raise ValueError("This architectural operation is already applied.")
        if any(not _legacy_drainage_line(entity, self._drawing)
               for entity, _ in self._drainage):
            raise ValueError("A legacy drainage line changed before its color could be updated.")
        previous = []
        dirty, revision = document.dirty, document.revision
        try:
            for _, layer, color in self._layers:
                previous.append((layer, _color_state(layer)))
                # This setter preserves the negative DXF color/off-state sign.
                layer.color = color
                if layer.dxf.hasattr("true_color"):
                    layer.dxf.discard("true_color")
            for entity, _ in self._drainage:
                previous.append((entity, _color_state(entity)))
                entity.dxf.color = 256
            document.dirty = True
        except Exception:
            try:
                _restore_many(previous)
            finally:
                document._dirty, document.revision = dirty, revision
            raise
        self._previous = previous
        self._applied = True

    def undo(self, document):
        if not self._applied:
            return
        self._check_targets(document)
        current = []
        dirty, revision = document.dirty, document.revision
        try:
            for entity, previous in reversed(self._previous):
                current.append((entity, _color_state(entity)))
                _write_color_state(entity, previous)
            document.dirty = True
        except Exception:
            try:
                _restore_many(current)
            finally:
                document._dirty, document.revision = dirty, revision
            raise
        self._applied = False


def update_architecture_layer_colors(document):
    """Return an undoable update or None; never create a missing layer.

    Only layers or legacy drainage that need a change must be unlocked.
    This function prepares the operation without modifying the drawing.
    """
    command = UpdateArchitectureLayerColorsCommand(document)
    return command if command.layer_count or command.drainage_count else None
