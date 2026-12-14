# SPDX-License-Identifier: GPL-3.0-or-later
"""Recursive display support for attached XREFs.

IngeCAD core 0.7 intentionally expands only one XREF level.  Arquitectura's
``Emplazar archivo`` creates attached (not overlay) references, so a placed
project drawing can itself contain other placed project drawings.  This module
extends ``core.xrefs.virtual_entities`` at runtime to follow those attached
nested references while preserving each INSERT transform and source document.

Overlay semantics are kept: an overlay referenced by another XREF is not
propagated into the host.  Cycles are ignored and nesting is capped.
"""
from __future__ import annotations

from pathlib import Path

from core import xrefs


_MAX_NESTED_DEPTH = 8
_ORIGINAL_VIRTUAL_ENTITIES = xrefs.virtual_entities
_INSTALLED = False


def _resolved_key(document, block) -> str:
    """Stable cycle key for one referenced drawing."""
    try:
        path = xrefs.resolve_path(getattr(document, "path", None), xrefs.xref_path_of(block))
        if path is not None:
            return str(Path(path).resolve()).casefold()
    except Exception:  # noqa: BLE001 - a missing xref is simply skipped
        pass
    return f"doc:{id(document)}:{getattr(block, 'name', '')}".casefold()


def _copy_with_transforms(entity, transforms):
    try:
        copy = entity if entity.dxf.handle is None else entity.copy()
        # Transform from the innermost referenced drawing outward.
        for matrix in transforms:
            copy.transform(matrix)
        return copy
    except Exception:  # noqa: BLE001 - viewer should draw what it can
        return None


def _walk_entity(entity, owner_document, transforms, depth: int, visited: frozenset[str]):
    """Yield plain entities, recursively following attached nested XREFs."""
    if depth > _MAX_NESTED_DEPTH:
        return

    if entity.dxftype() == "INSERT":
        if xrefs.is_xref_insert(entity):
            try:
                block = entity.doc.blocks.get(entity.dxf.name)
            except Exception:  # noqa: BLE001
                block = None
            if block is None:
                return

            # AutoCAD-style overlay: visible in its own host, but not when that
            # host is itself referenced by another drawing.
            if xrefs.is_overlay(block):
                return

            key = _resolved_key(owner_document, block)
            if key in visited:
                return
            nested_document = xrefs.referenced_document(owner_document, block)
            if nested_document is None:
                return
            try:
                nested_matrix = entity.matrix44()
            except Exception:  # noqa: BLE001
                return

            next_visited = visited | {key}
            next_transforms = (nested_matrix,) + tuple(transforms)
            for child in nested_document.doc.modelspace():
                yield from _walk_entity(
                    child,
                    nested_document,
                    next_transforms,
                    depth + 1,
                    next_visited,
                )
            return

        # Ordinary block reference inside a referenced drawing. ezdxf expands
        # it in that drawing's coordinate system; the enclosing XREF transforms
        # are then applied below.
        try:
            children = list(entity.virtual_entities())
        except Exception:  # noqa: BLE001
            return
        for child in children:
            yield from _walk_entity(child, owner_document, transforms, depth + 1, visited)
        return

    copy = _copy_with_transforms(entity, transforms)
    if copy is not None:
        yield copy


def recursive_virtual_entities(insert, document):
    """Replacement for ``core.xrefs.virtual_entities`` with nested attachments."""
    from .xref_geometry_cache import current_geometry
    xdoc = xrefs.referenced_for_insert(document, insert)
    if xdoc is None:
        return
    prepared = current_geometry()
    if prepared is not None and prepared[0] is insert and prepared[1].source is xdoc:
        yield from prepared[1].entities()
        return
    try:
        outer_matrix = insert.matrix44()
        block = insert.doc.blocks.get(insert.dxf.name) if insert.doc is not None else None
    except Exception:  # noqa: BLE001
        return

    visited = set()
    if block is not None:
        visited.add(_resolved_key(document, block))

    for entity in xdoc.doc.modelspace():
        yield from _walk_entity(entity, xdoc, (outer_matrix,), 0, frozenset(visited))


def leaf_entities(source, matrix):
    for entity in source.doc.modelspace():
        yield from _walk_entity(entity, source, (matrix,), 0, frozenset())


def install_nested_xref_support() -> None:
    """Install recursive XREF expansion once for the current IngeCAD process."""
    global _INSTALLED
    if _INSTALLED:
        return
    # Do not stack wrappers after a plugin reload.
    current = xrefs.virtual_entities
    if getattr(current, "_arquitectura_nested_xrefs", False):
        _INSTALLED = True
        return
    recursive_virtual_entities._arquitectura_nested_xrefs = True
    xrefs.virtual_entities = recursive_virtual_entities
    from .xref_geometry_cache import install_xref_geometry_cache
    install_xref_geometry_cache()
    _INSTALLED = True
