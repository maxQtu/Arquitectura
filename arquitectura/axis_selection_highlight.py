# SPDX-License-Identifier: GPL-3.0-or-later
"""Reversible whole-wall and whole-opening highlight for IngeCAD 0.8.

Draw the remaining strokes of each selected architectural object while the
native selection and MOVE adapter continue to use their existing handles.
"""
from __future__ import annotations
from .textos import _t

import sys
from weakref import ref

from .axis_scene_dxf import projection_wall_id, projection_opening_id

_ORIGINAL = None
_CONTROLLER = None
_AUTO_DISABLED = False


def _projection_owner(entity):
    """Use exactly the existing authoritative owner/symbol classification."""
    if entity is None or not getattr(entity, 'is_alive', False):
        return None
    owner = projection_wall_id(entity)
    if owner:
        opening = projection_opening_id(entity)
        return ('opening', opening) if opening else ('wall', owner)
    return None


def _build_owner_map(space):
    owners = {}
    for entity in space:
        owner = _projection_owner(entity)
        if owner:
            owners.setdefault(owner, []).append(entity.dxf.handle)
    return {owner: tuple(handles) for owner, handles in owners.items()}


def _owner_map(document, space, index):
    # The host bumps revision on every committed edit, including undo/redo.
    # Native index changes also cover explicit reindex and cache invalidation.
    # Store only handles, never entities, and only one space per document.
    revision = getattr(document, 'revision', None)
    if revision is None or index is None:
        return _build_owner_map(space)
    key = (ref(document.doc), revision, space.block_record_handle,
           ref(index), index.version)
    cached = getattr(document, '_arch_highlight_owner_map', None)
    if cached is not None and cached[0] == key:
        return cached[1]
    owners = _build_owner_map(space)
    document._arch_highlight_owner_map = (key, owners)
    return owners


def extra_projection_handles(controller):
    """Return the remaining strokes of the selected walls and openings."""
    selection = getattr(controller, 'selection', None)
    if not selection:
        return frozenset()
    window = getattr(controller, 'window', None)
    document = getattr(window, 'document', None)
    if document is None or getattr(document, 'doc', None) is None:
        return frozenset()
    space = document.current_space()
    entitydb = document.doc.entitydb
    selected_owners = set()
    for handle in selection:
        entity = entitydb.get(handle)
        if (entity is not None and getattr(entity, 'is_alive', False)
                and entity.dxf.get('owner') == space.block_record_handle):
            owner = _projection_owner(entity)
            if owner:
                selected_owners.add(owner)
    if not selected_owners:
        return frozenset()
    owners = _owner_map(document, space, getattr(controller, 'index', None))
    return frozenset(handle for owner in selected_owners
                     for handle in owners.get(owner, ()) if handle not in selection)


def _whole_wall_highlight(self):
    original = _ORIGINAL
    base = original(self)
    if (not getattr(self, 'selection', None)
            or getattr(getattr(self, 'tool', None), 'suppress_selection_highlight', False)
            or getattr(self, 'index', None) is None):
        self._arch_wall_highlight_cache = None
        self._arch_wall_combined_cache = None
        return base
    document = getattr(getattr(self, 'window', None), 'document', None)
    if document is None:
        self._arch_wall_highlight_cache = None
        self._arch_wall_combined_cache = None
        return base
    # Do not defeat the host's asynchronous index warm-up on large spaces.
    # The original may return its last geometry while a worker is preparing
    # the new index; in that case avoid forcing a synchronous rebuild here.
    if (getattr(self.index, '_dirty', False) and getattr(self, '_warmers', None)
            and self._big_space()):
        self._arch_wall_highlight_cache = None
        self._arch_wall_combined_cache = None
        return base
    # Extra contours are LINEs, so their geometry is independent of the
    # curve tessellation bucket. Retain the native base's zoom behaviour.
    try:
        space = document.current_space()
        # A controller can outlive a drawing or its spatial index. Do not
        # keep either alive via a paint-cache key (especially when the
        # highlight hook is disabled before the next paint).
        cache_key = (ref(document), ref(document.doc), getattr(document, 'revision', None),
                     space.block_record_handle, ref(self.index), self.index.version,
                     frozenset(self.selection))
        cached = getattr(self, '_arch_wall_highlight_cache', None)
        if cached is not None and cached[0] == cache_key:
            other = cached[1]
        else:
            extra = extra_projection_handles(self)
            other = self.index.highlight_of(extra) if extra else None
            self._arch_wall_highlight_cache = (cache_key, other)
    except (AttributeError, KeyError, TypeError, ValueError, RuntimeError):
        # Native highlight still works if the document is disappearing.
        self._arch_wall_highlight_cache = None
        self._arch_wall_combined_cache = None
        return base
    if other is None:
        self._arch_wall_combined_cache = None
        return base
    # The host caches screen lines by array identity. Reuse the merged
    # arrays only while both source tuples retain the same identity.
    merged = getattr(self, '_arch_wall_combined_cache', None)
    if merged is not None and merged[0] is base and merged[1] is other:
        return merged[2]
    import numpy as np
    result = tuple(np.concatenate((a, b), axis=0) if len(b) else a
                   for a, b in zip(base, other))
    self._arch_wall_combined_cache = (base, other, result)
    return result


def auto_enable_wall_highlight(ctx):
    """Activate after the IngeCAD GUI exists; return False if not yet ready."""
    global _CONTROLLER, _ORIGINAL
    if _AUTO_DISABLED:
        return False
    module = sys.modules.get('views.tool_controller')
    cls = getattr(module, 'ToolController', None) if module else None
    if cls is None or not hasattr(cls, 'highlight_geometry'):
        return False
    if cls.highlight_geometry is _whole_wall_highlight:
        return True
    if _CONTROLLER is not None and cls is not _CONTROLLER:
        return False
    if _ORIGINAL is not None and cls.highlight_geometry is not _ORIGINAL:
        return False
    if _ORIGINAL is None:
        _ORIGINAL = cls.highlight_geometry
    _CONTROLLER = cls
    cls.highlight_geometry = _whole_wall_highlight
    return True


def enable_wall_highlight(ctx):
    global _AUTO_DISABLED
    _AUTO_DISABLED = False
    if auto_enable_wall_highlight(ctx):
        ctx.echo(_t('Resaltado de muros y carpinterías completas activado. ARCHWALLHIGHLIGHTOFF para desactivar.'))
        return True
    ctx.echo(_t('Resaltado no disponible: abre un dibujo de IngeCAD.'))
    return False


def disable_wall_highlight(ctx):
    global _AUTO_DISABLED
    _AUTO_DISABLED = True
    if (_CONTROLLER is not None and _ORIGINAL is not None
            and _CONTROLLER.highlight_geometry is _whole_wall_highlight):
        _CONTROLLER.highlight_geometry = _ORIGINAL
    controller = getattr(getattr(ctx, 'host', None), 'tools', None)
    if controller is not None:
        controller._arch_wall_highlight_cache = None
        controller._arch_wall_combined_cache = None
    ctx.echo(_t('Resaltado visual de muros y carpinterías desactivado.'))
    return True
