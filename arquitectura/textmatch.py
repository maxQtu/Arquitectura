# SPDX-License-Identifier: GPL-3.0-or-later
"""Undoable text-property matching for native TEXT and MTEXT entities."""
from __future__ import annotations

import copy
import math

from core.commands import Command

from . import annotations


_COMMON = (
    "layer", "color", "linetype", "lineweight", "ltscale", "invisible",
    "style", "rotation", "thickness", "extrusion",
)
_TEXT_ONLY = ("height", "width", "oblique", "text_generation_flag", "halign", "valign")
_MTEXT_ONLY = (
    "char_height", "width", "attachment_point", "flow_direction",
    "line_spacing_style", "line_spacing_factor", "bg_fill", "box_fill_scale",
    "bg_fill_color", "bg_fill_true_color", "bg_fill_color_name",
)


def _current_space(document):
    if document is None or getattr(document, "doc", None) is None:
        raise ValueError("Open a drawing before matching text properties.")
    space = document.current_space()
    if not (space.is_modelspace or space.is_any_paperspace):
        raise ValueError("Select independent texts in Model or paper space.")
    return space


def _validate_text_ownership(document, entity, space, *, editable):
    if (entity is None or not getattr(entity, "is_alive", False)
            or entity.dxftype() not in ("TEXT", "MTEXT")):
        raise ValueError("Select an independent TEXT or MTEXT entity.")
    handle = entity.dxf.get("handle")
    if (entity.doc is not document.doc
            or entity.dxf.get("owner") != space.block_record_handle
            or not handle or document.doc.entitydb.get(handle) is not entity):
        raise ValueError("Select independent texts in the current drawing space.")
    layer = entity.dxf.get("layer", "0")
    if layer not in document.doc.layers:
        raise ValueError("The selected text layer is missing.")
    if editable and document.doc.layers.get(layer).is_locked():
        raise ValueError("The selected text is on a locked layer.")


def _validate_entity(document, entity, space, *, editable):
    _validate_text_ownership(document, entity, space, editable=editable)
    style = entity.dxf.get("style", "Standard")
    if style not in document.doc.styles:
        raise ValueError("The selected text style is missing.")
    field = "height" if entity.dxftype() == "TEXT" else "char_height"
    height = float(entity.dxf.get(field, 0.0))
    if not math.isfinite(height) or height <= 0:
        raise ValueError("Text height must be finite and greater than zero.")


def _snapshot(entity):
    return (
        copy.deepcopy(entity.dxf.all_existing_dxf_attribs()),
        copy.deepcopy(entity.xdata),
    )


def _restore(entity, state):
    attributes, xdata = state
    for key in tuple(entity.dxf.all_existing_dxf_attribs()):
        if key not in attributes:
            entity.dxf.discard(key)
    for key, value in attributes.items():
        entity.dxf.set(key, copy.deepcopy(value))
    entity.xdata = copy.deepcopy(xdata)


def _copy_attribute(source, target, name):
    if not target.dxf.is_supported(name):
        return
    if source.dxf.is_supported(name) and source.dxf.hasattr(name):
        target.dxf.set(name, copy.deepcopy(source.dxf.get(name)))
    else:
        target.dxf.discard(name)


def _apply_format(source, target):
    """Copy display configuration while preserving content and placement."""
    for name in _COMMON:
        _copy_attribute(source, target, name)

    if source.dxftype() == target.dxftype() == "TEXT":
        for name in _TEXT_ONLY:
            _copy_attribute(source, target, name)
    elif source.dxftype() == target.dxftype() == "MTEXT":
        for name in _MTEXT_ONLY:
            _copy_attribute(source, target, name)
        if source.dxf.hasattr("text_direction"):
            target.dxf.set("text_direction", copy.deepcopy(source.dxf.text_direction))
        elif target.dxf.is_supported("text_direction"):
            target.dxf.discard("text_direction")
    else:
        # Cross-type matching maps the properties that have a clear equivalent.
        source_height = source.dxf.get("height" if source.dxftype() == "TEXT" else "char_height")
        target_height = "height" if target.dxftype() == "TEXT" else "char_height"
        target.dxf.set(target_height, float(source_height))

    # Architecture free-text metadata controls its paper-size behaviour. Copy
    # only that dedicated XDATA record; never copy room/quantity associations.
    if source.has_xdata(annotations.APPID):
        target.set_xdata(annotations.APPID, copy.deepcopy(source.get_xdata(annotations.APPID)))
    elif target.has_xdata(annotations.APPID):
        target.discard_xdata(annotations.APPID)


class MatchTextCommand(Command):
    name = "ARQIGUALARTEXTO"
    needs_regen = True

    def __init__(self, document, source, targets):
        self.document = document
        self.drawing = document.doc
        self.space = _current_space(document)
        _validate_entity(document, source, self.space, editable=True)

        if not isinstance(targets, (list, tuple, set)):
            targets = [targets]
        unique = []
        seen = set()
        for target in targets:
            if target is source:
                raise ValueError("Select destination texts different from the source text.")
            marker = id(target)
            if marker in seen:
                continue
            _validate_entity(document, target, self.space, editable=True)
            seen.add(marker)
            unique.append(target)
        if not unique:
            raise ValueError("Select at least one destination text.")

        self.source = source
        self.targets = tuple(unique)
        # Kept for compatibility with callers/tests that inspect a single target.
        self.target = self.targets[0]
        self.before = tuple(_snapshot(target) for target in self.targets)
        self.after = None
        self.applied = False

    def _check(self, document):
        if document is not self.document or document.doc is not self.drawing:
            raise ValueError("The drawing changed; select the texts again.")
        _validate_entity(document, self.source, self.space, editable=False)
        for target in self.targets:
            _validate_entity(document, target, self.space, editable=True)

    def do(self, document):
        self._check(document)
        if self.applied:
            raise ValueError("Text properties are already matched.")
        current = tuple(_snapshot(target) for target in self.targets)
        dirty, revision = document.dirty, document.revision
        try:
            if self.after is None:
                for target in self.targets:
                    _apply_format(self.source, target)
                self.after = tuple(_snapshot(target) for target in self.targets)
            else:
                for target, state in zip(self.targets, self.after):
                    _restore(target, state)
        except Exception:
            for target, state in zip(self.targets, current):
                _restore(target, state)
            document._dirty, document.revision = dirty, revision
            raise
        self.applied = True
        document.dirty = True

    def undo(self, document):
        self._check(document)
        if not self.applied:
            return
        current = tuple(_snapshot(target) for target in self.targets)
        dirty, revision = document.dirty, document.revision
        try:
            for target, state in zip(self.targets, self.before):
                _restore(target, state)
        except Exception:
            for target, state in zip(self.targets, current):
                _restore(target, state)
            document._dirty, document.revision = dirty, revision
            raise
        self.applied = False
        document.dirty = True


def match_text(document, source, target):
    return MatchTextCommand(document, source, target)


def match_texts(document, source, targets):
    return MatchTextCommand(document, source, targets)
