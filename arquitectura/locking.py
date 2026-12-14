# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-entity Architecture locking without changing layers or appearance."""
from __future__ import annotations

from core.commands import Command

APPID = "INGECAD_ARCH_LOCKING"
LOCKED_MARKER = "locked"


def _marker_tags():
    return [(1000, LOCKED_MARKER)]


def is_locked_by_architecture(entity):
    """Return True only for entities locked by ARCHLOCK."""
    try:
        tags = entity.get_xdata(APPID)
    except Exception:
        return False
    return any(tag.code == 1000 and tag.value == LOCKED_MARKER for tag in tags)


def locked_entities(space):
    return tuple(
        entity for entity in space
        if getattr(entity, "is_alive", False) and is_locked_by_architecture(entity)
    )


class _LockCommand(Command):
    needs_regen = True
    touches_blocks = False

    def __init__(self, document, entities):
        if document is None or getattr(document, "doc", None) is None:
            raise ValueError("Open a drawing first.")
        self._drawing = document.doc
        self._space = document.current_space()
        owner = self._space.block_record_handle
        unique = []
        seen = set()
        for entity in entities:
            handle = entity.dxf.get("handle") if getattr(entity, "is_alive", False) else None
            if not handle or handle in seen or entity.dxf.get("owner") != owner:
                continue
            seen.add(handle)
            unique.append(entity)
        self.entities = tuple(unique)
        self._applied = False
        self._created_appid = False
        self._previous = []

    def _check(self, document):
        if document.doc is not self._drawing:
            raise ValueError("Change locking in the original drawing.")
        if document.current_space().block_record_handle != self._space.block_record_handle:
            raise ValueError("Return to the original drawing space first.")

    def _prepare_appid(self):
        if APPID not in self._drawing.appids:
            self._drawing.appids.add(APPID)
            self._created_appid = True

    def _cleanup_appid_if_unused(self):
        if not self._created_appid or APPID not in self._drawing.appids:
            return
        for block in self._drawing.blocks:
            for entity in block:
                try:
                    if entity.has_xdata(APPID):
                        return
                except Exception:
                    continue
        self._drawing.appids.remove(APPID)
        self._created_appid = False


class LockEntitiesCommand(_LockCommand):
    name = "Lock objects"

    def __init__(self, document, entities):
        super().__init__(document, entities)
        self.entities = tuple(e for e in self.entities if not is_locked_by_architecture(e))
        if not self.entities:
            raise ValueError("Select at least one unlocked object to lock.")

    def do(self, document):
        self._check(document)
        if self._applied:
            raise ValueError("These objects are already locked by this command.")
        self._prepare_appid()
        self._previous = []
        try:
            for entity in self.entities:
                if not entity.is_alive or entity.dxf.get("owner") != self._space.block_record_handle:
                    raise ValueError("One of the selected objects is no longer available.")
                old_xdata = None
                try:
                    old_xdata = list(entity.get_xdata(APPID))
                except Exception:
                    pass
                self._previous.append((entity, old_xdata))
                entity.set_xdata(APPID, _marker_tags())
        except Exception:
            for entity, old_xdata in reversed(self._previous):
                if old_xdata is None:
                    entity.discard_xdata(APPID)
                else:
                    entity.set_xdata(APPID, old_xdata)
            self._cleanup_appid_if_unused()
            raise
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        self._check(document)
        for entity, old_xdata in self._previous:
            if not entity.is_alive:
                continue
            if old_xdata is None:
                entity.discard_xdata(APPID)
            else:
                entity.set_xdata(APPID, old_xdata)
        self._applied = False
        self._cleanup_appid_if_unused()
        document.dirty = True


class UnlockEntitiesCommand(_LockCommand):
    name = "Unlock objects"

    def __init__(self, document, entities=None):
        space = document.current_space()
        targets = locked_entities(space) if entities is None else entities
        super().__init__(document, targets)
        self.entities = tuple(e for e in self.entities if is_locked_by_architecture(e))
        if not self.entities:
            raise ValueError("There are no objects locked with Bloqueo in this drawing space.")

    def do(self, document):
        self._check(document)
        if self._applied:
            raise ValueError("These objects are already unlocked by this command.")
        self._previous = []
        for entity in self.entities:
            old_xdata = list(entity.get_xdata(APPID))
            self._previous.append((entity, old_xdata))
            entity.discard_xdata(APPID)
        self._applied = True
        document.dirty = True

    def undo(self, document):
        if not self._applied:
            return
        self._check(document)
        if APPID not in self._drawing.appids:
            self._drawing.appids.add(APPID)
        for entity, old_xdata in self._previous:
            if not entity.is_alive:
                continue
            entity.set_xdata(APPID, old_xdata)
        self._applied = False
        document.dirty = True


def lock_entities(document, entities):
    return LockEntitiesCommand(document, entities)


def unlock_entities(document):
    return UnlockEntitiesCommand(document)
