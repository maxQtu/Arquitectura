# SPDX-License-Identifier: GPL-3.0-or-later
"""Undoable content-only editing for TEXT and MTEXT entities."""
from __future__ import annotations

from core.commands import Command

SUPPORTED_TEXT_TYPES = ("TEXT", "MTEXT")


def entity_text(entity) -> str:
    if entity is None or not getattr(entity, "is_alive", True):
        raise ValueError("Select a valid text object.")
    kind = entity.dxftype()
    if kind == "MTEXT":
        try:
            return entity.plain_text()
        except Exception:
            return str(getattr(entity, "text", ""))
    if kind == "TEXT":
        return str(entity.dxf.get("text", ""))
    raise ValueError("Select a TEXT or MTEXT object.")


def _set_entity_text(entity, value: str) -> None:
    if entity.dxftype() == "MTEXT":
        entity.text = value
    elif entity.dxftype() == "TEXT":
        entity.dxf.text = value
    else:
        raise ValueError("Select a TEXT or MTEXT object.")


class EditTextContentCommand(Command):
    name = "Edit text"
    needs_regen = True

    def __init__(self, entity, new_text: str) -> None:
        if entity is None or not getattr(entity, "is_alive", True):
            raise ValueError("Select a valid text object.")
        if entity.dxftype() not in SUPPORTED_TEXT_TYPES:
            raise ValueError("Select a TEXT or MTEXT object.")
        self.handle = entity.dxf.handle
        self.old_text = str(getattr(entity, "text", "")) if entity.dxftype() == "MTEXT" else str(entity.dxf.get("text", ""))
        from .textcallout import is_callout_text
        self._linked = is_callout_text(entity)
        if self._linked:
            from .textactions import _literal_text, validate_text
            self.new_text = _literal_text(validate_text(new_text))
        elif entity.dxftype() == "MTEXT":
            self.new_text = str(new_text).replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", r"\P")
        else:
            if "\n" in new_text or "\r" in new_text:
                raise ValueError("Single-line TEXT cannot contain line breaks.")
            self.new_text = str(new_text)
        self._geometry_before = None
        self.targets = None

    @property
    def entities(self):
        return self.targets or ()

    @property
    def is_callout(self):
        return self._linked

    def do(self, document) -> None:
        entity = document.doc.entitydb.get(self.handle)
        if entity is None or not entity.is_alive:
            raise ValueError("The selected text is no longer available.")
        if self._linked:
            from .textcallout import linked_frame, capture_frame, restore_frame, refit_callout
            frame = linked_frame(document, entity)
            before = capture_frame(entity, frame)
            try:
                _set_entity_text(entity, self.new_text)
                refit_callout(document, entity)
            except Exception:
                _set_entity_text(entity, self.old_text)
                restore_frame(entity, frame, before)
                raise
            self._geometry_before = before
            self.targets = (entity,frame)
        else:
            _set_entity_text(entity, self.new_text)
        document.dirty = True

    def undo(self, document) -> None:
        entity = document.doc.entitydb.get(self.handle)
        if entity is None or not entity.is_alive:
            return
        _set_entity_text(entity, self.old_text)
        if self._linked and self._geometry_before is not None:
            from .textcallout import linked_frame, restore_frame
            restore_frame(entity, linked_frame(document, entity), self._geometry_before)
        document.dirty = True


def validate_edit_target(document, entity, space):
    from .textmatch import _validate_entity
    from .locking import is_locked_by_architecture
    from .visibility import is_hidden_by_architecture
    _validate_entity(document, entity, space, editable=True)
    layer = document.doc.layers.get(entity.dxf.layer)
    if (is_locked_by_architecture(entity) or is_hidden_by_architecture(entity)
            or layer.is_off() or layer.is_frozen() or entity.dxf.get('invisible', 0)):
        raise ValueError('The selected text is locked or hidden.')
    from .textcallout import is_callout_text, linked_frame
    if is_callout_text(entity):
        frame = linked_frame(document, entity)
        layer = document.doc.layers.get(frame.dxf.layer)
        if layer.is_locked() or is_locked_by_architecture(frame):
            raise ValueError('The linked text frame is locked.')


def matching_texts(document, source, space):
    validate_edit_target(document, source, space)
    original = entity_text(source)
    result = []
    for entity in space:
        if entity.dxftype() not in SUPPORTED_TEXT_TYPES:
            continue
        try:
            if entity_text(entity) == original:
                validate_edit_target(document, entity, space)
                result.append(entity)
        except ValueError:
            continue
    return result


class EditEqualTextsCommand(Command):
    name = 'Edit equal texts'
    needs_regen = True

    def __init__(self, document, targets, value):
        self.commands = []
        self.drawing = document.doc
        space = document.current_space()
        seen = set()
        for entity in targets:
            validate_edit_target(document, entity, space)
            if entity.dxf.handle not in seen and entity_text(entity) != value:
                self.commands.append(EditTextContentCommand(entity, value))
                seen.add(entity.dxf.handle)

    def do(self, document):
        if document.doc is not self.drawing:
            raise ValueError('Continue in the original drawing.')
        applied = []
        dirty = document.dirty
        try:
            for command in self.commands:
                command.do(document)
                applied.append(command)
        except Exception:
            for command in reversed(applied):
                command.undo(document)
            document.dirty = dirty
            raise

    def undo(self, document):
        for command in reversed(self.commands):
            command.undo(document)
