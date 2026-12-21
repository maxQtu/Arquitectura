# SPDX-License-Identifier: GPL-3.0-or-later
"""Temporarily suppress HATCH/MPOLYGON rendering without changing the DXF.

Built on IngeCAD 0.8.0's native session-only core.isolate.hidden_handles.
Each document owns its own hatch mode and only the handles hidden by this
feature are restored. HIDEOBJECTS, ARCHHIDE, layer visibility and DXF data
remain untouched.
"""
from __future__ import annotations
from .textos import _t

from core.isolate import hidden_handles

_TYPES = frozenset(("HATCH", "MPOLYGON"))
_MODE_ATTR = "_architecture_hatches_off"
_OWNED_ATTR = "_architecture_hatches_owned"
_REVISION_ATTR = "_architecture_hatches_scanned_revision"
TOGGLE_COMMAND = "ARCHHATCHTOGGLE"


def _owned(document):
    owned = getattr(document, _OWNED_ATTR, None)
    if owned is None:
        owned = set()
        setattr(document, _OWNED_ATTR, owned)
    return owned


def hatch_handles(document) -> set[str]:
    """Direct hatch handles in the drawing's model and paper layouts.

    IngeCAD renders block references using virtual entities whose original
    block-member handles are not available to the isolation filter. Hiding
    a whole INSERT would erase other content too, so we deliberately avoid
    that unsafe behavior. Blocks and XREFs are untouched.
    """
    handles: set[str] = set()
    drawing = getattr(document, "doc", None)
    if drawing is None:
        return handles
    for layout in drawing.layouts:
        for entity in layout:
            if entity.dxftype() not in _TYPES or not entity.is_alive:
                continue
            handle = entity.dxf.get("handle")
            if handle:
                handles.add(handle)
    return handles


def _sync_hidden(document) -> int:
    """Add new hatch handles, retaining ownership of only what we hid.

    Native HIDEOBJECTS may already have hidden some hatches. Their handles
    are never claimed, so our Show button will not reveal those objects.
    """
    hidden = hidden_handles(document)
    owned = _owned(document)
    current = hatch_handles(document)
    stale = owned - current
    if stale:
        owned.difference_update(stale)
        hidden.difference_update(stale)
    additions = current - hidden
    hidden.update(additions)
    owned.update(additions)
    setattr(document, _REVISION_ATTR, getattr(document, "revision", None))
    return len(additions) + len(stale)


def hatches_are_off(document) -> bool:
    return bool(getattr(document, _MODE_ATTR, False))


def sync_hatch_toggle(host):
    """Keep the button in step with the active drawing and explicit commands."""
    get_toolbar = getattr(host, "plugin_toolbar", None)
    if not callable(get_toolbar):
        return
    bar = get_toolbar("arquitectura", "tramas")
    if bar is None:
        return
    hidden = hatches_are_off(getattr(host, "document", None))
    for action in bar.actions():
        if action.property("plugin_key") == TOGGLE_COMMAND:
            action.setCheckable(True)
            action.setChecked(hidden)
            action.setToolTip(_t("Mostrar sombreados") if hidden else _t("Ocultar sombreados"))
            return


def hide_all_hatches(document) -> int:
    """Turn off hatch display, preserving all drawing entities and layers."""
    setattr(document, _MODE_ATTR, True)
    _sync_hidden(document)
    return len(_owned(document))


def show_all_hatches(document) -> int:
    """Restore only hatch handles hidden by this command."""
    owned = _owned(document)
    count = len(owned)
    hidden_handles(document).difference_update(owned)
    owned.clear()
    setattr(document, _MODE_ATTR, False)
    setattr(document, _REVISION_ATTR, None)
    return count


def _surgical_visibility(ctx, method, handles):
    """Update existing GPU geometry immediately while REGEN runs async."""
    viewport = getattr(getattr(ctx, "host", None), "viewport", None)
    update = getattr(viewport, method, None)
    if callable(update) and handles:
        update(tuple(handles))


def _refresh(ctx):
    """Use the host's own isolation refresh: invalidates pick/snap + regen.

    No undo step or dirty flag: this is session-only display state.
    """
    host = getattr(ctx, "host", None)
    after = getattr(host, "after_isolation_change", None)
    if callable(after):
        after()
    else:
        # The public plugin API provides regen; version 0.8.0 has the
        # stronger method above and always takes that branch in the GUI.
        ctx.regen()


def hatch_off_command(ctx, *args):
    document = ctx.document
    if document is None:
        ctx.echo(_t("Abre un dibujo antes de ocultar los sombreados."))
        return
    was_off = hatches_are_off(document)
    count = hide_all_hatches(document)
    if not was_off:
        _surgical_visibility(ctx, "hide_handles", _owned(document))
        _refresh(ctx)
    sync_hatch_toggle(getattr(ctx, "host", None))
    ctx.echo(_t('Sombreados ocultos temporalmente: {a0}. El DXF no se modifica.', a0=count))


def hatch_on_command(ctx, *args):
    document = ctx.document
    if document is None:
        ctx.echo(_t("Abre un dibujo antes de mostrar los sombreados."))
        return
    was_off = hatches_are_off(document)
    owned = tuple(_owned(document))
    count = show_all_hatches(document)
    if was_off:
        _surgical_visibility(ctx, "unhide_handles", owned)
        _refresh(ctx)
    sync_hatch_toggle(getattr(ctx, "host", None))
    ctx.echo(_t('Sombreados restaurados: {a0}. Los demás objetos ocultos siguen ocultos.', a0=count))


def hatch_toggle_command(ctx, *args):
    document = ctx.document
    if document is None:
        sync_hatch_toggle(getattr(ctx, "host", None))
        ctx.echo(_t("Abre un dibujo antes de cambiar la visibilidad de los sombreados."))
        return
    if hatches_are_off(document):
        hatch_on_command(ctx)
    else:
        hatch_off_command(ctx)


def hatch_visibility_regen_done(ctx, layout):
    """Hide newly created hatches too, but scan only after a drawing edit.

    IngeCAD builds a scene from a snapshot of hidden_handles. If a hatch was
    created while display was off, request one follow-up render with the new
    handle suppressed. The second regen sees an unchanged revision/hidden
    set and stops; there is no endless regeneration loop.
    """
    sync_hatch_toggle(getattr(ctx, "host", None))
    document = ctx.document
    if document is None or not hatches_are_off(document):
        return
    hidden = hidden_handles(document)
    owned = _owned(document)
    missing = owned - hidden
    revision = getattr(document, "revision", None)
    if (revision == getattr(document, _REVISION_ATTR, None) and not missing):
        return
    if missing:
        hidden.update(missing)  # native UNISOLATEOBJECTS cleared the shared set
    changes = _sync_hidden(document)
    if missing or changes:
        _refresh(ctx)  # reindex picking/snaps, then rebuild the scene
